from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.database.models.admin import (
    AdminActionLog,
    AdminAnnouncement,
    BotMaintenance,
    GuildActivity,
    GuildFeatureToggle,
    GuildMembershipEvent,
    GuildRestriction,
    SystemError,
)


MANAGEABLE_FEATURES = (
    "tickets",
    "verification",
    "welcome",
    "join_to_create",
    "notifications",
    "stats",
    "moderation",
    "reaction_roles",
    "autoroles",
    "antispam",
    "logs",
)
SYSTEM_ERROR_LIMIT = 500


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class AdminRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_maintenance(self) -> BotMaintenance | None:
        return await self.session.get(BotMaintenance, 1)

    async def set_maintenance(
        self,
        *,
        active: bool,
        message: str | None,
        actor_user_id: int,
    ) -> BotMaintenance:
        entry = await self.get_maintenance()
        if entry is None:
            entry = BotMaintenance(id=1)
            self.session.add(entry)
        entry.active = active
        entry.message = message.strip() if message else None
        entry.updated_by_user_id = actor_user_id
        entry.updated_at = datetime.now(timezone.utc)
        await self.session.flush()
        return entry

    async def list_disabled_features(self) -> dict[int, set[str]]:
        query = select(GuildFeatureToggle).where(GuildFeatureToggle.enabled.is_(False))
        result = await self.session.execute(query)
        disabled: dict[int, set[str]] = {}
        for entry in result.scalars().all():
            disabled.setdefault(entry.guild_id, set()).add(entry.feature_key)
        return disabled

    async def list_feature_toggles(self, guild_id: int) -> list[GuildFeatureToggle]:
        query = select(GuildFeatureToggle).where(GuildFeatureToggle.guild_id == guild_id)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def is_feature_enabled(self, guild_id: int, feature_key: str, *, default: bool) -> bool:
        entry = await self.session.get(GuildFeatureToggle, (guild_id, feature_key))
        return entry.enabled if entry is not None else default

    async def set_feature_enabled(
        self,
        guild_id: int,
        feature_key: str,
        *,
        enabled: bool,
        actor_user_id: int,
    ) -> GuildFeatureToggle:
        entry = await self.session.get(GuildFeatureToggle, (guild_id, feature_key))
        if entry is None:
            entry = GuildFeatureToggle(guild_id=guild_id, feature_key=feature_key)
            self.session.add(entry)
        entry.enabled = enabled
        entry.updated_by_user_id = actor_user_id
        entry.updated_at = datetime.now(timezone.utc)
        await self.session.flush()
        return entry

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

    async def record_error(
        self,
        *,
        source: str,
        message: str,
        traceback_text: str | None = None,
        guild_id: int | None = None,
        level: str = "error",
    ) -> SystemError:
        normalized_message = message.strip()[:4000] or "Unbekannter Fehler"
        query = select(SystemError).where(
            SystemError.source == source[:96],
            SystemError.message == normalized_message,
            SystemError.guild_id == guild_id,
            SystemError.resolved.is_(False),
        )
        existing = (await self.session.execute(query)).scalars().first()
        now = datetime.now(timezone.utc)
        if existing is not None:
            existing.occurrence_count += 1
            existing.last_seen_at = now
            existing.traceback_text = traceback_text[-12000:] if traceback_text else existing.traceback_text
            await self.session.flush()
            return existing

        entry = SystemError(
            source=source[:96],
            level=level[:16],
            message=normalized_message,
            traceback_text=traceback_text[-12000:] if traceback_text else None,
            guild_id=guild_id,
            first_seen_at=now,
            last_seen_at=now,
        )
        self.session.add(entry)
        await self.session.flush()
        older_ids = (
            select(SystemError.id)
            .order_by(desc(SystemError.last_seen_at), desc(SystemError.id))
            .offset(SYSTEM_ERROR_LIMIT)
        )
        await self.session.execute(delete(SystemError).where(SystemError.id.in_(older_ids)))
        return entry

    async def list_errors(self, *, limit: int = 100, include_resolved: bool = False) -> list[SystemError]:
        query = select(SystemError)
        if not include_resolved:
            query = query.where(SystemError.resolved.is_(False))
        query = query.order_by(desc(SystemError.last_seen_at), desc(SystemError.id)).limit(limit)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def resolve_error(self, error_id: int, *, actor_user_id: int) -> SystemError | None:
        entry = await self.session.get(SystemError, error_id)
        if entry is None:
            return None
        entry.resolved = True
        entry.resolved_at = datetime.now(timezone.utc)
        entry.resolved_by_user_id = actor_user_id
        await self.session.flush()
        return entry

    async def list_activity(self, *, limit: int = 100, guild_id: int | None = None) -> list[GuildActivity]:
        query = select(GuildActivity)
        if guild_id is not None:
            query = query.where(GuildActivity.guild_id == guild_id)
        query = query.order_by(desc(GuildActivity.created_at), desc(GuildActivity.id)).limit(limit)
        result = await self.session.execute(query)
        return list(result.scalars().all())

    def add_membership_event(
        self, *, guild_id: int, guild_name: str, event_type: Literal["joined", "removed"],
        occurred_at: datetime,
    ) -> None:
        self.session.add(GuildMembershipEvent(
            guild_id=guild_id,
            guild_name=guild_name,
            event_type=event_type,
            created_at=occurred_at,
        ))

    async def latest_membership_event(
        self, guild_id: int, *, event_type: Literal["joined", "removed"] | None = None,
    ) -> GuildMembershipEvent | None:
        query = select(GuildMembershipEvent).where(GuildMembershipEvent.guild_id == guild_id)
        if event_type is not None:
            query = query.where(GuildMembershipEvent.event_type == event_type)
        return await self.session.scalar(
            query.order_by(GuildMembershipEvent.created_at.desc(), GuildMembershipEvent.id.desc()).limit(1),
        )

    async def sync_membership_join(self, *, guild_id: int, guild_name: str, joined_at: datetime) -> None:
        latest = await self.latest_membership_event(guild_id)
        if latest is not None:
            last_time = _as_utc(latest.created_at)
            if last_time is not None and joined_at <= last_time:
                if latest.event_type == "joined" and joined_at < last_time:
                    last_removal = await self.latest_membership_event(guild_id, event_type="removed")
                    last_removal_time = _as_utc(last_removal.created_at) if last_removal else None
                    if last_removal_time is None or joined_at > last_removal_time:
                        # Replace the observation time for this connection with Discord's timestamp.
                        latest.created_at = joined_at
                return
        self.add_membership_event(guild_id=guild_id, guild_name=guild_name, event_type="joined", occurred_at=joined_at)

    async def list_membership_events(self, *, since: datetime | None, until: datetime) -> list[GuildMembershipEvent]:
        query = select(GuildMembershipEvent).where(GuildMembershipEvent.created_at <= until)
        if since is not None:
            query = query.where(GuildMembershipEvent.created_at >= since)
        result = await self.session.scalars(
            query.order_by(GuildMembershipEvent.created_at.desc(), GuildMembershipEvent.id.desc()),
        )
        return list(result)
