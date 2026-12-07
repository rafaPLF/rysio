from __future__ import annotations

import hashlib
import time
import xml.etree.ElementTree as ET
from typing import Any

import aiohttp
import discord

from bot.database.repositories.notification_repo import NotificationSubscriptionRepository
from bot.modules.notifications.content import NotificationContent
from bot.modules.notifications.social import (
    SOCIAL_PLATFORMS,
    fetch_instagram_posts,
    fetch_tiktok_posts,
    normalize_social_target,
)

YOUTUBE_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}


def _post_position(post: NotificationContent) -> tuple[int, str]:
    return post.published_at, post.content_id


def _social_cursor(value: str | None) -> tuple[int, str]:
    timestamp, _, post_id = (value or "").partition(":")
    return (int(timestamp), post_id) if timestamp.isdecimal() and len(timestamp) <= 12 else (int(time.time()), "~")


class NotificationService:
    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None
        self._twitch_token: str | None = None
        self._twitch_token_expires_at: float = 0.0
        self._kick_token: str | None = None
        self._kick_token_expires_at: float = 0.0

    async def startup(self) -> None:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20))

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def _fetch_social_posts(self, bot, guild_id: int, platform: str, target: str) -> list[NotificationContent]:
        await self.startup()
        assert self._session is not None
        if platform == "instagram":
            return await fetch_instagram_posts(self._session, bot.settings, target)
        return await fetch_tiktok_posts(self._session, bot, guild_id, target)

    async def _initial_content(self, bot, guild_id: int, platform: str, target: str) -> tuple[str | None, bool]:
        if platform in SOCIAL_PLATFORMS:
            baseline = int(time.time())
            posts = await self._fetch_social_posts(bot, guild_id, platform, target)
            timestamp, post_id = max((baseline, "~"), max(map(_post_position, posts), default=(0, "")))
            return f"{timestamp}:{post_id}", bool(posts)
        latest = await self.fetch_latest_content(bot, platform, target)
        return (latest.content_id if latest and platform == "youtube" else None), latest is not None

    async def add_subscription(
        self,
        bot: discord.Client,
        *,
        guild_id: int,
        platform: str,
        target: str,
        announce_channel_id: int,
        mention_role_id: int | None,
    ):
        normalized_platform = self.normalize_platform(platform)
        normalized_target = self.normalize_target(normalized_platform, target)
        await bot.guild_config.ensure_guild(bot.database, guild_id)  # type: ignore[attr-defined]
        initial_last_seen_content_id, initial_content_found = await self._initial_content(
            bot, guild_id, normalized_platform, normalized_target,
        )

        async with bot.database.session() as session:  # type: ignore[attr-defined]
            repo = NotificationSubscriptionRepository(session)
            subscription = await repo.upsert_subscription(
                guild_id=guild_id,
                platform=normalized_platform,
                target=normalized_target,
                announce_channel_id=announce_channel_id,
                mention_role_id=mention_role_id,
                last_seen_content_id=initial_last_seen_content_id,
                preserve_existing_cursor=normalized_platform in SOCIAL_PLATFORMS,
            )
        return subscription, initial_content_found

    async def remove_subscription(self, bot: discord.Client, *, guild_id: int, platform: str, target: str) -> int:
        async with bot.database.session() as session:  # type: ignore[attr-defined]
            repo = NotificationSubscriptionRepository(session)
            return await repo.delete_by_target(
                guild_id=guild_id,
                platform=self.normalize_platform(platform),
                target=self.normalize_target(self.normalize_platform(platform), target),
            )

    async def list_for_guild(self, bot: discord.Client, guild_id: int):
        async with bot.database.session() as session:  # type: ignore[attr-defined]
            repo = NotificationSubscriptionRepository(session)
            return await repo.list_for_guild(guild_id)

    async def update_subscription(
        self,
        bot: discord.Client,
        *,
        guild_id: int,
        subscription_id: int,
        platform: str,
        target: str,
        announce_channel_id: int,
        mention_role_id: int | None,
    ):
        normalized_platform = self.normalize_platform(platform)
        normalized_target = self.normalize_target(normalized_platform, target)
        async with bot.database.session() as session:  # type: ignore[attr-defined]
            repo = NotificationSubscriptionRepository(session)
            subscription = await repo.get_by_id(subscription_id, lock=True)
            if subscription is None or subscription.guild_id != guild_id:
                return None, False
            same_social_target = (
                normalized_platform in SOCIAL_PLATFORMS
                and (subscription.platform, subscription.target) == (normalized_platform, normalized_target)
            )
            initial_last_seen_content_id, initial_content_found = (None, False) if same_social_target else (
                await self._initial_content(bot, guild_id, normalized_platform, normalized_target)
            )
            subscription = await repo.update_subscription(
                subscription,
                platform=normalized_platform,
                target=normalized_target,
                announce_channel_id=announce_channel_id,
                mention_role_id=mention_role_id,
                enabled=True,
            )
            if initial_last_seen_content_id is not None:
                subscription.last_seen_content_id = initial_last_seen_content_id
                await session.flush()
        return subscription, initial_content_found

    async def delete_subscription_by_id(self, bot: discord.Client, *, guild_id: int, subscription_id: int) -> int:
        async with bot.database.session() as session:  # type: ignore[attr-defined]
            repo = NotificationSubscriptionRepository(session)
            subscription = await repo.get_by_id(subscription_id)
            if subscription is None or subscription.guild_id != guild_id:
                return 0
            return await repo.delete_by_id(subscription_id)

    async def poll_all(self, bot: discord.Client) -> None:
        await self.startup()
        async with bot.database.session() as session:  # type: ignore[attr-defined]
            repo = NotificationSubscriptionRepository(session)
            subscriptions = await repo.list_enabled()

        social_cache: dict = {}
        for subscription in subscriptions:
            await self._process_subscription(bot, subscription, social_cache)

    async def poll_guild(self, bot: discord.Client, guild_id: int) -> int:
        if getattr(bot, "is_guild_blocked", lambda _guild_id: False)(guild_id):
            return 0
        if not getattr(bot, "is_feature_enabled", lambda _guild_id, _feature: True)(guild_id, "notifications"):
            return 0
        await self.startup()
        async with bot.database.session() as session:  # type: ignore[attr-defined]
            repo = NotificationSubscriptionRepository(session)
            subscriptions = await repo.list_for_guild(guild_id)

        processed = 0
        social_cache: dict = {}
        for subscription in subscriptions:
            await self._process_subscription(bot, subscription, social_cache)
            processed += 1
        return processed

    async def _process_subscription(self, bot: discord.Client, subscription, social_cache: dict) -> None:
        if not getattr(subscription, "enabled", True):
            return
        if getattr(bot, "is_guild_blocked", lambda _guild_id: False)(subscription.guild_id):
            return
        if not getattr(bot, "is_feature_enabled", lambda _guild_id, _feature: True)(
            subscription.guild_id,
            "notifications",
        ):
            return

        if subscription.platform in SOCIAL_PLATFORMS:
            await self._process_social_subscription(bot, subscription, social_cache)
            return

        try:
            content = await self.fetch_latest_content(bot, subscription.platform, subscription.target)
        except Exception:
            return

        if content is None or content.content_id == subscription.last_seen_content_id:
            return

        if await self._announce(bot, subscription, content):
            async with bot.database.session() as session:  # type: ignore[attr-defined]
                repo = NotificationSubscriptionRepository(session)
                await repo.update_last_seen_content_id(subscription.id, content.content_id)

    async def _process_social_subscription(self, bot, subscription, cache: dict) -> None:
        platform, target = subscription.platform, subscription.target
        key = (platform, target, subscription.guild_id if platform == "tiktok" else None)
        if key not in cache:
            try:
                cache[key] = await self._fetch_social_posts(bot, subscription.guild_id, platform, target)
            except ValueError:
                cache[key] = []
        if not cache[key]:
            return
        async with bot.database.session() as session:
            current = await NotificationSubscriptionRepository(session).get_by_id(subscription.id, lock=True)
            if current is None or not current.enabled or (current.platform, current.target) != (platform, target):
                return
            cursor = _social_cursor(current.last_seen_content_id)
            for post in sorted(cache[key], key=_post_position):
                position = _post_position(post)
                if position <= cursor:
                    continue
                nonce = hashlib.blake2s(f"social:{current.id}:{post.content_id}".encode(), digest_size=12).hexdigest()
                if not await self._announce(bot, current, post, nonce=nonce):
                    return
                cursor = position
                current.last_seen_content_id = f"{post.published_at}:{post.content_id}"

    async def _announce(self, bot, subscription, content: NotificationContent, *, nonce: str | None = None) -> bool:
        guild = bot.get_guild(subscription.guild_id)
        if guild is None:
            return False

        channel = guild.get_channel(subscription.announce_channel_id)
        if not isinstance(channel, discord.TextChannel):
            return False

        bot_member = guild.me or guild.get_member(bot.user.id)  # type: ignore[attr-defined]
        if bot_member is None:
            return False
        permissions = channel.permissions_for(bot_member)
        if not (permissions.view_channel and permissions.send_messages and permissions.embed_links):
            return False

        embed = self._build_announcement_embed(content)
        try:
            role = guild.get_role(subscription.mention_role_id) if subscription.mention_role_id else None
            message_content = self._build_announcement_message(content, role)
            allowed_mentions = discord.AllowedMentions(roles=[role] if role else False, everyone=False, users=False, replied_user=False)
            await channel.send(content=message_content, embed=embed, allowed_mentions=allowed_mentions, nonce=nonce)
        except (discord.HTTPException, aiohttp.ClientError, TimeoutError):
            return False
        return True

    def normalize_platform(self, platform: str) -> str:
        normalized = platform.strip().lower()
        if normalized not in {"youtube", "twitch", "kick"} | SOCIAL_PLATFORMS:
            raise ValueError("unsupported_platform")
        return normalized

    def normalize_target(self, platform: str, target: str) -> str:
        raw = target.strip()
        if platform in SOCIAL_PLATFORMS:
            return normalize_social_target(platform, raw)
        if platform == "youtube":
            if "/channel/" in raw:
                raw = raw.split("/channel/", 1)[1].split("/", 1)[0]
            return raw
        if raw.startswith("https://"):
            raw = raw.rstrip("/").rsplit("/", 1)[-1]
        return raw.lower()

    async def fetch_latest_content(
        self,
        bot: discord.Client,
        platform: str,
        target: str,
    ) -> NotificationContent | None:
        await self.startup()
        if self._session is None:
            return None
        if platform == "youtube":
            return await self._fetch_youtube_latest(target)
        if platform == "twitch":
            return await self._fetch_twitch_latest(bot, target)
        if platform == "kick":
            return await self._fetch_kick_latest(bot, target)
        return None

    async def _fetch_youtube_latest(self, channel_id: str) -> NotificationContent | None:
        assert self._session is not None
        async with self._session.get(
            "https://www.youtube.com/feeds/videos.xml",
            params={"channel_id": channel_id},
        ) as response:
            if response.status >= 400:
                return None
            xml_text = await response.text()

        root = ET.fromstring(xml_text)
        entry = root.find("atom:entry", YOUTUBE_ATOM_NS)
        if entry is None:
            return None

        video_id = entry.findtext("yt:videoId", default="", namespaces=YOUTUBE_ATOM_NS).strip()
        title = entry.findtext("atom:title", default="Neues Video", namespaces=YOUTUBE_ATOM_NS).strip()
        link = entry.find("atom:link", YOUTUBE_ATOM_NS)
        author = entry.find("atom:author/atom:name", YOUTUBE_ATOM_NS)
        if not video_id:
            return None

        return NotificationContent(
            content_id=video_id,
            title=title or "Neues Video",
            url=link.attrib.get("href", f"https://www.youtube.com/watch?v={video_id}") if link is not None else f"https://www.youtube.com/watch?v={video_id}",
            creator_name=author.text.strip() if author is not None and author.text else channel_id,
            description="Neues YouTube-Video hochgeladen.",
            thumbnail_url=f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
            platform_label="YouTube",
        )

    async def _fetch_twitch_latest(self, bot: discord.Client, login_name: str) -> NotificationContent | None:
        assert self._session is not None
        token = await self._get_twitch_app_token(bot)
        if token is None or not bot.settings.twitch_client_id:  # type: ignore[attr-defined]
            return None

        headers = {
            "Authorization": f"Bearer {token}",
            "Client-ID": bot.settings.twitch_client_id,  # type: ignore[attr-defined]
        }
        async with self._session.get(
            "https://api.twitch.tv/helix/streams",
            params={"user_login": login_name},
            headers=headers,
        ) as response:
            if response.status >= 400:
                return None
            payload = await response.json()

        data = payload.get("data") or []
        if not data:
            return None
        stream = data[0]
        thumbnail = str(stream.get("thumbnail_url", "")).replace("{width}", "1280").replace("{height}", "720")
        return NotificationContent(
            content_id=str(stream.get("id")),
            title=str(stream.get("title") or f"{login_name} ist live"),
            url=f"https://www.twitch.tv/{login_name}",
            creator_name=str(stream.get("user_name") or login_name),
            description=str(stream.get("game_name") or "Twitch Livestream"),
            thumbnail_url=thumbnail or None,
            platform_label="Twitch",
        )

    async def _fetch_kick_latest(self, bot: discord.Client, slug: str) -> NotificationContent | None:
        assert self._session is not None
        token = await self._get_kick_app_token(bot)
        if token is None:
            return None

        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        async with self._session.get(
            "https://api.kick.com/public/v1/channels",
            params={"slug": slug},
            headers=headers,
        ) as response:
            if response.status >= 400:
                return None
            payload = await response.json()

        data = payload.get("data")
        if isinstance(data, list) and data:
            channel = data[0]
            if isinstance(channel, dict):
                return self._parse_kick_channel_payload(slug, channel)
        return None

    async def _get_twitch_app_token(self, bot: discord.Client) -> str | None:
        if time.time() < self._twitch_token_expires_at and self._twitch_token:
            return self._twitch_token

        client_id = bot.settings.twitch_client_id  # type: ignore[attr-defined]
        client_secret = bot.settings.twitch_client_secret  # type: ignore[attr-defined]
        if not client_id or not client_secret or self._session is None:
            return None

        async with self._session.post(
            "https://id.twitch.tv/oauth2/token",
            params={
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "client_credentials",
            },
        ) as response:
            if response.status >= 400:
                return None
            payload = await response.json()

        access_token = payload.get("access_token")
        expires_in = int(payload.get("expires_in") or 0)
        if not access_token:
            return None

        self._twitch_token = str(access_token)
        self._twitch_token_expires_at = time.time() + max(60, expires_in - 120)
        return self._twitch_token

    async def _get_kick_app_token(self, bot: discord.Client) -> str | None:
        if time.time() < self._kick_token_expires_at and self._kick_token:
            return self._kick_token

        client_id = bot.settings.kick_client_id  # type: ignore[attr-defined]
        client_secret = bot.settings.kick_client_secret  # type: ignore[attr-defined]
        if not client_id or not client_secret or self._session is None:
            return None

        async with self._session.post(
            "https://id.kick.com/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        ) as response:
            if response.status >= 400:
                return None
            payload = await response.json()

        access_token = payload.get("access_token")
        expires_in = int(payload.get("expires_in") or 0)
        if not access_token:
            return None

        self._kick_token = str(access_token)
        self._kick_token_expires_at = time.time() + max(60, expires_in - 120)
        return self._kick_token

    def _build_announcement_embed(self, content: NotificationContent) -> discord.Embed:
        embed = discord.Embed(
            title=content.title,
            url=content.url,
            description=content.description,
            color={"Twitch": discord.Color.purple(), "Instagram": 0xE1306C, "TikTok": 0x252A37}.get(content.platform_label, discord.Color.red()),
        )
        embed.add_field(name="Plattform", value=content.platform_label, inline=True)
        embed.add_field(name="Creator", value=content.creator_name, inline=True)
        embed.add_field(name="Link", value=f"[Jetzt ansehen]({content.url})", inline=False)
        if content.thumbnail_url:
            embed.set_image(url=content.thumbnail_url)
        return embed

    def _build_announcement_message(self, content: NotificationContent, role: discord.Role | None) -> str:
        prefix = f"{role.mention} " if role else ""
        creator = discord.utils.escape_markdown(content.creator_name)
        if content.platform_label == "Instagram":
            kind = "ein neues Reel" if content.title == "Neues Reel" else "einen neuen Beitrag"
            return f"{prefix}{creator} hat {kind} auf Instagram veröffentlicht."
        if content.platform_label == "TikTok":
            return f"{prefix}{creator} hat ein neues Video auf TikTok veröffentlicht."
        return f"{prefix}{creator} ist jetzt live!"

    def _parse_kick_channel_payload(self, slug: str, payload: dict[str, Any]) -> NotificationContent | None:
        livestream = payload.get("stream") or payload.get("livestream") or payload.get("broadcast")
        if not isinstance(livestream, dict):
            return None

        if not self._kick_stream_looks_live(livestream):
            return None

        creator_name = self._pick_first_string(
            payload.get("slug"),
            payload.get("slug"),
            slug,
        )
        title = self._pick_first_string(
            payload.get("stream_title"),
            livestream.get("title"),
            livestream.get("session_title"),
            f"{slug} ist live auf Kick",
        )
        content_id = self._pick_first_string(
            livestream.get("id"),
            livestream.get("created_at"),
            livestream.get("start_time"),
            livestream.get("started_at"),
            title,
            slug,
        )
        thumbnail = self._pick_first_string(
            livestream.get("thumbnail"),
            livestream.get("thumbnail_url"),
            payload.get("banner_image", {}).get("url") if isinstance(payload.get("banner_image"), dict) else None,
        )

        return NotificationContent(
            content_id=content_id,
            title=title,
            url=f"https://kick.com/{slug}",
            creator_name=creator_name,
            description=self._pick_first_string(
                payload.get("category", {}).get("name") if isinstance(payload.get("category"), dict) else None,
                "Kick Livestream gestartet.",
            ),
            thumbnail_url=thumbnail,
            platform_label="Kick",
        )

    def _kick_stream_looks_live(self, livestream: dict[str, Any]) -> bool:
        for key in ("is_live", "live", "isLivestream", "livestream"):
            value = livestream.get(key)
            if isinstance(value, bool):
                return value

        status = self._pick_first_string(
            livestream.get("status"),
            livestream.get("livestream_status"),
            livestream.get("state"),
        ).lower()
        if status in {"live", "online", "streaming"}:
            return True

        if livestream.get("session_title") or livestream.get("title"):
            if livestream.get("started_at") or livestream.get("start_time") or livestream.get("created_at"):
                return True

        return False

    def _pick_first_string(self, *values: Any) -> str:
        for value in values:
            if value is None:
                continue
            text = str(value).strip()
            if text:
                return text
        return ""
