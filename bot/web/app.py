from __future__ import annotations

import base64
import binascii
import asyncio
import json
import os
import platform
import re
import shutil
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import discord
from aiohttp import web
from sqlalchemy import select, text

from bot.database.models.admin import AdminAnnouncement
from bot.database.models.game_patch import GamePatchSettings
from bot.database.models.scheduled_message import ScheduledMessage
from bot.modules.scheduled_messages.schedule import as_utc, next_occurrence, parse_timing
from bot.modules.scheduled_messages.service import writable_channel
from bot.database.repositories.admin_repo import MANAGEABLE_FEATURES, AdminRepository
from bot.database.repositories.audit_log_repo import AuditLogRepository
from bot.database.repositories.guild_repo import GuildRepository
from bot.database.repositories.guild_statistics_repo import GuildStatisticsRepository
from bot.database.repositories.notification_repo import NotificationSubscriptionRepository
from bot.database.repositories.premium_repo import PremiumRepository
from bot.database.repositories.stat_channel_repo import StatChannelRepository
from bot.database.repositories.ticket_note_repo import TicketNoteRepository
from bot.database.repositories.ticket_repo import TicketRepository
from bot.database.repositories.verification_repo import VerificationRepository
from bot.database.session import DatabaseSessionManager
from bot.modules.stats.service import StatsService
from bot.modules.notifications.service import NotificationService
from bot.modules.notifications.social import SocialSourceError, instagram_configured, list_tiktok_accounts, tiktok_configured
from bot.modules.game_patches.service import SOURCE_ERRORS, LatestPatchPreview, configured_games, patch_channel, send_test_post
from bot.modules.game_patches.sources import GAMES as PATCH_GAMES, visible_patch_notes
from bot.modules.tickets.views import MAX_OPEN_TICKETS_PER_USER, TicketCreateView
from bot.modules.translation.service import FEATURE_KEY as TRANSLATION_FEATURE_KEY
from bot.modules.translation.service import PREMIUM_FEATURE as TRANSLATION_PREMIUM_FEATURE
from bot.modules.verification.views import VerificationView
from bot.modules.welcome.service import PREMIUM_WELCOME_STYLES, send_welcome_message
from bot.services.guild_statistics import STATISTICS_RANGES, read_statistics
from bot.services.server_history import summarize_server_history
from bot.utils.access import has_owner_access, has_owner_bypass
from bot.web.founders import (
    APPLY_PATH,
    LOGIN_PATH,
    admin_founders,
    admin_list_community,
    admin_review_founder,
    admin_set_founder_badge,
    founder_callback,
    founder_login,
    founder_selection,
    founder_submit,
    public_communities,
)
from bot.web.oauth import (
    build_callback_redirect,
    build_login_url,
    create_oauth_settings,
    create_session,
    create_state,
    exchange_code_for_session_payload,
    get_manageable_guild_ids,
    get_session,
    pop_state,
)
from bot.web.viewer_page import render_logs_viewer_page
from bot.web.tiktok import TIKTOK_CALLBACK, TIKTOK_START, finish_tiktok_connection, new_tiktok_connection, tiktok_start


BRANDING_IMAGE_MAX_BYTES = 4 * 1024 * 1024
BRANDING_IMAGE_RE = re.compile(
    r"^data:image/(?P<format>png|jpeg|jpg|webp);base64,(?P<data>[A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)


def _parse_positive_int(value: str | None, default: int, *, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value or default)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(parsed, maximum))


def _decode_details(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"raw": raw}
    return data if isinstance(data, dict) else {"value": data}


def _normalize_origin(value: str | None) -> str:
    if not value:
        return ""
    return value.strip().rstrip("/").lower()


def _session_user_id(request: web.Request) -> int | None:
    session = request.get("panel_session")
    if not session:
        return None
    try:
        return int(session["user"]["id"])
    except (KeyError, TypeError, ValueError):
        return None


def _serialize_text_channel(channel: discord.TextChannel) -> dict[str, Any]:
    return {
        "id": str(channel.id),
        "name": channel.name,
        "position": channel.position,
        "category_id": str(channel.category_id) if channel.category_id else None,
    }


def _serialize_voice_channel(channel: discord.VoiceChannel) -> dict[str, Any]:
    return {
        "id": str(channel.id),
        "name": channel.name,
        "position": channel.position,
        "category_id": str(channel.category_id) if channel.category_id else None,
    }


def _serialize_category(channel: discord.CategoryChannel) -> dict[str, Any]:
    return {
        "id": str(channel.id),
        "name": channel.name,
        "position": channel.position,
    }


def _serialize_role(role: discord.Role) -> dict[str, Any]:
    return {
        "id": str(role.id),
        "name": role.name,
        "position": role.position,
        "managed": role.managed,
    }


def _serialize_guild_branding(bot, guild: discord.Guild, *, member: discord.Member | None = None) -> dict[str, Any]:
    bot_user = getattr(bot, "user", None)
    member = member or guild.me or (guild.get_member(bot_user.id) if bot_user else None)
    avatar_url = str(member.display_avatar.url) if member is not None else (str(bot_user.display_avatar.url) if bot_user else None)
    return {
        "nickname": member.nick if member is not None else None,
        "display_name": member.display_name if member is not None else (bot_user.display_name if bot_user else "Rysio"),
        "avatar_url": avatar_url,
        "has_custom_server_avatar": bool(getattr(member, "guild_avatar", None)) if member is not None else False,
    }


def _decode_branding_image(value: str) -> str:
    match = BRANDING_IMAGE_RE.match(value.strip())
    if not match:
        raise ValueError("unsupported_branding_image")

    try:
        raw_bytes = base64.b64decode(match.group("data"), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("invalid_branding_image") from exc

    if not raw_bytes:
        raise ValueError("empty_branding_image")
    if len(raw_bytes) > BRANDING_IMAGE_MAX_BYTES:
        raise ValueError("branding_image_too_large")

    image_format = match.group("format").lower()
    if image_format == "jpg":
        image_format = "jpeg"

    encoded = base64.b64encode(raw_bytes).decode("ascii")
    return f"data:image/{image_format};base64,{encoded}"


def _display_name_for_member(member: discord.Member | None, fallback_id: int | None) -> str:
    if member is not None:
        return member.display_name
    if fallback_id:
        return f"User {fallback_id}"
    return "Unbekannt"


def _parse_ticket_panel_category_ids(panel) -> list[int]:
    if getattr(panel, "category_ids_json", None):
        try:
            raw_values = json.loads(panel.category_ids_json)
        except json.JSONDecodeError:
            raw_values = []
        if isinstance(raw_values, list):
            parsed: list[int] = []
            for value in raw_values:
                try:
                    parsed.append(int(value))
                except (TypeError, ValueError):
                    continue
            if parsed:
                return parsed
    if getattr(panel, "category_id", None):
        return [int(panel.category_id)]
    return []


def _parse_ticket_panel_topics(panel) -> list[str]:
    raw_value = getattr(panel, "topic_options_json", None)
    if not raw_value:
        return []
    try:
        parsed = json.loads(raw_value)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    topics: list[str] = []
    for value in parsed:
        topic = str(value).strip()
        if topic and topic not in topics:
            topics.append(topic)
    return topics[:25]


def _parse_ticket_panel_topic_routes(panel) -> list[dict[str, str | None]]:
    raw_value = getattr(panel, "topic_routes_json", None)
    if not raw_value:
        return []
    try:
        parsed = json.loads(raw_value)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []

    routes: list[dict[str, str | None]] = []
    for entry in parsed:
        if not isinstance(entry, dict):
            continue
        topic = str(entry.get("topic", "")).strip()
        if not topic:
            continue
        category_id = entry.get("category_id")
        support_role_id = entry.get("support_role_id")
        routes.append(
            {
                "topic": topic,
                "category_id": str(category_id) if category_id not in (None, "", "null") else None,
                "support_role_id": str(support_role_id) if support_role_id not in (None, "", "null") else None,
            }
        )
    return routes[:25]


def _serialize_ticket_panel(panel, guild: discord.Guild) -> dict[str, Any]:
    channel = guild.get_channel(panel.channel_id)
    category_ids = _parse_ticket_panel_category_ids(panel)
    categories = [
        category
        for category_id in category_ids
        for category in [guild.get_channel(category_id)]
        if isinstance(category, discord.CategoryChannel)
    ]
    category = categories[0] if categories else None
    support_role = guild.get_role(panel.support_role_id) if panel.support_role_id else None
    topics = _parse_ticket_panel_topics(panel)
    topic_routes = _parse_ticket_panel_topic_routes(panel)
    route_details: list[dict[str, Any]] = []
    for route in topic_routes:
        category = guild.get_channel(int(route["category_id"])) if route.get("category_id") else None
        role = guild.get_role(int(route["support_role_id"])) if route.get("support_role_id") else None
        route_details.append(
            {
                "topic": route["topic"],
                "category_id": route.get("category_id"),
                "category_name": category.name if isinstance(category, discord.CategoryChannel) else None,
                "support_role_id": route.get("support_role_id"),
                "support_role_name": role.name if isinstance(role, discord.Role) else None,
            }
        )
    return {
        "id": panel.id,
        "channel_id": str(panel.channel_id),
        "channel_name": channel.name if isinstance(channel, discord.TextChannel) else f"#{panel.channel_id}",
        "message_id": str(panel.message_id),
        "title": panel.title,
        "description_text": panel.description_text,
        "category_id": str(panel.category_id) if panel.category_id else None,
        "category_name": category.name if isinstance(category, discord.CategoryChannel) else None,
        "category_ids": [str(category_id) for category_id in category_ids],
        "category_names": [category.name for category in categories],
        "topic_options": topics,
        "topic_routes": route_details,
        "support_role_id": str(panel.support_role_id) if panel.support_role_id else None,
        "support_role_name": support_role.name if support_role else None,
        "welcome_message": panel.welcome_message or "",
    }


def _serialize_ticket(ticket, guild: discord.Guild, notes: list[Any]) -> dict[str, Any]:
    channel = guild.get_channel(ticket.channel_id)
    opener = guild.get_member(ticket.user_id)
    claimer = guild.get_member(ticket.claimed_by_user_id) if ticket.claimed_by_user_id else None
    return {
        "id": ticket.id,
        "channel_id": str(ticket.channel_id),
        "channel_name": channel.name if isinstance(channel, discord.TextChannel) else f"ticket-{ticket.channel_id}",
        "user_id": str(ticket.user_id),
        "opener_name": _display_name_for_member(opener, ticket.user_id),
        "status": ticket.status,
        "selected_topic": ticket.selected_topic,
        "panel_id": ticket.panel_id,
        "claimed_by_user_id": str(ticket.claimed_by_user_id) if ticket.claimed_by_user_id else None,
        "claimed_by_name": _display_name_for_member(claimer, ticket.claimed_by_user_id) if ticket.claimed_by_user_id else None,
        "created_at": ticket.created_at.isoformat() if ticket.created_at else None,
        "closed_at": ticket.closed_at.isoformat() if ticket.closed_at else None,
        "transcript_path": ticket.transcript_path,
        "transcript_available": bool(ticket.transcript_path),
        "transcript_api_path": f"/api/guilds/{guild.id}/tickets/{ticket.id}/transcript" if ticket.transcript_path else None,
        "notes": [
            {
                "id": note.id,
                "author_user_id": str(note.author_user_id),
                "author_username": note.author_username,
                "note_text": note.note_text,
                "created_at": note.created_at.isoformat() if note.created_at else None,
            }
            for note in notes
        ],
    }


def _serialize_notification_subscription(subscription, guild: discord.Guild) -> dict[str, Any]:
    channel = guild.get_channel(subscription.announce_channel_id)
    mention_role = guild.get_role(subscription.mention_role_id) if subscription.mention_role_id else None
    return {
        "id": subscription.id,
        "platform": subscription.platform,
        "target": subscription.target,
        "announce_channel_id": str(subscription.announce_channel_id),
        "announce_channel_name": channel.name if isinstance(channel, discord.TextChannel) else f"#{subscription.announce_channel_id}",
        "mention_role_id": str(subscription.mention_role_id) if subscription.mention_role_id else None,
        "mention_role_name": mention_role.name if mention_role else None,
        "enabled": bool(subscription.enabled),
        "last_seen_content_id": subscription.last_seen_content_id,
        "created_at": subscription.created_at.isoformat() if subscription.created_at else None,
    }


def _serialize_verification_settings(settings, guild: discord.Guild, *, enabled: bool) -> dict[str, Any]:
    channel = guild.get_channel(settings.verification_channel_id) if settings and settings.verification_channel_id else None
    role = guild.get_role(settings.verified_role_id) if settings and settings.verified_role_id else None
    return {
        "enabled": enabled,
        "verification_channel_id": str(settings.verification_channel_id) if settings and settings.verification_channel_id else None,
        "verification_channel_name": channel.name if isinstance(channel, discord.TextChannel) else None,
        "verified_role_id": str(settings.verified_role_id) if settings and settings.verified_role_id else None,
        "verified_role_name": role.name if role else None,
        "panel_message_id": str(settings.panel_message_id) if settings and settings.panel_message_id else None,
        "captcha_type": settings.captcha_type if settings else "button",
        "panel_title": settings.panel_title if settings else None,
        "panel_description": settings.panel_description if settings else None,
        "reaction_emoji": settings.reaction_emoji if settings else None,
    }


def _serialize_welcome_settings(settings, guild: discord.Guild) -> dict[str, Any]:
    channel = guild.get_channel(settings.welcome_channel_id) if settings and settings.welcome_channel_id else None
    return {
        "enabled": bool(settings.welcome_enabled) if settings else False,
        "welcome_channel_id": str(settings.welcome_channel_id) if settings and settings.welcome_channel_id else None,
        "welcome_channel_name": channel.name if isinstance(channel, discord.TextChannel) else None,
        "welcome_style": settings.welcome_style if settings and settings.welcome_style else "rysio_card",
        "welcome_message": settings.welcome_message if settings else None,
    }


def _serialize_join_to_create_settings(settings, guild: discord.Guild) -> dict[str, Any]:
    lobby = guild.get_channel(settings.join_to_create_channel_id) if settings and settings.join_to_create_channel_id else None
    category = guild.get_channel(settings.join_to_create_category_id) if settings and settings.join_to_create_category_id else None
    return {
        "enabled": bool(settings.join_to_create_enabled) if settings else False,
        "lobby_channel_id": str(settings.join_to_create_channel_id) if settings and settings.join_to_create_channel_id else None,
        "lobby_channel_name": lobby.name if isinstance(lobby, discord.VoiceChannel) else None,
        "category_id": str(settings.join_to_create_category_id) if settings and settings.join_to_create_category_id else None,
        "category_name": category.name if isinstance(category, discord.CategoryChannel) else None,
    }


def _serialize_stat_channel(entry, guild: discord.Guild) -> dict[str, Any]:
    channel = guild.get_channel(entry.channel_id)
    category = guild.get_channel(entry.category_id) if entry.category_id else None
    return {
        "id": entry.id,
        "channel_id": str(entry.channel_id),
        "channel_name": channel.name if isinstance(channel, discord.VoiceChannel) else f"stat-{entry.channel_id}",
        "category_id": str(entry.category_id) if entry.category_id else None,
        "category_name": category.name if isinstance(category, discord.CategoryChannel) else None,
        "metric_type": entry.metric_type,
        "template": entry.template,
        "source_target": entry.source_target,
        "enabled": bool(entry.enabled),
    }


def _serialize_admin_guild(
    guild: discord.Guild,
    *,
    owner_name: str,
    plan: str,
    owner_bypass_enabled: bool,
    premium_expires_at=None,
    settings=None,
    notification_count: int = 0,
    panel_count: int = 0,
    open_ticket_count: int = 0,
    last_activity=None,
    guild_record=None,
    restriction=None,
    feature_controls: dict[str, bool] | None = None,
) -> dict[str, Any]:
    restriction_active = False
    if restriction and restriction.active:
        restriction_expires_at = restriction.expires_at
        if restriction_expires_at is not None and restriction_expires_at.tzinfo is None:
            restriction_expires_at = restriction_expires_at.replace(tzinfo=timezone.utc)
        restriction_active = restriction_expires_at is None or restriction_expires_at > datetime.now(timezone.utc)
    mod_role_count = 0
    if settings is not None and settings.mod_role_ids_json:
        try:
            raw_mod_roles = json.loads(settings.mod_role_ids_json)
            if isinstance(raw_mod_roles, list):
                mod_role_count = len(raw_mod_roles)
        except json.JSONDecodeError:
            mod_role_count = 0

    verification_active = bool(
        settings is not None
        and settings.verification_enabled
    )
    welcome_active = bool(
        settings is not None
        and settings.welcome_enabled
        and settings.welcome_channel_id
    )
    join_to_create_active = bool(
        settings is not None
        and settings.join_to_create_enabled
        and settings.join_to_create_channel_id
    )
    logs_active = bool(
        settings is not None
        and settings.logs_enabled
        and settings.logs_channel_id
    )
    tickets_active = bool(
        settings is not None
        and settings.ticket_enabled
    ) or panel_count > 0 or open_ticket_count > 0

    bot_member = guild.me
    required_permissions = {
        "view_channel": "Kanäle ansehen",
        "send_messages": "Nachrichten senden",
        "embed_links": "Links einbetten",
        "read_message_history": "Nachrichtenverlauf anzeigen",
        "manage_channels": "Kanäle verwalten",
        "manage_roles": "Rollen verwalten",
        "manage_messages": "Nachrichten verwalten",
    }
    missing_permissions: list[str] = []
    if bot_member is None:
        missing_permissions = list(required_permissions.values())
    else:
        guild_permissions = bot_member.guild_permissions
        missing_permissions = [
            label
            for permission_name, label in required_permissions.items()
            if not getattr(guild_permissions, permission_name, False)
        ]
    intents = getattr(getattr(guild, "_state", None), "_intents", None)

    return {
        "id": str(guild.id),
        "name": guild.name,
        "icon": str(guild.icon.url) if guild.icon else None,
        "member_count": guild.member_count,
        "owner_id": str(guild.owner_id),
        "owner_name": owner_name,
        "plan": plan,
        "premium_active": plan != "free",
        "premium_expires_at": premium_expires_at.isoformat() if premium_expires_at else None,
        "owner_bypass_enabled": owner_bypass_enabled,
        "restriction": {
            "active": restriction_active,
            "reason": restriction.reason if restriction else None,
            "expires_at": restriction.expires_at.isoformat() if restriction and restriction.expires_at else None,
            "updated_at": restriction.updated_at.isoformat() if restriction and restriction.updated_at else None,
        },
        "feature_controls": feature_controls or {key: True for key in MANAGEABLE_FEATURES},
        "bot_state": {
            "available": not guild.unavailable,
            "bot_member_present": bot_member is not None,
            "permissions_ok": not missing_permissions,
            "missing_permissions": missing_permissions,
            "members_intent_enabled": bool(getattr(intents, "members", False)),
            "message_content_intent_enabled": bool(getattr(intents, "message_content", False)),
        },
        "limits": {
            "ticket_panels": 1 if plan == "free" else 5,
            "open_tickets_per_user": MAX_OPEN_TICKETS_PER_USER,
        },
        "counts": {
            "notifications": notification_count,
            "ticket_panels": panel_count,
            "open_tickets": open_ticket_count,
            "mod_roles": mod_role_count,
        },
        "features": {
            "tickets": tickets_active,
            "verification": verification_active,
            "welcome": welcome_active,
            "join_to_create": join_to_create_active,
            "notifications": notification_count > 0,
            "logs": logs_active,
        },
        "channels": {
            "info_channel_id": str(settings.info_channel_id) if settings and settings.info_channel_id else None,
            "logs_channel_id": str(settings.logs_channel_id) if settings and settings.logs_channel_id else None,
            "welcome_channel_id": str(settings.welcome_channel_id) if settings and settings.welcome_channel_id else None,
            "join_to_create_channel_id": str(settings.join_to_create_channel_id) if settings and settings.join_to_create_channel_id else None,
        },
        "last_activity": {
            "event_type": last_activity.event_type,
            "summary": last_activity.summary,
            "created_at": last_activity.created_at.isoformat() if last_activity and last_activity.created_at else None,
        } if last_activity is not None else None,
        "db_created_at": guild_record.created_at.isoformat() if guild_record and guild_record.created_at else None,
        "db_updated_at": guild_record.updated_at.isoformat() if guild_record and guild_record.updated_at else None,
    }


def _build_ticket_panel_embed(
    bot: discord.Client,
    *,
    language: str,
    title: str,
    description_text: str,
    show_category_hint: bool = False,
    topic_options: list[str] | None = None,
) -> discord.Embed:
    embed = discord.Embed(title=title, description=description_text, color=discord.Color.blurple())
    if show_category_hint:
        embed.add_field(
            name=bot.localization.translate("tickets.panel_category_field_name", language=language),  # type: ignore[attr-defined]
            value=bot.localization.translate("tickets.panel_category_field_value", language=language),  # type: ignore[attr-defined]
            inline=False,
        )
    if topic_options:
        embed.add_field(
            name=bot.localization.translate("tickets.panel_topic_field_name", language=language),  # type: ignore[attr-defined]
            value="\n".join(f"• {topic}" for topic in topic_options),
            inline=False,
        )
    return embed


def _build_verification_reaction_hint(language: str, reaction_emoji: str) -> str:
    if language.lower().startswith("de"):
        return f"Reagiere mit {reaction_emoji}, um dich zu verifizieren."
    if language.lower().startswith("pl"):
        return f"Zareaguj {reaction_emoji}, aby się zweryfikować."
    return f"React with {reaction_emoji} to verify yourself."


def _build_verification_panel_embed(
    bot: discord.Client,
    *,
    language: str,
    panel_title: str | None = None,
    panel_description: str | None = None,
    captcha_type: str = "button",
    reaction_emoji: str | None = None,
) -> discord.Embed:
    title = (panel_title or "").strip() or bot.localization.translate("verification.panel_title", language=language)  # type: ignore[attr-defined]
    description = (panel_description or "").strip() or bot.localization.translate("verification.panel_description", language=language)  # type: ignore[attr-defined]
    field_value = bot.localization.translate("verification.panel_field_value", language=language)  # type: ignore[attr-defined]
    if captcha_type == "reaction":
        field_value = _build_verification_reaction_hint(language, reaction_emoji or "✅")

    embed = discord.Embed(
        title=title,
        description=description,
        color=discord.Color.green(),
    )
    embed.add_field(
        name=bot.localization.translate("verification.panel_field_name", language=language),  # type: ignore[attr-defined]
        value=field_value,
        inline=False,
    )
    return embed


async def _delete_verification_panel_message(guild: discord.Guild, verification_settings) -> None:
    if verification_settings is None or verification_settings.panel_message_id is None:
        return

    channel = guild.get_channel(verification_settings.verification_channel_id) if verification_settings.verification_channel_id else None
    if not isinstance(channel, discord.TextChannel):
        return

    try:
        message = await channel.fetch_message(verification_settings.panel_message_id)
        await message.delete()
    except (discord.NotFound, discord.HTTPException):
        return


async def _send_verification_panel_message(
    channel: discord.TextChannel,
    *,
    embed: discord.Embed,
    captcha_type: str,
    reaction_emoji: str | None,
) -> discord.Message:
    if captcha_type == "reaction":
        message = await channel.send(embed=embed)
        await message.add_reaction(reaction_emoji or "✅")
        return message

    return await channel.send(embed=embed, view=VerificationView())


async def _get_authorized_guild(request: web.Request) -> discord.Guild | None:
    bot = request.app["bot"]
    if bot is None:
        return None

    guild_id = int(request.match_info["guild_id"])
    panel_session = request.get("panel_session")
    if panel_session is not None and guild_id not in get_manageable_guild_ids(panel_session):
        return None

    if panel_session is not None and not _session_is_owner(request):
        database: DatabaseSessionManager = request.app["database"]
        async with database.session() as session:
            if await AdminRepository(session).is_guild_restricted(guild_id):
                return None

    return bot.get_guild(guild_id)


async def _get_authorized_member(request: web.Request, guild: discord.Guild) -> discord.Member | None:
    user_id = _session_user_id(request)
    if user_id is None:
        return None

    member = guild.get_member(user_id)
    if member is not None:
        return member

    try:
        return await guild.fetch_member(user_id)
    except discord.HTTPException:
        return None


async def _session_can_manage_guild(request: web.Request, guild: discord.Guild) -> bool:
    if request.get("panel_session") is None:
        return True
    user_id = _session_user_id(request)
    if user_id is None:
        return False
    if has_owner_access(user_id):
        return True
    member = await _get_authorized_member(request, guild)
    if member is None:
        return False
    return member.guild_permissions.administrator or member.guild_permissions.manage_guild


async def _session_can_use_ticket_staff(request: web.Request, guild: discord.Guild) -> bool:
    if request.get("panel_session") is None:
        return True
    user_id = _session_user_id(request)
    if user_id is None:
        return False
    if has_owner_access(user_id):
        return True

    member = await _get_authorized_member(request, guild)
    if member is None:
        return False
    if member.guild_permissions.administrator or member.guild_permissions.manage_guild:
        return True

    bot = request.app["bot"]
    role_ids = await bot.guild_config.get_mod_role_ids(bot.database, guild.id)  # type: ignore[attr-defined]
    return any(role.id in role_ids for role in member.roles)


def _forbidden(message: str, *, status: int = 403) -> web.Response:
    return web.json_response({"error": message}, status=status)


def _session_is_owner(request: web.Request) -> bool:
    user_id = _session_user_id(request)
    if user_id is None:
        return False
    return has_owner_access(user_id)


@web.middleware
async def auth_middleware(request: web.Request, handler):
    if request.method == "OPTIONS":
        return web.Response(status=204)

    if request.path in {
        "/",
        "/logs",
        "/api/health",
        "/api/oauth/discord/login",
        "/api/oauth/discord/callback",
        TIKTOK_START,
        TIKTOK_CALLBACK,
        LOGIN_PATH,
        APPLY_PATH,
        "/api/communities",
        "/api/panel/session",
    }:
        return await handler(request)

    expected_token = request.app["api_token"]
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        provided_token = auth_header.removeprefix("Bearer ").strip()
        if provided_token == expected_token:
            request["panel_session"] = None
            return await handler(request)
        return web.json_response({"error": "invalid_token"}, status=403)

    panel_token = request.headers.get("X-Rysio-Panel-Token", "").strip()
    if not panel_token:
        panel_token = request.query.get("panel_token", "").strip()
    session = get_session(request.app, panel_token)
    if session is None:
        return web.json_response({"error": "missing_authentication"}, status=401)

    request["panel_session"] = session
    return await handler(request)


@web.middleware
async def feature_control_middleware(request: web.Request, handler):
    if request.method == "OPTIONS" or request.path.startswith("/api/admin/") or _session_is_owner(request):
        return await handler(request)

    bot = request.app.get("bot")
    if bot is None:
        return await handler(request)
    if bot.maintenance_active and request.path.startswith("/api/guilds/"):
        return web.json_response(
            {"error": "maintenance", "message": bot.maintenance_message},
            status=503,
        )
    if request.method in {"GET", "HEAD"}:
        return await handler(request)

    match = re.match(r"^/api/guilds/(?P<guild_id>\d+)/(?P<section>[^/]+)", request.path)
    if match is None:
        return await handler(request)
    feature_key = {
        "tickets": "tickets",
        "verification": "verification",
        "welcome": "welcome",
        "join-to-create": "join_to_create",
        "notifications": "notifications",
        "stats": "stats",
        "logs": "logs",
        "moderation": "moderation",
        "reaction-roles": "reaction_roles",
        "autoroles": "autoroles",
        "antispam": "antispam",
    }.get(match.group("section"))
    guild_id = int(match.group("guild_id"))
    if feature_key and not bot.is_feature_enabled(guild_id, feature_key):
        return web.json_response(
            {"error": "feature_disabled", "feature_key": feature_key},
            status=423,
        )
    return await handler(request)


async def health(request: web.Request) -> web.Response:
    bot = request.app["bot"]
    guild_count = len(bot.guilds) if bot is not None and bot.is_ready() else None
    return web.json_response(
        {"status": "ok", "guild_count": guild_count},
        headers={"Cache-Control": "no-store"},
    )


async def logs_viewer(_: web.Request) -> web.Response:
    return web.Response(text=render_logs_viewer_page(), content_type="text/html")


async def get_guild_logs(request: web.Request) -> web.Response:
    panel_session = request.get("panel_session")
    database: DatabaseSessionManager = request.app["database"]
    guild_id = int(request.match_info["guild_id"])
    if panel_session is not None and guild_id not in get_manageable_guild_ids(panel_session):
        return web.json_response({"error": "guild_access_denied"}, status=403)
    limit = _parse_positive_int(request.query.get("limit"), 50, minimum=1, maximum=200)
    offset = _parse_positive_int(request.query.get("offset"), 0, minimum=0, maximum=10000)
    event_type = request.query.get("event_type")

    async with database.session() as session:
        repo = AuditLogRepository(session)
        total = await repo.count_for_guild(guild_id, event_type=event_type)
        entries = await repo.list_for_guild(
            guild_id,
            limit=limit,
            offset=offset,
            event_type=event_type,
        )

    payload = {
        "guild_id": guild_id,
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": entry.id,
                "event_type": entry.event_type,
                "summary": entry.summary,
                "user_id": entry.user_id,
                "channel_id": entry.channel_id,
                "details": _decode_details(entry.details_json),
                "created_at": entry.created_at.isoformat() if entry.created_at else None,
            }
            for entry in entries
        ],
    }
    return web.json_response(payload)


async def get_guild_overview(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")

    database: DatabaseSessionManager = request.app["database"]
    bot = request.app["bot"]
    async with database.session() as session:
        guild_repo = GuildRepository(session)
        notification_repo = NotificationSubscriptionRepository(session)
        premium_repo = PremiumRepository(session)
        stat_repo = StatChannelRepository(session)
        ticket_repo = TicketRepository(session)
        note_repo = TicketNoteRepository(session)
        verification_repo = VerificationRepository(session)
        settings = await guild_repo.ensure_settings(guild.id)
        language = await guild_repo.get_language(guild.id) or bot.guild_config.get_default_language()
        plan = await premium_repo.get_active_plan(guild.id)
        verification = await verification_repo.get_settings(guild.id)
        notifications = await notification_repo.list_for_guild(guild.id)
        tiktok_accounts = await list_tiktok_accounts(session, guild.id)
        stats = await stat_repo.list_for_guild(guild.id)
        panels = await ticket_repo.get_panels_for_guild(guild.id)
        active_tickets = await ticket_repo.get_active_tickets_for_guild(guild.id)
        closed_tickets = await ticket_repo.get_recent_closed_tickets_for_guild(guild.id, limit=25)

        serialized_tickets = []
        for ticket in active_tickets:
            notes = await note_repo.list_for_ticket(ticket.id, limit=3)
            serialized_tickets.append(_serialize_ticket(ticket, guild, notes))

        serialized_closed_tickets = []
        for ticket in closed_tickets:
            serialized_closed_tickets.append(_serialize_ticket(ticket, guild, []))

    payload = {
        "guild": {
            "id": str(guild.id),
            "name": guild.name,
            "icon": str(guild.icon.url) if guild.icon else None,
            "member_count": guild.member_count,
            "language": language,
        },
        "premium": {
            "plan": plan,
            "branding_enabled": bool(bot.premium.has_feature(plan, "branding.guild_identity")),  # type: ignore[attr-defined]
            "welcome_custom_cards_enabled": bool(bot.premium.has_feature(plan, "welcome.custom_cards")),  # type: ignore[attr-defined]
        },
        "branding": _serialize_guild_branding(bot, guild),
        "settings": {
            "info_channel_id": str(settings.info_channel_id) if settings.info_channel_id else None,
            "logs_enabled": bool(settings.logs_enabled),
            "logs_channel_id": str(settings.logs_channel_id) if settings.logs_channel_id else None,
            "ticket_enabled": bool(settings.ticket_enabled),
        },
        "channels": sorted(
            [_serialize_text_channel(channel) for channel in guild.text_channels],
            key=lambda item: (item["position"], item["name"].lower()),
        ),
        "voice_channels": sorted(
            [_serialize_voice_channel(channel) for channel in guild.voice_channels],
            key=lambda item: (item["position"], item["name"].lower()),
        ),
        "categories": sorted(
            [_serialize_category(channel) for channel in guild.categories],
            key=lambda item: (item["position"], item["name"].lower()),
        ),
        "roles": sorted(
            [_serialize_role(role) for role in guild.roles if not role.is_default()],
            key=lambda item: (-item["position"], item["name"].lower()),
        ),
        "notifications": [_serialize_notification_subscription(subscription, guild) for subscription in notifications],
        "notification_sources": {
            "instagram": instagram_configured(bot.settings),
            "tiktok": tiktok_configured(bot.settings) and bool(request.app["oauth_settings"].panel_public_url),
            "tiktok_accounts": tiktok_accounts,
        },
        "stats": [_serialize_stat_channel(entry, guild) for entry in stats],
        "verification": _serialize_verification_settings(verification, guild, enabled=bool(settings.verification_enabled)),
        "welcome": _serialize_welcome_settings(settings, guild),
        "join_to_create": _serialize_join_to_create_settings(settings, guild),
        "members_intent_enabled": bool(getattr(bot.settings, "enable_members_intent", False)),
        "ticket_panels": [_serialize_ticket_panel(panel, guild) for panel in panels],
        "active_tickets": serialized_tickets,
        "closed_tickets": serialized_closed_tickets,
    }
    return web.json_response(payload)


async def save_guild_branding(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    bot = request.app["bot"]
    if bot is None or bot.user is None:
        return web.json_response({"error": "bot_unavailable"}, status=503)

    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        premium_repo = PremiumRepository(session)
        plan = await premium_repo.get_active_plan(guild.id)

    if not bot.premium.has_feature(plan, "branding.guild_identity"):  # type: ignore[attr-defined]
        return _forbidden("premium_required")

    nickname_raw = payload.get("nickname", None)
    avatar_data_raw = str(payload.get("avatar_data", "")).strip()
    reset_avatar = bool(payload.get("reset_avatar"))
    has_nickname = "nickname" in payload
    has_avatar = bool(avatar_data_raw) or reset_avatar

    if not has_nickname and not has_avatar:
        return web.json_response({"error": "no_branding_changes"}, status=400)

    update_payload: dict[str, Any] = {}
    if has_nickname:
        nickname = str(nickname_raw or "").strip() or None
        if nickname is not None and len(nickname) > 32:
            return web.json_response({"error": "branding_nickname_too_long"}, status=400)
        update_payload["nick"] = nickname

    if avatar_data_raw:
        try:
            update_payload["avatar"] = _decode_branding_image(avatar_data_raw)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
    elif reset_avatar:
        update_payload["avatar"] = None

    route = discord.http.Route("PATCH", "/guilds/{guild_id}/members/@me", guild_id=guild.id)
    try:
        await bot.http.request(route, json=update_payload)
    except discord.HTTPException as exc:
        return web.json_response({"error": "branding_update_failed", "details": str(exc)}, status=400)

    member = guild.get_member(bot.user.id)
    try:
        member = await guild.fetch_member(bot.user.id)
    except discord.HTTPException:
        pass

    return web.json_response(
        {
            "updated": True,
            "premium": {
                "plan": plan,
                "branding_enabled": True,
            },
            "branding": _serialize_guild_branding(bot, guild, member=member),
        }
    )


async def delete_guild_branding(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    bot = request.app["bot"]
    if bot is None or bot.user is None:
        return web.json_response({"error": "bot_unavailable"}, status=503)

    route = discord.http.Route("PATCH", "/guilds/{guild_id}/members/@me", guild_id=guild.id)
    try:
        await bot.http.request(route, json={"nick": None, "avatar": None})
    except discord.HTTPException as exc:
        return web.json_response({"error": "branding_reset_failed", "details": str(exc)}, status=400)

    member = guild.get_member(bot.user.id)
    try:
        member = await guild.fetch_member(bot.user.id)
    except discord.HTTPException:
        pass

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        premium_repo = PremiumRepository(session)
        plan = await premium_repo.get_active_plan(guild.id)

    return web.json_response(
        {
            "deleted": True,
            "premium": {
                "plan": plan,
                "branding_enabled": bool(bot.premium.has_feature(plan, "branding.guild_identity")),  # type: ignore[attr-defined]
            },
            "branding": _serialize_guild_branding(bot, guild, member=member),
        }
    )


async def get_ticket_transcript(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_use_ticket_staff(request, guild):
        return _forbidden("ticket_staff_required")

    ticket_id = int(request.match_info["ticket_id"])
    database: DatabaseSessionManager = request.app["database"]
    bot = request.app["bot"]
    async with database.session() as session:
        ticket_repo = TicketRepository(session)
        ticket = await ticket_repo.get_ticket_by_id(ticket_id)
        if ticket is None or ticket.guild_id != guild.id:
            return web.json_response({"error": "ticket_not_found"}, status=404)
        if not ticket.transcript_path:
            return web.json_response({"error": "transcript_not_found"}, status=404)

    transcript_path = Path(ticket.transcript_path).resolve()
    transcript_root = Path(bot.tickets._transcript_dir()).resolve()  # type: ignore[attr-defined]
    try:
        transcript_path.relative_to(transcript_root)
    except ValueError:
        return web.json_response({"error": "transcript_path_invalid"}, status=400)
    if not transcript_path.exists() or not transcript_path.is_file():
        return web.json_response({"error": "transcript_file_missing"}, status=404)

    return web.FileResponse(path=transcript_path)


async def get_guild_stats(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("manage_guild_required")

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        repo = StatChannelRepository(session)
        entries = await repo.list_for_guild(guild.id)

    return web.json_response({"stats": [_serialize_stat_channel(entry, guild) for entry in entries]})


async def get_guild_statistics(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("manage_guild_required")

    days = request.query.get("days", "30")
    if days not in STATISTICS_RANGES:
        return web.json_response({"error": "invalid_statistics_range"}, status=400)
    async with request.app["database"].session() as session:
        result = await read_statistics(GuildStatisticsRepository(session), guild.id, days, datetime.now(timezone.utc))
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def create_guild_stat(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("manage_guild_required")

    bot = request.app["bot"]
    stats_service: StatsService = request.app["stats_service"]
    payload = await request.json()

    metric_type = str(payload.get("metric_type") or "").strip()
    template = str(payload.get("template") or "").strip() or None
    source_target = str(payload.get("source_target") or "").strip() or None
    raw_category_id = str(payload.get("category_id") or "").strip()

    category: discord.CategoryChannel | None = None
    if raw_category_id:
        try:
            category_id = int(raw_category_id)
        except ValueError:
            return web.json_response({"error": "invalid_category_id"}, status=400)
        category = guild.get_channel(category_id)
        if not isinstance(category, discord.CategoryChannel):
            return web.json_response({"error": "category_not_found"}, status=404)

    me = guild.me
    if me is None or not guild.me.guild_permissions.manage_channels:
        return web.json_response({"error": "bot_missing_manage_channels"}, status=403)

    try:
        entry, _channel = await stats_service.create_stat_channel(
            bot,
            guild=guild,
            metric=metric_type,
            category=category,
            template=template,
            source_target=source_target,
        )
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    except discord.Forbidden:
        return web.json_response({"error": "bot_missing_permissions"}, status=403)
    except discord.HTTPException:
        return web.json_response({"error": "stats_channel_create_failed"}, status=500)

    return web.json_response({"created": True, "stat": _serialize_stat_channel(entry, guild)}, status=201)


async def delete_guild_stat(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("manage_guild_required")

    try:
        channel_id = int(request.match_info["channel_id"])
    except ValueError:
        return web.json_response({"error": "invalid_channel_id"}, status=400)

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        repo = StatChannelRepository(session)
        entry = await repo.get_by_channel_id(channel_id)
        if entry is None or entry.guild_id != guild.id:
            return web.json_response({"error": "stat_not_found"}, status=404)

    stats_service: StatsService = request.app["stats_service"]
    removed = await stats_service.remove_stat_channel(request.app["bot"], channel_id=channel_id, delete_channel=True)
    return web.json_response({"deleted": removed > 0})


async def refresh_guild_stats(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("manage_guild_required")

    stats_service: StatsService = request.app["stats_service"]
    updated = await stats_service.refresh_guild(request.app["bot"], guild)

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        repo = StatChannelRepository(session)
        entries = await repo.list_for_guild(guild.id)

    return web.json_response(
        {
            "updated": updated,
            "stats": [_serialize_stat_channel(entry, guild) for entry in entries],
        }
    )


async def delete_ticket_transcript(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_use_ticket_staff(request, guild):
        return _forbidden("ticket_staff_required")

    ticket_id = int(request.match_info["ticket_id"])
    database: DatabaseSessionManager = request.app["database"]
    bot = request.app["bot"]

    async with database.session() as session:
        ticket_repo = TicketRepository(session)
        ticket = await ticket_repo.get_ticket_by_id(ticket_id)
        if ticket is None or ticket.guild_id != guild.id:
            return web.json_response({"error": "ticket_not_found"}, status=404)
        if not ticket.transcript_path:
            return web.json_response({"error": "transcript_not_found"}, status=404)

        transcript_path = Path(ticket.transcript_path).resolve()
        transcript_root = Path(bot.tickets._transcript_dir()).resolve()
        try:
            transcript_path.relative_to(transcript_root)
        except ValueError:
            return web.json_response({"error": "transcript_path_invalid"}, status=400)

        if transcript_path.exists() and transcript_path.is_file():
            transcript_path.unlink()

        await ticket_repo.delete_ticket_transcript(ticket)

    return web.json_response({"deleted": True, "ticket_id": ticket_id})


async def get_guild_welcome(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")

    database: DatabaseSessionManager = request.app["database"]
    bot = request.app["bot"]
    async with database.session() as session:
        guild_repo = GuildRepository(session)
        settings = await guild_repo.ensure_settings(guild.id)

    return web.json_response(
        {
            "welcome": _serialize_welcome_settings(settings, guild),
            "members_intent_enabled": bool(getattr(bot.settings, "enable_members_intent", False)),
        }
    )


async def guild_translation_settings(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_not_accessible")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("manage_guild_required")

    bot = request.app["bot"]
    available = bool(bot.settings.deepl_api_key)
    requested = None
    if request.method == "PUT":
        try:
            data = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            return web.json_response({"error": "invalid_json"}, status=400)
        requested = data.get("enabled") if isinstance(data, dict) else None
        if not isinstance(requested, bool):
            return web.json_response({"error": "enabled_must_be_boolean"}, status=400)

    async with request.app["database"].session() as session:
        plan = await PremiumRepository(session).get_active_plan(guild.id)
        premium_enabled = bot.premium.has_feature(plan, TRANSLATION_PREMIUM_FEATURE)
        status = {"enabled": False, "available": available, "premium_enabled": premium_enabled}
        headers = {"Cache-Control": "no-store"}
        if not premium_enabled:
            if requested is None:
                return web.json_response(status, headers=headers)
            return web.json_response({**status, "error": "premium_required"}, status=403, headers=headers)
        if requested and not available:
            return web.json_response({"error": "translation_unavailable"}, status=503)
        repo = AdminRepository(session)
        if requested is None:
            enabled = await repo.is_feature_enabled(guild.id, TRANSLATION_FEATURE_KEY, default=False)
        else:
            await GuildRepository(session).ensure_guild(guild.id, bot.settings.default_language)
            await repo.set_feature_enabled(
                guild.id, TRANSLATION_FEATURE_KEY, enabled=requested, actor_user_id=_session_user_id(request) or 0,
            )
            enabled = requested
    return web.json_response({**status, "enabled": enabled}, headers=headers)


def _patch_channel_id(value: object) -> int | None:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,19}", value):
        return None
    channel_id = int(value)
    return channel_id if 0 < channel_id < 2**63 else None


def _scheduled_message_payload(item: ScheduledMessage) -> dict:
    return {
        "id": item.id, "channel_id": str(item.channel_id), "message": item.message,
        "days": item.days, "local_time": item.local_time, "timezone": item.timezone,
        "repeat_days": item.repeat_days, "enabled": item.enabled, "last_error": item.last_error,
        "next_run_at": as_utc(item.next_run_at).isoformat() if item.next_run_at else None,
        "last_sent_at": as_utc(item.last_sent_at).isoformat() if item.last_sent_at else None,
    }


async def guild_scheduled_messages(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_not_accessible")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("manage_guild_required")
    database = request.app["database"]
    query = select(ScheduledMessage).where(ScheduledMessage.guild_id == guild.id)
    if request.method == "GET":
        async with database.session() as db:
            items = [_scheduled_message_payload(item) for item in await db.scalars(query.order_by(ScheduledMessage.id))]
        return web.json_response({
            "items": items,
            "channels": [
                {"id": str(channel.id), "name": channel.name, "can_post": writable_channel(guild, channel.id) is not None}
                for channel in guild.text_channels
            ],
        })

    editing = request.method in {"PUT", "DELETE"}
    if editing:
        item_id = request.match_info["message_id"]
        if len(item_id) > 10 or int(item_id) > 2**31 - 1:
            return web.json_response({"error": "schedule_not_found"}, status=404)
        query = query.where(ScheduledMessage.id == int(item_id)).with_for_update()
    if request.method != "DELETE":
        try:
            data = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            return web.json_response({"error": "invalid_json"}, status=400)
        if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
            return web.json_response({"error": "invalid_schedule"}, status=400)
        message = data.get("message")
        if not isinstance(message, str) or not message.strip() or len(message) > 2000:
            return web.json_response({"error": "invalid_message"}, status=400)
        try:
            if len(message.encode("utf-16-le")) > 4000:
                raise ValueError("invalid_message")
            timing = parse_timing(data.get("days"), data.get("local_time"), data.get("timezone"), data.get("repeat_days"))
        except ValueError as exc:
            error = "invalid_message" if isinstance(exc, UnicodeEncodeError) else str(exc)
            return web.json_response({"error": error}, status=400)
        channel_id = _patch_channel_id(data.get("channel_id"))
        enabled = data["enabled"]

    async with database.session() as db:
        item = await db.scalar(query) if editing else None
        if editing and item is None:
            return web.json_response({"error": "schedule_not_found"}, status=404)
        if request.method == "DELETE":
            await db.delete(item)
            return web.Response(status=204)
        keeping_unavailable = item is not None and not enabled and item.channel_id == channel_id
        if channel_id is None or (not keeping_unavailable and writable_channel(guild, channel_id) is None):
            return web.json_response({"error": "channel_unavailable"}, status=400)
        keep_next_run = item is not None and item.enabled and enabled and timing == (
            item.days, item.local_time, item.timezone, item.repeat_days,
        )
        if not keep_next_run:
            next_run = next_occurrence(*timing, datetime.now(timezone.utc)) if enabled else None
            if enabled and next_run is None:
                return web.json_response({"error": "no_future_date"}, status=400)
        if item is None:
            item = ScheduledMessage(guild_id=guild.id)
            db.add(item)
        if not keep_next_run:
            item.next_run_at = next_run
        if not keep_next_run or item.channel_id != channel_id:
            item.last_error = None
            item.retry_at = None
        item.channel_id = channel_id
        item.message = message
        item.days, item.local_time, item.timezone, item.repeat_days = timing
        item.enabled = enabled
        await db.flush()
        payload = _scheduled_message_payload(item)
    return web.json_response(payload, status=200 if editing else 201)


def _game_patch_settings_payload(guild: discord.Guild, settings: GamePatchSettings | None) -> dict:
    watched = settings.games if settings else {}
    return {
        "default_channel_id": str(settings.default_channel_id) if settings else "",
        "games": [
            {"id": key, "name": game.name, "enabled": key in watched,
             "channel_id": str(watched[key]["channel_id"]) if key in watched and watched[key]["channel_id"] else ""}
            for key, game in PATCH_GAMES.items()
        ],
        "channels": [
            {"id": str(channel.id), "name": channel.name, "can_post": patch_channel(guild, channel.id) is not None}
            for channel in guild.text_channels
        ],
    }


async def guild_game_patch_settings(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_not_accessible")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("manage_guild_required")
    database = request.app["database"]
    if request.method == "GET":
        async with database.session() as db:
            settings = await db.get(GamePatchSettings, guild.id)
        return web.json_response(_game_patch_settings_payload(guild, settings))

    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return web.json_response({"error": "invalid_json"}, status=400)
    if not isinstance(data, dict) or not isinstance(data.get("games"), dict):
        return web.json_response({"error": "invalid_patch_settings"}, status=400)
    default_value = data.get("default_channel_id")
    default_id = _patch_channel_id(default_value)
    if default_id is None and (default_value not in (None, "") or data["games"]):
        return web.json_response({"error": "default_channel_required"}, status=400)

    games = {}
    for game, override in data["games"].items():
        channel_id = _patch_channel_id(override)
        if game not in PATCH_GAMES or (override not in (None, "") and channel_id is None):
            return web.json_response({"error": "invalid_patch_settings"}, status=400)
        games[game] = channel_id
    destinations = {channel_id for channel_id in (default_id, *games.values()) if channel_id is not None}
    if any(patch_channel(guild, channel_id) is None for channel_id in destinations):
        return web.json_response({"error": "patch_channel_unavailable"}, status=400)

    async with request.app["game_patch_settings_lock"], database.session() as db:
        settings = await db.get(GamePatchSettings, guild.id)
        if default_id is None:
            if settings is not None:
                await db.delete(settings)
            settings = None
        else:
            watches = configured_games(default_id, games, settings, datetime.now(timezone.utc))
            if settings is None:
                settings = GamePatchSettings(guild_id=guild.id)
                db.add(settings)
            settings.games = watches
            settings.default_channel_id = default_id
    return web.json_response(_game_patch_settings_payload(guild, settings))


async def guild_game_patch_preview(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_not_accessible")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("manage_guild_required")
    game = request.query.get("game")
    if game not in PATCH_GAMES:
        return web.json_response({"error": "invalid_patch_settings"}, status=400)
    try:
        patch = await request.app["game_patch_preview"].get(game)
    except SOURCE_ERRORS:
        return web.json_response({"error": "patch_preview_unavailable"}, status=503)
    return web.json_response({
        "title": patch.title, "notes": visible_patch_notes(patch.summary), "url": patch.url,
        "published_at": patch.published_at.isoformat(),
    })


async def guild_game_patch_test(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_not_accessible")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("manage_guild_required")
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return web.json_response({"error": "invalid_json"}, status=400)
    if not isinstance(data, dict) or not isinstance(data.get("game"), str) or data["game"] not in PATCH_GAMES:
        return web.json_response({"error": "invalid_patch_settings"}, status=400)
    channel_id = _patch_channel_id(data.get("channel_id"))
    channel = patch_channel(guild, channel_id) if channel_id is not None else None
    if channel is None:
        return web.json_response({"error": "patch_channel_unavailable"}, status=400)
    try:
        patch = await request.app["game_patch_preview"].get(data["game"])
    except SOURCE_ERRORS:
        return web.json_response({"error": "patch_preview_unavailable"}, status=503)
    try:
        message = await send_test_post(channel, data["game"], patch)
    except (discord.HTTPException, TimeoutError, OSError):
        return web.json_response({"error": "patch_post_failed"}, status=502)
    return web.json_response({"message_url": message.jump_url})


async def get_guild_join_to_create(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        guild_repo = GuildRepository(session)
        settings = await guild_repo.ensure_settings(guild.id)

    return web.json_response(
        {
            "join_to_create": _serialize_join_to_create_settings(settings, guild),
        }
    )


async def save_welcome_settings(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)

    if not isinstance(payload, dict):
        return web.json_response({"error": "invalid_json"}, status=400)
    enabled = payload.get("enabled", True)
    if not isinstance(enabled, bool):
        return web.json_response({"error": "invalid_welcome_enabled"}, status=400)
    message = payload.get("welcome_message")
    if "welcome_message" in payload:
        if not isinstance(message, str) or len(message.strip()) > 1000:
            return web.json_response({"error": "invalid_welcome_message"}, status=400)
        message = message.strip()

    channel_id_raw = str(payload.get("welcome_channel_id") or "").strip()
    style = str(payload.get("welcome_style", "rysio_card")).strip() or "rysio_card"
    if style not in {"neon_card", "rysio_card"} | PREMIUM_WELCOME_STYLES:
        return web.json_response({"error": "unsupported_welcome_style"}, status=400)
    if enabled and not channel_id_raw:
        return web.json_response({"error": "missing_welcome_channel_id"}, status=400)

    channel = None
    if channel_id_raw:
        try:
            channel_id = int(channel_id_raw)
        except ValueError:
            return web.json_response({"error": "invalid_welcome_channel_id"}, status=400)
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return web.json_response({"error": "welcome_channel_not_found"}, status=404)

    bot = request.app["bot"]
    async with bot.database.session() as session:
        premium_repo = PremiumRepository(session)
        plan = await premium_repo.get_active_plan(guild.id)
    if enabled and style in PREMIUM_WELCOME_STYLES and not bot.premium.has_feature(plan, "welcome.custom_cards"):  # type: ignore[attr-defined]
        return _forbidden("premium_required")

    if enabled and channel is not None:
        bot_member = guild.me or guild.get_member(bot.user.id)
        if bot_member is None:
            return web.json_response({"error": "bot_member_missing"}, status=500)
        permissions = channel.permissions_for(bot_member)
        if not (permissions.view_channel and permissions.send_messages and permissions.embed_links and permissions.attach_files):
            return web.json_response({"error": "missing_welcome_channel_permissions"}, status=400)

    await bot.guild_config.set_welcome(  # type: ignore[attr-defined]
        bot.database, guild.id, enabled, channel.id if channel else None, style, message=message,
    )
    settings = await bot.guild_config.get_settings(bot.database, guild.id)  # type: ignore[attr-defined]
    return web.json_response({"updated": True, "welcome": _serialize_welcome_settings(settings, guild)})


async def delete_welcome_settings(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    bot = request.app["bot"]
    await bot.guild_config.set_welcome(bot.database, guild.id, False, None, "rysio_card", message="")  # type: ignore[attr-defined]
    settings = await bot.guild_config.get_settings(bot.database, guild.id)  # type: ignore[attr-defined]
    return web.json_response({"deleted": True, "welcome": _serialize_welcome_settings(settings, guild)})


async def preview_welcome_settings(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    bot = request.app["bot"]
    user_id = _session_user_id(request)
    if user_id is None:
        return web.json_response({"error": "missing_panel_user"}, status=401)

    member = await _get_authorized_member(request, guild)
    if member is None:
        return web.json_response({"error": "member_not_found"}, status=404)

    settings = await bot.guild_config.get_settings(bot.database, guild.id)  # type: ignore[attr-defined]
    if settings is None or not settings.welcome_channel_id:
        return web.json_response({"error": "welcome_not_configured"}, status=400)

    channel = guild.get_channel(settings.welcome_channel_id)
    if not isinstance(channel, discord.TextChannel):
        return web.json_response({"error": "welcome_channel_not_found"}, status=404)

    await send_welcome_message(
        bot, member, channel=channel, style=settings.welcome_style or "rysio_card", message=settings.welcome_message,
    )
    return web.json_response({"preview_sent": True, "channel_id": str(channel.id)})


async def save_join_to_create_settings(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)

    lobby_channel_id_raw = str(payload.get("lobby_channel_id", "")).strip()
    category_id_raw = str(payload.get("category_id", "")).strip()
    if not lobby_channel_id_raw:
        return web.json_response({"error": "missing_lobby_channel_id"}, status=400)

    try:
        lobby_channel_id = int(lobby_channel_id_raw)
    except ValueError:
        return web.json_response({"error": "invalid_lobby_channel_id"}, status=400)

    lobby_channel = guild.get_channel(lobby_channel_id)
    if not isinstance(lobby_channel, discord.VoiceChannel):
        return web.json_response({"error": "lobby_channel_not_found"}, status=404)

    category_id: int | None = None
    if category_id_raw:
        try:
            category_id = int(category_id_raw)
        except ValueError:
            return web.json_response({"error": "invalid_category_id"}, status=400)
        category = guild.get_channel(category_id)
        if not isinstance(category, discord.CategoryChannel):
            return web.json_response({"error": "category_not_found"}, status=404)

    bot = request.app["bot"]
    bot_member = guild.me or guild.get_member(bot.user.id)
    if bot_member is None:
        return web.json_response({"error": "bot_member_missing"}, status=500)
    if not bot_member.guild_permissions.manage_channels:
        return web.json_response({"error": "missing_manage_channels_permission"}, status=400)
    if not bot_member.guild_permissions.move_members:
        return web.json_response({"error": "missing_move_members_permission"}, status=400)

    await bot.guild_config.set_join_to_create(bot.database, guild.id, True, lobby_channel.id, category_id)  # type: ignore[attr-defined]
    settings = await bot.guild_config.get_settings(bot.database, guild.id)  # type: ignore[attr-defined]
    return web.json_response({"updated": True, "join_to_create": _serialize_join_to_create_settings(settings, guild)})


async def delete_join_to_create_settings(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    bot = request.app["bot"]
    await bot.guild_config.set_join_to_create(bot.database, guild.id, False, None, None)  # type: ignore[attr-defined]
    settings = await bot.guild_config.get_settings(bot.database, guild.id)  # type: ignore[attr-defined]
    return web.json_response({"deleted": True, "join_to_create": _serialize_join_to_create_settings(settings, guild)})


async def get_guild_verification(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        guild_repo = GuildRepository(session)
        verification_repo = VerificationRepository(session)
        settings = await guild_repo.ensure_settings(guild.id)
        verification = await verification_repo.get_settings(guild.id)

    return web.json_response(
        {
            "guild_id": str(guild.id),
            "verification": _serialize_verification_settings(verification, guild, enabled=bool(settings.verification_enabled)),
        }
    )


async def start_tiktok_connection(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None or not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")
    return new_tiktok_connection(request, guild.id)


async def tiktok_callback(request: web.Request) -> web.Response:
    return await finish_tiktok_connection(request, _session_can_manage_guild)


def _social_notification_error(exc: SocialSourceError) -> web.Response:
    error = str(exc)
    status = 503 if error.endswith("_not_configured") or error == "social_api_unavailable" else 400
    return web.json_response({"error": error}, status=status)


async def create_notification_subscription(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    bot = request.app["bot"]
    service: NotificationService = request.app["notification_service"]
    if bot is None:
        return web.json_response({"error": "bot_unavailable"}, status=503)

    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)

    platform = str(payload.get("platform", "")).strip()
    target = str(payload.get("target", "")).strip()
    channel_id_raw = str(payload.get("announce_channel_id", "")).strip()
    mention_role_id_raw = str(payload.get("mention_role_id", "")).strip()
    if not platform or not target or not channel_id_raw:
        return web.json_response({"error": "missing_required_fields"}, status=400)

    try:
        channel_id = int(channel_id_raw)
    except ValueError:
        return web.json_response({"error": "invalid_channel_id"}, status=400)

    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        return web.json_response({"error": "channel_not_found"}, status=404)

    mention_role = None
    mention_role_id = None
    if mention_role_id_raw:
        try:
            mention_role_id = int(mention_role_id_raw)
        except ValueError:
            return web.json_response({"error": "invalid_mention_role_id"}, status=400)
        mention_role = guild.get_role(mention_role_id)
        if mention_role is None:
            return web.json_response({"error": "mention_role_not_found"}, status=404)

    try:
        subscription, initial_content_found = await service.add_subscription(
            bot,
            guild_id=guild.id,
            platform=platform,
            target=target,
            announce_channel_id=channel.id,
            mention_role_id=mention_role.id if mention_role else None,
        )
    except SocialSourceError as exc:
        return _social_notification_error(exc)
    except ValueError:
        return web.json_response({"error": "unsupported_platform"}, status=400)

    return web.json_response(
        {
            "created": True,
            "subscription": _serialize_notification_subscription(subscription, guild),
            "initial_content_found": initial_content_found,
        },
        status=201,
    )


async def update_notification_subscription(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    bot = request.app["bot"]
    service: NotificationService = request.app["notification_service"]
    if bot is None:
        return web.json_response({"error": "bot_unavailable"}, status=503)

    subscription_id = int(request.match_info["subscription_id"])
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)

    platform = str(payload.get("platform", "")).strip()
    target = str(payload.get("target", "")).strip()
    channel_id_raw = str(payload.get("announce_channel_id", "")).strip()
    mention_role_id_raw = str(payload.get("mention_role_id", "")).strip()
    if not platform or not target or not channel_id_raw:
        return web.json_response({"error": "missing_required_fields"}, status=400)

    try:
        channel_id = int(channel_id_raw)
    except ValueError:
        return web.json_response({"error": "invalid_channel_id"}, status=400)
    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        return web.json_response({"error": "channel_not_found"}, status=404)

    mention_role = None
    mention_role_id = None
    if mention_role_id_raw:
        try:
            mention_role_id = int(mention_role_id_raw)
        except ValueError:
            return web.json_response({"error": "invalid_mention_role_id"}, status=400)
        mention_role = guild.get_role(mention_role_id)
        if mention_role is None:
            return web.json_response({"error": "mention_role_not_found"}, status=404)

    try:
        subscription, initial_content_found = await service.update_subscription(
            bot,
            guild_id=guild.id,
            subscription_id=subscription_id,
            platform=platform,
            target=target,
            announce_channel_id=channel.id,
            mention_role_id=mention_role.id if mention_role else None,
        )
    except SocialSourceError as exc:
        return _social_notification_error(exc)
    except ValueError:
        return web.json_response({"error": "unsupported_platform"}, status=400)

    if subscription is None:
        return web.json_response({"error": "subscription_not_found"}, status=404)

    return web.json_response(
        {
            "updated": True,
            "subscription": _serialize_notification_subscription(subscription, guild),
            "initial_content_found": initial_content_found,
        }
    )


async def delete_notification_subscription(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    bot = request.app["bot"]
    service: NotificationService = request.app["notification_service"]
    if bot is None:
        return web.json_response({"error": "bot_unavailable"}, status=503)

    subscription_id = int(request.match_info["subscription_id"])
    deleted = await service.delete_subscription_by_id(bot, guild_id=guild.id, subscription_id=subscription_id)
    if deleted == 0:
        return web.json_response({"error": "subscription_not_found"}, status=404)
    return web.json_response({"deleted": True, "subscription_id": subscription_id})


async def check_guild_notifications(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    bot = request.app["bot"]
    service: NotificationService = request.app["notification_service"]
    if bot is None:
        return web.json_response({"error": "bot_unavailable"}, status=503)

    processed = await service.poll_guild(bot, guild.id)
    return web.json_response({"checked": True, "processed": processed})


def _parse_ticket_panel_category_payload(
    payload: dict[str, Any],
    guild: discord.Guild,
) -> tuple[list[int], discord.CategoryChannel | None] | web.Response:
    category_ids: list[int] = []
    raw_values = payload.get("category_ids")

    if isinstance(raw_values, list):
        iterable = raw_values
    else:
        iterable = []
        category_id_raw = str(payload.get("category_id", "")).strip()
        if category_id_raw:
            iterable = [category_id_raw]

    for raw_value in iterable:
        raw_text = str(raw_value).strip()
        if not raw_text:
            continue
        try:
            category_id = int(raw_text)
        except ValueError:
            continue
        category = guild.get_channel(category_id)
        if not isinstance(category, discord.CategoryChannel):
            continue
        if category_id not in category_ids:
            category_ids.append(category_id)

    primary_category = guild.get_channel(category_ids[0]) if category_ids else None
    return category_ids, primary_category if isinstance(primary_category, discord.CategoryChannel) else None


def _parse_ticket_panel_topics_payload(payload: dict[str, Any]) -> list[str] | web.Response:
    raw_values = payload.get("topic_options")
    if raw_values is None:
        return []
    if not isinstance(raw_values, list):
        return web.json_response({"error": "invalid_topic_options"}, status=400)

    topics: list[str] = []
    for raw_value in raw_values:
        topic = str(raw_value).strip()
        if not topic:
            continue
        if len(topic) > 100:
            return web.json_response({"error": "topic_too_long"}, status=400)
        if topic not in topics:
            topics.append(topic)
    return topics[:25]


def _parse_ticket_panel_topic_routes_payload(
    payload: dict[str, Any],
    guild: discord.Guild,
    topic_options: list[str],
) -> list[dict[str, int | str | None]] | web.Response:
    raw_values = payload.get("topic_routes")
    if raw_values is None:
        return []
    if not isinstance(raw_values, list):
        return web.json_response({"error": "invalid_topic_routes"}, status=400)

    known_topics = set(topic_options)
    routes: list[dict[str, int | str | None]] = []
    seen_topics: set[str] = set()

    for raw_entry in raw_values[:25]:
        if not isinstance(raw_entry, dict):
            continue

        topic = str(raw_entry.get("topic", "")).strip()
        if not topic:
            continue
        if topic not in known_topics:
            continue
        if topic in seen_topics:
            continue

        category_id: int | None = None
        support_role_id: int | None = None

        raw_category_id = str(raw_entry.get("category_id", "")).strip()
        raw_support_role_id = str(raw_entry.get("support_role_id", "")).strip()

        if raw_category_id:
            try:
                category_id = int(raw_category_id)
            except ValueError:
                category_id = None
            category = guild.get_channel(category_id)
            if not isinstance(category, discord.CategoryChannel):
                category_id = None

        if raw_support_role_id:
            try:
                support_role_id = int(raw_support_role_id)
            except ValueError:
                support_role_id = None
            role = guild.get_role(support_role_id)
            if role is None:
                support_role_id = None

        routes.append(
            {
                "topic": topic,
                "category_id": category_id,
                "support_role_id": support_role_id,
            }
        )
        seen_topics.add(topic)

    return routes


async def create_ticket_panel(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    bot = request.app["bot"]
    if bot is None:
        return web.json_response({"error": "bot_unavailable"}, status=503)

    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)

    channel_id_raw = str(payload.get("channel_id", "")).strip()
    title = str(payload.get("title", "")).strip()
    description_text = str(payload.get("description_text", "")).strip()
    support_role_id_raw = str(payload.get("support_role_id", "")).strip()
    welcome_message = str(payload.get("welcome_message", "")).strip()

    if not channel_id_raw or not title or not description_text:
        return web.json_response({"error": "missing_required_fields"}, status=400)

    try:
        channel_id = int(channel_id_raw)
    except ValueError:
        return web.json_response({"error": "invalid_channel_id"}, status=400)

    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        return web.json_response({"error": "channel_not_found"}, status=404)

    category_result = _parse_ticket_panel_category_payload(payload, guild)
    if isinstance(category_result, web.Response):
        return category_result
    category_ids, category = category_result
    topic_result = _parse_ticket_panel_topics_payload(payload)
    if isinstance(topic_result, web.Response):
        return topic_result
    topic_options = topic_result
    topic_routes_result = _parse_ticket_panel_topic_routes_payload(payload, guild, topic_options)
    if isinstance(topic_routes_result, web.Response):
        return topic_routes_result
    topic_routes = topic_routes_result

    support_role = None
    if support_role_id_raw:
        try:
            support_role_id = int(support_role_id_raw)
        except ValueError:
            return web.json_response({"error": "invalid_support_role_id"}, status=400)
        support_role = guild.get_role(support_role_id)
        if support_role is None:
            return web.json_response({"error": "support_role_not_found"}, status=404)

    bot_member = guild.me or guild.get_member(bot.user.id)
    if bot_member is None:
        return web.json_response({"error": "bot_member_missing"}, status=500)

    permissions = channel.permissions_for(bot_member)
    if not (permissions.send_messages and permissions.embed_links):
        return web.json_response({"error": "missing_channel_permissions"}, status=400)

    language = await bot.guild_config.get_language(bot.database, guild.id)  # type: ignore[attr-defined]
    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        guild_repo = GuildRepository(session)
        ticket_repo = TicketRepository(session)
        await guild_repo.ensure_guild(guild.id, bot.guild_config.get_default_language())  # type: ignore[attr-defined]
        settings = await guild_repo.ensure_settings(guild.id)
        settings.ticket_enabled = True
        embed = _build_ticket_panel_embed(
            bot,
            language=language,
            title=title,
            description_text=description_text,
            show_category_hint=len(category_ids) > 1,
            topic_options=topic_options,
        )
        message = await channel.send(embed=embed, view=TicketCreateView())
        panel = await ticket_repo.create_panel(
            guild_id=guild.id,
            channel_id=channel.id,
            message_id=message.id,
            title=title,
            description_text=description_text,
            category_id=category.id if category else None,
            category_ids_json=json.dumps(category_ids) if category_ids else None,
            topic_options_json=json.dumps(topic_options) if topic_options else None,
            topic_routes_json=json.dumps(topic_routes) if topic_routes else None,
            support_role_id=support_role.id if support_role else None,
            welcome_message=welcome_message or None,
        )

    bot.add_view(TicketCreateView(), message_id=message.id)
    return web.json_response({"created": True, "panel": _serialize_ticket_panel(panel, guild)}, status=201)


async def save_verification_settings(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    bot = request.app["bot"]
    if bot is None:
        return web.json_response({"error": "bot_unavailable"}, status=503)

    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)

    verification_channel_id_raw = str(payload.get("verification_channel_id", "")).strip()
    verified_role_id_raw = str(payload.get("verified_role_id", "")).strip()
    captcha_type = str(payload.get("captcha_type", "button")).strip().lower() or "button"
    panel_title = str(payload.get("panel_title", "")).strip() or None
    panel_description = str(payload.get("panel_description", "")).strip() or None
    reaction_emoji = str(payload.get("reaction_emoji", "")).strip() or None

    if not verification_channel_id_raw or not verified_role_id_raw:
        return web.json_response({"error": "missing_required_fields"}, status=400)
    if captcha_type not in {"button", "reaction"}:
        return web.json_response({"error": "unsupported_captcha_type"}, status=400)
    if captcha_type == "reaction" and not reaction_emoji:
        return web.json_response({"error": "missing_reaction_emoji"}, status=400)
    if captcha_type == "button":
        reaction_emoji = None

    try:
        verification_channel_id = int(verification_channel_id_raw)
    except ValueError:
        return web.json_response({"error": "invalid_verification_channel_id"}, status=400)

    try:
        verified_role_id = int(verified_role_id_raw)
    except ValueError:
        return web.json_response({"error": "invalid_verified_role_id"}, status=400)

    channel = guild.get_channel(verification_channel_id)
    if not isinstance(channel, discord.TextChannel):
        return web.json_response({"error": "verification_channel_not_found"}, status=404)

    verified_role = guild.get_role(verified_role_id)
    if verified_role is None:
        return web.json_response({"error": "verified_role_not_found"}, status=404)

    bot_member = guild.me or guild.get_member(bot.user.id)
    if bot_member is None:
        return web.json_response({"error": "bot_member_missing"}, status=500)
    if not bot_member.guild_permissions.manage_roles:
        return web.json_response({"error": "missing_manage_roles_permission"}, status=400)
    if verified_role >= bot_member.top_role:
        return web.json_response({"error": "verified_role_above_bot"}, status=400)

    permissions = channel.permissions_for(bot_member)
    if not (permissions.send_messages and permissions.embed_links):
        return web.json_response({"error": "missing_channel_permissions"}, status=400)
    if captcha_type == "reaction" and not permissions.add_reactions:
        return web.json_response({"error": "missing_reaction_permissions"}, status=400)

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        guild_repo = GuildRepository(session)
        verification_repo = VerificationRepository(session)
        await guild_repo.ensure_guild(guild.id, bot.guild_config.get_default_language())  # type: ignore[attr-defined]
        settings = await guild_repo.ensure_settings(guild.id)
        verification_settings = await verification_repo.get_settings(guild.id)
        language = await bot.guild_config.get_language(bot.database, guild.id)  # type: ignore[attr-defined]
        embed = _build_verification_panel_embed(
            bot,
            language=language,
            panel_title=panel_title,
            panel_description=panel_description,
            captcha_type=captcha_type,
            reaction_emoji=reaction_emoji,
        )

        final_message_id = verification_settings.panel_message_id if verification_settings else None
        recreate_message = (
            verification_settings is None
            or verification_settings.panel_message_id is None
            or verification_settings.verification_channel_id != channel.id
            or verification_settings.captcha_type != captcha_type
            or (captcha_type == "reaction" and verification_settings.reaction_emoji != reaction_emoji)
        )

        if recreate_message:
            message = await _send_verification_panel_message(
                channel,
                embed=embed,
                captcha_type=captcha_type,
                reaction_emoji=reaction_emoji,
            )
            if captcha_type == "button":
                bot.add_view(VerificationView(), message_id=message.id)
            final_message_id = message.id
            await _delete_verification_panel_message(guild, verification_settings)
        else:
            try:
                existing_message = await channel.fetch_message(verification_settings.panel_message_id)
                if captcha_type == "button":
                    await existing_message.edit(embed=embed, view=VerificationView())
                    bot.add_view(VerificationView(), message_id=existing_message.id)
                else:
                    await existing_message.edit(embed=embed, view=None)
                    await existing_message.add_reaction(reaction_emoji or "✅")
                final_message_id = existing_message.id
            except discord.NotFound:
                message = await _send_verification_panel_message(
                    channel,
                    embed=embed,
                    captcha_type=captcha_type,
                    reaction_emoji=reaction_emoji,
                )
                if captcha_type == "button":
                    bot.add_view(VerificationView(), message_id=message.id)
                final_message_id = message.id
            except discord.HTTPException:
                return web.json_response({"error": "verification_panel_update_failed"}, status=500)

        verification_settings = await verification_repo.upsert_settings(
            guild_id=guild.id,
            verification_channel_id=channel.id,
            verified_role_id=verified_role.id,
            panel_message_id=final_message_id,
            captcha_type=captcha_type,
            panel_title=panel_title,
            panel_description=panel_description,
            reaction_emoji=reaction_emoji,
        )
        settings.verification_enabled = True

    return web.json_response(
        {
            "saved": True,
            "verification": _serialize_verification_settings(verification_settings, guild, enabled=True),
        }
    )


async def delete_verification_settings(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        guild_repo = GuildRepository(session)
        verification_repo = VerificationRepository(session)
        settings = await guild_repo.ensure_settings(guild.id)
        verification_settings = await verification_repo.get_settings(guild.id)
        await _delete_verification_panel_message(guild, verification_settings)
        await verification_repo.delete_settings(guild.id)
        settings.verification_enabled = False

    return web.json_response(
        {
            "deleted": True,
            "guild_id": str(guild.id),
            "verification": _serialize_verification_settings(None, guild, enabled=False),
        }
    )


async def update_ticket_panel(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    bot = request.app["bot"]
    if bot is None:
        return web.json_response({"error": "bot_unavailable"}, status=503)

    panel_id = int(request.match_info["panel_id"])
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)

    channel_id_raw = str(payload.get("channel_id", "")).strip()
    title = str(payload.get("title", "")).strip()
    description_text = str(payload.get("description_text", "")).strip()
    support_role_id_raw = str(payload.get("support_role_id", "")).strip()
    welcome_message = str(payload.get("welcome_message", "")).strip()

    if not channel_id_raw or not title or not description_text:
        return web.json_response({"error": "missing_required_fields"}, status=400)

    try:
        channel_id = int(channel_id_raw)
    except ValueError:
        return web.json_response({"error": "invalid_channel_id"}, status=400)

    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        return web.json_response({"error": "channel_not_found"}, status=404)

    category_result = _parse_ticket_panel_category_payload(payload, guild)
    if isinstance(category_result, web.Response):
        return category_result
    category_ids, category = category_result
    topic_result = _parse_ticket_panel_topics_payload(payload)
    if isinstance(topic_result, web.Response):
        return topic_result
    topic_options = topic_result
    topic_routes_result = _parse_ticket_panel_topic_routes_payload(payload, guild, topic_options)
    if isinstance(topic_routes_result, web.Response):
        return topic_routes_result
    topic_routes = topic_routes_result

    support_role = None
    if support_role_id_raw:
        try:
            support_role_id = int(support_role_id_raw)
        except ValueError:
            return web.json_response({"error": "invalid_support_role_id"}, status=400)
        support_role = guild.get_role(support_role_id)
        if support_role is None:
            return web.json_response({"error": "support_role_not_found"}, status=404)

    bot_member = guild.me or guild.get_member(bot.user.id)
    if bot_member is None:
        return web.json_response({"error": "bot_member_missing"}, status=500)
    permissions = channel.permissions_for(bot_member)
    if not (permissions.send_messages and permissions.embed_links):
        return web.json_response({"error": "missing_channel_permissions"}, status=400)

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        ticket_repo = TicketRepository(session)
        panel = await ticket_repo.get_panel_by_id(panel_id)
        if panel is None or panel.guild_id != guild.id:
            return web.json_response({"error": "panel_not_found"}, status=404)

        language = await bot.guild_config.get_language(bot.database, guild.id)  # type: ignore[attr-defined]
        embed = _build_ticket_panel_embed(
            bot,
            language=language,
            title=title,
            description_text=description_text,
            show_category_hint=len(category_ids) > 1,
            topic_options=topic_options,
        )

        final_message_id = panel.message_id
        if panel.channel_id != channel.id:
            new_message = await channel.send(embed=embed, view=TicketCreateView())
            bot.add_view(TicketCreateView(), message_id=new_message.id)
            final_message_id = new_message.id

            old_channel = guild.get_channel(panel.channel_id)
            if isinstance(old_channel, discord.TextChannel):
                try:
                    old_message = await old_channel.fetch_message(panel.message_id)
                    await old_message.delete()
                except (discord.NotFound, discord.HTTPException):
                    pass
        else:
            try:
                existing_message = await channel.fetch_message(panel.message_id)
                await existing_message.edit(embed=embed, view=TicketCreateView())
                bot.add_view(TicketCreateView(), message_id=existing_message.id)
            except discord.NotFound:
                recreated_message = await channel.send(embed=embed, view=TicketCreateView())
                bot.add_view(TicketCreateView(), message_id=recreated_message.id)
                final_message_id = recreated_message.id
            except discord.HTTPException:
                return web.json_response({"error": "panel_message_update_failed"}, status=500)

        panel = await ticket_repo.update_panel(
            panel,
            channel_id=channel.id,
            message_id=final_message_id,
            title=title,
            description_text=description_text,
            category_id=category.id if category else None,
            category_ids_json=json.dumps(category_ids) if category_ids else None,
            topic_options_json=json.dumps(topic_options) if topic_options else None,
            topic_routes_json=json.dumps(topic_routes) if topic_routes else None,
            support_role_id=support_role.id if support_role else None,
            welcome_message=welcome_message or None,
        )

    return web.json_response({"updated": True, "panel": _serialize_ticket_panel(panel, guild)})


async def delete_ticket_panel(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_manage_guild(request, guild):
        return _forbidden("guild_manage_required")

    panel_id = int(request.match_info["panel_id"])
    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        repo = TicketRepository(session)
        panel = await repo.get_panel_by_id(panel_id)
        if panel is None or panel.guild_id != guild.id:
            return web.json_response({"error": "panel_not_found"}, status=404)

        channel = guild.get_channel(panel.channel_id)
        if isinstance(channel, discord.TextChannel):
            try:
                message = await channel.fetch_message(panel.message_id)
                await message.delete()
            except (discord.NotFound, discord.HTTPException):
                pass

        await repo.delete_panel_by_id(panel_id)

    return web.json_response({"deleted": True, "panel_id": panel_id})


async def add_ticket_note(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_use_ticket_staff(request, guild):
        return _forbidden("ticket_staff_required")

    ticket_id = int(request.match_info["ticket_id"])
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)

    note_text = str(payload.get("note_text", "")).strip()
    if not note_text:
        return web.json_response({"error": "missing_note_text"}, status=400)

    user_id = _session_user_id(request) or 0
    member = await _get_authorized_member(request, guild)
    author_name = member.display_name if member is not None else f"PanelUser {user_id}"

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        ticket_repo = TicketRepository(session)
        note_repo = TicketNoteRepository(session)
        ticket = await ticket_repo.get_ticket_by_id(ticket_id)
        if ticket is None or ticket.guild_id != guild.id:
            return web.json_response({"error": "ticket_not_found"}, status=404)
        note = await note_repo.create_note(
            ticket_id=ticket.id,
            author_user_id=user_id,
            author_username=author_name,
            note_text=note_text,
        )

    return web.json_response(
        {
            "created": True,
            "note": {
                "id": note.id,
                "author_user_id": str(note.author_user_id),
                "author_username": note.author_username,
                "note_text": note.note_text,
                "created_at": note.created_at.isoformat() if note.created_at else None,
            },
        },
        status=201,
    )


async def claim_ticket_from_panel(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_use_ticket_staff(request, guild):
        return _forbidden("ticket_staff_required")

    ticket_id = int(request.match_info["ticket_id"])
    user_id = _session_user_id(request)
    if user_id is None:
        return web.json_response({"error": "missing_panel_user"}, status=401)

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        ticket_repo = TicketRepository(session)
        ticket = await ticket_repo.get_ticket_by_id(ticket_id)
        if ticket is None or ticket.guild_id != guild.id:
            return web.json_response({"error": "ticket_not_found"}, status=404)
        if ticket.status == "closed":
            return web.json_response({"error": "ticket_closed"}, status=400)
        if ticket.claimed_by_user_id and ticket.claimed_by_user_id != user_id:
            return web.json_response({"error": "ticket_already_claimed"}, status=409)
        ticket = await ticket_repo.claim_ticket(ticket, user_id)

    channel = guild.get_channel(ticket.channel_id)
    member = await _get_authorized_member(request, guild)
    if isinstance(channel, discord.TextChannel):
        try:
            await channel.send(f"Ticket uebernommen von {member.mention if member else f'<@{user_id}>'}. Status: `claimed`")
        except discord.HTTPException:
            pass

    return web.json_response({"updated": True, "status": ticket.status})


async def set_ticket_waiting_user_from_panel(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_use_ticket_staff(request, guild):
        return _forbidden("ticket_staff_required")

    bot = request.app["bot"]
    ticket_id = int(request.match_info["ticket_id"])
    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        ticket_repo = TicketRepository(session)
        ticket = await ticket_repo.get_ticket_by_id(ticket_id)
        if ticket is None or ticket.guild_id != guild.id:
            return web.json_response({"error": "ticket_not_found"}, status=404)
        ticket = await ticket_repo.set_ticket_status(ticket, "waiting_user")

    channel = guild.get_channel(ticket.channel_id)
    if isinstance(channel, discord.TextChannel):
        await bot.tickets.refresh_ticket_status_message(bot, channel, ticket)  # type: ignore[attr-defined]
        await bot.tickets.notify_waiting_user(bot, ticket, channel)  # type: ignore[attr-defined]
        try:
            await channel.send("Ticket-Status auf `waiting_user` gesetzt.")
        except discord.HTTPException:
            pass

    return web.json_response({"updated": True, "status": ticket.status})


async def close_ticket_from_panel(request: web.Request) -> web.Response:
    guild = await _get_authorized_guild(request)
    if guild is None:
        return _forbidden("guild_access_denied")
    if not await _session_can_use_ticket_staff(request, guild):
        return _forbidden("ticket_staff_required")

    ticket_id = int(request.match_info["ticket_id"])
    database: DatabaseSessionManager = request.app["database"]
    user_id = _session_user_id(request)

    async with database.session() as session:
        ticket_repo = TicketRepository(session)
        ticket = await ticket_repo.get_ticket_by_id(ticket_id)
        if ticket is None or ticket.guild_id != guild.id:
            return web.json_response({"error": "ticket_not_found"}, status=404)

        channel = guild.get_channel(ticket.channel_id)
        if not isinstance(channel, discord.TextChannel):
            return web.json_response({"error": "ticket_channel_not_found"}, status=404)
        ticket = await ticket_repo.close_ticket(ticket, closed_by_user_id=user_id)

    try:
        await channel.send("Ticket wird geschlossen.")
    except discord.HTTPException:
        pass

    try:
        await channel.delete(reason=f"Ticket closed from panel by {user_id}")
    except discord.HTTPException:
        pass

    return web.json_response({"updated": True, "status": ticket.status, "transcript_path": ticket.transcript_path})


async def discord_login(request: web.Request) -> web.Response:
    oauth_settings = request.app["oauth_settings"]
    if not oauth_settings.enabled:
        return web.Response(text="Discord OAuth ist noch nicht konfiguriert.", status=503)

    state = create_state(request.app)
    raise web.HTTPFound(build_login_url(oauth_settings, state))


async def discord_callback(request: web.Request) -> web.Response:
    state = request.query.get("state", "")
    if state and state in request.app["founder_oauth_states"]:
        return await founder_callback(request)

    oauth_settings = request.app["oauth_settings"]
    if not oauth_settings.enabled:
        raise web.HTTPFound(build_callback_redirect(oauth_settings, session_token="", error="oauth_not_configured"))

    error = request.query.get("error")
    if error:
        raise web.HTTPFound(build_callback_redirect(oauth_settings, session_token="", error=error))

    code = request.query.get("code", "")
    if not state or not pop_state(request.app, state):
        raise web.HTTPFound(build_callback_redirect(oauth_settings, session_token="", error="invalid_state"))
    if not code:
        raise web.HTTPFound(build_callback_redirect(oauth_settings, session_token="", error="missing_code"))

    try:
        payload = await exchange_code_for_session_payload(
            settings=oauth_settings,
            bot=request.app["bot"],
            code=code,
        )
    except RuntimeError as exc:
        raise web.HTTPFound(build_callback_redirect(oauth_settings, session_token="", error=str(exc))) from exc

    session_token = create_session(request.app, payload)
    raise web.HTTPFound(build_callback_redirect(oauth_settings, session_token=session_token))


async def get_panel_session(request: web.Request) -> web.Response:
    session_token = request.headers.get("X-Rysio-Panel-Token", "").strip()
    session = get_session(request.app, session_token)
    if session is None:
        return web.json_response({"error": "invalid_or_expired_session"}, status=401)

    bot = request.app["bot"]
    bot_ready = bool(bot and bot.is_ready())
    installed = {str(guild.id) for guild in bot.guilds} if bot_ready else set()
    guilds = [
        {**guild, "bot_in_guild": str(guild["id"]) in installed}
        for guild in session["guilds"]
    ]
    return web.json_response(
        {
            "user": session["user"],
            "guilds": guilds,
            "bot_ready": bot_ready,
            "expires_at": session["expires_at"],
            "is_owner": has_owner_access(int(session["user"]["id"])),
        },
        headers={"Cache-Control": "no-store"},
    )


async def get_admin_maintenance(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")
    bot = request.app["bot"]
    return web.json_response(
        {
            "active": bool(getattr(bot, "maintenance_active", False)),
            "message": getattr(bot, "maintenance_message", "Rysio wird gerade gewartet."),
        }
    )


async def update_admin_maintenance(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)
    active = bool(payload.get("active"))
    message = str(payload.get("message") or "").strip()[:1000]
    if active and not message:
        return web.json_response({"error": "maintenance_message_required"}, status=400)
    actor_user_id = _session_user_id(request) or 0
    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        repo = AdminRepository(session)
        entry = await repo.set_maintenance(
            active=active,
            message=message or None,
            actor_user_id=actor_user_id,
        )
        await repo.add_action(
            action_type="maintenance_updated",
            actor_user_id=actor_user_id,
            summary=f"Globaler Wartungsmodus: {'aktiviert' if active else 'deaktiviert'}",
            details={"active": active, "message": message or None},
        )
    bot = request.app["bot"]
    bot.set_maintenance(entry.active, entry.message)
    return web.json_response({"active": entry.active, "message": bot.maintenance_message})


async def update_admin_guild_feature(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")
    bot = request.app["bot"]
    guild_id = int(request.match_info["guild_id"])
    feature_key = request.match_info["feature_key"]
    if feature_key not in MANAGEABLE_FEATURES:
        return web.json_response({"error": "unsupported_feature"}, status=400)
    guild = bot.get_guild(guild_id) if bot is not None else None
    if guild is None:
        return web.json_response({"error": "guild_not_found"}, status=404)
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)
    if not isinstance(payload.get("enabled"), bool):
        return web.json_response({"error": "enabled_must_be_boolean"}, status=400)
    enabled = payload["enabled"]
    actor_user_id = _session_user_id(request) or 0
    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        repo = AdminRepository(session)
        await repo.set_feature_enabled(
            guild_id,
            feature_key,
            enabled=enabled,
            actor_user_id=actor_user_id,
        )
        await repo.add_action(
            action_type="feature_toggle_updated",
            actor_user_id=actor_user_id,
            guild_id=guild_id,
            summary=f"{feature_key} fuer {guild.name}: {'aktiviert' if enabled else 'deaktiviert'}",
            details={"feature_key": feature_key, "enabled": enabled},
        )
    bot.set_feature_enabled(guild_id, feature_key, enabled)
    return web.json_response({"guild_id": str(guild_id), "feature_key": feature_key, "enabled": enabled})


async def get_admin_guilds(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")

    bot = request.app["bot"]
    if bot is None:
        return web.json_response({"error": "bot_unavailable"}, status=503)

    database: DatabaseSessionManager = request.app["database"]
    guild_payload: list[dict[str, Any]] = []
    user_id = _session_user_id(request) or 0
    async with database.session() as session:
        admin_repo = AdminRepository(session)
        premium_repo = PremiumRepository(session)
        guild_repo = GuildRepository(session)
        notification_repo = NotificationSubscriptionRepository(session)
        ticket_repo = TicketRepository(session)
        audit_log_repo = AuditLogRepository(session)
        for guild in sorted(bot.guilds, key=lambda entry: entry.name.lower()):
            owner_member = guild.get_member(guild.owner_id)
            owner_name = owner_member.display_name if owner_member is not None else f"User {guild.owner_id}"
            premium = await premium_repo.get_entitlement(guild.id)
            settings = await guild_repo.get_settings(guild.id)
            guild_record = await guild_repo.get_guild(guild.id)
            notifications = await notification_repo.list_for_guild(guild.id)
            panel_count = await ticket_repo.count_panels_for_guild(guild.id)
            open_tickets = await ticket_repo.get_active_tickets_for_guild(guild.id)
            last_entries = await audit_log_repo.list_for_guild(guild.id, limit=1)
            activity_entries = await admin_repo.list_activity(limit=1, guild_id=guild.id)
            activity_candidates = [entry for entry in [*(last_entries[:1]), *(activity_entries[:1])] if entry is not None]
            last_activity = max(activity_candidates, key=lambda entry: entry.created_at) if activity_candidates else None
            restriction = await admin_repo.get_restriction(guild.id)
            guild_payload.append(
                _serialize_admin_guild(
                    guild,
                    owner_name=owner_name,
                    plan=premium.plan,
                    owner_bypass_enabled=has_owner_bypass(bot, user_id),
                    premium_expires_at=premium.expires_at,
                    settings=settings,
                    notification_count=len(notifications),
                    panel_count=panel_count,
                    open_ticket_count=len(open_tickets),
                    last_activity=last_activity,
                    guild_record=guild_record,
                    restriction=restriction,
                    feature_controls={key: bot.is_feature_enabled(guild.id, key) for key in MANAGEABLE_FEATURES},
                )
            )

    return web.json_response(
        {
            "owner_bypass_enabled": has_owner_bypass(bot, user_id),
            "guilds": guild_payload,
        }
    )


async def update_admin_guild_premium(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")

    bot = request.app["bot"]
    if bot is None:
        return web.json_response({"error": "bot_unavailable"}, status=503)

    guild = bot.get_guild(int(request.match_info["guild_id"]))
    if guild is None:
        return web.json_response({"error": "guild_not_found"}, status=404)

    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)

    plan = str(payload.get("plan", "")).strip().lower()
    if plan not in {"free", "premium"}:
        return web.json_response({"error": "invalid_plan"}, status=400)

    expires_at = None
    raw_expires_at = str(payload.get("expires_at") or "").strip()
    if plan == "premium" and raw_expires_at:
        try:
            expires_at = datetime.fromisoformat(raw_expires_at.replace("Z", "+00:00"))
        except ValueError:
            return web.json_response({"error": "invalid_expiration"}, status=400)
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        expires_at = expires_at.astimezone(timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            return web.json_response({"error": "expiration_must_be_in_future"}, status=400)

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        admin_repo = AdminRepository(session)
        premium_repo = PremiumRepository(session)
        guild_repo = GuildRepository(session)
        notification_repo = NotificationSubscriptionRepository(session)
        ticket_repo = TicketRepository(session)
        audit_log_repo = AuditLogRepository(session)
        previous_plan = await premium_repo.get_active_plan(guild.id)
        await premium_repo.set_plan(
            guild.id,
            plan,
            active=(plan != "free"),
            expires_at=expires_at,
        )
        premium = await premium_repo.get_entitlement(guild.id)
        current_plan = premium.plan
        settings = await guild_repo.get_settings(guild.id)
        guild_record = await guild_repo.get_guild(guild.id)
        notifications = await notification_repo.list_for_guild(guild.id)
        panel_count = await ticket_repo.count_panels_for_guild(guild.id)
        open_tickets = await ticket_repo.get_active_tickets_for_guild(guild.id)
        last_entries = await audit_log_repo.list_for_guild(guild.id, limit=1)
        activity_entries = await admin_repo.list_activity(limit=1, guild_id=guild.id)
        activity_candidates = [entry for entry in [*(last_entries[:1]), *(activity_entries[:1])] if entry is not None]
        last_activity = max(activity_candidates, key=lambda entry: entry.created_at) if activity_candidates else None
        restriction = await admin_repo.get_restriction(guild.id)
        await admin_repo.add_action(
            action_type="premium_updated",
            actor_user_id=_session_user_id(request) or 0,
            guild_id=guild.id,
            summary=f"Premium fuer {guild.name}: {previous_plan} -> {current_plan}",
            details={
                "previous_plan": previous_plan,
                "plan": current_plan,
                "expires_at": premium.expires_at.isoformat() if premium.expires_at else None,
            },
        )

    owner_member = guild.get_member(guild.owner_id)
    owner_name = owner_member.display_name if owner_member is not None else f"User {guild.owner_id}"
    return web.json_response(
        {
            "updated": True,
            "guild": _serialize_admin_guild(
                guild,
                owner_name=owner_name,
                plan=current_plan,
                owner_bypass_enabled=has_owner_bypass(bot, _session_user_id(request) or 0),
            premium_expires_at=premium.expires_at,
                settings=settings,
                notification_count=len(notifications),
                panel_count=panel_count,
                open_ticket_count=len(open_tickets),
                last_activity=last_activity,
                guild_record=guild_record,
                restriction=restriction,
                feature_controls={key: bot.is_feature_enabled(guild.id, key) for key in MANAGEABLE_FEATURES},
            ),
        }
    )


def _serialize_admin_action(entry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "action_type": entry.action_type,
        "actor_user_id": str(entry.actor_user_id),
        "guild_id": str(entry.guild_id) if entry.guild_id else None,
        "summary": entry.summary,
        "details": _decode_details(entry.details_json),
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
    }


def _serialize_announcement(entry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "title": entry.title,
        "message": entry.message,
        "target_scope": entry.target_scope,
        "guild_id": str(entry.guild_id) if entry.guild_id else None,
        "created_by_user_id": str(entry.created_by_user_id),
        "status": entry.status,
        "sent_count": entry.sent_count,
        "failed_count": entry.failed_count,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
        "completed_at": entry.completed_at.isoformat() if entry.completed_at else None,
    }


def _serialize_system_error(entry, bot) -> dict[str, Any]:
    guild = bot.get_guild(entry.guild_id) if bot is not None and entry.guild_id else None
    return {
        "id": entry.id,
        "source": entry.source,
        "level": entry.level,
        "message": entry.message,
        "traceback": entry.traceback_text,
        "guild_id": str(entry.guild_id) if entry.guild_id else None,
        "guild_name": guild.name if guild is not None else None,
        "occurrence_count": entry.occurrence_count,
        "resolved": entry.resolved,
        "first_seen_at": entry.first_seen_at.isoformat() if entry.first_seen_at else None,
        "last_seen_at": entry.last_seen_at.isoformat() if entry.last_seen_at else None,
        "resolved_at": entry.resolved_at.isoformat() if entry.resolved_at else None,
    }


def _serialize_guild_activity(entry, bot) -> dict[str, Any]:
    guild = bot.get_guild(entry.guild_id) if bot is not None else None
    return {
        "id": entry.id,
        "guild_id": str(entry.guild_id),
        "guild_name": guild.name if guild is not None else f"Server {entry.guild_id}",
        "guild_icon_url": str(guild.icon.url) if guild is not None and guild.icon else None,
        "event_type": entry.event_type,
        "summary": entry.summary,
        "user_id": str(entry.user_id) if entry.user_id else None,
        "channel_id": str(entry.channel_id) if entry.channel_id else None,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
    }


async def get_admin_guild_history(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")
    guild_id = int(request.match_info["guild_id"])
    bot = request.app["bot"]
    if bot is None or bot.get_guild(guild_id) is None:
        return web.json_response({"error": "guild_not_found"}, status=404)

    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        premium_entries = await PremiumRepository(session).list_history(guild_id)
        actions = await AdminRepository(session).list_actions(limit=50, guild_id=guild_id)
    return web.json_response({
        "premium": [
            {
                "id": entry.id,
                "plan": entry.plan,
                "status": entry.status,
                "source": entry.source,
                "expires_at": entry.expires_at.isoformat() if entry.expires_at else None,
                "created_at": entry.created_at.isoformat() if entry.created_at else None,
            }
            for entry in premium_entries
        ],
        "actions": [_serialize_admin_action(entry) for entry in actions],
    })


async def update_admin_guild_restriction(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")
    bot = request.app["bot"]
    guild_id = int(request.match_info["guild_id"])
    guild = bot.get_guild(guild_id) if bot is not None else None
    if guild is None:
        return web.json_response({"error": "guild_not_found"}, status=404)
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)

    active = bool(payload.get("active"))
    reason = str(payload.get("reason") or "").strip()
    if active and not reason:
        return web.json_response({"error": "reason_required"}, status=400)
    if len(reason) > 1000:
        return web.json_response({"error": "reason_too_long"}, status=400)

    expires_at = None
    raw_expires_at = str(payload.get("expires_at") or "").strip()
    if active and raw_expires_at:
        try:
            expires_at = datetime.fromisoformat(raw_expires_at.replace("Z", "+00:00"))
        except ValueError:
            return web.json_response({"error": "invalid_expiration"}, status=400)
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        expires_at = expires_at.astimezone(timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            return web.json_response({"error": "expiration_must_be_in_future"}, status=400)

    actor_user_id = _session_user_id(request) or 0
    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        await GuildRepository(session).ensure_guild(guild_id, bot.settings.default_language)
        admin_repo = AdminRepository(session)
        restriction = await admin_repo.set_restriction(
            guild_id,
            active=active,
            reason=reason or None,
            expires_at=expires_at,
            actor_user_id=actor_user_id,
        )
        await admin_repo.add_action(
            action_type="guild_restricted" if active else "guild_reactivated",
            actor_user_id=actor_user_id,
            guild_id=guild_id,
            summary=f"{guild.name} wurde {'deaktiviert' if active else 'reaktiviert'}",
            details={"reason": reason or None, "expires_at": expires_at.isoformat() if expires_at else None},
        )
    bot.set_guild_blocked(guild_id, active, expires_at)
    return web.json_response({
        "updated": True,
        "restriction": {
            "active": restriction.active,
            "reason": restriction.reason,
            "expires_at": restriction.expires_at.isoformat() if restriction.expires_at else None,
            "updated_at": restriction.updated_at.isoformat() if restriction.updated_at else None,
        },
    })


async def get_admin_actions(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")
    limit = _parse_positive_int(request.query.get("limit"), 50, minimum=1, maximum=200)
    guild_id = None
    if request.query.get("guild_id"):
        try:
            guild_id = int(request.query["guild_id"])
        except ValueError:
            return web.json_response({"error": "invalid_guild_id"}, status=400)
    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        actions = await AdminRepository(session).list_actions(limit=limit, guild_id=guild_id)
    return web.json_response({"items": [_serialize_admin_action(entry) for entry in actions]})


async def get_admin_announcements(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")
    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        entries = await AdminRepository(session).list_announcements(limit=25)
    return web.json_response({"items": [_serialize_announcement(entry) for entry in entries]})


async def get_admin_errors(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")
    include_resolved = request.query.get("include_resolved", "false").lower() == "true"
    limit = _parse_positive_int(request.query.get("limit"), 100, minimum=1, maximum=250)
    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        entries = await AdminRepository(session).list_errors(limit=limit, include_resolved=include_resolved)
    return web.json_response({
        "items": [_serialize_system_error(entry, request.app["bot"]) for entry in entries],
    })


async def resolve_admin_error(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")
    error_id = int(request.match_info["error_id"])
    actor_user_id = _session_user_id(request) or 0
    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        repo = AdminRepository(session)
        entry = await repo.resolve_error(error_id, actor_user_id=actor_user_id)
        if entry is None:
            return web.json_response({"error": "error_not_found"}, status=404)
        await repo.add_action(
            action_type="system_error_resolved",
            actor_user_id=actor_user_id,
            guild_id=entry.guild_id,
            summary=f"Systemfehler #{entry.id} als erledigt markiert",
            details={"source": entry.source},
        )
    return web.json_response({"resolved": True, "id": error_id})


async def get_admin_activity(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")
    limit = _parse_positive_int(request.query.get("limit"), 100, minimum=1, maximum=250)
    guild_id = None
    if request.query.get("guild_id"):
        try:
            guild_id = int(request.query["guild_id"])
        except ValueError:
            return web.json_response({"error": "invalid_guild_id"}, status=400)
    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        entries = await AdminRepository(session).list_activity(limit=limit, guild_id=guild_id)
    return web.json_response({
        "items": [_serialize_guild_activity(entry, request.app["bot"]) for entry in entries],
    })


async def get_admin_server_history(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")

    requested_days = request.query.get("days")
    now = datetime.now(timezone.utc)
    start = None
    if requested_days != "all":
        days = _parse_positive_int(requested_days, 30, minimum=7, maximum=90)
        start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)

    async with request.app["database"].session() as session:
        events = await AdminRepository(session).list_membership_events(since=start, until=now)

    bot = request.app["bot"]
    return web.json_response({
        "server_count": len(bot.guilds) if bot is not None and bot.is_ready() else None,
        **summarize_server_history(events, start=start.date() if start else None, today=now.date()),
    }, headers={"Cache-Control": "no-store"})


def _announcement_channel(guild: discord.Guild, settings) -> discord.TextChannel | None:
    candidates: list[discord.TextChannel] = []
    configured = guild.get_channel(settings.info_channel_id) if settings and settings.info_channel_id else None
    if isinstance(configured, discord.TextChannel):
        candidates.append(configured)
    if guild.system_channel is not None and guild.system_channel not in candidates:
        candidates.append(guild.system_channel)
    candidates.extend(channel for channel in guild.text_channels if channel not in candidates)
    bot_member = guild.me
    if bot_member is None:
        return None
    for channel in candidates:
        permissions = channel.permissions_for(bot_member)
        if permissions.view_channel and permissions.send_messages and permissions.embed_links:
            return channel
    return None


async def create_admin_announcement(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")
    bot = request.app["bot"]
    if bot is None:
        return web.json_response({"error": "bot_unavailable"}, status=503)
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid_json"}, status=400)

    title = str(payload.get("title") or "").strip()
    message = str(payload.get("message") or "").strip()
    target_scope = str(payload.get("target_scope") or "all").strip().lower()
    if not title or len(title) > 255:
        return web.json_response({"error": "invalid_title"}, status=400)
    if not message or len(message) > 4000:
        return web.json_response({"error": "invalid_message"}, status=400)
    if target_scope not in {"all", "guild"}:
        return web.json_response({"error": "invalid_target_scope"}, status=400)
    guild_id = None
    if target_scope == "guild":
        try:
            guild_id = int(payload.get("guild_id"))
        except (TypeError, ValueError):
            return web.json_response({"error": "invalid_guild_id"}, status=400)
        if bot.get_guild(guild_id) is None:
            return web.json_response({"error": "guild_not_found"}, status=404)

    actor_user_id = _session_user_id(request) or 0
    database: DatabaseSessionManager = request.app["database"]
    async with database.session() as session:
        if guild_id is not None:
            await GuildRepository(session).ensure_guild(guild_id, bot.settings.default_language)
        admin_repo = AdminRepository(session)
        announcement = await admin_repo.create_announcement(
            title=title,
            message=message,
            target_scope=target_scope,
            guild_id=guild_id,
            actor_user_id=actor_user_id,
        )

    targets = [bot.get_guild(guild_id)] if guild_id else list(bot.guilds)
    sent_count = 0
    failed_count = 0
    embed = discord.Embed(title=title, description=message, color=discord.Color.blue(), timestamp=datetime.now(timezone.utc))
    embed.set_footer(text="Rysio Ankuendigung")
    for guild in targets:
        if guild is None:
            failed_count += 1
            continue
        async with database.session() as session:
            settings = await GuildRepository(session).get_settings(guild.id)
        channel = _announcement_channel(guild, settings)
        if channel is None:
            failed_count += 1
            continue
        try:
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
            sent_count += 1
        except discord.HTTPException:
            failed_count += 1

    async with database.session() as session:
        admin_repo = AdminRepository(session)
        stored = await session.get(AdminAnnouncement, announcement.id)
        if stored is not None:
            await admin_repo.complete_announcement(stored, sent_count=sent_count, failed_count=failed_count)
        await admin_repo.add_action(
            action_type="announcement_sent",
            actor_user_id=actor_user_id,
            guild_id=guild_id,
            summary=f"Ankuendigung '{title}' gesendet: {sent_count} erfolgreich, {failed_count} fehlgeschlagen",
            details={"target_scope": target_scope, "sent_count": sent_count, "failed_count": failed_count},
        )
    return web.json_response({"created": True, "sent_count": sent_count, "failed_count": failed_count})


def _read_memory_status() -> dict[str, int | float | None]:
    values: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            key, raw_value = line.split(":", 1)
            values[key] = int(raw_value.strip().split()[0]) * 1024
    except (OSError, ValueError):
        return {"total_bytes": None, "used_bytes": None, "percent": None}
    total = values.get("MemTotal", 0)
    available = values.get("MemAvailable", 0)
    used = max(0, total - available)
    return {
        "total_bytes": total or None,
        "used_bytes": used if total else None,
        "percent": round(used / total * 100, 1) if total else None,
    }


def _read_process_memory_bytes() -> int | None:
    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def _read_cpu_ticks() -> tuple[int, int] | None:
    try:
        values = [int(value) for value in Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0].split()[1:]]
    except (OSError, ValueError, IndexError):
        return None
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    return sum(values), idle


async def _cpu_percent() -> float | None:
    first = _read_cpu_ticks()
    if first is None:
        return None
    await asyncio.sleep(0.12)
    second = _read_cpu_ticks()
    if second is None:
        return None
    total_delta = second[0] - first[0]
    idle_delta = second[1] - first[1]
    return round(max(0.0, min(100.0, (total_delta - idle_delta) / total_delta * 100)), 1) if total_delta else 0.0


async def get_admin_system_status(request: web.Request) -> web.Response:
    if not _session_is_owner(request):
        return _forbidden("owner_required")

    bot = request.app["bot"]
    database: DatabaseSessionManager = request.app["database"]
    database_ok = False
    database_latency_ms = None
    database_error = None
    database_size_bytes = None
    started = time.perf_counter()
    try:
        async with database.session() as session:
            await session.execute(text("SELECT 1"))
            if database._engine.dialect.name == "postgresql":
                database_size_bytes = int((await session.execute(text("SELECT pg_database_size(current_database())"))).scalar_one())
        database_ok = True
        database_latency_ms = round((time.perf_counter() - started) * 1000, 1)
    except Exception as exc:  # pragma: no cover - depends on external database state
        database_error = type(exc).__name__

    bot_ready = bool(bot is not None and bot.is_ready())
    disk = shutil.disk_usage(Path.cwd().anchor or "/")
    memory = _read_memory_status()
    cpu_percent = await _cpu_percent()
    try:
        load_average = [round(value, 2) for value in os.getloadavg()]
    except (AttributeError, OSError):
        load_average = None
    return web.json_response(
        {
            "api": {
                "ok": True,
                "uptime_seconds": round(time.monotonic() - request.app["started_monotonic"]),
            },
            "database": {
                "ok": database_ok,
                "latency_ms": database_latency_ms,
                "error": database_error,
                "size_bytes": database_size_bytes,
            },
            "discord": {
                "ok": bot_ready,
                "latency_ms": round(bot.latency * 1000, 1) if bot_ready else None,
                "guild_count": len(bot.guilds) if bot is not None else 0,
                "user": str(bot.user) if bot is not None and bot.user is not None else None,
            },
            "system": {
                "hostname": platform.node(),
                "platform": platform.platform(),
                "python_version": platform.python_version(),
                "cpu_count": os.cpu_count(),
                "cpu_percent": cpu_percent,
                "load_average": load_average,
                "memory": memory,
                "process_memory_bytes": _read_process_memory_bytes(),
                "disk": {
                    "total_bytes": disk.total,
                    "used_bytes": disk.used,
                    "free_bytes": disk.free,
                    "percent": round(disk.used / disk.total * 100, 1) if disk.total else None,
                },
            },
        }
    )


@web.middleware
async def error_capture_middleware(request: web.Request, handler):
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except Exception as exc:
        error_traceback = traceback.format_exc()
        guild_match = re.search(r"/api/(?:admin/)?guilds/(\d+)", request.path)
        guild_id = int(guild_match.group(1)) if guild_match else None
        bot = request.app.get("bot")
        if bot is not None:
            await bot.record_system_error(
                source=f"web.api.{request.method.lower()}",
                message=f"{type(exc).__name__}: {exc}",
                traceback_text=error_traceback,
                guild_id=guild_id,
            )
        return web.json_response({"error": "internal_server_error"}, status=500)


@web.middleware
async def cors_middleware(request: web.Request, handler):
    if request.method == "OPTIONS":
        response = web.Response(status=204)
    else:
        response = await handler(request)

    if request.path in {"/api/communities", "/api/health"}:
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
        return response

    allowed_origin = _normalize_origin(request.app["allowed_origin"])
    origin = _normalize_origin(request.headers.get("Origin"))
    if allowed_origin and origin == allowed_origin:
        response.headers["Access-Control-Allow-Origin"] = request.headers.get("Origin", allowed_origin).rstrip("/")
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, X-Rysio-Panel-Token"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
    return response


def create_web_app(database: DatabaseSessionManager, api_token: str, allowed_origin: str = "", *, bot=None) -> web.Application:
    app = web.Application(
        middlewares=[cors_middleware, error_capture_middleware, auth_middleware, feature_control_middleware],
        client_max_size=8 * 1024**2,
    )
    app["database"] = database
    app["bot"] = bot
    app["api_token"] = api_token
    app["allowed_origin"] = allowed_origin
    app["started_monotonic"] = time.monotonic()
    app["oauth_states"] = {}
    app["panel_sessions"] = {}
    app["founder_oauth_states"] = {}
    app["tiktok_oauth_flows"] = {}
    app["founder_sessions"] = {}
    app["founder_review_lock"] = asyncio.Lock()
    app["game_patch_settings_lock"] = asyncio.Lock()
    app["game_patch_preview"] = LatestPatchPreview()
    app["notification_service"] = NotificationService()
    app["stats_service"] = StatsService()
    app["oauth_settings"] = create_oauth_settings(
        client_id=getattr(bot.settings, "discord_client_id", "") if bot is not None else "",
        client_secret=getattr(bot.settings, "discord_client_secret", "") if bot is not None else "",
        redirect_uri=getattr(bot.settings, "discord_redirect_uri", "") if bot is not None else "",
        panel_public_url=getattr(bot.settings, "panel_public_url", "") if bot is not None else "",
    )
    app.router.add_get("/", logs_viewer)
    app.router.add_get("/logs", logs_viewer)
    app.router.add_get("/api/health", health)
    app.router.add_get("/api/oauth/discord/login", discord_login)
    app.router.add_get("/api/oauth/discord/callback", discord_callback)
    app.router.add_get(LOGIN_PATH, founder_login)
    app.router.add_get(APPLY_PATH, founder_selection)
    app.router.add_post(APPLY_PATH, founder_submit)
    app.router.add_get("/api/communities", public_communities)
    app.router.add_get(TIKTOK_START, tiktok_start)
    app.router.add_get(TIKTOK_CALLBACK, tiktok_callback)
    app.router.add_get("/api/panel/session", get_panel_session)
    app.router.add_get("/api/admin/founders", admin_founders)
    app.router.add_put("/api/admin/communities/{guild_id:\\d+}", admin_list_community)
    app.router.add_patch("/api/admin/founders/{guild_id:\\d+}", admin_review_founder)
    app.router.add_put("/api/admin/founders/{guild_id:\\d+}/badge", admin_set_founder_badge)
    app.router.add_get("/api/admin/guilds", get_admin_guilds)
    app.router.add_get("/api/admin/maintenance", get_admin_maintenance)
    app.router.add_put("/api/admin/maintenance", update_admin_maintenance)
    app.router.add_get("/api/admin/system-status", get_admin_system_status)
    app.router.add_get("/api/admin/errors", get_admin_errors)
    app.router.add_patch("/api/admin/errors/{error_id:\\d+}/resolve", resolve_admin_error)
    app.router.add_get("/api/admin/activity", get_admin_activity)
    app.router.add_get("/api/admin/server-history", get_admin_server_history)
    app.router.add_get("/api/admin/actions", get_admin_actions)
    app.router.add_get("/api/admin/announcements", get_admin_announcements)
    app.router.add_post("/api/admin/announcements", create_admin_announcement)
    app.router.add_get("/api/admin/guilds/{guild_id:\\d+}/history", get_admin_guild_history)
    app.router.add_put("/api/admin/guilds/{guild_id:\\d+}/premium", update_admin_guild_premium)
    app.router.add_put("/api/admin/guilds/{guild_id:\\d+}/restriction", update_admin_guild_restriction)
    app.router.add_put(
        "/api/admin/guilds/{guild_id:\\d+}/features/{feature_key}",
        update_admin_guild_feature,
    )
    app.router.add_get("/api/guilds/{guild_id:\\d+}/logs", get_guild_logs)
    app.router.add_get("/api/guilds/{guild_id:\\d+}/overview", get_guild_overview)
    app.router.add_put("/api/guilds/{guild_id:\\d+}/branding", save_guild_branding)
    app.router.add_delete("/api/guilds/{guild_id:\\d+}/branding", delete_guild_branding)
    app.router.add_get("/api/guilds/{guild_id:\\d+}/stats", get_guild_stats)
    app.router.add_get("/api/guilds/{guild_id:\\d+}/stats/analytics", get_guild_statistics)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/stats", create_guild_stat)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/stats/refresh", refresh_guild_stats)
    app.router.add_delete("/api/guilds/{guild_id:\\d+}/stats/{channel_id:\\d+}", delete_guild_stat)
    app.router.add_get("/api/guilds/{guild_id:\\d+}/welcome", get_guild_welcome)
    app.router.add_put("/api/guilds/{guild_id:\\d+}/welcome", save_welcome_settings)
    app.router.add_delete("/api/guilds/{guild_id:\\d+}/welcome", delete_welcome_settings)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/welcome/preview", preview_welcome_settings)
    app.router.add_get("/api/guilds/{guild_id:\\d+}/join-to-create", get_guild_join_to_create)
    app.router.add_put("/api/guilds/{guild_id:\\d+}/join-to-create", save_join_to_create_settings)
    app.router.add_delete("/api/guilds/{guild_id:\\d+}/join-to-create", delete_join_to_create_settings)
    app.router.add_get("/api/guilds/{guild_id:\\d+}/translation", guild_translation_settings)
    app.router.add_put("/api/guilds/{guild_id:\\d+}/translation", guild_translation_settings)
    app.router.add_get("/api/guilds/{guild_id:\\d+}/patch-updates", guild_game_patch_settings)
    app.router.add_put("/api/guilds/{guild_id:\\d+}/patch-updates", guild_game_patch_settings)
    app.router.add_get("/api/guilds/{guild_id:\\d+}/scheduled-messages", guild_scheduled_messages)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/scheduled-messages", guild_scheduled_messages)
    app.router.add_put("/api/guilds/{guild_id:\\d+}/scheduled-messages/{message_id:\\d+}", guild_scheduled_messages)
    app.router.add_delete("/api/guilds/{guild_id:\\d+}/scheduled-messages/{message_id:\\d+}", guild_scheduled_messages)
    app.router.add_get("/api/guilds/{guild_id:\\d+}/patch-updates/preview", guild_game_patch_preview)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/patch-updates/test", guild_game_patch_test)
    app.router.add_get("/api/guilds/{guild_id:\\d+}/verification", get_guild_verification)
    app.router.add_put("/api/guilds/{guild_id:\\d+}/verification", save_verification_settings)
    app.router.add_delete("/api/guilds/{guild_id:\\d+}/verification", delete_verification_settings)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/notifications", create_notification_subscription)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/notifications/tiktok/connect", start_tiktok_connection)
    app.router.add_patch("/api/guilds/{guild_id:\\d+}/notifications/{subscription_id:\\d+}", update_notification_subscription)
    app.router.add_delete("/api/guilds/{guild_id:\\d+}/notifications/{subscription_id:\\d+}", delete_notification_subscription)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/notifications/check", check_guild_notifications)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/tickets/panels", create_ticket_panel)
    app.router.add_patch("/api/guilds/{guild_id:\\d+}/tickets/panels/{panel_id:\\d+}", update_ticket_panel)
    app.router.add_delete("/api/guilds/{guild_id:\\d+}/tickets/panels/{panel_id:\\d+}", delete_ticket_panel)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/tickets/{ticket_id:\\d+}/note", add_ticket_note)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/tickets/{ticket_id:\\d+}/claim", claim_ticket_from_panel)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/tickets/{ticket_id:\\d+}/waiting-user", set_ticket_waiting_user_from_panel)
    app.router.add_post("/api/guilds/{guild_id:\\d+}/tickets/{ticket_id:\\d+}/close", close_ticket_from_panel)
    app.router.add_get("/api/guilds/{guild_id:\\d+}/tickets/{ticket_id:\\d+}/transcript", get_ticket_transcript)
    app.router.add_delete("/api/guilds/{guild_id:\\d+}/tickets/{ticket_id:\\d+}/transcript", delete_ticket_transcript)
    async def _close_notification_service(application: web.Application) -> None:
        await application["notification_service"].close()

    app.on_cleanup.append(_close_notification_service)
    return app
