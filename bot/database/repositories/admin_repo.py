from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.database.models.admin import AdminActionLog, AdminAnnouncement, GuildRestriction


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class AdminRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_restriction(self, guild_id: int) -> GuildRestriction | None:
        return await self.session.get(GuildRestriction, guild_id)

    async def is_guild_restricted(self, guild_id: int) -> bool:
        restriction = await self.get_restriction(guild_id)
        if restriction is None or not restriction.active:
            return False
        expires_at = _as_utc(restriction.expires_at)
        return expires_at is None or expires_at > datetime.now(timezone.utc)

    async def list_restricted_guild_ids(self) -> list[int]:
        query = select(GuildRestriction).where(GuildRestriction.active.is_(True))
        result = await self.session.execute(query)
        now = datetime.now(timezone.utc)
        return [
            entry.guild_id
            for entry in result.scalars().all()
            if _as_utc(entry.expires_at) is None or _as_utc(entry.expires_at) > now
        ]

    async def list_active_restrictions(self) -> list[GuildRestriction]:
        query = select(GuildRestriction).where(GuildRestriction.active.is_(True))
        result = await self.session.execute(query)
        now = datetime.now(timezone.utc)
        return [
            entry
            for entry in result.scalars().all()
            if _as_utc(entry.expires_at) is None or _as_utc(entry.expires_at) > now
        ]

    async def set_restriction(
        self,
        guild_id: int,
        *,
        active: bool,
        reason: str | None,
        expires_at: datetime | None,
        actor_user_id: int,
    ) -> GuildRestriction:
        restriction = await self.get_restriction(guild_id)
        if restriction is None:
            restriction = GuildRestriction(guild_id=guild_id)
            self.session.add(restriction)
        restriction.active = active
        restriction.reason = reason.strip() if reason else None
        restriction.expires_at = _as_utc(expires_at) if active else None
        restriction.updated_by_user_id = actor_user_id
        restriction.updated_at = datetime.now(timezone.utc)
        await self.session.flush()
        return restriction

    async def add_action(
        self,
        *,
        action_type: str,
        actor_user_id: int,
        summary: str,
        guild_id: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> AdminActionLog:
        entry = AdminActionLog(
            action_type=action_type,
            actor_user_id=actor_user_id,
            guild_id=guild_id,
            summary=summary[:255],
            details_json=json.dumps(details, ensure_ascii=False) if details else None,
        )
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def list_actions(self, *, limit: int = 50, guild_id: int | None = None) -> list[AdminActionLog]:
        query = select(AdminActionLog)
        if guild_id is not None:
            query = query.where(AdminActionLog.guild_id == guild_id)
        query = query.order_by(desc(AdminActionLog.created_at), desc(AdminActionLog.id)).limit(limit)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def create_announcement(
        self,
        *,
        title: str,
        message: str,
        target_scope: str,
        guild_id: int | None,
        actor_user_id: int,
    ) -> AdminAnnouncement:
        announcement = AdminAnnouncement(
            title=title,
            message=message,
            target_scope=target_scope,
            guild_id=guild_id,
            created_by_user_id=actor_user_id,
        )
        self.session.add(announcement)
        await self.session.flush()
        return announcement

    async def complete_announcement(
        self,
        announcement: AdminAnnouncement,
        *,
        sent_count: int,
        failed_count: int,
    ) -> None:
        announcement.sent_count = sent_count
        announcement.failed_count = failed_count
        announcement.status = "sent" if failed_count == 0 else ("partial" if sent_count else "failed")
        announcement.completed_at = datetime.now(timezone.utc)
        await self.session.flush()

    async def list_announcements(self, *, limit: int = 25) -> list[AdminAnnouncement]:
        query = (
            select(AdminAnnouncement)
            .order_by(desc(AdminAnnouncement.created_at), desc(AdminAnnouncement.id))
            .limit(limit)
        )
        result = await self.session.execute(query)
        return list(result.scalars().all())
