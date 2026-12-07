import json
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import discord
from PIL import Image
from sqlalchemy import create_engine, text

from bot.database.session import DatabaseSessionManager
from bot.modules.welcome.cog import WelcomeGroup
from bot.modules.welcome.service import (
    WELCOME_STYLE_MADANINE, WELCOME_STYLE_NEON, WELCOME_STYLE_RYSIO, WELCOME_STYLE_SUKRU,
    render_welcome_message, send_welcome_message,
)
from bot.services.guild_config_service import GuildConfigService
from bot.web.app import delete_welcome_settings, save_welcome_settings


class WelcomeSettingsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = DatabaseSessionManager("sqlite+aiosqlite:///:memory:")
        await self.database.connect()
        self.addAsyncCleanup(self.database.close)
        self.config = GuildConfigService()
        self.channel = Mock(spec=discord.TextChannel, id=22)
        self.channel.name = "willkommen"
        self.channel.permissions_for.return_value = SimpleNamespace(
            view_channel=True, send_messages=True, embed_links=True, attach_files=True,
        )
        self.guild = SimpleNamespace(
            id=122, name="Nordlicht", me=object(), get_channel=lambda channel_id: self.channel if channel_id == 22 else None,
        )
        self.bot = SimpleNamespace(
            database=self.database, guild_config=self.config, premium=SimpleNamespace(has_feature=lambda *args: False),
        )
        for name, result in [("_get_authorized_guild", self.guild), ("_session_can_manage_guild", True)]:
            mocked = patch(f"bot.web.app.{name}", new_callable=AsyncMock, return_value=result)
            mocked.start()
            self.addCleanup(mocked.stop)

    def request(self, payload):
        return SimpleNamespace(app={"bot": self.bot}, json=AsyncMock(return_value=payload))

    async def test_old_client_and_pause_keep_saved_message(self):
        saved = await save_welcome_settings(self.request({
            "welcome_channel_id": "22", "welcome_style": "rysio_card",
            "enabled": True, "welcome_message": "  Hallo {user} auf {server}! ",
        }))
        self.assertEqual(saved.status, 200)
        self.assertEqual(json.loads(saved.body)["welcome"]["welcome_message"], "Hallo {user} auf {server}!")

        old_client = await save_welcome_settings(self.request({
            "welcome_channel_id": "22", "welcome_style": "neon_card",
        }))
        self.assertEqual(old_client.status, 200)
        self.assertTrue(json.loads(old_client.body)["welcome"]["enabled"])
        self.assertEqual(json.loads(old_client.body)["welcome"]["welcome_message"], "Hallo {user} auf {server}!")

        paused = await save_welcome_settings(self.request({"welcome_channel_id": "22", "enabled": False}))
        self.assertEqual(paused.status, 200)
        self.assertFalse(json.loads(paused.body)["welcome"]["enabled"])
        self.assertEqual(json.loads(paused.body)["welcome"]["welcome_channel_id"], "22")

        reset = await delete_welcome_settings(self.request({}))
        self.assertEqual(reset.status, 200)
        fresh = await self.config.get_settings(self.database, self.guild.id)
        self.assertIsNone(fresh.welcome_channel_id)
        self.assertIsNone(fresh.welcome_message)

    async def test_validates_enabled_text_and_channel_permissions(self):
        for payload in [
            {"enabled": "false"},
            {"welcome_message": None},
            {"welcome_message": "x" * 1001},
            {"enabled": True, "welcome_channel_id": ""},
        ]:
            response = await save_welcome_settings(self.request(payload))
            self.assertEqual(response.status, 400)
        self.channel.permissions_for.return_value.attach_files = False
        denied = await save_welcome_settings(self.request({"welcome_channel_id": "22"}))
        self.assertEqual(denied.status, 400)
        self.assertEqual(json.loads(denied.body)["error"], "missing_welcome_channel_permissions")
        paused = await save_welcome_settings(self.request({"welcome_channel_id": "22", "enabled": False}))
        self.assertEqual(paused.status, 200)

    async def test_sends_formatted_message_without_mass_mentions(self):
        member = SimpleNamespace(id=42, mention="<@42>", guild=SimpleNamespace(name="Nordlicht", member_count=7, id=122))
        channel = SimpleNamespace(send=AsyncMock())
        with patch("bot.modules.welcome.service.build_rysio_welcome_card", new_callable=AsyncMock, return_value=BytesIO(b"card")):
            await send_welcome_message(
                self.bot, member, channel=channel, message="Hi {user}, willkommen auf {server}! @everyone",
            )
        call = channel.send.await_args.kwargs
        self.assertEqual(call["content"], "Hi <@42>, willkommen auf Nordlicht! @everyone")
        self.assertEqual(call["allowed_mentions"].to_dict(), {"parse": [], "users": [42]})
        self.assertLessEqual(len(render_welcome_message("{server}" * 100, "", "🦊" * 80).encode("utf-16-le")), 4000)

    async def test_cards_can_be_saved_and_send_a_png(self):
        avatar = BytesIO()
        Image.new("RGB", (256, 256), "#206140").save(avatar, "PNG")
        asset = Mock()
        asset.replace.return_value.read = AsyncMock(return_value=avatar.getvalue())
        member = SimpleNamespace(
            id=42, mention="<@42>", display_name="Langer Discord-Name " * 4,
            guild=SimpleNamespace(name="Community", member_count=326, id=122), display_avatar=asset,
        )
        channel = SimpleNamespace(send=AsyncMock())
        styles = (
            (WELCOME_STYLE_RYSIO, (586, 394), False),
            (WELCOME_STYLE_NEON, (268, 265), False),
            (WELCOME_STYLE_MADANINE, (605, 400), True),
            (WELCOME_STYLE_SUKRU, (693, 400), True),
        )
        for style, avatar_center, premium_required in styles:
            with self.subTest(style=style):
                payload = {"welcome_channel_id": "22", "welcome_style": style}
                self.bot.premium.has_feature = lambda *_: False
                saved = await save_welcome_settings(self.request(payload))
                if premium_required:
                    self.assertEqual(saved.status, 403)
                    self.bot.premium.has_feature = lambda *_: True
                    saved = await save_welcome_settings(self.request(payload))
                self.assertEqual(saved.status, 200)
                self.assertEqual(json.loads(saved.body)["welcome"]["welcome_style"], style)

                await send_welcome_message(self.bot, member, channel=channel, style=style)
                file = channel.send.await_args.kwargs["file"]
                with Image.open(BytesIO(file.fp.read())) as preview:
                    self.assertEqual(preview.size, (1200, 540))
                    self.assertEqual(preview.format, "PNG")
                    self.assertEqual(preview.getpixel(avatar_center), (32, 97, 64))

    async def test_discord_setup_defaults_to_rysio_and_remembers_an_explicit_style(self):
        interaction = SimpleNamespace(
            client=self.bot, guild=self.guild, user=object(), response=SimpleNamespace(send_message=AsyncMock()),
        )
        group = WelcomeGroup()
        with patch("bot.modules.welcome.cog.can_manage_guild", return_value=True):
            await group.setup.callback(group, interaction, self.channel)
            settings = await self.config.get_settings(self.database, self.guild.id)
            self.assertEqual(settings.welcome_style, WELCOME_STYLE_RYSIO)
            await group.setup.callback(group, interaction, self.channel, SimpleNamespace(value=WELCOME_STYLE_NEON))
            await group.setup.callback(group, interaction, self.channel)
            settings = await self.config.get_settings(self.database, self.guild.id)
            self.assertEqual(settings.welcome_style, WELCOME_STYLE_NEON)

    def test_existing_database_gains_nullable_column(self):
        engine = create_engine("sqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE verification_settings (guild_id BIGINT PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE guild_settings (guild_id BIGINT PRIMARY KEY, welcome_channel_id BIGINT)"))
                connection.execute(text("INSERT INTO guild_settings VALUES (122, 22)"))
                DatabaseSessionManager._run_bootstrap_migrations(connection)
                DatabaseSessionManager._run_bootstrap_migrations(connection)
                row = connection.execute(text("SELECT welcome_channel_id, welcome_message FROM guild_settings")).one()
                self.assertEqual(tuple(row), (22, None))
        finally:
            engine.dispose()
