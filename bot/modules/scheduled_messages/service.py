from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime, timedelta, timezone

import aiohttp
import discord
from sqlalchemy import or_, select

from bot.database.models.scheduled_message import ScheduledMessage
from bot.modules.scheduled_messages.schedule import as_utc, next_occurrence

logger = logging.getLogger(__name__)
DELIVERY_WINDOW = timedelta(hours=1)


def writable_channel(guild: discord.Guild, channel_id: int) -> discord.TextChannel | None:
    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel) or guild.me is None:
        return None
    permissions = channel.permissions_for(guild.me)
    return channel if permissions.view_channel and permissions.send_messages else None


def next_message_run(message: ScheduledMessage, after: datetime) -> datetime | None:
    return next_occurrence(message.days, message.local_time, message.timezone, message.repeat_days, after)


def due_query(now: datetime):
    return select(ScheduledMessage).where(
        ScheduledMessage.enabled.is_(True),
        ScheduledMessage.next_run_at <= now,
        or_(ScheduledMessage.retry_at.is_(None), ScheduledMessage.retry_at <= now),
    )


async def deliver_scheduled_messages(bot, *, now: datetime | None = None) -> None:
    if bot.maintenance_active or not bot.is_ready():
        return
    now = now or datetime.now(timezone.utc)
    async with bot.database.session() as db:
        ids = list(await db.scalars(
            due_query(now).with_only_columns(ScheduledMessage.id)
            .order_by(ScheduledMessage.retry_at.asc().nulls_first(), ScheduledMessage.next_run_at)
            .limit(40),
        ))
    for message_id in ids:
        if bot.maintenance_active:
            return
        async with bot.database.session() as db:
            message = await db.scalar(
                due_query(now).where(ScheduledMessage.id == message_id).with_for_update(skip_locked=True),
            )
            if message is not None:
                await _deliver(bot, message, now)


async def _deliver(bot, message: ScheduledMessage, now: datetime) -> None:
    due = as_utc(message.next_run_at)
    if due < now - DELIVERY_WINDOW:
        message.next_run_at = next_message_run(message, now - DELIVERY_WINDOW)
        message.retry_at = None
        message.last_error = "missed"
        return

    guild = bot.get_guild(message.guild_id)
    if guild is None or guild.unavailable or bot.is_guild_blocked(message.guild_id):
        channel = None
    else:
        channel = writable_channel(guild, message.channel_id)
    if channel is None:
        message.last_error = "channel_unavailable"
        message.retry_at = now + timedelta(minutes=5)
        return

    key = f"schedule:{message.guild_id}:{message.id}:{message.channel_id}:{due.isoformat()}"
    nonce = hashlib.blake2s(key.encode(), digest_size=12).hexdigest()
    try:
        await asyncio.wait_for(channel.send(
            message.message, nonce=nonce, allowed_mentions=discord.AllowedMentions.none(),
        ), timeout=12)
    except (discord.HTTPException, aiohttp.ClientError, TimeoutError, OSError):
        message.last_error = "delivery_failed"
        message.retry_at = now + timedelta(minutes=2)
        logger.debug("Scheduled message delivery failed for id=%s", message.id)
        return

    message.last_sent_at = now
    message.next_run_at = next_message_run(message, now)
    message.retry_at = None
    message.last_error = None
