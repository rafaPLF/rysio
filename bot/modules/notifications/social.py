from __future__ import annotations

import json
import re
import time
from datetime import datetime
from urllib.parse import urlsplit

import aiohttp
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from bot.database.models.tiktok_account import TikTokAccount, TikTokGuildLink
from bot.modules.notifications.content import NotificationContent

TIKTOK_BASE = "https://open.tiktokapis.com/v2"
TIKTOK_CALLBACK = "/api/notifications/tiktok/callback"
TIKTOK_SCOPES = "user.info.basic,video.list"
SOCIAL_PLATFORMS = frozenset({"instagram", "tiktok"})


class SocialSourceError(ValueError):
    pass


def _cipher(settings) -> Fernet:
    try:
        return Fernet(getattr(settings, "tiktok_token_encryption_key", ""))
    except (ValueError, TypeError):
        raise SocialSourceError("tiktok_not_configured") from None


def tiktok_configured(settings) -> bool:
    if not getattr(settings, "tiktok_client_key", "") or not getattr(settings, "tiktok_client_secret", ""):
        return False
    try:
        uri = urlsplit(getattr(settings, "tiktok_redirect_uri", ""))
        _cipher(settings)
    except ValueError:
        return False
    return uri.scheme == "https" and bool(uri.hostname) and uri.path == TIKTOK_CALLBACK and not (uri.query or uri.fragment)


def instagram_configured(settings) -> bool:
    return bool(
        re.fullmatch(r"[0-9]{1,30}", getattr(settings, "instagram_business_account_id", ""))
        and getattr(settings, "instagram_access_token", "")
        and re.fullmatch(r"v[0-9]+\.[0-9]+", getattr(settings, "instagram_graph_version", "")),
    )


def normalize_social_target(platform: str, raw: str) -> str:
    if platform == "tiktok":
        if not re.fullmatch(r"[A-Za-z0-9_./+=-]{1,128}", raw):
            raise SocialSourceError("tiktok_account_required")
        return raw
    name = raw.removeprefix("@")
    if raw.startswith("https://"):
        try:
            uri = urlsplit(raw)
        except ValueError:
            raise SocialSourceError("instagram_invalid_username") from None
        if uri.netloc.lower() in {"instagram.com", "www.instagram.com"}:
            name = uri.path.strip("/")
    if not re.fullmatch(r"[A-Za-z0-9_.]{1,30}", name):
        raise SocialSourceError("instagram_invalid_username")
    return name.lower()


async def list_tiktok_accounts(db, guild_id: int) -> list[dict]:
    rows = await db.execute(
        select(TikTokAccount.open_id, TikTokAccount.display_name, TikTokAccount.refresh_expires_at)
        .join(TikTokGuildLink, TikTokGuildLink.open_id == TikTokAccount.open_id)
        .where(TikTokGuildLink.guild_id == guild_id)
        .order_by(TikTokAccount.display_name, TikTokAccount.open_id),
    )
    now = time.time()
    return [{"id": uid, "name": name, "needs_reconnect": expires <= now} for uid, name, expires in rows]


def _media_url(value: object, domains: tuple[str, ...] = ()) -> str | None:
    if not isinstance(value, str) or not value.startswith("https://") or len(value) > 2048:
        return None
    try:
        host = urlsplit(value).hostname
    except ValueError:
        return None
    return value if host and (not domains or any(host == domain or host.endswith("." + domain) for domain in domains)) else None


def _caption(value: object) -> str | None:
    return (value.strip()[:900] or None) if isinstance(value, str) else None


def _object(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _records(value: object) -> list:
    return value if isinstance(value, list) else []


def _instagram_posts(media: list, target: str) -> list[NotificationContent]:
    posts = []
    for row in media:
        if not isinstance(row, dict):
            continue
        url = _media_url(row.get("permalink"), ("instagram.com",))
        post_id = row.get("id")
        try:
            published = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
            if published.tzinfo is None:
                continue
        except (KeyError, AttributeError, TypeError, ValueError):
            continue
        if not url or not isinstance(post_id, str) or not post_id.isascii() or not post_id.isdecimal():
            continue
        product = row.get("media_product_type")
        if product == "STORY":
            continue
        kind = "Neues Reel" if product == "REELS" or "/reel/" in url else "Neuer Instagram-Beitrag"
        image = row.get("media_url") if row.get("media_type") == "IMAGE" else row.get("thumbnail_url")
        posts.append(NotificationContent(
            post_id, kind, url, "@" + target, _caption(row.get("caption")),
            _media_url(image), "Instagram", int(published.timestamp()),
        ))
    return posts


async def fetch_instagram_posts(client: aiohttp.ClientSession, settings, target: str) -> list[NotificationContent]:
    if not instagram_configured(settings):
        raise SocialSourceError("instagram_not_configured")
    fields = (
        f"business_discovery.username({target})"
        "{username,media.limit(25){id,caption,permalink,media_type,media_product_type,media_url,thumbnail_url,timestamp}}"
    )
    try:
        async with client.get(
            f"https://graph.facebook.com/{settings.instagram_graph_version}/{settings.instagram_business_account_id}",
            params={"fields": fields}, headers={"Authorization": f"Bearer {settings.instagram_access_token}"},
            allow_redirects=False,
        ) as response:
            body = _object(await response.json(content_type=None))
            error = _object(body.get("error"))
            if error.get("code") in (10, 190, 200) or response.status in (401, 403):
                raise SocialSourceError("instagram_authorization_failed")
            if response.status == 400 or (response.status == 200 and not _object(body.get("business_discovery"))):
                raise SocialSourceError("instagram_profile_unavailable")
            if response.status != 200:
                raise SocialSourceError("social_api_unavailable")
    except (aiohttp.ClientError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError):
        raise SocialSourceError("social_api_unavailable") from None
    profile = body["business_discovery"]
    return _instagram_posts(_records(_object(profile.get("media")).get("data")), target)


async def _tiktok_request(client: aiohttp.ClientSession, method: str, path: str, **kwargs) -> dict:
    try:
        async with client.request(method, TIKTOK_BASE + path, allow_redirects=False, **kwargs) as response:
            data = await response.json(content_type=None)
            if not isinstance(data, dict):
                raise SocialSourceError("social_api_unavailable")
            error = data.get("error")
            code = error.get("code") if isinstance(error, dict) else error
            if response.status == 401 or code in ("invalid_grant", "access_token_invalid", "scope_not_authorized", "scope_permission_missed"):
                raise SocialSourceError("tiktok_reconnect_required")
            if response.status != 200 or code not in (None, "ok"):
                raise SocialSourceError("social_api_unavailable")
            return data
    except (aiohttp.ClientError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError):
        raise SocialSourceError("social_api_unavailable") from None


async def _tiktok_tokens(client: aiohttp.ClientSession, settings, **grant) -> dict:
    payload = await _tiktok_request(
        client, "POST", "/oauth/token/", data={
            "client_key": settings.tiktok_client_key, "client_secret": settings.tiktok_client_secret, **grant,
        },
    )
    try:
        uid, access, refresh = (payload[key] for key in ("open_id", "access_token", "refresh_token"))
        scopes = set(re.split(r"[, ]+", payload["scope"]))
        expires, refresh_expires = int(payload["expires_in"]), int(payload["refresh_expires_in"])
        if not all(isinstance(value, str) and value for value in (uid, access, refresh)):
            raise ValueError
        if min(expires, refresh_expires) <= 0:
            raise ValueError
        normalize_social_target("tiktok", uid)
    except (TypeError, ValueError, KeyError):
        raise SocialSourceError("social_api_unavailable") from None
    if not set(TIKTOK_SCOPES.split(",")).issubset(scopes):
        raise SocialSourceError("tiktok_scope_required")
    return payload


def _save_tokens(account: TikTokAccount, cipher: Fernet, tokens: dict) -> None:
    now = int(time.time())
    account.credentials = cipher.encrypt(json.dumps({
        "access_token": tokens["access_token"], "refresh_token": tokens["refresh_token"], "scope": tokens["scope"],
    }).encode()).decode("ascii")
    account.access_expires_at = now + int(tokens["expires_in"])
    account.refresh_expires_at = now + int(tokens["refresh_expires_in"])


async def connect_tiktok(client: aiohttp.ClientSession, bot, guild_id: int, code: str) -> None:
    settings = bot.settings
    if not tiktok_configured(settings):
        raise SocialSourceError("tiktok_not_configured")
    cipher = _cipher(settings)
    tokens = await _tiktok_tokens(
        client, settings, grant_type="authorization_code", code=code, redirect_uri=settings.tiktok_redirect_uri,
    )
    uid = tokens["open_id"]
    profile = await _tiktok_request(
        client, "GET", "/user/info/", params={"fields": "open_id,display_name"},
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    user = _object(_object(profile.get("data")).get("user"))
    if user.get("open_id") != uid or not user.get("display_name"):
        raise SocialSourceError("social_api_unavailable")
    await bot.guild_config.ensure_guild(bot.database, guild_id)
    async with bot.database.session() as db:
        account = await db.get(TikTokAccount, uid, with_for_update=True)
        if account is None:
            try:
                async with db.begin_nested():
                    account = TikTokAccount(open_id=uid, display_name=str(user["display_name"])[:120])
                    _save_tokens(account, cipher, tokens)
                    db.add(account)
                    await db.flush()
            except IntegrityError:
                account = await db.get(TikTokAccount, uid, with_for_update=True)
                if account is None:
                    raise
        account.display_name = str(user["display_name"])[:120]
        _save_tokens(account, cipher, tokens)
        if await db.get(TikTokGuildLink, (guild_id, uid)) is None:
            db.add(TikTokGuildLink(guild_id=guild_id, open_id=uid))


async def _tiktok_access(client: aiohttp.ClientSession, bot, guild_id: int, uid: str, *, rejected_access: str | None = None) -> tuple[str, str]:
    if not tiktok_configured(bot.settings):
        raise SocialSourceError("tiktok_not_configured")
    cipher = _cipher(bot.settings)
    async with bot.database.session() as db:
        if await db.get(TikTokGuildLink, (guild_id, uid)) is None:
            raise SocialSourceError("tiktok_account_required")
        account = await db.get(TikTokAccount, uid, with_for_update=True)
        now = time.time()
        if account is None or account.refresh_expires_at <= now:
            raise SocialSourceError("tiktok_reconnect_required")
        try:
            credentials = json.loads(cipher.decrypt(account.credentials.encode("ascii")))
        except (InvalidToken, ValueError):
            raise SocialSourceError("tiktok_reconnect_required") from None
        if account.access_expires_at > now + 60 and credentials["access_token"] != rejected_access:
            return account.display_name, credentials["access_token"]
        try:
            tokens = await _tiktok_tokens(
                client, bot.settings, grant_type="refresh_token", refresh_token=credentials["refresh_token"],
            )
            if tokens["open_id"] != uid:
                raise SocialSourceError("tiktok_reconnect_required")
        except SocialSourceError as exc:
            if str(exc) not in {"tiktok_reconnect_required", "tiktok_scope_required"}:
                raise
            account.refresh_expires_at = 0
        else:
            _save_tokens(account, cipher, tokens)
            return account.display_name, tokens["access_token"]
    raise SocialSourceError("tiktok_reconnect_required")


def _tiktok_posts(videos: list, name: str) -> list[NotificationContent]:
    posts = []
    for row in videos:
        if not isinstance(row, dict):
            continue
        url = _media_url(row.get("share_url"), ("tiktok.com",))
        post_id, published = row.get("id"), row.get("create_time")
        if not url or not isinstance(post_id, str) or not post_id.isascii() or not post_id.isdecimal():
            continue
        if type(published) is not int or published <= 0:
            continue
        title = _caption(row.get("title"))
        posts.append(NotificationContent(
            post_id, title[:150] if title else "Neues TikTok-Video", url, name, _caption(row.get("video_description")),
            _media_url(row.get("cover_image_url")), "TikTok", published,
        ))
    return posts


async def fetch_tiktok_posts(client: aiohttp.ClientSession, bot, guild_id: int, uid: str) -> list[NotificationContent]:
    name, access = await _tiktok_access(client, bot, guild_id, uid)

    async def videos(token: str) -> dict:
        return await _tiktok_request(
            client, "POST", "/video/list/",
            params={"fields": "id,create_time,title,video_description,share_url,cover_image_url"},
            json={"max_count": 20}, headers={"Authorization": f"Bearer {token}"},
        )

    try:
        payload = await videos(access)
    except SocialSourceError as exc:
        if str(exc) != "tiktok_reconnect_required":
            raise
        name, access = await _tiktok_access(client, bot, guild_id, uid, rejected_access=access)
        payload = await videos(access)
    return _tiktok_posts(_records(_object(payload.get("data")).get("videos")), name)
