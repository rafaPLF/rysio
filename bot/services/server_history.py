from __future__ import annotations

from datetime import date, timedelta, timezone

from bot.database.models.admin import GuildMembershipEvent


def summarize_server_history(
    events: list[GuildMembershipEvent], *, start: date | None, today: date,
) -> dict:
    timestamps = [event.created_at.replace(tzinfo=event.created_at.tzinfo or timezone.utc).astimezone(timezone.utc)
                  for event in events]
    if start is None:
        start = min(timestamps[-1].date(), today - timedelta(days=1)) if timestamps else today - timedelta(days=6)
    span = (today - start).days + 1
    bucket = "month" if span > 730 else "week" if span > 90 else "day"

    def period_start(day: date) -> date:
        if bucket == "month":
            return day.replace(day=1)
        if bucket == "week":
            return day - timedelta(days=day.weekday())
        return day

    periods = {}
    current = period_start(start)
    while current <= today:
        periods[current] = {"joined": 0, "removed": 0}
        if bucket == "month":
            current = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
        else:
            current += timedelta(days=7 if bucket == "week" else 1)

    totals = {"joined": 0, "removed": 0}
    items = []
    for event, timestamp in zip(events, timestamps, strict=True):
        periods[period_start(timestamp.date())][event.event_type] += 1
        totals[event.event_type] += 1
        if len(items) < 100:
            items.append({
                "id": event.id,
                "guild_id": str(event.guild_id),
                "guild_name": event.guild_name,
                "event_type": event.event_type,
                "created_at": timestamp.isoformat(),
            })

    series = [{"date": period.isoformat(), **counts} for period, counts in periods.items()]
    return {**totals, "bucket": bucket, "series": series, "daily": series if bucket == "day" else [], "items": items}
