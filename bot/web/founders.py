from __future__ import annotations

import json
import re
import secrets
from html import escape
from typing import Any

from aiohttp import ClientError, web
from discord.utils import snowflake_time

from bot.database.models.founder import FeaturedCommunity, FounderApplication
from bot.database.repositories.founder_repo import FounderRepository
from bot.utils.access import has_owner_access
from bot.web.oauth import (
    STATE_TTL_SECONDS,
    build_login_url,
    create_session,
    create_state,
    exchange_code_for_session_payload,
    get_session,
    pop_state,
)

PUBLIC_SITE = "https://rysio.app"
LOGIN_PATH = "/api/founders/login"
APPLY_PATH = "/api/founders/apply"
CALLBACK_PATH = "/api/oauth/discord/callback"
STATE_COOKIE = "rysio_founder_state"
SESSION_COOKIE = "rysio_founder_session"
SESSION_TTL = 600
FEATURED_COMMUNITY_GUILDS = (729297404406530089,)
FOUNDER_LIMIT = 50


def _page(title: str, content: str, *, status: int = 200) -> web.Response:
    return web.Response(
        text=f"""<!doctype html>
<html lang="de">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} | Rysio Founders Program</title>
<link rel="stylesheet" href="{PUBLIC_SITE}/homepage.css">
<link rel="stylesheet" href="{PUBLIC_SITE}/community-pages.css">
<style>
  .founder-choice {{ width: min(94%, 610px); margin: clamp(32px, 8vh, 105px) auto; }}
  .founder-choice h1 {{ font-size: clamp(28px, 5vw, 46px); margin-bottom: 14px; }}
  .founder-choice .input-panel {{ margin: 20px 0; }}
  .founder-choice select {{ min-height: 44px; padding: 8px; border: 1px solid #52514c; border-radius: 5px;
    background: #111418; color: #f3f1ec; font: inherit; }}
  .founder-choice .back {{ display: inline-block; margin-top: 20px; text-decoration: underline; }}
</style></head>
<body class="founders-page"><main class="founder-choice">
<p class="eyebrow">Rysio Founders Program</p><h1>{escape(title)}</h1>
{content}
<a class="back" href="{PUBLIC_SITE}/founders.html">Zurück zum Founder Program</a>
</main></body></html>""",
        status=status,
        content_type="text/html",
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'unsafe-inline' https://rysio.app; "
                "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
            ),
        },
    )


def _login_retry(message: str, *, status: int = 401) -> web.Response:
    return _page(
        "Mit Discord anmelden",
        f'<p>{escape(message)}</p><a class="action" href="{LOGIN_PATH}">Mit Discord anmelden</a>',
        status=status,
    )


def _secure_cookie(request: web.Request) -> bool:
    return request.app["oauth_settings"].redirect_uri.startswith("https://")


def _matches(expected: str, received: str) -> bool:
    return secrets.compare_digest(expected.encode(), received.encode())


def _applications_open(request: web.Request) -> bool:
    bot = request.app["bot"]
    return bool(bot and getattr(bot.settings, "founder_applications_enabled", False))


def _applications_paused() -> web.Response:
    return _page("Founder-Anmeldungen pausiert", "<p>Die Anmeldung öffnet zu einem späteren Zeitpunkt.</p>", status=503)


async def founder_login(request: web.Request) -> web.Response:
    if not _applications_open(request):
        return _applications_paused()
    settings = request.app["oauth_settings"]
    if not settings.enabled or request.app["bot"] is None:
        return _page("Anmeldung derzeit nicht verfügbar", "<p>Versuche es später erneut.</p>", status=503)
    state = create_state(request.app, key="founder_oauth_states")
    response = web.HTTPFound(build_login_url(settings, state), headers={"Cache-Control": "no-store"})
    response.set_cookie(
        STATE_COOKIE, state, max_age=STATE_TTL_SECONDS, path=CALLBACK_PATH,
        secure=_secure_cookie(request), httponly=True, samesite="Lax",
    )
    raise response


async def founder_callback(request: web.Request) -> web.Response:
    if not _applications_open(request):
        return _applications_paused()
    state = request.query.get("state", "")
    cookie = request.cookies.get(STATE_COOKIE, "")
    if not state or not _matches(state, cookie) or not pop_state(request.app, state, key="founder_oauth_states"):
        return _login_retry("Die Anmeldung ist abgelaufen. Bitte starte sie erneut.")
    code = request.query.get("code", "")
    if request.query.get("error") or not code:
        return _login_retry("Discord hat die Anmeldung nicht abgeschlossen.")

    try:
        payload = await exchange_code_for_session_payload(
            settings=request.app["oauth_settings"], bot=request.app["bot"], code=code,
        )
    except (ClientError, RuntimeError, TimeoutError):
        return _login_retry("Discord konnte die Anmeldung gerade nicht abschließen.")

    user_id = str(payload["user"].get("id", ""))
    if not user_id.isdecimal():
        return _login_retry("Discord hat keinen gültigen Account zurückgegeben.")
    token = create_session(
        request.app,
        {"applicant_id": int(user_id), "guilds": payload["guilds"], "csrf": secrets.token_urlsafe(24)},
        key="founder_sessions",
        ttl=SESSION_TTL,
    )
    response = web.HTTPSeeOther(APPLY_PATH, headers={"Cache-Control": "no-store"})
    response.del_cookie(STATE_COOKIE, path=CALLBACK_PATH)
    response.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_TTL, path=APPLY_PATH,
        secure=_secure_cookie(request), httponly=True, samesite="Lax",
    )
    raise response


def _founder_session(request: web.Request) -> dict[str, Any] | None:
    return get_session(request.app, request.cookies.get(SESSION_COOKIE), key="founder_sessions")


async def founder_selection(request: web.Request) -> web.Response:
    if not _applications_open(request):
        return _applications_paused()
    session = _founder_session(request)
    if session is None:
        return _login_retry("Bitte melde dich erneut an, um einen Server auszuwählen.")
    guilds = sorted(session["guilds"], key=lambda guild: str(guild["name"]).casefold())
    if not guilds:
        return _page("Kein verwaltbarer Server", "<p>Mit diesem Discord-Konto kannst du derzeit keinen Server anmelden.</p>")

    options = "".join(
        f'<option value="{escape(str(guild["id"]))}">{escape(str(guild["name"]))}</option>' for guild in guilds
    )
    return _page("Server auswählen", f"""
<p>Wähle die Community aus, mit der du dich bewerben möchtest.</p>
<form class="input-panel" action="{APPLY_PATH}" method="post">
  <input type="hidden" name="csrf" value="{escape(session["csrf"])}">
  <label for="guild-id">Discord-Server</label>
  <select id="guild-id" name="guild_id" required><option value="" selected disabled>Server auswählen</option>{options}</select>
  <p>Mit dem Absenden gibst du Servername, Icon, Gründungsdatum und verfügbare Mitgliederzahl für beide öffentlichen Listen frei.
  Auf beiden Seiten erscheint dein Server bis zur Prüfung als Pending.</p>
  <button class="action" type="submit">Anfrage senden</button>
</form>""")


async def founder_submit(request: web.Request) -> web.Response:
    if not _applications_open(request):
        return _applications_paused()
    session = _founder_session(request)
    if session is None:
        return _login_retry("Deine Discord-Anmeldung ist abgelaufen. Bitte melde dich erneut an.")
    data = await request.post()
    if not _matches(session["csrf"], str(data.get("csrf", ""))):
        return _page("Anfrage nicht bestätigt", f'<p><a href="{APPLY_PATH}">Server erneut auswählen</a></p>', status=403)
    guild_id = data.get("guild_id", "")
    guild = next((entry for entry in session["guilds"] if str(entry["id"]) == guild_id), None)
    if guild is None:
        return _page("Server nicht verfügbar", f'<p><a href="{APPLY_PATH}">Anderen Server auswählen</a></p>', status=403)
    icon = guild.get("icon")
    if not isinstance(icon, str) or not re.fullmatch(r"(?:a_)?[a-f0-9]{32}", icon):
        icon = None

    async with request.app["database"].session() as db:
        entry = await FounderRepository(db).submit(
            guild_id=int(guild_id), guild_name=str(guild["name"])[:100],
            guild_icon=icon, applicant_id=session["applicant_id"],
        )
    if entry.status == "declined":
        return _page("Bewerbung bereits entschieden", "<p>Die Bewerbung für diesen Server wurde abgelehnt.</p>")
    raise web.HTTPSeeOther(
        f"{PUBLIC_SITE}/founders.html?anfrage={entry.guild_id}#bewerbungen",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


def _public_entry(entry: FounderApplication) -> dict[str, Any]:
    return {
        "guild_id": str(entry.guild_id),
        "guild_name": entry.guild_name,
        "guild_icon": entry.guild_icon,
        "status": entry.status,
        "founder": entry.status == "accepted" and entry.founder_enabled,
    }


def _guild_entry(guild_id: int, guild) -> dict[str, Any]:
    return {"guild_id": str(guild_id), "guild_name": guild.name, "guild_icon": guild.icon.key if guild.icon else None}


def _community_entries(bot, applications: list[FounderApplication], featured_ids: tuple[int, ...]) -> list[dict[str, Any]]:
    entries = {}
    if bot is not None:
        for guild_id in dict.fromkeys((*FEATURED_COMMUNITY_GUILDS, *featured_ids)):
            guild = bot.get_guild(guild_id)
            if guild is not None:
                entries[guild_id] = {**_guild_entry(guild_id, guild), "status": "featured", "founder": False}
    for entry in applications:
        if entry.status in ("pending", "accepted"):
            entries[entry.guild_id] = _public_entry(entry)
    return list(entries.values())


async def public_communities(request: web.Request) -> web.Response:
    bot = request.app["bot"]
    invites = getattr(bot.settings, "community_invites", {}) if bot is not None else {}
    async with request.app["database"].session() as db:
        repo = FounderRepository(db)
        applications = await repo.list_applications(public=True)
        featured_ids = await repo.list_featured_communities()
    items = _community_entries(bot, applications, featured_ids)
    for item in items:
        guild_id = int(item["guild_id"])
        guild = bot.get_guild(guild_id) if bot is not None else None
        if guild is not None:
            item["guild_name"] = guild.name
            item["guild_icon"] = guild.icon.key if guild.icon else None
        item["bot_in_guild"] = guild is not None
        item["member_count"] = getattr(guild, "member_count", None)
        item["guild_created_at"] = snowflake_time(guild_id).date().isoformat()
        item["invite_url"] = invites.get(guild_id)
    settings = request.app["oauth_settings"]
    return web.json_response({
        "items": items,
        "applications_open": _applications_open(request) and settings.enabled,
        "discord_client_id": settings.client_id,
    }, headers={"Cache-Control": "no-store"})


def _owner_id(request: web.Request) -> int | None:
    panel_session = request.get("panel_session")
    if not panel_session:
        return None
    user_id = int(panel_session["user"]["id"])
    return user_id if has_owner_access(user_id) else None


def _admin_entry(entry: FounderApplication) -> dict[str, Any]:
    return {
        **_public_entry(entry),
        "applicant_id": str(entry.applicant_id),
        "created_at": entry.created_at.isoformat(),
        "reviewed_at": entry.reviewed_at.isoformat() if entry.reviewed_at else None,
    }


async def admin_founders(request: web.Request) -> web.Response:
    if _owner_id(request) is None:
        return web.json_response({"error": "owner_required"}, status=403)
    bot = request.app["bot"]
    async with request.app["database"].session() as db:
        repo = FounderRepository(db)
        applications = await repo.list_applications()
        featured_ids = await repo.list_featured_communities()
    communities = _community_entries(bot, applications, featured_ids)
    listed = {item["guild_id"] for item in communities}
    available = [
        _guild_entry(guild.id, guild) for guild in getattr(bot, "guilds", ())
        if not guild.unavailable and str(guild.id) not in listed
    ]
    return web.json_response({
        "items": [_admin_entry(entry) for entry in applications],
        "communities": communities,
        "available_communities": sorted(available, key=lambda guild: guild["guild_name"].casefold()),
        "limit": FOUNDER_LIMIT,
    }, headers={"Cache-Control": "no-store"})


async def admin_list_community(request: web.Request) -> web.Response:
    if _owner_id(request) is None:
        return web.json_response({"error": "owner_required"}, status=403)
    raw_id = request.match_info["guild_id"]
    guild_id = int(raw_id) if len(raw_id) <= 19 else 0
    bot = request.app["bot"]
    guild = bot.get_guild(guild_id) if bot is not None and 0 < guild_id < 2**63 else None
    if guild is None or guild.unavailable:
        return web.json_response({"error": "community_not_found"}, status=404)
    async with request.app["founder_review_lock"], request.app["database"].session() as db:
        repo = FounderRepository(db)
        await repo.lock_reviews()
        application = await db.get(FounderApplication, guild_id)
        if application is not None and application.status == "pending":
            return web.json_response({"error": "founder_review_required"}, status=409)
        if (guild_id not in FEATURED_COMMUNITY_GUILDS
                and (application is None or application.status != "accepted")
                and await db.get(FeaturedCommunity, guild_id) is None):
            db.add(FeaturedCommunity(guild_id=guild_id))
    return web.json_response({"listed": True})


async def admin_review_founder(request: web.Request) -> web.Response:
    owner_id = _owner_id(request)
    if owner_id is None:
        return web.json_response({"error": "owner_required"}, status=403)
    try:
        payload = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return web.json_response({"error": "invalid_json"}, status=400)
    decision = payload.get("status") if isinstance(payload, dict) else None
    if decision not in ("accepted", "declined"):
        return web.json_response({"error": "invalid_decision"}, status=400)

    guild_id = int(request.match_info["guild_id"])
    if not 0 < guild_id < 2**63:
        return web.json_response({"error": "founder_not_found"}, status=404)
    async with request.app["founder_review_lock"], request.app["database"].session() as db:
        repo = FounderRepository(db)
        await repo.lock_reviews()
        entry = await db.get(FounderApplication, guild_id)
        if entry is None:
            return web.json_response({"error": "founder_not_found"}, status=404)
        if entry.status != "pending":
            if entry.status != decision:
                return web.json_response({"error": "founder_already_reviewed"}, status=409)
        else:
            if decision == "accepted" and await repo.count_founders() >= FOUNDER_LIMIT:
                return web.json_response({"error": "founder_limit_reached"}, status=409)
            entry = await repo.review(guild_id, decision=decision, owner_id=owner_id)
    return web.json_response({"item": _admin_entry(entry)})


async def admin_set_founder_badge(request: web.Request) -> web.Response:
    owner_id = _owner_id(request)
    if owner_id is None:
        return web.json_response({"error": "owner_required"}, status=403)
    try:
        payload = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return web.json_response({"error": "invalid_json"}, status=400)
    enabled = payload.get("founder") if isinstance(payload, dict) else None
    if not isinstance(enabled, bool):
        return web.json_response({"error": "invalid_founder_value"}, status=400)
    guild_id = int(request.match_info["guild_id"])
    if not 0 < guild_id < 2**63:
        return web.json_response({"error": "community_not_found"}, status=404)

    bot = request.app["bot"]
    async with request.app["founder_review_lock"], request.app["database"].session() as db:
        repo = FounderRepository(db)
        await repo.lock_reviews()
        manually_listed = guild_id in FEATURED_COMMUNITY_GUILDS or await db.get(FeaturedCommunity, guild_id) is not None
        featured = bot.get_guild(guild_id) if bot is not None and manually_listed else None
        entry = await db.get(FounderApplication, guild_id)
        if entry is not None and entry.status == "pending":
            return web.json_response({"error": "founder_review_required"}, status=409)
        if featured is None and (entry is None or entry.status != "accepted"):
            return web.json_response({"error": "community_not_found"}, status=404)
        is_founder = entry is not None and entry.status == "accepted" and entry.founder_enabled
        if enabled and not is_founder and await repo.count_founders() >= FOUNDER_LIMIT:
            return web.json_response({"error": "founder_limit_reached"}, status=409)
        if entry is None and enabled:
            await repo.add_featured_founder(
                guild_id=guild_id, name=featured.name, icon=featured.icon.key if featured.icon else None, owner_id=owner_id,
            )
        elif entry is not None:
            if entry.status != "accepted" and enabled:
                entry.status = "accepted"
            entry.founder_enabled = enabled
    return web.json_response({"founder": enabled})
