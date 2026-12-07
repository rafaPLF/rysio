from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from bot.database.models.founder import FeaturedCommunity, FounderApplication


class FounderRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def submit(
        self, *, guild_id: int, guild_name: str, guild_icon: str | None, applicant_id: int
    ) -> FounderApplication:
        existing = await self.session.get(FounderApplication, guild_id)
        if existing is not None:
            return existing
        try:
            async with self.session.begin_nested():
                entry = FounderApplication(
                    guild_id=guild_id, guild_name=guild_name, guild_icon=guild_icon, applicant_id=applicant_id,
                )
                self.session.add(entry)
                await self.session.flush()
        except IntegrityError:
            existing = await self.session.get(FounderApplication, guild_id)
            if existing is None:
                raise
            return existing
        return entry

    async def list_applications(self, *, public: bool = False) -> list[FounderApplication]:
        statement = select(FounderApplication)
        if public:
            statement = statement.where(FounderApplication.status.in_(("pending", "accepted")))
        statement = statement.order_by(FounderApplication.created_at, FounderApplication.guild_id)
        return list((await self.session.scalars(statement)).all())

    async def lock_reviews(self) -> None:
        if self.session.get_bind().dialect.name == "postgresql":
            await self.session.execute(text("LOCK TABLE founder_applications IN SHARE ROW EXCLUSIVE MODE"))

    async def count_founders(self) -> int:
        statement = select(func.count()).select_from(FounderApplication).where(
            FounderApplication.status == "accepted", FounderApplication.founder_enabled.is_(True),
        )
        return int(await self.session.scalar(statement) or 0)

    async def list_featured_communities(self) -> tuple[int, ...]:
        return tuple(await self.session.scalars(select(FeaturedCommunity.guild_id).order_by(FeaturedCommunity.guild_id)))

    async def add_featured_founder(self, *, guild_id: int, name: str, icon: str | None, owner_id: int) -> FounderApplication:
        entry = FounderApplication(
            guild_id=guild_id, guild_name=name, guild_icon=icon, applicant_id=owner_id,
            status="accepted", reviewed_at=datetime.now(timezone.utc), reviewed_by=owner_id,
        )
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def review(self, guild_id: int, *, decision: str, owner_id: int) -> FounderApplication | None:
        statement = (
            update(FounderApplication)
            .where(FounderApplication.guild_id == guild_id, FounderApplication.status == "pending")
            .values(status=decision, reviewed_at=datetime.now(timezone.utc), reviewed_by=owner_id)
            .returning(FounderApplication)
        )
        return (await self.session.execute(statement)).scalar_one_or_none()
