from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone

import aiohttp
import discord
from sqlalchemy import delete, select

from bot.database.models.game_patch import GamePatchDelivery, GamePatchRelease, GamePatchSettings
from bot.modules.game_patches.sources import GAMES, Patch, enrich_patch, fetch_patches, visible_patch_notes

logger = logging.getLogger(__name__)
RETENTION = timedelta(days=14)
SOURCE_ERRORS = (aiohttp.ClientError, TimeoutError, ValueError, TypeError)


class LatestPatchPreview:
    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, Patch]] = {}
        self._locks = {key: asyncio.Lock() for key in GAMES}

    async def get(self, game_key: str) -> Patch:
        async with self._locks[game_key]:
            cached = self._cache.get(game_key)
            if cached and time.monotonic() - cached[0] < 600:
                return cached[1]
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
                    patches = await fetch_patches(session, GAMES[game_key])
                    published = [patch for patch in patches if patch.published_at <= datetime.now(timezone.utc)]
                    if not published:
                        raise ValueError("No published patches available")
                    patch = max(published, key=lambda item: item.published_at)
                    patch = await enrich_patch(session, GAMES[game_key], patch)
            except SOURCE_ERRORS:
                if cached:
                    return cached[1]
                raise
            self._cache[game_key] = time.monotonic(), patch
            return patch


def patch_channel(guild: discord.Guild, channel_id: int) -> discord.TextChannel | None:
    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel) or guild.me is None:
        return None
    permissions = channel.permissions_for(guild.me)
    if not (permissions.view_channel and permissions.send_messages and permissions.embed_links):
        return None
    return channel


def configured_games(default_channel_id: int, games: dict[str, int | None], previous, now: datetime) -> dict:
    watches = {}
    for game, override in games.items():
        old = previous.games.get(game) if previous else None
        unchanged = old is not None and (old["channel_id"] or previous.default_channel_id) == (override or default_channel_id)
        watches[game] = {"channel_id": override, "since": old["since"] if unchanged else now.isoformat()}
    return watches


def patch_message(game_key: str, patch: Patch | GamePatchRelease, *, test: bool = False) -> dict:
    game = GAMES[game_key]
    timestamp = patch.published_at
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    points = []
    for note in visible_patch_notes(patch.summary):
        label, separator, body = note.partition(" · ")
        if separator:
            points.append(f"• **{discord.utils.escape_markdown(label)}** · {discord.utils.escape_markdown(body)}")
        else:
            points.append(f"• {discord.utils.escape_markdown(note)}")
    title = patch.title
    if title.casefold().startswith(game.name.casefold() + " "):
        title = title[len(game.name):].lstrip(" –—-")
    embed = discord.Embed(
        title=discord.utils.escape_markdown(title)[:256],
        description=("**TL;DR**\n\n" + "\n".join(points)) if points else None,
        colour=game.color, timestamp=timestamp,
    )
    embed.set_author(name=game.name)
    if test:
        embed.set_footer(text="Rysio · Testpost")
    ui = discord.ui.View(timeout=None)
    ui.add_item(discord.ui.Button(label="Vollständige Patchnotizen", style=discord.ButtonStyle.link, url=patch.url))
    return {"embed": embed, "view": ui, "allowed_mentions": discord.AllowedMentions.none()}


async def send_test_post(channel: discord.TextChannel, game_key: str, patch: Patch) -> discord.Message:
    return await channel.send(**patch_message(game_key, patch, test=True))


async def _with_details(session: aiohttp.ClientSession, game_key: str, patch: Patch) -> Patch | None:
    try:
        return await enrich_patch(session, GAMES[game_key], patch)
    except SOURCE_ERRORS as error:
        logger.warning("Could not fetch patch details for %s/%s: %s", game_key, patch.source_id, error)
        return None


async def _fetch_game(session: aiohttp.ClientSession, game_key: str) -> tuple[str, list[Patch]]:
    try:
        return game_key, await fetch_patches(session, GAMES[game_key])
    except SOURCE_ERRORS as error:
        logger.warning("Could not fetch patch updates for %s: %s", game_key, error)
        return game_key, []


async def poll_patch_updates(bot) -> None:
    if bot.maintenance_active or not bot.is_ready():
        return
    cutoff = datetime.now(timezone.utc) - RETENTION
    async with bot.database.session() as db:
        settings = list(await db.scalars(select(GamePatchSettings)))
        await db.execute(delete(GamePatchRelease).where(GamePatchRelease.published_at < cutoff))
        await db.execute(delete(GamePatchDelivery).where(GamePatchDelivery.sent_at < cutoff))
        known = set((await db.execute(select(GamePatchRelease.game, GamePatchRelease.source_id))).tuples().all())
    games = {game for entry in settings for game in entry.games if game in GAMES}
    if not games:
        return

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=18)) as session:
        results = await asyncio.gather(*(_fetch_game(session, key) for key in games))
        new_patches = {
            (game_key, patch.source_id): patch for game_key, patches in results for patch in patches
            if patch.published_at >= cutoff and (game_key, patch.source_id) not in known
        }
        details = await asyncio.gather(*(
            _with_details(session, game_key, patch) for (game_key, _), patch in new_patches.items()
        ))

    now = datetime.now(timezone.utc)
    async with bot.database.session() as db:
        for (game_key, _), patch in zip(new_patches, details):
            if patch is None:
                continue
            db.add(GamePatchRelease(
                game=game_key, source_id=patch.source_id, title=patch.title,
                summary=patch.summary, url=patch.url, published_at=patch.published_at,
            ))
        releases = list(await db.scalars(
            select(GamePatchRelease).where(GamePatchRelease.game.in_(games), GamePatchRelease.published_at <= now)
            .order_by(GamePatchRelease.published_at, GamePatchRelease.source_id),
        ))
        subscriptions = list(await db.scalars(select(GamePatchSettings)))
        deliveries = (await db.execute(
            select(GamePatchDelivery.guild_id, GamePatchDelivery.channel_id, GamePatchDelivery.game, GamePatchDelivery.source_id),
        )).tuples().all()
    sent = set(deliveries)
    by_game: dict[str, list[GamePatchRelease]] = {}
    for release in releases:
        by_game.setdefault(release.game, []).append(release)

    for subscription in subscriptions:
        if bot.maintenance_active:
            return
        guild = bot.get_guild(subscription.guild_id)
        if guild is None or guild.unavailable or bot.is_guild_blocked(guild.id):
            continue
        for game, watch in subscription.games.items():
            candidates = by_game.get(game, [])
            if not candidates:
                continue
            channel_id = watch["channel_id"] or subscription.default_channel_id
            channel = patch_channel(guild, channel_id)
            if channel is None:
                continue
            since = datetime.fromisoformat(watch["since"]).astimezone(timezone.utc)
            for release in candidates:
                published = release.published_at
                if published.tzinfo is None:
                    published = published.replace(tzinfo=timezone.utc)
                key = guild.id, channel_id, game, release.source_id
                if published <= since or key in sent:
                    continue
                async with bot.database.session() as db:
                    current = await db.get(GamePatchSettings, guild.id)
                    if current is None or current.games.get(game) != watch or current.default_channel_id != subscription.default_channel_id:
                        break
                if bot.maintenance_active or bot.is_guild_blocked(guild.id):
                    break
                nonce = hashlib.blake2s(repr(key).encode(), digest_size=12).hexdigest()
                try:
                    await channel.send(nonce=nonce, **patch_message(game, release))
                except (discord.HTTPException, aiohttp.ClientError, TimeoutError, OSError):
                    logger.debug("Patch delivery failed in channel %d", channel_id, exc_info=True)
                    break
                async with bot.database.session() as db:
                    if await db.get(GamePatchDelivery, key) is None:
                        db.add(GamePatchDelivery(
                            guild_id=guild.id, channel_id=channel_id, game=game, source_id=release.source_id,
                            sent_at=datetime.now(timezone.utc),
                        ))
                sent.add(key)
