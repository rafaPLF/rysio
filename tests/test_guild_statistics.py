import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer

from bot.database.models import Guild, Ticket
from bot.database.repositories.guild_statistics_repo import GuildStatisticsRepository
from bot.database.session import DatabaseSessionManager
from bot.services.guild_statistics import GuildStatisticsService, statistics_window
from bot.web.app import create_web_app
from bot.web.oauth import create_session


class GuildStatisticsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = DatabaseSessionManager("sqlite+aiosqlite:///:memory:")
        await self.database.connect()
        self.addAsyncCleanup(self.database.close)
        manager = SimpleNamespace(guild_permissions=SimpleNamespace(administrator=False, manage_guild=True))
        guilds = {guild_id: SimpleNamespace(id=guild_id, get_member=lambda _: manager) for guild_id in (101, 202)}
        bot = SimpleNamespace(settings=SimpleNamespace(), maintenance_active=False, get_guild=guilds.get)
        app = create_web_app(self.database, "test-api-token", "https://console.rysio.app", bot=bot)
        token = create_session(app, {"user": {"id": "44"}, "guilds": [{"id": "101"}]})
        self.headers = {"X-Rysio-Panel-Token": token}
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def get_stats(self, period="30"):
        async with self.client.get(f"/api/guilds/101/stats/analytics?days={period}", headers=self.headers) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            return await response.json()

    def test_schedule_stays_at_six_and_eighteen_across_dst(self):
        before, upcoming = statistics_window(datetime(2026, 3, 29, 3, 59, tzinfo=timezone.utc))
        self.assertEqual(before, datetime(2026, 3, 28, 17, tzinfo=timezone.utc))
        self.assertEqual(upcoming, datetime(2026, 3, 29, 4, tzinfo=timezone.utc))
        before, upcoming = statistics_window(datetime(2026, 10, 25, 5, tzinfo=timezone.utc))
        self.assertEqual(before, datetime(2026, 10, 25, 5, tzinfo=timezone.utc))
        self.assertEqual(upcoming, datetime(2026, 10, 25, 17, tzinfo=timezone.utc))

    async def test_unpublished_changes_stay_hidden_until_next_snapshot(self):
        first = datetime(2026, 1, 19, 5, tzinfo=timezone.utc)
        second = first + timedelta(hours=12)
        self.assertIsNone((await self.get_stats())["last_update"])
        async with self.database.session() as session:
            session.add(Guild(guild_id=101))
            await session.flush()
            session.add(Ticket(guild_id=101, channel_id=998, user_id=3, status="closed",
                               created_at=first - timedelta(hours=8), closed_at=first + timedelta(hours=4)))
            repo = GuildStatisticsRepository(session)
            await repo.record_member_change(101, first.date(), first, joined=True)
            await repo.record_member_change(101, first.date(), first, joined=True)
            await repo.record_member_change(101, first.date(), second, joined=False)
            await repo.record_member_change(202, first.date(), first, joined=True)

        service = GuildStatisticsService()
        await service.publish(self.database, {101: 30}, member_tracking=True, published_at=first)
        await service.publish(self.database, {101: 99}, member_tracking=True, published_at=first)
        published = await self.get_stats()
        self.assertEqual(published["last_update"], first.isoformat())
        self.assertEqual((published["members"]["total"], published["members"]["joined"], published["members"]["left"]), (30, 2, 0))
        self.assertEqual(published["tickets"], {"created": 1, "open": 1, "closed": 0, "median_close_seconds": None})

        await service.publish(self.database, {101: 29}, member_tracking=True, published_at=second)
        published = await self.get_stats("all")
        self.assertEqual((published["members"]["total"], published["members"]["joined"], published["members"]["left"]), (29, 2, 1))
        self.assertEqual(published["tickets"], {"created": 1, "open": 0, "closed": 1, "median_close_seconds": 43200})
        async with self.client.get("/api/guilds/202/stats/analytics", headers=self.headers) as response:
            self.assertEqual(response.status, 403)
