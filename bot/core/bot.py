from __future__ import annotations

import logging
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

logger = logging.getLogger(__name__)


class RysioCommandTree(app_commands.CommandTree):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        checker = getattr(self.client, "is_guild_blocked", None)
        if interaction.guild_id is None or checker is None or not checker(interaction.guild_id):
            return True
        if not interaction.response.is_done():
            await interaction.response.send_message(
                "Rysio ist auf diesem Server voruebergehend deaktiviert. Bitte wende dich an den Server-Owner.",
                ephemeral=True,
            )
        return False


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
        if event_name not in {"interaction", "guild_remove"} and guild_id is not None and self.is_guild_blocked(guild_id):
            return
        super().dispatch(event_name, *args, **kwargs)

    async def setup_hook(self) -> None:
        await self.database.connect()
        from bot.database.repositories.admin_repo import AdminRepository

        async with self.database.session() as session:
            restrictions = await AdminRepository(session).list_active_restrictions()
            self._blocked_guilds = {entry.guild_id: entry.expires_at for entry in restrictions}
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
