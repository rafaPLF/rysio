import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import discord
from aiohttp.test_utils import TestClient, TestServer
from cryptography.fernet import Fernet

from bot.database.models.tiktok_account import TikTokAccount
from bot.database.session import DatabaseSessionManager
from bot.modules.notifications.content import NotificationContent
from bot.modules.notifications.service import NotificationService
from bot.modules.notifications.social import (
    TIKTOK_CALLBACK,
    SocialSourceError,
    _instagram_posts,
    _tiktok_access,
    _tiktok_posts,
    connect_tiktok,
    list_tiktok_accounts,
    normalize_social_target,
)
from bot.services.guild_config_service import GuildConfigService
from bot.web.app import create_web_app
from bot.web.oauth import create_session
from bot.web.tiktok import COOKIE, TIKTOK_START


class SocialParsingTests(unittest.TestCase):
    def test_instagram_and_tiktok_use_post_links_and_timestamps(self):
        instagram = {
            "id": "30", "permalink": "https://www.instagram.com/reel/ABC/",
            "media_product_type": "REELS", "timestamp": "2026-12-07T10:00:00+0000", "caption": "hi",
        }
        reel, = _instagram_posts([instagram, {**instagram, "media_product_type": "STORY"}], "creator")
        self.assertEqual((reel.title, reel.creator_name, reel.published_at), ("Neues Reel", "@creator", 1796637600))
        video, = _tiktok_posts([{
            "id": "12", "share_url": "https://www.tiktok.com/@creator/video/12", "create_time": 1796637600,
            "title": "Welcome",
        }, {"id": "21", "share_url": "https://tiktok.com.example/a", "create_time": 1796637600}], "Creator")
        self.assertEqual((video.platform_label, video.title), ("TikTok", "Welcome"))
        self.assertEqual(normalize_social_target("instagram", "https://www.instagram.com/Some.Creator/"), "some.creator")
        with self.assertRaisesRegex(SocialSourceError, "instagram_invalid_username"):
            normalize_social_target("instagram", "name){private}")


class SocialNotificationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = DatabaseSessionManager("sqlite+aiosqlite:///:memory:")
        await self.database.connect()
        self.addAsyncCleanup(self.database.close)
        self.channel = MagicMock(spec=discord.TextChannel)
        self.channel.id = 23
        self.channel.name = "social"
        self.channel.permissions_for.return_value = SimpleNamespace(view_channel=True, send_messages=True, embed_links=True)
        self.channel.send = AsyncMock()
        member = SimpleNamespace(guild_permissions=SimpleNamespace(administrator=False, manage_guild=True))
        self.guild = SimpleNamespace(
            id=101, me=object(), get_member={11: member}.get, get_role=lambda _: None,
            get_channel={23: self.channel}.get,
        )
        self.bot = SimpleNamespace(
            database=self.database, guild_config=GuildConfigService(),
            get_guild={101: self.guild}.get, maintenance_active=False, is_guild_blocked=lambda _: False,
            is_feature_enabled=lambda *_: True,
            settings=SimpleNamespace(
                tiktok_client_key="test-key", tiktok_client_secret="test-secret",
                tiktok_redirect_uri="https://api.rysio.app" + TIKTOK_CALLBACK,
                tiktok_token_encryption_key=Fernet.generate_key().decode(), panel_public_url="https://console.rysio.app",
            ),
        )
        self.service = NotificationService()
        self.addAsyncCleanup(self.service.close)

    async def test_social_subscriptions_post_new_entries_only_and_resume_after_failure(self):
        def post(id_: str, published: int) -> NotificationContent:
            return NotificationContent(id_, "Neues Reel", f"https://www.instagram.com/reel/{id_}/", "@creator", platform_label="Instagram", published_at=published)

        baseline = int(time.time())
        old, first, second = post("1", baseline - 60), post("2", baseline + 60), post("3", baseline + 120)
        with patch.object(self.service, "_fetch_social_posts", AsyncMock(return_value=[old])) as fetch:
            sub, _ = await self.service.add_subscription(
                self.bot, guild_id=101, platform="instagram", target="@creator", announce_channel_id=23, mention_role_id=None,
            )
            await self.service.poll_guild(self.bot, 101)
            self.channel.send.assert_not_awaited()
            fetch.return_value = [second, old, first]
            self.channel.send.side_effect = [None, TimeoutError(), None]
            await self.service.poll_guild(self.bot, 101)
            await self.service.update_subscription(
                self.bot, guild_id=101, subscription_id=sub.id, platform="instagram", target="@creator",
                announce_channel_id=23, mention_role_id=None,
            )
            await self.service.poll_guild(self.bot, 101)
            await self.service.poll_guild(self.bot, 101)
            self.assertEqual(self.channel.send.await_count, 3)
            calls = [call.kwargs for call in self.channel.send.await_args_list]
            self.assertTrue(calls[0]["embed"].url.endswith("/2/"))
            self.assertTrue(calls[1]["embed"].url.endswith("/3/"))
            self.assertEqual(calls[1]["nonce"], calls[2]["nonce"])
            self.assertIn("ein neues Reel", calls[0]["content"])

    async def test_tiktok_encrypted_shared_tokens_refresh_and_remain_guild_scoped(self):
        tokens = {
            "open_id": "test-creator", "access_token": "private_access", "refresh_token": "private_refresh",
            "expires_in": 1, "refresh_expires_in": 3600, "scope": "user.info.basic,video.list",
        }
        profile = {"data": {"user": {"open_id": "test-creator", "display_name": "Test Creator"}}}
        with patch("bot.modules.notifications.social._tiktok_request", AsyncMock(side_effect=[tokens, profile])) as request:
            await connect_tiktok(None, self.bot, 101, "auth-code")
            self.assertEqual(request.await_args_list[0].kwargs["data"]["code"], "auth-code")
        async with self.database.session() as db:
            account = await db.get(TikTokAccount, "test-creator")
            self.assertNotIn("private_refresh", account.credentials)
            self.assertEqual((await list_tiktok_accounts(db, 101))[0]["name"], "Test Creator")
            self.assertEqual(await list_tiktok_accounts(db, 102), [])

        refreshed = {**tokens, "access_token": "new_access", "refresh_token": "new_refresh", "expires_in": 3600}
        with patch("bot.modules.notifications.social._tiktok_request", AsyncMock(return_value=refreshed)) as request:
            with self.assertRaisesRegex(SocialSourceError, "tiktok_account_required"):
                await _tiktok_access(None, self.bot, 102, "test-creator")
            self.assertEqual(await _tiktok_access(None, self.bot, 101, "test-creator"), ("Test Creator", "new_access"))
            self.assertEqual(await _tiktok_access(None, self.bot, 101, "test-creator"), ("Test Creator", "new_access"))
            request.assert_awaited_once()
            self.assertEqual(request.await_args.kwargs["data"]["refresh_token"], "private_refresh")
        with patch("bot.modules.notifications.social._tiktok_request", AsyncMock(side_effect=SocialSourceError("tiktok_reconnect_required"))):
            with self.assertRaisesRegex(SocialSourceError, "tiktok_reconnect_required"):
                await _tiktok_access(None, self.bot, 101, "test-creator", rejected_access="new_access")
        async with self.database.session() as db:
            self.assertTrue((await list_tiktok_accounts(db, 101))[0]["needs_reconnect"])

    async def test_tiktok_callback_requires_live_discord_session_cookie_and_single_use_state(self):
        app = create_web_app(self.database, "test-secret", bot=self.bot)
        async with TestClient(TestServer(app)) as client:
            token = create_session(app, {"user": {"id": "11"}, "guilds": [{"id": "101"}]})
            headers = {"X-Rysio-Panel-Token": token}
            endpoint = "/api/guilds/101/notifications/tiktok/connect"
            unauthorized = await client.post(endpoint)
            self.assertEqual(unauthorized.status, 401)
            response = await client.post(endpoint, headers=headers)
            self.assertEqual(response.status, 200)
            start_url = urlsplit((await response.json())["url"])
            self.assertEqual(start_url.path, TIKTOK_START)
            start = await client.get(start_url.path + "?" + start_url.query, allow_redirects=False)
            self.assertEqual(start.status, 303)
            state = parse_qs(urlsplit(start.headers["Location"]).query)["state"][0]
            self.assertTrue(start.cookies[COOKIE]["httponly"])
            self.assertTrue(start.cookies[COOKIE]["secure"])
            rejected = await client.get(TIKTOK_CALLBACK, params={"state": state, "code": "auth-code"}, allow_redirects=False)
            self.assertEqual(rejected.status, 400)
            with patch("bot.web.tiktok.connect_tiktok", new_callable=AsyncMock) as connect:
                options = {"params": {"state": state, "code": "auth-code"}, "cookies": {COOKIE: state}, "allow_redirects": False}
                callback = await client.get(TIKTOK_CALLBACK, **options)
                self.assertEqual(callback.status, 303)
                self.assertIn("tiktok_notification=connected", callback.headers["Location"])
                self.assertEqual(connect.await_args.args[2:], (101, "auth-code"))
                replay = await client.get(TIKTOK_CALLBACK, **options)
                self.assertEqual(replay.status, 400)
                connect.assert_awaited_once()
