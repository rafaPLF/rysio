import unittest
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer

from bot.web.app import create_web_app
from bot.web.oauth import create_session


class PanelSessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_guild_membership_recovers_after_startup_with_the_same_session(self):
        state = SimpleNamespace(ready=False)
        bot = SimpleNamespace(is_ready=lambda: state.ready, guilds=[], settings=SimpleNamespace(), maintenance_active=False)
        app = create_web_app(None, "test-secret", bot=bot)
        client = TestClient(TestServer(app))
        await client.start_server()
        self.addAsyncCleanup(client.close)

        guilds = [
            {"id": "101", "name": "Joined server", "bot_in_guild": False},
            {"id": "102", "name": "Removed server", "bot_in_guild": True},
        ]
        token = create_session(app, {"user": {"id": "11"}, "guilds": guilds})
        headers = {"X-Rysio-Panel-Token": token}

        startup = await client.get("/api/panel/session", headers=headers)
        self.assertFalse((await startup.json())["bot_ready"])

        state.ready = True
        bot.guilds = [SimpleNamespace(id=101), SimpleNamespace(id=999)]
        ready = await client.get("/api/panel/session", headers=headers)
        payload = await ready.json()
        self.assertTrue(payload["bot_ready"])
        self.assertEqual(payload["guilds"], [
            {"id": "101", "name": "Joined server", "bot_in_guild": True},
            {"id": "102", "name": "Removed server", "bot_in_guild": False},
        ])
        self.assertEqual(ready.headers["Cache-Control"], "no-store")
        self.assertFalse(guilds[0]["bot_in_guild"])

        unauthorized = await client.get("/api/panel/session")
        self.assertEqual(unauthorized.status, 401)
