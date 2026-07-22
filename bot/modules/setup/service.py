from __future__ import annotations

import discord


class SetupMessageService:
    CREATOR_USER_ID = 727980706575286323

    async def send_welcome_message(self, bot: discord.Client, guild: discord.Guild, channel: discord.abc.Messageable) -> None:
        from bot.modules.rysio.cog import RysioInfoView

        language = await bot.guild_config.get_language(bot.database, guild.id)  # type: ignore[attr-defined]

        embed = discord.Embed(
            title=bot.localization.translate("rysio.welcome_title", language=language),  # type: ignore[attr-defined]
            description=bot.localization.translate("rysio.welcome_description", language=language),  # type: ignore[attr-defined]
            color=discord.Color.blurple(),
        )
        embed.add_field(
            name=bot.localization.translate("rysio.help_field_title", language=language),  # type: ignore[attr-defined]
            value=bot.localization.translate("rysio.help_field_value", language=language),  # type: ignore[attr-defined]
            inline=False,
        )
        embed.add_field(
            name=bot.localization.translate("rysio.features_field_title", language=language),  # type: ignore[attr-defined]
            value=bot.localization.translate("rysio.features_field_value", language=language),  # type: ignore[attr-defined]
            inline=False,
        )
        embed.add_field(
            name=bot.localization.translate("rysio.contact_field_title", language=language),  # type: ignore[attr-defined]
            value=bot.localization.translate(
                "rysio.contact_field_value",
                language=language,
                creator=f"<@{self.CREATOR_USER_ID}>",
            ),  # type: ignore[attr-defined]
            inline=False,
        )
        embed.add_field(
            name=bot.localization.translate("rysio.website_field_title", language=language),  # type: ignore[attr-defined]
            value=bot.localization.translate("rysio.website_field_value", language=language),  # type: ignore[attr-defined]
            inline=False,
        )
        await channel.send(embed=embed, view=RysioInfoView())

    async def send_join_prompt(self, bot: discord.Client, guild: discord.Guild, channel: discord.abc.Messageable) -> None:
        language = await bot.guild_config.get_language(bot.database, guild.id)  # type: ignore[attr-defined]
        embed = discord.Embed(
            title=bot.localization.translate("rysio.join_title", language=language),  # type: ignore[attr-defined]
            description=bot.localization.translate(  # type: ignore[attr-defined]
                "rysio.join_description",
                language=language,
                guild_name=guild.name,
            ),
            color=discord.Color.from_rgb(75, 133, 255),
        )
        if bot.user is not None:
            embed.set_thumbnail(url=bot.user.display_avatar.url)
        embed.add_field(
            name=bot.localization.translate("rysio.join_field_title", language=language),  # type: ignore[attr-defined]
            value=bot.localization.translate("rysio.join_field_value", language=language),  # type: ignore[attr-defined]
            inline=False,
        )
        embed.add_field(
            name=bot.localization.translate("rysio.console_field_title", language=language),  # type: ignore[attr-defined]
            value="[console.rysio.app](https://console.rysio.app)",
            inline=False,
        )
        embed.set_footer(text=bot.localization.translate("rysio.join_footer", language=language))  # type: ignore[attr-defined]

        view = discord.ui.View()
        view.add_item(
            discord.ui.Button(
                label=bot.localization.translate("rysio.console_button", language=language),  # type: ignore[attr-defined]
                style=discord.ButtonStyle.link,
                url="https://console.rysio.app",
            )
        )
        await channel.send(embed=embed, view=view)
