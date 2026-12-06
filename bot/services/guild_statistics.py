from __future__ import annotations

import asyncio
from collections import OrderedDict, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

from bot.database.models.guild_statistics import GuildStatisticsSnapshot
from bot.database.repositories.guild_statistics_repo import GuildStatisticsRepository
from bot.database.session import DatabaseSessionManager


STATISTICS_TIMEZONE = ZoneInfo("Europe/Berlin")
STATISTICS_UPDATE_TIMES = (time(6, tzinfo=STATISTICS_TIMEZONE), time(18, tzinfo=STATISTICS_TIMEZONE))
STATISTICS_RANGES = ("7", "30", "90", "all")


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=value.tzinfo or timezone.utc).astimezone(timezone.utc)


def statistics_window(now: datetime) -> tuple[datetime, datetime]:
    now = as_utc(now)
    today = now.astimezone(STATISTICS_TIMEZONE).date()
    boundaries = [datetime.combine(today + timedelta(days=offset), hour).astimezone(timezone.utc)
                  for offset in (-1, 0, 1) for hour in STATISTICS_UPDATE_TIMES]
    return max(boundary for boundary in boundaries if boundary <= now), min(boundary for boundary in boundaries if boundary > now)


def range_start(today: date, period: str) -> date | None:
    return None if period == "all" else today - timedelta(days=int(period) - 1)


def summarize_tickets(tickets: list[tuple[datetime, datetime | None]], cutoff: datetime) -> dict:
    today = cutoff.astimezone(STATISTICS_TIMEZONE).date()
    cohorts = {period: [] for period in STATISTICS_RANGES}
    starts = {period: range_start(today, period) for period in STATISTICS_RANGES}

    for created_at, closed_at in tickets:
        created = as_utc(created_at)
        created_day = created.astimezone(STATISTICS_TIMEZONE).date()
        closed = as_utc(closed_at) if closed_at else None
        duration = max(0, (closed - created).total_seconds()) if closed and closed < cutoff else None
        for period, start in starts.items():
            if start is None or created_day >= start:
                cohorts[period].append(duration)

    result = {}
    for period, cohort in cohorts.items():
        durations = [duration for duration in cohort if duration is not None]
        result[period] = {
            "created": len(cohort), "open": len(cohort) - len(durations), "closed": len(durations),
            "median_close_seconds": round(median(durations)) if durations else None,
        }
    return result


async def read_statistics(repo: GuildStatisticsRepository, guild_id: int, period: str, now: datetime) -> dict:
    _, next_update = statistics_window(now)
    snapshot = await repo.get_snapshot(guild_id)
    payload = {"last_update": None, "next_update": next_update.isoformat(), "members": None, "tickets": None}
    if snapshot is None:
        return payload

    cutoff = as_utc(snapshot.published_at)
    today = cutoff.astimezone(STATISTICS_TIMEZONE).date()
    start = range_start(today, period)
    rows = await repo.member_totals(guild_id, cutoff, start)
    payload.update({
        "last_update": cutoff.isoformat(), "tickets": snapshot.tickets[period],
        "members": summarize_members(snapshot, today, start, rows),
    })
    return payload


def summarize_members(snapshot: GuildStatisticsSnapshot, today: date, start: date | None, rows: list) -> dict:
    first_record = min(snapshot.started_on, rows[0][0]) if rows else snapshot.started_on
    first = max(first_record, start) if start is not None else first_record
    by_day = {day: (joined, left) for day, joined, left in rows}
    daily = []
    for offset in range((today - first).days + 1):
        day = first + timedelta(days=offset)
        joined, left = by_day.get(day, (0, 0))
        daily.append({"date": day.isoformat(), "joined": joined, "left": left})
    return {
        "total": snapshot.member_count, "tracking": snapshot.member_tracking,
        "started_on": first_record.isoformat(), "daily": daily,
        "joined": sum(row[1] for row in rows), "left": sum(row[2] for row in rows),
    }


class GuildStatisticsService:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._recent_joins: OrderedDict[tuple[int, int, datetime], None] = OrderedDict()

    async def record_change(
        self, database: DatabaseSessionManager, guild_id: int, observed_at: datetime, *, joined: bool,
        join_key: tuple[int, int, datetime] | None = None,
    ) -> None:
        day = as_utc(observed_at).astimezone(STATISTICS_TIMEZONE).date()
        async with self._lock:
            if join_key is not None and join_key in self._recent_joins:
                return
            _, publishes_at = statistics_window(datetime.now(timezone.utc))
            async with database.session() as session:
                await GuildStatisticsRepository(session).record_member_change(guild_id, day, publishes_at, joined=joined)
            if join_key is not None:
                self._recent_joins[join_key] = None
                if len(self._recent_joins) > 4096:
                    self._recent_joins.popitem(last=False)

    async def publish(
        self, database: DatabaseSessionManager, guild_counts: dict[int, int | None], *, member_tracking: bool,
        published_at: datetime,
    ) -> None:
        if not guild_counts:
            return
        async with self._lock, database.session() as session:
            repo = GuildStatisticsRepository(session)
            tickets_by_guild = defaultdict(list)
            for guild_id, created, closed in await repo.ticket_dates(list(guild_counts), published_at):
                tickets_by_guild[guild_id].append((created, closed))
            await repo.write_snapshots([
                {"guild_id": guild_id, "published_at": published_at, "member_count": count,
                 "member_tracking": member_tracking, "started_on": published_at.astimezone(STATISTICS_TIMEZONE).date(),
                 "tickets": summarize_tickets(tickets_by_guild[guild_id], published_at)}
                for guild_id, count in guild_counts.items()
            ])
