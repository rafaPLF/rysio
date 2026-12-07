import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from aiohttp.test_utils import TestClient, TestServer
from sqlalchemy import select

from bot.database.models.game_patch import GamePatchDelivery, GamePatchSettings
from bot.database.session import DatabaseSessionManager
from bot.modules.game_patches.service import configured_games, poll_patch_updates
from bot.modules.game_patches.sources import GAMES, Patch, parse_riot, parse_steam, riot_details
from bot.web.app import create_web_app
from bot.web.oauth import create_session


class PatchSourceTests(unittest.TestCase):
    def test_riot_keeps_official_patch_metadata_and_ignores_external_links(self):
        body = """
          <a aria-label="VALORANT Patchnotes 13.11" href="/de-de/news/game-updates/valorant-patch-notes-13-11">
            <time dateTime="2026-12-01T14:00:00.000Z">datum</time>
            <div data-testid="card-description"><div>Neue <b>Karten</b> &amp; Fixes</div></div>
          </a>
          <a aria-label="VALORANT Patchnotes 13.12" href="https://example.com/de-de/news/game-updates/patch-13-12">
            <time datetime="2026-12-02T14:00:00Z">datum</time>
          </a>
        """
        [release] = parse_riot(body, GAMES["valorant"].source)
        self.assertEqual(release.title, "VALORANT Patchnotes 13.11")
        self.assertEqual(release.summary, "Neue Karten & Fixes")
        self.assertEqual(release.published_at, datetime(2026, 12, 1, 14, tzinfo=timezone.utc))
        self.assertEqual(release.url, "https://playvalorant.com/de-de/news/game-updates/valorant-patch-notes-13-11")

    def test_steam_accepts_patch_tags_and_dota_versioned_gameplay_updates(self):
        def entry(source_id, title, *, tags=None, feed="steam_community_announcements"):
            return {"gid": source_id, "title": title, "feedname": feed, "tags": tags, "date": 1795612000,
                    "contents": "[h2]Gameplay[/h2][list][*]Fixed a collision near the spawn area.[/list]"}

        payload = {"appnews": {"newsitems": [
            entry("1", "Counter-Strike 2 Update", tags=["patchnotes"]),
            entry("2", "7.42 Gameplay Update"),
            entry("3", "International results"),
            entry("4", "Fake patch", tags=["patchnotes"], feed="external"),
        ]}}
        cs2 = parse_steam(payload, GAMES["cs2"])
        self.assertEqual([item.source_id for item in cs2], ["1"])
        self.assertEqual(cs2[0].summary, "Fixed a collision near the spawn area.")
        dota2 = parse_steam(payload, GAMES["dota2"])
        self.assertEqual([item.source_id for item in dota2], ["1", "2"])
        self.assertEqual(dota2[1].url, "https://store.steampowered.com/news/externalpost/steam_community_announcements/2")

    def test_changing_only_an_unrelated_channel_does_not_move_a_watch_start_time(self):
        earlier = datetime(2026, 12, 1, tzinfo=timezone.utc)
        now = earlier + timedelta(days=1)
        saved = SimpleNamespace(default_channel_id=12, games=configured_games(12, {"valorant": 34, "cs2": None}, None, earlier))
        edited = configured_games(56, {"valorant": 34, "cs2": None}, saved, now)
        self.assertEqual(edited["valorant"]["since"], earlier.isoformat())
        self.assertEqual(edited["cs2"]["since"], now.isoformat())

    def test_patch_details_include_changes_from_different_sections(self):
        body = """<h2>Waffen</h2><ul><li>Eintrag</li><li>Die Feuerrate der Testwaffe wurde erhöht.</li></ul>
        <h2>Karten</h2><ul><li>Abdeckungen am Eingang zum Testbereich wurden verschoben.</li></ul>
        <h2>Ähnliche Artikel</h2><ul><li>Dieser Link gehört nicht zur aktuellen Patchnotiz.</li></ul>"""
        self.assertEqual(riot_details(body).splitlines(), [
            "Waffen · Die Feuerrate der Testwaffe wurde erhöht.",
            "Karten · Abdeckungen am Eingang zum Testbereich wurden verschoben.",
        ])

    def test_tldr_keeps_complete_changes_instead_of_truncating_long_entries(self):
        long_detail = " und ".join(["dieser zusätzliche Abschnitt verlängert den Eintrag"] * 8)
        body = f"""<h2>Karten</h2><p><strong>Testkarte</strong></p><ul><li>{long_detail}.</li>
        <li>Die Abdeckung am Eingang wurde versetzt. {long_detail.capitalize()}.</li></ul>
        <h2>Waffen</h2><ul><li>Feuerrate der Testwaffe 6,5 Schuss pro Sekunde ⇒ 7 Schuss pro Sekunde.</li></ul>"""
        notes = riot_details(body).splitlines()
        self.assertEqual(notes, [
            "Testkarte · Die Abdeckung am Eingang wurde versetzt.",
            "Waffen · Feuerrate der Testwaffe 6,5 Schuss pro Sekunde → 7 Schuss pro Sekunde.",
        ])

    def test_steam_tldr_removes_list_markup_and_keeps_abbreviations_intact(self):
        payload = {"appnews": {"newsitems": [{
            "gid": "1", "title": "Update", "date": 1795612000, "feedname": "steam_community_announcements",
            "tags": ["patchnotes"], "contents": "[p]Map name[/p][list][*]Fixed queued actions (e.g. Ability orders) sometimes being delayed.[/*][/list]",
        }]}}
        [release] = parse_steam(payload, GAMES["cs2"])
        self.assertEqual(release.summary, "Map name · Fixed queued actions (e.g. Ability orders) sometimes being delayed.")


class GamePatchIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = DatabaseSessionManager("sqlite+aiosqlite:///:memory:")
        await self.database.connect()
        self.addAsyncCleanup(self.database.close)
        self.channels = {}
        self.guilds = {}
        for guild_id in (101, 202):
            channels = self.channels[guild_id] = {}
            for offset in (1, 2):
                channel_id = guild_id + offset
                channel = MagicMock(spec=discord.TextChannel)
                channel.id = channel_id
                channel.name = f"patches-{offset}"
                channel.permissions_for.return_value = SimpleNamespace(view_channel=True, send_messages=True, embed_links=True)
                channel.send = AsyncMock(return_value=SimpleNamespace(jump_url=f"https://discord.com/channels/{guild_id}/{channel_id}/100"))
                channels[channel_id] = channel
            manager = SimpleNamespace(guild_permissions=SimpleNamespace(administrator=False, manage_guild=True))
            member = SimpleNamespace(guild_permissions=SimpleNamespace(administrator=False, manage_guild=False))
            self.guilds[guild_id] = SimpleNamespace(
                id=guild_id, unavailable=False, me=object(), text_channels=list(channels.values()),
                get_channel=channels.get, get_member={11: manager, 22: member}.get,
            )
        self.bot = SimpleNamespace(
            database=self.database, is_ready=lambda: True, maintenance_active=False,
            get_guild=self.guilds.get, is_guild_blocked=lambda _: False,
            settings=SimpleNamespace(),
        )
        app = create_web_app(self.database, "test-secret", bot=self.bot)
        self.latest = Patch("test", "VALORANT Patchnotes 42.1", "Die Feuerrate wurde von sechs auf sieben erhöht.",
                            GAMES["valorant"].source, datetime.now(timezone.utc))
        app["game_patch_preview"] = SimpleNamespace(get=AsyncMock(return_value=self.latest))
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.endpoint = "/api/guilds/101/patch-updates"
        self.owner = self.auth(app, "11")
        self.member = self.auth(app, "22")

    @staticmethod
    def auth(app, user_id):
        token = create_session(app, {"user": {"id": user_id}, "guilds": [{"id": "101"}]})
        return {"X-Rysio-Panel-Token": token}

    async def test_console_permissions_overrides_and_test_post(self):
        denied = await self.client.get(self.endpoint, headers=self.member)
        self.assertEqual(denied.status, 403)
        current = await self.client.get(self.endpoint, headers=self.owner)
        self.assertEqual(len((await current.json())["games"]), 4)
        body = {"default_channel_id": "102", "games": {"valorant": "103", "cs2": ""}}
        invalid = await self.client.put(self.endpoint, headers=self.owner, json={**body, "default_channel_id": "203"})
        self.assertEqual(invalid.status, 400)
        save = await self.client.put(self.endpoint, headers=self.owner, json=body)
        self.assertEqual(save.status, 200)
        games = {game["id"]: game for game in (await save.json())["games"]}
        self.assertEqual(games["valorant"]["channel_id"], "103")
        self.assertTrue(games["cs2"]["enabled"])
        self.assertFalse(games["dota2"]["enabled"])
        sample = {"game": "valorant", "channel_id": "103"}
        preview = await self.client.get(self.endpoint + "/preview?game=valorant", headers=self.owner)
        self.assertEqual((await preview.json())["notes"], [self.latest.summary])
        blocked = await self.client.post(self.endpoint + "/test", headers=self.member, json=sample)
        self.assertEqual(blocked.status, 403)
        test = await self.client.post(self.endpoint + "/test", headers=self.owner, json=sample)
        self.assertEqual((await test.json())["message_url"], "https://discord.com/channels/101/103/100")
        await_message = self.channels[101][103].send.await_args.kwargs
        self.assertEqual(await_message["embed"].footer.text, "Rysio · Testpost")
        self.assertEqual(await_message["embed"].title, "Patchnotes 42.1")
        self.assertIn("**TL;DR**", await_message["embed"].description)
        self.assertIn(self.latest.summary, await_message["embed"].description)
        self.assertFalse(await_message["allowed_mentions"].everyone)
        removed = await self.client.put(self.endpoint, headers=self.owner, json={"default_channel_id": "", "games": {}})
        self.assertEqual(removed.status, 200)
        self.assertFalse(any(game["enabled"] for game in (await removed.json())["games"]))

    async def test_poll_retries_cached_patch_once_and_skips_patches_before_subscription(self):
        now = datetime.now(timezone.utc)
        old_patch = Patch("old", "Old patch", "", GAMES["cs2"].source, now - timedelta(hours=2))
        new_patch = Patch("new", "New patch", "", GAMES["cs2"].source, now - timedelta(seconds=1))
        for guild_id in self.guilds:
            async with self.database.session() as db:
                db.add(GamePatchSettings(
                    guild_id=guild_id, default_channel_id=guild_id + 1,
                    games=configured_games(guild_id + 1, {"cs2": None}, None, now - timedelta(hours=1)),
                ))
        first = self.channels[101][102].send
        retry = self.channels[202][203].send
        retry.side_effect = [discord.HTTPException(SimpleNamespace(status=502, reason="test"), "retry"), object()]
        with patch("bot.modules.game_patches.service.fetch_patches", new=AsyncMock(side_effect=[[old_patch, new_patch], [], []])) as fetch:
            for _ in range(3):
                await poll_patch_updates(self.bot)
            self.assertEqual(fetch.await_count, 3)
        self.assertEqual(first.await_count, 1)
        self.assertEqual(retry.await_count, 2)
        self.assertEqual(retry.await_args_list[0].kwargs["nonce"], retry.await_args_list[1].kwargs["nonce"])
        self.assertEqual(first.await_args.kwargs["embed"].title, "New patch")
        async with self.database.session() as db:
            self.assertEqual(len(list(await db.scalars(select(GamePatchDelivery)))), 2)

    async def test_riot_patch_waits_if_its_article_temporarily_fails(self):
        now = datetime.now(timezone.utc)
        patch_info = Patch("new", "VALORANT Patchnotes 42.1", "Kurzbeschreibung", GAMES["valorant"].source, now)
        detailed = Patch("new", patch_info.title, "Konkrete Änderung an der Karte", patch_info.url, now)
        async with self.database.session() as db:
            db.add(GamePatchSettings(
                guild_id=101, default_channel_id=102,
                games=configured_games(102, {"valorant": None}, None, now - timedelta(minutes=5)),
            ))
        channel = self.channels[101][102]
        with (
            patch("bot.modules.game_patches.service.fetch_patches", new=AsyncMock(return_value=[patch_info])),
            patch("bot.modules.game_patches.service.enrich_patch", new=AsyncMock(side_effect=[TimeoutError(), detailed])),
        ):
            await poll_patch_updates(self.bot)
            channel.send.assert_not_awaited()
            await poll_patch_updates(self.bot)
        self.assertIn(detailed.summary, channel.send.await_args.kwargs["embed"].description)
