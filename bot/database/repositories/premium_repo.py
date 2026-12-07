from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.database.models.founder import FounderApplication
from bot.database.models.premium import PremiumSubscription


@dataclass(frozen=True)
class PremiumEntitlement:
    plan: str
    expires_at: datetime | None


class PremiumRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _as_utc(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    async def get_latest_subscription(self, guild_id: int) -> PremiumSubscription | None:
        query = (
            select(PremiumSubscription)
            .where(PremiumSubscription.guild_id == guild_id)
            .order_by(desc(PremiumSubscription.created_at), desc(PremiumSubscription.id))
            .limit(1)
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def get_active_subscription(self, guild_id: int) -> PremiumSubscription | None:
        subscription = await self.get_latest_subscription(guild_id)
        if subscription is None or subscription.status != "active" or subscription.plan == "free":
            return None

        expires_at = self._as_utc(subscription.expires_at)
        if expires_at is not None and expires_at <= datetime.now(timezone.utc):
            return None
        return subscription

    async def get_active_plan(self, guild_id: int) -> str:
        return (await self.get_entitlement(guild_id)).plan

    async def get_entitlement(self, guild_id: int) -> PremiumEntitlement:
        founder = await self.session.get(FounderApplication, guild_id)
        if founder is not None and founder.status == "accepted" and founder.founder_enabled:
            return PremiumEntitlement("premium", None)
        subscription = await self.get_active_subscription(guild_id)
        if subscription is not None:
            return PremiumEntitlement(subscription.plan, subscription.expires_at)
        return PremiumEntitlement("free", None)

    async def list_history(self, guild_id: int, *, limit: int = 25) -> list[PremiumSubscription]:
        query = (
            select(PremiumSubscription)
            .where(PremiumSubscription.guild_id == guild_id)
            .order_by(desc(PremiumSubscription.created_at), desc(PremiumSubscription.id))
            .limit(limit)
        )
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def set_plan(
        self,
        guild_id: int,
        plan: str,
        *,
        active: bool,
        expires_at: datetime | None = None,
    ) -> PremiumSubscription:
        subscription = PremiumSubscription(
            guild_id=guild_id,
            plan=plan,
            status="active" if active else "inactive",
            source="owner_override",
            expires_at=self._as_utc(expires_at) if active else datetime.now(timezone.utc),
        )
        self.session.add(subscription)
        await self.session.flush()
        return subscription
