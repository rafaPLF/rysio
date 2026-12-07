from __future__ import annotations

import secrets
from urllib.parse import urlencode, urlsplit, urlunsplit

import aiohttp
from aiohttp import web

from bot.modules.notifications.social import (
    TIKTOK_CALLBACK,
    TIKTOK_SCOPES,
    SocialSourceError,
    connect_tiktok,
    tiktok_configured,
)
from bot.web.oauth import STATE_TTL_SECONDS, create_session, get_manageable_guild_ids, get_session

TIKTOK_START = "/api/notifications/tiktok/start"
COOKIE = "__Secure-rysio-tiktok-state"
FLOWS = "tiktok_oauth_flows"


def _redirect(location: str) -> web.HTTPSeeOther:
    return web.HTTPSeeOther(location, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def new_tiktok_connection(request: web.Request, guild_id: int) -> web.Response:
    bot = request.app["bot"]
    token = request.headers.get("X-Rysio-Panel-Token", "").strip()
    if get_session(request.app, token) is None:
        return web.json_response({"error": "discord_login_required"}, status=403)
    if not tiktok_configured(bot.settings) or not request.app["oauth_settings"].panel_public_url:
        return web.json_response({"error": "tiktok_not_configured"}, status=503)
    ticket = create_session(request.app, {"guild_id": guild_id, "panel_token": token, "step": "start"}, key=FLOWS, ttl=90)
    base = urlsplit(bot.settings.tiktok_redirect_uri)
    url = urlunsplit((base.scheme, base.netloc, TIKTOK_START, urlencode({"ticket": ticket}), ""))
    return web.json_response({"url": url}, headers={"Cache-Control": "no-store"})


def _take_flow(request: web.Request, token: str, step: str) -> dict | None:
    flow = get_session(request.app, token, key=FLOWS)
    if flow is None or flow["step"] != step:
        return None
    return request.app[FLOWS].pop(token, None)


async def tiktok_start(request: web.Request) -> web.Response:
    flow = _take_flow(request, request.query.get("ticket", ""), "start")
    if flow is None or get_session(request.app, flow["panel_token"]) is None:
        return web.Response(text="TikTok connection expired. Open it again from the Rysio Console.", status=400)
    settings = request.app["bot"].settings
    state = create_session(request.app, {**flow, "step": "callback"}, key=FLOWS, ttl=STATE_TTL_SECONDS)
    response = _redirect("https://www.tiktok.com/v2/auth/authorize/?" + urlencode({
        "client_key": settings.tiktok_client_key, "response_type": "code", "scope": TIKTOK_SCOPES,
        "redirect_uri": settings.tiktok_redirect_uri, "state": state, "disable_auto_auth": "1",
    }))
    response.set_cookie(COOKIE, state, max_age=STATE_TTL_SECONDS, path=TIKTOK_CALLBACK, secure=True, httponly=True, samesite="Lax")
    return response


async def finish_tiktok_connection(request: web.Request, can_manage) -> web.Response:
    state = request.query.get("state", "")
    cookie = request.cookies.get(COOKIE, "")
    if not state or not state.isascii() or not cookie.isascii() or not secrets.compare_digest(state, cookie):
        return web.Response(text="Invalid TikTok connection. Open it again from the Rysio Console.", status=400)
    flow = _take_flow(request, state, "callback")
    if flow is None:
        return web.Response(text="TikTok connection expired. Open it again from the Rysio Console.", status=400)

    bot = request.app["bot"]
    guild_id = flow["guild_id"]
    panel_session = get_session(request.app, flow["panel_token"])
    guild = bot.get_guild(guild_id) if bot is not None else None
    request["panel_session"] = panel_session
    code = request.query.get("code")
    if (
        panel_session is None or guild is None or guild_id not in get_manageable_guild_ids(panel_session)
        or bot.maintenance_active or bot.is_guild_blocked(guild_id) or not bot.is_feature_enabled(guild_id, "notifications")
        or not await can_manage(request, guild)
    ):
        outcome = "guild_manage_required"
    elif not code or request.query.get("error"):
        outcome = "tiktok_cancelled"
    else:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as client:
                await connect_tiktok(client, bot, guild_id, code)
            outcome = "connected"
        except SocialSourceError as exc:
            outcome = str(exc)
    panel = request.app["oauth_settings"].panel_public_url
    response = _redirect(f"{panel}/?" + urlencode({"tiktok_notification": outcome, "tiktok_guild": guild_id}))
    response.del_cookie(COOKIE, path=TIKTOK_CALLBACK)
    return response
