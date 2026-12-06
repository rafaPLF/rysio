from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from bot.core.bot import DCBot
from bot.database.models import GuildMembershipEvent
from bot.database.session import DatabaseSessionManager
from bot.web.app import create_web_app
from bot.web.oauth import create_session


class BotWithHistory:
    on_guild_join = DCBot.on_guild_join
    on_guild_remove = DCBot.on_guild_remove
    _record_guild_membership = DCBot._record_guild_membership

    def __init__(self, database):
        self.database = database
        self.settings = SimpleNamespace()
        self.guilds = []
        self.maintenance_active = False
        self.ready = True

    def is_ready(self):
        return self.ready


class AdminServerHistoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = DatabaseSessionManager("sqlite+aiosqlite:///:memory:")
        await self.database.connect()
        self.addAsyncCleanup(self.database.close)
        self.bot = BotWithHistory(self.database)
        app = create_web_app(self.database, "test-api-token", "https://console.rysio.app", bot=self.bot)
        self.owner_headers = {"X-Rysio-Panel-Token": create_session(app, {"user": {"id": "99"}, "guilds": []})}
        self.member_headers = {"X-Rysio-Panel-Token": create_session(app, {"user": {"id": "30"}, "guilds": []})}
        self.enterContext(patch("bot.web.app.has_owner_access", side_effect=lambda user_id: user_id == 99))
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def test_access_requires_owner_session(self):
        url = "/api/admin/server-history"
        async with self.client.get(url) as response:
            self.assertEqual(response.status, 401)
        async with self.client.get(url, headers=self.member_headers) as response:
            self.assertEqual(response.status, 403)

    async def test_bot_events_are_persisted_with_names_and_counted_in_requested_window(self):
        guild = SimpleNamespace(id=729297404406530089, name="Beispielserver")
        self.bot.guilds = [guild]
        await self.bot.on_guild_join(guild)
        await self.bot.on_guild_remove(SimpleNamespace(id=44, name="Abgegangener Server"))
        async with self.database.session() as session:
            session.add(GuildMembershipEvent(
                guild_id=55, guild_name="Früherer Zugang", event_type="joined",
                created_at=datetime.now(timezone.utc) - timedelta(days=8),
            ))

        async with self.client.get("/api/admin/server-history?days=7", headers=self.owner_headers) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            data = await response.json()
        self.assertEqual((data["server_count"], data["joined"], data["removed"]), (1, 1, 1))
        self.assertEqual(len(data["daily"]), 7)
        self.assertEqual(sum(row["joined"] for row in data["daily"]), 1)
        self.assertEqual(sum(row["removed"] for row in data["daily"]), 1)
        removed, joined = data["items"]
        self.assertEqual((removed["guild_name"], removed["event_type"]), ("Abgegangener Server", "removed"))
        self.assertEqual((joined["guild_id"], joined["guild_name"]), (str(guild.id), guild.name))
        self.assertEqual(datetime.fromisoformat(joined["created_at"]).utcoffset(), timedelta(0))

        self.bot.ready = False
        async with self.client.get("/api/admin/server-history?days=30", headers=self.owner_headers) as response:
            data = await response.json()
        self.assertIsNone(data["server_count"])
        self.assertEqual((data["joined"], data["removed"], len(data["daily"])), (2, 1, 30))
