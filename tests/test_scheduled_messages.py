import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
from aiohttp.test_utils import TestClient, TestServer

from bot.database.models.scheduled_message import ScheduledMessage
from bot.database.session import DatabaseSessionManager
from bot.modules.scheduled_messages.schedule import next_occurrence, parse_timing
from bot.modules.scheduled_messages.service import deliver_scheduled_messages
from bot.web.app import create_web_app
from bot.web.oauth import create_session


class ScheduleTimingTests(unittest.TestCase):
    def test_multiple_anchors_repeat_without_double_delivery(self):
        days = ["2026-12-07", "2026-12-08", "2026-12-12"]
        after = datetime.fromisoformat("2026-12-08T17:00:00+00:00")
        hit = next_occurrence(days, "18:00", "Europe/Berlin", 5, after)
        self.assertEqual(hit.isoformat(), "2026-12-12T17:00:00+00:00")
        hit = next_occurrence(days, "18:00", "Europe/Berlin", 5, hit)
        self.assertEqual(hit.isoformat(), "2026-12-13T17:00:00+00:00")

    def test_recurrence_keeps_local_time_across_summer_time(self):
        day = ["2026-03-28"]
        before = datetime.fromisoformat("2026-03-29T00:00:00+00:00")
        hit = next_occurrence(day, "18:00", "Europe/Berlin", 1, before)
        self.assertEqual(hit.isoformat(), "2026-03-29T16:00:00+00:00")
        after = datetime.fromisoformat("2026-10-25T00:30:00+00:00")
        hit = next_occurrence(day, "02:30", "Europe/Berlin", 1, after)
        self.assertEqual(hit.isoformat(), "2026-10-26T01:30:00+00:00")

    def test_invalid_calendar_and_interval(self):
        with self.assertRaisesRegex(ValueError, "invalid_days"):
            parse_timing(["2026-02-29"], "18:00", "UTC", 5)
        with self.assertRaisesRegex(ValueError, "invalid_repeat"):
            parse_timing(["2026-12-07"], "18:00", "UTC", True)


class ScheduleIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = DatabaseSessionManager("sqlite+aiosqlite:///:memory:")
        await self.database.connect()
        self.addAsyncCleanup(self.database.close)
        self.channel = MagicMock(spec=discord.TextChannel)
        self.channel.id = 103
        self.channel.name = "announcements"
        self.perms = SimpleNamespace(view_channel=True, send_messages=True)
        self.channel.permissions_for.return_value = self.perms
        self.channel.send = AsyncMock()
        members = {
            11: SimpleNamespace(guild_permissions=SimpleNamespace(administrator=False, manage_guild=True)),
            22: SimpleNamespace(guild_permissions=SimpleNamespace(administrator=False, manage_guild=False)),
        }
        guilds = {
            guild_id: SimpleNamespace(
                id=guild_id, unavailable=False, me=object(), get_member=members.get,
                get_channel={103: self.channel}.get if guild_id == 101 else {}.get,
                text_channels=[self.channel] if guild_id == 101 else [],
            )
            for guild_id in (101, 202)
        }
        self.bot = SimpleNamespace(
            database=self.database, is_ready=lambda: True, maintenance_active=False,
            get_guild=guilds.get, is_guild_blocked=lambda _: False, settings=SimpleNamespace(),
        )
        app = create_web_app(self.database, "test-secret", bot=self.bot)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.endpoint = "/api/guilds/101/scheduled-messages"
        self.manager = self.auth(app, "11")
        self.member = self.auth(app, "22")
        tomorrow = datetime.now(timezone.utc).date() + timedelta(days=1)
        self.payload = {
            "days": [tomorrow.isoformat(), (tomorrow + timedelta(days=5)).isoformat()],
            "local_time": "18:00", "timezone": "Europe/Berlin", "repeat_days": 5,
            "channel_id": "103", "message": "Vergesst den Angriff nicht!", "enabled": True,
        }

    @staticmethod
    def auth(app, user_id):
        token = create_session(app, {"user": {"id": user_id}, "guilds": [{"id": str(guild_id)} for guild_id in (101, 202)]})
        return {"X-Rysio-Panel-Token": token}

    async def create(self, **overrides):
        res = await self.client.post(self.endpoint, json={**self.payload, **overrides}, headers=self.manager)
        self.assertEqual(res.status, 201)
        return await res.json()

    async def test_console_crud_permissions_and_pause_without_channel_access(self):
        denied = await self.client.post(self.endpoint, json=self.payload, headers=self.member)
        self.assertEqual(denied.status, 403)
        wrong_channel = await self.client.post(self.endpoint, json={**self.payload, "channel_id": "401"}, headers=self.manager)
        self.assertEqual(wrong_channel.status, 400)
        created = await self.create()
        endpoint = f"{self.endpoint}/{created['id']}"
        foreign = await self.client.delete(endpoint.replace("/101/", "/202/"), headers=self.manager)
        self.assertEqual(foreign.status, 404)
        self.perms.send_messages = False
        paused = await self.client.put(endpoint, json={**self.payload, "enabled": False}, headers=self.manager)
        self.assertEqual(paused.status, 200)
        self.assertIsNone((await paused.json())["next_run_at"])
        self.perms.send_messages = True
        resumed = await self.client.put(endpoint, json=self.payload, headers=self.manager)
        self.assertEqual((await resumed.json())["next_run_at"], created["next_run_at"])
        deleted = await self.client.delete(endpoint, headers=self.manager)
        self.assertEqual(deleted.status, 204)
        listed = await self.client.get(self.endpoint, headers=self.manager)
        self.assertEqual((await listed.json())["items"], [])

    async def test_delivery_persists_next_run_and_retries_without_early_send(self):
        item = await self.create()
        due = datetime.fromisoformat(item["next_run_at"])
        await deliver_scheduled_messages(self.bot, now=due - timedelta(seconds=1))
        self.channel.send.assert_not_awaited()
        self.channel.send.side_effect = [TimeoutError, None]
        await deliver_scheduled_messages(self.bot, now=due)
        await deliver_scheduled_messages(self.bot, now=due + timedelta(minutes=1))
        self.assertEqual(self.channel.send.await_count, 1)
        await deliver_scheduled_messages(self.bot, now=due + timedelta(minutes=2))
        await deliver_scheduled_messages(self.bot, now=due + timedelta(minutes=3))
        self.assertEqual(self.channel.send.await_count, 2)
        first, retry = self.channel.send.await_args_list
        self.assertEqual(first.args[0], self.payload["message"])
        self.assertEqual(first.kwargs["nonce"], retry.kwargs["nonce"])
        self.assertFalse(retry.kwargs["allowed_mentions"].everyone)
        listed = await self.client.get(self.endpoint, headers=self.manager)
        [persisted] = (await listed.json())["items"]
        self.assertEqual(persisted["next_run_at"], next_occurrence(
            self.payload["days"], "18:00", "Europe/Berlin", 5, due,
        ).isoformat())
        self.assertIsNotNone(persisted["last_sent_at"])
        self.assertIsNone(persisted["last_error"])

    async def test_long_downtime_skips_old_one_offs(self):
        item = await self.create(repeat_days=None)
        due = datetime.fromisoformat(item["next_run_at"])
        await deliver_scheduled_messages(self.bot, now=due + timedelta(days=10))
        self.channel.send.assert_not_awaited()
        async with self.database.session() as db:
            row = await db.get(ScheduledMessage, item["id"])
            self.assertIsNone(row.next_run_at)
            self.assertEqual(row.last_error, "missed")
