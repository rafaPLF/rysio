from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from bot.database.models.guild_statistics import GuildMemberStatisticsBucket, GuildStatisticsSnapshot
from bot.database.models.ticket import Ticket


class GuildStatisticsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._insert = sqlite_insert if session.get_bind().dialect.name == "sqlite" else postgres_insert

    async def record_member_change(self, guild_id: int, activity_day: date, publishes_at: datetime, *, joined: bool) -> None:
        table = GuildMemberStatisticsBucket
        stmt = self._insert(table).values(
            guild_id=guild_id, activity_day=activity_day, publishes_at=publishes_at,
            joined=int(joined), left=int(not joined),
        )
        await self.session.execute(stmt.on_conflict_do_update(
            index_elements=[table.guild_id, table.activity_day, table.publishes_at],
            set_={"joined": table.joined + stmt.excluded.joined, "left": table.left + stmt.excluded.left},
        ))

    async def get_snapshot(self, guild_id: int) -> GuildStatisticsSnapshot | None:
        return await self.session.get(GuildStatisticsSnapshot, guild_id)

    async def write_snapshots(self, rows: list[dict]) -> None:
        table = GuildStatisticsSnapshot
        # Keep each statement below the bind-parameter limit on both databases.
        for offset in range(0, len(rows), 500):
            stmt = self._insert(table).values(rows[offset:offset + 500])
            await self.session.execute(stmt.on_conflict_do_update(
                index_elements=[table.guild_id],
                set_={column: getattr(stmt.excluded, column) for column in
                      ("published_at", "member_count", "member_tracking", "tickets")},
                where=table.published_at < stmt.excluded.published_at,
            ))

    async def ticket_dates(self, guild_ids: list[int], published_at: datetime):
        return (await self.session.execute(
            select(Ticket.guild_id, Ticket.created_at, Ticket.closed_at)
            .where(Ticket.guild_id.in_(guild_ids), Ticket.created_at < published_at),
        )).all()

    async def member_totals(self, guild_id: int, published_at: datetime, start: date | None):
        table = GuildMemberStatisticsBucket
        query = select(table.activity_day, func.sum(table.joined), func.sum(table.left)).where(
            table.guild_id == guild_id, table.publishes_at <= published_at,
        )
        if start is not None:
            query = query.where(table.activity_day >= start)
        return (await self.session.execute(query.group_by(table.activity_day).order_by(table.activity_day))).all()
