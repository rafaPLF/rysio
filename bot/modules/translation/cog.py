from __future__ import annotations

from io import BytesIO

import discord
from discord import app_commands
from discord.ext import commands

from bot.database.repositories.admin_repo import AdminRepository
from bot.database.repositories.premium_repo import PremiumRepository
from bot.modules.translation.service import (
    FEATURE_KEY,
    LANGUAGES,
    MAX_INPUT_LENGTH,
    MISSING_API_KEY_MESSAGE,
    PREMIUM_FEATURE,
    DeepLProvider,
    Translation,
    TranslationError,
    TranslationProvider,
    locale_target,
    source_label,
)

RYSIO_BLUE = 0x5B88FF
LayoutView = getattr(discord.ui, "LayoutView", None)
TranslationViewBase = LayoutView or discord.ui.View


class TranslationCog(commands.Cog):
    def __init__(self, bot: commands.Bot, provider: TranslationProvider) -> None:
        self.bot = bot
        self.provider = provider
        self.cooldown = commands.CooldownMapping.from_cooldown(3, 15, lambda interaction: interaction.user.id)
        self.context_menu = app_commands.ContextMenu(
            name="Translate with Rysio",
            callback=self.translate_message,
            allowed_contexts=app_commands.AppCommandContext(guild=True, dm_channel=False, private_channel=False),
        )

    async def cog_load(self) -> None:
        self.bot.tree.add_command(self.context_menu)

    async def cog_unload(self) -> None:
        self.bot.tree.remove_command(self.context_menu.name, type=self.context_menu.type)

    @app_commands.command(name="translate", description="Translate text privately with DeepL.")
    @app_commands.guild_only()
    @app_commands.describe(text="Text to translate", target="Target language (defaults to your Discord language)")
    @app_commands.choices(target=[app_commands.Choice(name=name, value=code) for code, name in LANGUAGES.items()])
    async def translate_command(
        self,
        interaction: discord.Interaction,
        text: app_commands.Range[str, 1, MAX_INPUT_LENGTH],
        target: str | None = None,
    ) -> None:
        await self.start_translation(interaction, text, target or locale_target(interaction.locale.value))

    async def translate_message(self, interaction: discord.Interaction, message: discord.Message) -> None:
        await self.start_translation(interaction, message.content, locale_target(interaction.locale.value))

    async def start_translation(self, interaction: discord.Interaction, text: str, target: str) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        text = text.strip()
        try:
            await self.show_translation(interaction, text, target)
        except TranslationError as error:
            await interaction.edit_original_response(content=str(error), allowed_mentions=discord.AllowedMentions.none())

    async def show_translation(
        self,
        interaction: discord.Interaction,
        text: str,
        target: str,
        *,
        view: TranslationView | None = None,
    ) -> None:
        if not text:
            raise TranslationError("This message has no text to translate.")
        if len(text) > MAX_INPUT_LENGTH:
            raise TranslationError(f"Translate up to {MAX_INPUT_LENGTH:,} characters at a time.")
        if target not in LANGUAGES:
            raise TranslationError("Choose a supported target language.")
        guild_id = interaction.guild_id
        if guild_id is None:
            raise TranslationError("Translation is available on Discord servers.")
        if self.bot.maintenance_active or self.bot.is_guild_blocked(guild_id):
            raise TranslationError("Translation is unavailable on this server right now.")
        async with self.bot.database.session() as session:
            plan = await PremiumRepository(session).get_active_plan(guild_id)
            if not self.bot.premium.has_feature(plan, PREMIUM_FEATURE):
                raise TranslationError("Translation is available on Rysio Premium servers.")
            enabled = await AdminRepository(session).is_feature_enabled(guild_id, FEATURE_KEY, default=False)
        if not enabled:
            raise TranslationError("Ask a server admin to enable Translation in the Rysio Console.")
        if not self.provider.available:
            raise TranslationError(MISSING_API_KEY_MESSAGE)
        if self.cooldown.update_rate_limit(interaction) is not None:
            raise TranslationError("You can request three translations every 15 seconds. Try again shortly.")

        result = await self.provider.translate(text, target)
        if view is None:
            view = TranslationView(self, interaction.user.id, text, target)
        embed, attachments = view.render(result, target)
        await interaction.edit_original_response(
            view=view, attachments=attachments, allowed_mentions=discord.AllowedMentions.none(),
            **({"embed": embed} if embed is not None else {}),
        )
        view.target = target


class TranslationView(TranslationViewBase):
    def __init__(self, cog: TranslationCog, user_id: int, text: str, target: str) -> None:
        super().__init__(timeout=180)
        self.cog = cog
        self.user_id = user_id
        self.text = text
        self.busy = False
        self.target = target
        self.language = discord.ui.Select(
            placeholder="Change language",
            custom_id="rysio:translate:language",
            options=[discord.SelectOption(label=name, value=code) for code, name in LANGUAGES.items()],
        )
        self.language.callback = self.change_language
        if LayoutView is None:
            self.add_item(self.language)
        else:
            self.result = discord.ui.TextDisplay(" ")
            self.direction = discord.ui.TextDisplay(" ")
            self.actions = discord.ui.ActionRow(self.language)
            self.card = discord.ui.Container(accent_colour=RYSIO_BLUE)
            self.add_item(self.card)

    def render(self, result: Translation, target: str) -> tuple[discord.Embed | None, list[discord.File]]:
        output = discord.utils.escape_markdown(discord.utils.escape_mentions(result.text))
        direction = f"{source_label(result.source)} → {LANGUAGES[target]}"
        attachments = []
        if len(output) > 3900:
            attachments.append(discord.File(BytesIO(result.text.encode()), filename="translation.txt"))
            output = output[:3850].rstrip() + "…"
        short = len(output) <= 90 and "\n" not in output

        if LayoutView is None:
            embed = discord.Embed(
                title=output if short else None, description=None if short else output, colour=RYSIO_BLUE,
            )
            embed.set_footer(text=direction)
            return embed, attachments

        self.result.content = f"### {output}" if short else output
        self.direction.content = f"-# {direction}"
        self.card.clear_items()
        self.card.add_item(self.result).add_item(self.direction)
        if attachments:
            self.card.add_item(discord.ui.File("attachment://translation.txt"))
        self.card.add_item(discord.ui.Separator()).add_item(self.actions)
        return None, attachments

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.user_id == interaction.user.id:
            return True
        await interaction.response.send_message("This translation belongs to another user.", ephemeral=True)
        return False

    async def on_timeout(self) -> None:
        self.text = ""

    async def change_language(self, interaction: discord.Interaction) -> None:
        target = self.language.values[0]
        if target == self.target:
            await interaction.response.defer()
            return
        if self.busy:
            await interaction.response.send_message("A translation is already in progress.", ephemeral=True)
            return
        self.busy = True
        try:
            await interaction.response.defer()
            await self.cog.show_translation(interaction, self.text, target, view=self)
        except TranslationError as error:
            await interaction.followup.send(str(error), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        finally:
            self.busy = False


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TranslationCog(bot, DeepLProvider(bot.settings.deepl_api_key)))
