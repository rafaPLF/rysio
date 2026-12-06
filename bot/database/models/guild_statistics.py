from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, BigInteger, Boolean, Date, DateTime, Integer
from sqlalchemy.orm import Mapped, mapped_column

from bot.database.base import Base


class GuildMemberStatisticsBucket(Base):
    __tablename__ = "guild_member_statistics_buckets"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    activity_day: Mapped[date] = mapped_column(Date, primary_key=True)
    publishes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    joined: Mapped[int] = mapped_column(Integer, default=0)
    left: Mapped[int] = mapped_column(Integer, default=0)


class GuildStatisticsSnapshot(Base):
    __tablename__ = "guild_statistics_snapshots"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    member_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    member_tracking: Mapped[bool] = mapped_column(Boolean)
    started_on: Mapped[date] = mapped_column(Date)
    tickets: Mapped[dict] = mapped_column(JSON)
