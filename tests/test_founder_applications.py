import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from aiohttp import ClientTimeout, CookieJar
from aiohttp.test_utils import TestClient, TestServer

from bot.config.settings import _community_invites
from bot.database.session import DatabaseSessionManager
from bot.web.app import create_web_app
from bot.web.oauth import create_session


class FounderApplicationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = DatabaseSessionManager("sqlite+aiosqlite:///:memory:")
        await self.database.connect()
        self.addAsyncCleanup(self.database.close)
        bot = SimpleNamespace(maintenance_active=False, get_guild=lambda guild_id: None, settings=SimpleNamespace(
            discord_client_id="1",
            discord_client_secret="test-secret",
            discord_redirect_uri="http://localhost/api/oauth/discord/callback",
            panel_public_url="https://console.rysio.app",
            founder_applications_enabled=True,
        ))
        self.app = create_web_app(self.database, "test-api-token", "https://console.rysio.app", bot=bot)
        self.client = TestClient(
            TestServer(self.app), cookie_jar=CookieJar(unsafe=True), timeout=ClientTimeout(total=6),
        )
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.payload = {
            "user": {"id": "30"},
            "guilds": [
                {"id": "10", "name": 'Nordlicht <Discord>', "icon": "a" * 32},
                {"id": "20", "name": "Spieleabend", "icon": None},
            ],
        }
        owner = patch("bot.web.founders.has_owner_access", side_effect=lambda user_id: user_id == 99)
        owner.start()
        self.addCleanup(owner.stop)
        self.owner_headers = {"X-Rysio-Panel-Token": create_session(self.app, {"user": {"id": "99"}, "guilds": []})}
        self.member_headers = {"X-Rysio-Panel-Token": create_session(self.app, self.payload)}

    async def test_owner_lists_installed_communities_then_grants_founder_separately(self):
        guilds = [
            SimpleNamespace(id=101, name="Sükrü", icon=None, member_count=443, unavailable=False),
            SimpleNamespace(id=102, name="Madanine | Community", icon=None, member_count=326, unavailable=False),
        ]
        bot = self.app["bot"]
        bot.guilds = guilds
        bot.get_guild = {guild.id: guild for guild in guilds}.get
        bot.settings.founder_applications_enabled = False

        candidates = await self.client.get("/api/admin/founders", headers=self.owner_headers)
        self.assertEqual(
            [guild["guild_name"] for guild in (await candidates.json())["available_communities"]],
            ["Madanine | Community", "Sükrü"],
        )
        denied = await self.client.put("/api/admin/communities/101", headers=self.member_headers)
        self.assertEqual(denied.status, 403)
        absent = await self.client.put("/api/admin/communities/999", headers=self.owner_headers)
        self.assertEqual(absent.status, 404)
        for guild_id in (101, 102, 101):
            listed = await self.client.put(f"/api/admin/communities/{guild_id}", headers=self.owner_headers)
            self.assertEqual(listed.status, 200)

        public = await self.client.get("/api/communities")
        self.assertEqual(
            {item["guild_id"]: item["founder"] for item in (await public.json())["items"]},
            {"101": False, "102": False},
        )
        private = await self.client.get("/api/admin/founders", headers=self.owner_headers)
        self.assertEqual((await private.json())["available_communities"], [])
        badge = await self.client.put("/api/admin/founders/101/badge", json={"founder": True}, headers=self.owner_headers)
        self.assertEqual(badge.status, 200)
        public = await self.client.get("/api/communities")
        self.assertEqual(
            {item["guild_id"]: item["founder"] for item in (await public.json())["items"]},
            {"101": True, "102": False},
        )

    async def login(self):
        response = await self.client.get("/api/founders/login", allow_redirects=False)
        self.assertEqual(response.status, 302)
        query = parse_qs(urlsplit(response.headers["Location"]).query)
        self.assertEqual(query["scope"], ["identify guilds"])
        state = query["state"][0]
        with patch("bot.web.founders.exchange_code_for_session_payload", return_value=self.payload):
            callback = await self.client.get(
                "/api/oauth/discord/callback", params={"state": state, "code": "test-code"}, allow_redirects=False,
            )
        self.assertEqual(callback.status, 303)
        self.assertEqual(callback.headers["Location"], "/api/founders/apply")
        self.assertTrue(callback.cookies["rysio_founder_session"]["httponly"])
        token = callback.cookies["rysio_founder_session"].value
        self.assertNotIn(token, self.app["panel_sessions"])
        return self.app["founder_sessions"][token]["csrf"]

    async def test_server_selection_and_public_pending_listing(self):
        csrf = await self.login()
        selection = await self.client.get("/api/founders/apply")
        document = await selection.text()
        self.assertIn("Server auswählen", document)
        self.assertIn("Nordlicht &lt;Discord&gt;", document)
        self.assertNotIn("Nordlicht <Discord>", document)
        forbidden = await self.client.post("/api/founders/apply", data={"csrf": csrf, "guild_id": "999"})
        self.assertEqual(forbidden.status, 403)
        missing_csrf = await self.client.post("/api/founders/apply", data={"guild_id": "10"})
        self.assertEqual(missing_csrf.status, 403)

        submitted = await self.client.post("/api/founders/apply", data={"csrf": csrf, "guild_id": "10"})
        self.assertEqual(submitted.status, 200)
        self.assertIn("Pending", await submitted.text())
        duplicate = await self.client.post("/api/founders/apply", data={"csrf": csrf, "guild_id": "10"})
        self.assertIn("Pending", await duplicate.text())

        public = await self.client.get("/api/communities", headers={"Origin": "https://rysio.app"})
        self.assertEqual(public.headers["Access-Control-Allow-Origin"], "*")
        self.assertEqual((await public.json())["items"], [{
            "guild_id": "10", "guild_name": "Nordlicht <Discord>", "guild_icon": "a" * 32, "status": "pending",
            "member_count": None, "guild_created_at": "2015-01-01", "invite_url": None,
        }])

    async def test_only_owner_can_review_and_declined_servers_disappear(self):
        csrf = await self.login()
        for guild_id in ("10", "20"):
            await self.client.post("/api/founders/apply", data={"csrf": csrf, "guild_id": guild_id})
        denied = await self.client.get("/api/admin/founders", headers=self.member_headers)
        self.assertEqual(denied.status, 403)
        denied = await self.client.patch("/api/admin/founders/10", json={"status": "accepted"}, headers=self.member_headers)
        self.assertEqual(denied.status, 403)
        for guild_id, decision in (("10", "accepted"), ("20", "declined")):
            response = await self.client.patch(
                f"/api/admin/founders/{guild_id}", json={"status": decision}, headers=self.owner_headers,
            )
            self.assertEqual(response.status, 200)
            self.assertEqual((await response.json())["item"]["status"], decision)
        conflict = await self.client.patch(
            "/api/admin/founders/10", json={"status": "declined"}, headers=self.owner_headers,
        )
        self.assertEqual(conflict.status, 409)
        retry = await self.client.patch(
            "/api/admin/founders/10", json={"status": "accepted"}, headers=self.owner_headers,
        )
        self.assertEqual(retry.status, 200)

        public = await self.client.get("/api/communities")
        self.assertEqual([entry["guild_id"] for entry in (await public.json())["items"]], ["10"])
        private = await self.client.get("/api/admin/founders", headers=self.owner_headers)
        self.assertEqual([entry["status"] for entry in (await private.json())["items"]], ["accepted", "declined"])

    async def test_oauth_state_requires_original_browser(self):
        response = await self.client.get("/api/founders/login", allow_redirects=False)
        state = parse_qs(urlsplit(response.headers["Location"]).query)["state"][0]
        self.client.session.cookie_jar.clear()
        callback = await self.client.get(
            "/api/oauth/discord/callback", params={"state": state, "code": "test-code"}, allow_redirects=False,
        )
        self.assertEqual(callback.status, 401)
        self.assertEqual(self.app["founder_sessions"], {})

    async def test_paused_program_cannot_start_or_submit_application(self):
        csrf = await self.login()
        self.app["bot"].settings.founder_applications_enabled = False
        response = await self.client.get("/api/founders/login", allow_redirects=False)
        self.assertEqual(response.status, 503)
        response = await self.client.post("/api/founders/apply", data={"csrf": csrf, "guild_id": "10"})
        self.assertEqual(response.status, 503)
        public = await self.client.get("/api/communities")
        self.assertEqual((await public.json())["items"], [])

    async def test_featured_server_appears_even_when_founder_program_is_paused(self):
        guild_id = 729297404406530089
        server = SimpleNamespace(name="Beispielserver", icon=SimpleNamespace(key="a" * 32), member_count=125)
        self.app["bot"].settings.founder_applications_enabled = False
        self.app["bot"].settings.community_invites = {guild_id: "https://discord.gg/example"}
        self.app["bot"].get_guild = lambda request_id: server if request_id == guild_id else None
        public = await self.client.get("/api/communities")
        self.assertEqual((await public.json())["items"], [{
            "guild_id": str(guild_id), "guild_name": "Beispielserver", "guild_icon": "a" * 32, "status": "featured",
            "member_count": 125, "guild_created_at": "2020-07-05", "invite_url": "https://discord.gg/example",
        }])

    def test_only_discord_invite_urls_are_allowed(self):
        with patch.dict("os.environ", {"COMMUNITY_INVITES": (
            '{"10":"https://discord.gg/one","20":"https://discord.com/invite/two",'
            '"30":"https://discord.gg.example/three","40":"https://example.com/four"}'
        )}):
            self.assertEqual(_community_invites(), {
                10: "https://discord.gg/one", 20: "https://discord.com/invite/two",
            })
