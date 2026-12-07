from __future__ import annotations

from sqlalchemy import BigInteger, Boolean, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from bot.database.base import Base


class GuildSettings(Base):
    __tablename__ = "guild_settings"

    guild_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("guilds.guild_id"), primary_key=True)
    autorole_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    autorole_role_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    autorole_mode: Mapped[str] = mapped_column(String(16), default="join")
    spam_protection_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    spam_threshold: Mapped[int] = mapped_column(default=5)
    spam_interval_seconds: Mapped[int] = mapped_column(default=8)
    spam_action: Mapped[str] = mapped_column(String(16), default="delete_warn")
    info_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    logs_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    logs_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_patch_notes_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    join_to_create_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    join_to_create_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    join_to_create_category_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mod_role_ids_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    ticket_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    welcome_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    welcome_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    welcome_style: Mapped[str] = mapped_column(String(32), default="rysio_card")
    welcome_message: Mapped[str | None] = mapped_column(Text, nullable=True)
