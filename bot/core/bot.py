from __future__ import annotations

import asyncio
import logging
import time
import traceback
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from bot.config.settings import Settings, get_settings
from bot.core.extensions import load_extensions
from bot.core.logging import configure_logging
from bot.database.session import DatabaseSessionManager
from bot.services.guild_config_service import GuildConfigService
from bot.services.localization_service import LocalizationService
from bot.services.owner_service import OwnerService
from bot.services.patch_notes_service import PatchNotesService
from bot.services.premium_service import PremiumService
from bot.web.server import WebApiServer
from bot.modules.reaction_roles.service import ReactionRoleService
from bot.modules.tickets.service import TicketService
from bot.modules.verification.service import VerificationService
from bot.utils.access import has_owner_access

logger = logging.getLogger(__name__)


class RysioCommandTree(app_commands.CommandTree):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if has_owner_access(interaction.user.id):
            return True
        if getattr(self.client, "maintenance_active", False):
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    getattr(self.client, "maintenance_message", "Rysio wird gerade gewartet. Bitte versuche es spaeter erneut."),
                    ephemeral=True,
                )
            return False
        checker = getattr(self.client, "is_guild_blocked", None)
        if interaction.guild_id is not None and checker is not None and checker(interaction.guild_id):
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "Rysio ist auf diesem Server voruebergehend deaktiviert. Bitte wende dich an den Server-Owner.",
                    ephemeral=True,
                )
            return False
        command_name = interaction.command.qualified_name.split()[0] if interaction.command else ""
        feature_key = self.client.feature_for_command(command_name)  # type: ignore[attr-defined]
        if interaction.guild_id is not None and feature_key and not self.client.is_feature_enabled(interaction.guild_id, feature_key):  # type: ignore[attr-defined]
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "Dieses Rysio-Feature wurde fuer diesen Server deaktiviert.",
                    ephemeral=True,
                )
            return False
        return True

    async def on_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        recorder = getattr(self.client, "record_system_error", None)
        if recorder is not None:
            await recorder(
                source="discord.command",
                message=f"{type(error).__name__}: {error}",
                traceback_text="".join(traceback.format_exception(type(error), error, error.__traceback__)),
                guild_id=interaction.guild_id,
            )
        await super().on_error(interaction, error)


class DCBot(commands.Bot):
    def __init__(
        self,
        *,
        settings: Settings,
        database: DatabaseSessionManager,
        localization: LocalizationService,
        guild_config: GuildConfigService,
        premium: PremiumService,
        patch_notes: PatchNotesService,
        reaction_roles: ReactionRoleService,
        tickets: TicketService,
        verification: VerificationService,
        owner_control: OwnerService,
    ) -> None:
        intents = discord.Intents.default()
        intents.guilds = True
        intents.members = settings.enable_members_intent
        intents.messages = True
        intents.message_content = settings.enable_message_content_intent
        intents.voice_states = True

        super().__init__(command_prefix=settings.bot_prefix, intents=intents, tree_cls=RysioCommandTree)

        self.settings = settings
        self.database = database
        self.localization = localization
        self.guild_config = guild_config
        self.premium = premium
        self.patch_notes = patch_notes
        self.reaction_roles = reaction_roles
        self.tickets = tickets
        self.verification = verification
        self.owner_control = owner_control
        self.web_api = WebApiServer(settings, database, bot=self)
        self._patch_notes_checked = False
        self._guild_commands_synced = False
        self._blocked_guilds: dict[int, datetime | None] = {}
        self._maintenance_active = False
        self._maintenance_message = "Rysio wird gerade gewartet. Bitte versuche es spaeter erneut."
        self._disabled_features: dict[int, set[str]] = {}
        self._activity_throttle: dict[tuple[int, str], float] = {}
        self._activity_write_count = 0

    def is_guild_blocked(self, guild_id: int) -> bool:
        if guild_id not in self._blocked_guilds:
            return False
        expires_at = self._blocked_guilds[guild_id]
        if expires_at is not None:
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= datetime.now(timezone.utc):
                self._blocked_guilds.pop(guild_id, None)
                return False
        return True

    def set_guild_blocked(self, guild_id: int, blocked: bool, expires_at: datetime | None = None) -> None:
        if blocked:
            self._blocked_guilds[guild_id] = expires_at
        else:
            self._blocked_guilds.pop(guild_id, None)

    @property
    def maintenance_active(self) -> bool:
        return self._maintenance_active

    @property
    def maintenance_message(self) -> str:
        return self._maintenance_message

    def set_maintenance(self, active: bool, message: str | None = None) -> None:
        self._maintenance_active = active
        if message:
            self._maintenance_message = message

    def is_feature_enabled(self, guild_id: int, feature_key: str) -> bool:
        return feature_key not in self._disabled_features.get(guild_id, set())

    def set_feature_enabled(self, guild_id: int, feature_key: str, enabled: bool) -> None:
        disabled = self._disabled_features.setdefault(guild_id, set())
        if enabled:
            disabled.discard(feature_key)
            if not disabled:
                self._disabled_features.pop(guild_id, None)
        else:
            disabled.add(feature_key)

    @staticmethod
    def feature_for_command(command_name: str) -> str | None:
        return {
            "tickets": "tickets",
            "verification": "verification",
            "welcome": "welcome",
            "jtc": "join_to_create",
            "notifications": "notifications",
            "stats": "stats",
            "mod": "moderation",
            "reactionroles": "reaction_roles",
            "autorole": "autoroles",
            "antispam": "antispam",
            "logs": "logs",
        }.get(command_name)

    @staticmethod
    def feature_for_component(custom_id: str) -> str | None:
        prefixes = {
            "ticket": "tickets",
            "verification": "verification",
            "reaction-role": "reaction_roles",
            "reactionroles": "reaction_roles",
        }
        lowered = custom_id.lower()
        return next((feature for prefix, feature in prefixes.items() if lowered.startswith(prefix)), None)

    async def _reject_interaction(self, interaction: discord.Interaction, message: str) -> None:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    @staticmethod
    def _event_guild_id(args: tuple[object, ...]) -> int | None:
        for value in args:
            guild_id = getattr(value, "guild_id", None)
            if guild_id is not None:
                return int(guild_id)
            guild = getattr(value, "guild", None)
            if guild is not None:
                return int(guild.id)
        return None

    def dispatch(self, event_name: str, /, *args, **kwargs) -> None:
        guild_id = self._event_guild_id(args)
        if event_name == "interaction" and args and isinstance(args[0], discord.Interaction):
            interaction = args[0]
            if interaction.guild_id is not None and not has_owner_access(interaction.user.id):
                if interaction.type in {discord.InteractionType.component, discord.InteractionType.modal_submit}:
                    if self._maintenance_active:
                        asyncio.create_task(self._reject_interaction(interaction, self._maintenance_message))
                        return
                    custom_id = str((interaction.data or {}).get("custom_id", ""))
                    feature_key = self.feature_for_component(custom_id)
                    if feature_key and not self.is_feature_enabled(interaction.guild_id, feature_key):
                        asyncio.create_task(
                            self._reject_interaction(interaction, "Dieses Rysio-Feature wurde fuer diesen Server deaktiviert.")
                        )
                        return
        if event_name not in {"interaction", "guild_remove"} and guild_id is not None and self._maintenance_active:
            return
        if event_name not in {"interaction", "guild_remove"} and guild_id is not None and self.is_guild_blocked(guild_id):
            return
        activity = self._activity_payload(event_name, args)
        if activity is not None:
            activity_guild_id, event_type, summary, user_id, channel_id = activity
            throttle_key = (activity_guild_id, event_type)
            now = time.monotonic()
            if now - self._activity_throttle.get(throttle_key, 0.0) >= 30:
                self._activity_throttle[throttle_key] = now
                asyncio.create_task(
                    self._record_activity(
                        guild_id=activity_guild_id,
                        event_type=event_type,
                        summary=summary,
                        user_id=user_id,
                        channel_id=channel_id,
                    )
                )
        super().dispatch(event_name, *args, **kwargs)

    @staticmethod
    def _activity_payload(
        event_name: str,
        args: tuple[object, ...],
    ) -> tuple[int, str, str, int | None, int | None] | None:
        if not args:
            return None
        value = args[0]
        if event_name == "message" and isinstance(value, discord.Message):
            if value.guild is None or value.author.bot:
                return None
            return value.guild.id, "message", f"Nachricht in #{value.channel.name}", value.author.id, value.channel.id
        if event_name == "interaction" and isinstance(value, discord.Interaction):
            if value.guild_id is None:
                return None
            command_name = value.command.qualified_name if value.command else "Interaktion"
            channel_name = getattr(value.channel, "name", "unbekannt")
            return value.guild_id, "command", f"/{command_name} in #{channel_name}", value.user.id, value.channel_id
        if event_name in {"member_join", "member_remove"} and isinstance(value, discord.Member):
            label = "Mitglied beigetreten" if event_name == "member_join" else "Mitglied hat den Server verlassen"
            return value.guild.id, event_name, f"{label}: {value}", value.id, None
        if event_name == "voice_state_update" and isinstance(value, discord.Member):
            channel = getattr(args[2], "channel", None) if len(args) > 2 else None
            summary = f"Voice-Aktivitaet: {value}"
            if channel is not None:
                summary += f" in {channel.name}"
            return value.guild.id, "voice", summary, value.id, getattr(channel, "id", None)
        return None

    async def _record_activity(
        self,
        *,
        guild_id: int,
        event_type: str,
        summary: str,
        user_id: int | None,
        channel_id: int | None,
    ) -> None:
        from bot.database.repositories.admin_repo import AdminRepository
        from bot.database.repositories.guild_repo import GuildRepository

        try:
            async with self.database.session() as session:
                await GuildRepository(session).ensure_guild(guild_id, self.settings.default_language)
                repo = AdminRepository(session)
                await repo.add_activity(
                    guild_id=guild_id,
                    event_type=event_type,
                    summary=summary,
                    user_id=user_id,
                    channel_id=channel_id,
                )
                self._activity_write_count += 1
                if self._activity_write_count % 100 == 0:
                    await repo.prune_monitoring_data()
        except Exception:
            logger.exception("Could not persist guild activity")

    async def record_system_error(
        self,
        *,
        source: str,
        message: str,
        traceback_text: str | None = None,
        guild_id: int | None = None,
    ) -> None:
        from bot.database.repositories.admin_repo import AdminRepository
        from bot.database.repositories.guild_repo import GuildRepository

        try:
            async with self.database.session() as session:
                if guild_id is not None:
                    await GuildRepository(session).ensure_guild(guild_id, self.settings.default_language)
                await AdminRepository(session).record_error(
                    source=source,
                    message=message,
                    traceback_text=traceback_text,
                    guild_id=guild_id,
                )
        except Exception:
            logger.exception("Could not persist system error")

    async def on_error(self, event_method: str, /, *args, **kwargs) -> None:
        guild_id = self._event_guild_id(args)
        error_traceback = traceback.format_exc()
        await self.record_system_error(
            source=f"discord.event.{event_method}",
            message=error_traceback.strip().splitlines()[-1] if error_traceback.strip() else "Discord event error",
            traceback_text=error_traceback,
            guild_id=guild_id,
        )
        await super().on_error(event_method, *args, **kwargs)

    async def setup_hook(self) -> None:
        await self.database.connect()
        from bot.database.repositories.admin_repo import AdminRepository

        async with self.database.session() as session:
            admin_repo = AdminRepository(session)
            restrictions = await admin_repo.list_active_restrictions()
            self._blocked_guilds = {entry.guild_id: entry.expires_at for entry in restrictions}
            maintenance = await admin_repo.get_maintenance()
            if maintenance is not None:
                self.set_maintenance(maintenance.active, maintenance.message)
            self._disabled_features = await admin_repo.list_disabled_features()
        await self.web_api.start()
        await self.owner_control.load()
        await load_extensions(self)
        await self.reaction_roles.restore_views(self)
        await self.tickets.restore_views(self)
        await self.verification.restore_views(self)
        await self.tree.sync()
        logger.info("Global application commands synced")

    async def on_ready(self) -> None:
        await self.change_presence(activity=discord.Game(name="rysio.app"))
        logger.info(self.localization.translate("bot.ready", user=str(self.user)))
        if not self._guild_commands_synced:
            self._guild_commands_synced = True
            for guild in self.guilds:
                await self.tree.sync(guild=guild)
            logger.info("Guild application commands synced")
        if not self._patch_notes_checked:
            self._patch_notes_checked = True
            await self.patch_notes.publish_for_all_guilds(self)

    async def close(self) -> None:
        await self.web_api.close()
        await self.database.close()
        await super().close()


def create_bot() -> DCBot:
    settings = get_settings()
    configure_logging(settings.log_level)

    database = DatabaseSessionManager(settings.database_url)
    localization = LocalizationService(default_language=settings.default_language)
    guild_config = GuildConfigService(default_language=settings.default_language)
    premium = PremiumService()
    patch_notes = PatchNotesService()
    reaction_roles = ReactionRoleService()
    tickets = TicketService()
    verification = VerificationService()
    owner_control = OwnerService()

    return DCBot(
        settings=settings,
        database=database,
        localization=localization,
        guild_config=guild_config,
        premium=premium,
        patch_notes=patch_notes,
        reaction_roles=reaction_roles,
        tickets=tickets,
        verification=verification,
        owner_control=owner_control,
    )
