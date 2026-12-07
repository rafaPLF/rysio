from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from bot.database.base import Base


class TikTokAccount(Base):
    __tablename__ = "tiktok_accounts"

    open_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(120))
    credentials: Mapped[str] = mapped_column(Text)
    access_expires_at: Mapped[int] = mapped_column(BigInteger)
    refresh_expires_at: Mapped[int] = mapped_column(BigInteger)


class TikTokGuildLink(Base):
    __tablename__ = "tiktok_guild_links"

    guild_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("guilds.guild_id"), primary_key=True)
    open_id: Mapped[str] = mapped_column(String(128), ForeignKey("tiktok_accounts.open_id"), primary_key=True)
