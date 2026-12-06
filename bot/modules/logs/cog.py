from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from bot.modules.logs.service import LogService
from bot.utils.access import can_manage_guild


class LogsGroup(app_commands.Group):
    def __init__(self, service: LogService) -> None:
        super().__init__(name="logs", description="Moderationsprotokoll verwalten")
        self._service = service

    @app_commands.command(name="status", description="Zeigt den Status des Moderationsprotokolls.")
    async def status(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message("Das geht nur in einem Server.", ephemeral=True)
            return

        settings = await interaction.client.guild_config.get_settings(  # type: ignore[attr-defined]
            interaction.client.database,
            interaction.guild.id,
        )
        language = await interaction.client.guild_config.get_language(  # type: ignore[attr-defined]
            interaction.client.database,
            interaction.guild.id,
        )
        if settings is None or not settings.logs_enabled:
            message = interaction.client.localization.translate("logs.status_disabled", language=language)  # type: ignore[attr-defined]
            await interaction.response.send_message(message, ephemeral=True)
            return

        count = await self._service.get_log_count(interaction.client, interaction.guild.id)
        message = interaction.client.localization.translate(  # type: ignore[attr-defined]
            "logs.status_enabled",
            language=language,
            count=count,
        )
        await interaction.response.send_message(message, ephemeral=True)

    @app_commands.command(name="setup", description="Aktiviert das Moderationsprotokoll für diesen Server.")
    async def setup(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message("Das geht nur in einem Server.", ephemeral=True)
            return

        if not can_manage_guild(interaction.client, interaction.user):
            await interaction.response.send_message("Dafuer brauchst du Server-verwalten-Rechte.", ephemeral=True)
            return

        await interaction.client.guild_config.ensure_guild(  # type: ignore[attr-defined]
            interaction.client.database,
            interaction.guild.id,
        )
        await interaction.client.guild_config.set_logs(  # type: ignore[attr-defined]
            interaction.client.database,
            interaction.guild.id,
            True,
            None,
        )
        language = await interaction.client.guild_config.get_language(  # type: ignore[attr-defined]
            interaction.client.database,
            interaction.guild.id,
        )
        message = interaction.client.localization.translate("logs.setup_success", language=language)  # type: ignore[attr-defined]
        await interaction.response.send_message(message, ephemeral=True)

    @app_commands.command(name="disable", description="Deaktiviert das Moderationsprotokoll.")
    async def disable(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message("Das geht nur in einem Server.", ephemeral=True)
            return

        if not can_manage_guild(interaction.client, interaction.user):
            await interaction.response.send_message("Dafuer brauchst du Server-verwalten-Rechte.", ephemeral=True)
            return

        await interaction.client.guild_config.ensure_guild(  # type: ignore[attr-defined]
            interaction.client.database,
            interaction.guild.id,
        )
        await interaction.client.guild_config.set_logs(  # type: ignore[attr-defined]
            interaction.client.database,
            interaction.guild.id,
            False,
            None,
        )
        language = await interaction.client.guild_config.get_language(  # type: ignore[attr-defined]
            interaction.client.database,
            interaction.guild.id,
        )
        message = interaction.client.localization.translate("logs.disabled", language=language)  # type: ignore[attr-defined]
        await interaction.response.send_message(message, ephemeral=True)


class LogsCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._service = LogService()
        self.bot.tree.add_command(LogsGroup(self._service))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(LogsCog(bot))
