from __future__ import annotations

import json
import re
import unicodedata

import discord

from bot.utils.access import can_manage_guild, can_use_moderation


MAX_OPEN_TICKETS_PER_USER = 3


def _slugify_ticket_username(name: str) -> str:
    normalized = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    collapsed = re.sub(r"[^a-zA-Z0-9]+", "-", normalized.lower()).strip("-")
    return collapsed or "user"


def _get_panel_category_ids(panel) -> list[int]:
    if getattr(panel, "category_ids_json", None):
        try:
            raw_values = json.loads(panel.category_ids_json)
        except json.JSONDecodeError:
            raw_values = []
        if isinstance(raw_values, list):
            parsed: list[int] = []
            for value in raw_values:
                try:
                    parsed.append(int(value))
                except (TypeError, ValueError):
                    continue
            if parsed:
                return parsed
    if getattr(panel, "category_id", None):
        return [int(panel.category_id)]
    return []


def _get_panel_topic_options(panel) -> list[str]:
    raw_value = getattr(panel, "topic_options_json", None)
    if not raw_value:
        return []
    try:
        parsed = json.loads(raw_value)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    topics: list[str] = []
    for value in parsed:
        topic = str(value).strip()
        if topic and topic not in topics:
            topics.append(topic)
    return topics[:25]


def _get_panel_topic_routes(panel) -> dict[str, dict[str, int | None]]:
    raw_value = getattr(panel, "topic_routes_json", None)
    if not raw_value:
        return {}
    try:
        parsed = json.loads(raw_value)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, list):
        return {}

    routes: dict[str, dict[str, int | None]] = {}
    for entry in parsed:
        if not isinstance(entry, dict):
            continue
        topic = str(entry.get("topic", "")).strip()
        if not topic:
            continue

        category_id: int | None = None
        support_role_id: int | None = None
        raw_category_id = entry.get("category_id")
        raw_support_role_id = entry.get("support_role_id")
        try:
            if raw_category_id not in (None, "", "null"):
                category_id = int(raw_category_id)
        except (TypeError, ValueError):
            category_id = None
        try:
            if raw_support_role_id not in (None, "", "null"):
                support_role_id = int(raw_support_role_id)
        except (TypeError, ValueError):
            support_role_id = None

        routes[topic] = {
            "category_id": category_id,
            "support_role_id": support_role_id,
        }
    return routes


def _resolve_panel_categories(guild: discord.Guild, panel) -> list[discord.CategoryChannel]:
    categories: list[discord.CategoryChannel] = []
    for category_id in _get_panel_category_ids(panel):
        category = guild.get_channel(category_id)
        if isinstance(category, discord.CategoryChannel):
            categories.append(category)
    return categories


async def _create_ticket_from_panel(
    interaction: discord.Interaction,
    panel,
    *,
    category: discord.CategoryChannel | None = None,
    selected_topic: str | None = None,
) -> tuple[discord.TextChannel | None, str | None]:
    from bot.database.repositories.ticket_repo import TicketRepository

    if interaction.guild is None:
        return None, "Das geht nur in einem Server."

    language = await interaction.client.guild_config.get_language(  # type: ignore[attr-defined]
        interaction.client.database,
        interaction.guild.id,
    )
    support_role = interaction.guild.get_role(panel.support_role_id) if panel.support_role_id else None
    topic_route = _get_panel_topic_routes(panel).get(selected_topic or "")
    if topic_route and topic_route.get("support_role_id"):
        routed_role = interaction.guild.get_role(int(topic_route["support_role_id"]))
        if isinstance(routed_role, discord.Role):
            support_role = routed_role
    bot_member = interaction.guild.me or interaction.guild.get_member(interaction.client.user.id)  # type: ignore[attr-defined]
    if bot_member is None:
        return None, "Bot-Mitglied konnte nicht gefunden werden."

    overwrites: dict[discord.abc.Snowflake, discord.PermissionOverwrite] = {
        interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
        interaction.user: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
        ),
        bot_member: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            manage_channels=True,
            manage_messages=True,
        ),
    }
    if support_role is not None:
        overwrites[support_role] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
        )

    async with interaction.client.database.session() as session:  # type: ignore[attr-defined]
        repo = TicketRepository(session)
        open_ticket_count = await repo.count_open_tickets_for_user(interaction.guild.id, interaction.user.id)
        if open_ticket_count >= MAX_OPEN_TICKETS_PER_USER:
            message = interaction.client.localization.translate(  # type: ignore[attr-defined]
                "tickets.already_open",
                language=language,
                limit=MAX_OPEN_TICKETS_PER_USER,
            )
            return None, message

        ticket_number = open_ticket_count + 1
        username_slug = _slugify_ticket_username(interaction.user.name)
        channel_name = f"ticket-{username_slug}-{ticket_number}"[:90].rstrip("-")
        ticket_channel = await interaction.guild.create_text_channel(
            name=channel_name,
            category=category,
            overwrites=overwrites,
            reason=f"Ticket for {interaction.user}",
        )
        ticket = await repo.create_ticket(
            interaction.guild.id,
            ticket_channel.id,
            interaction.user.id,
            panel.id if panel else None,
            selected_topic=selected_topic,
        )

    ticket_service = interaction.client.tickets  # type: ignore[attr-defined]
    content = panel.welcome_message if panel and panel.welcome_message else interaction.client.localization.translate(  # type: ignore[attr-defined]
        "tickets.created_channel_message",
        language=language,
        user=interaction.user.mention,
    )
    if selected_topic:
        content = f"{content}\n\n**Thema:** `{selected_topic}`"
    await ticket_channel.send(
        content,
        embed=ticket_service.build_ticket_status_embed(ticket),
        view=TicketManageView(),
    )
    return ticket_channel, None


class TicketCategorySelect(discord.ui.Select):
    def __init__(self, panel, categories: list[discord.CategoryChannel], selected_topic: str | None = None) -> None:
        self.panel = panel
        self.selected_topic = selected_topic
        options = [
            discord.SelectOption(
                label=category.name[:100],
                value=str(category.id),
                description=f"Ticket in {category.name} erstellen"[:100],
            )
            for category in categories[:25]
        ]
        super().__init__(
            placeholder="Kategorie waehlen",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="tickets:category_select",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message("Das geht nur in einem Server.", ephemeral=True)
            return
        language = await interaction.client.guild_config.get_language(  # type: ignore[attr-defined]
            interaction.client.database,
            interaction.guild.id,
        )
        category = interaction.guild.get_channel(int(self.values[0]))
        if not isinstance(category, discord.CategoryChannel):
            await interaction.response.send_message(
                interaction.client.localization.translate("tickets.category_not_found", language=language),  # type: ignore[attr-defined]
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        ticket_channel, error = await _create_ticket_from_panel(
            interaction,
            self.panel,
            category=category,
            selected_topic=self.selected_topic,
        )
        if error:
            await interaction.followup.send(error, ephemeral=True)
            return
        response = interaction.client.localization.translate(  # type: ignore[attr-defined]
            "tickets.created_success",
            language=language,
            channel=ticket_channel.mention,
        )
        await interaction.followup.send(response, ephemeral=True)


class TicketCategorySelectView(discord.ui.View):
    def __init__(self, panel, categories: list[discord.CategoryChannel], selected_topic: str | None = None) -> None:
        super().__init__(timeout=180)
        self.add_item(TicketCategorySelect(panel, categories, selected_topic=selected_topic))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        from bot.utils.access import allow_guild_interaction

        return await allow_guild_interaction(interaction, feature_key="tickets")


class TicketTopicSelect(discord.ui.Select):
    def __init__(self, panel, topics: list[str], categories: list[discord.CategoryChannel]) -> None:
        self.panel = panel
        self.categories = categories
        self.topics = topics
        options = [
            discord.SelectOption(
                label=topic[:100],
                value=topic,
                description=f"Ticket zum Thema {topic}"[:100],
            )
            for topic in topics[:25]
        ]
        super().__init__(
            placeholder="Thema waehlen",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="tickets:topic_select",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message("Das geht nur in einem Server.", ephemeral=True)
            return
        language = await interaction.client.guild_config.get_language(  # type: ignore[attr-defined]
            interaction.client.database,
            interaction.guild.id,
        )
        selected_topic = str(self.values[0]).strip()
        if selected_topic not in self.topics:
            await interaction.response.send_message(
                interaction.client.localization.translate("tickets.topic_not_found", language=language),  # type: ignore[attr-defined]
                ephemeral=True,
            )
            return

        topic_route = _get_panel_topic_routes(self.panel).get(selected_topic)
        if topic_route and topic_route.get("category_id"):
            category = interaction.guild.get_channel(int(topic_route["category_id"]))
            if isinstance(category, discord.CategoryChannel):
                await interaction.response.defer(ephemeral=True, thinking=True)
                ticket_channel, error = await _create_ticket_from_panel(
                    interaction,
                    self.panel,
                    category=category,
                    selected_topic=selected_topic,
                )
                if error:
                    await interaction.followup.send(error, ephemeral=True)
                    return
                response = interaction.client.localization.translate(  # type: ignore[attr-defined]
                    "tickets.created_success",
                    language=language,
                    channel=ticket_channel.mention,
                )
                await interaction.followup.send(response, ephemeral=True)
                return

        if len(self.categories) > 1:
            await interaction.response.send_message(
                interaction.client.localization.translate("tickets.category_prompt", language=language),  # type: ignore[attr-defined]
                view=TicketCategorySelectView(self.panel, self.categories, selected_topic=selected_topic),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        ticket_channel, error = await _create_ticket_from_panel(
            interaction,
            self.panel,
            category=self.categories[0] if self.categories else None,
            selected_topic=selected_topic,
        )
        if error:
            await interaction.followup.send(error, ephemeral=True)
            return
        response = interaction.client.localization.translate(  # type: ignore[attr-defined]
            "tickets.created_success",
            language=language,
            channel=ticket_channel.mention,
        )
        await interaction.followup.send(response, ephemeral=True)


class TicketTopicSelectView(discord.ui.View):
    def __init__(self, panel, topics: list[str], categories: list[discord.CategoryChannel]) -> None:
        super().__init__(timeout=180)
        self.add_item(TicketTopicSelect(panel, topics, categories))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        from bot.utils.access import allow_guild_interaction

        return await allow_guild_interaction(interaction, feature_key="tickets")


class TicketCreateView(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        from bot.utils.access import allow_guild_interaction

        return await allow_guild_interaction(interaction, feature_key="tickets")

    @discord.ui.button(label="Ticket erstellen", style=discord.ButtonStyle.green, custom_id="tickets:create")
    async def create_ticket(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        from bot.database.repositories.ticket_repo import TicketRepository

        if interaction.guild is None or interaction.channel is None or interaction.message is None:
            await interaction.response.send_message("Das geht nur in einem Server.", ephemeral=True)
            return

        async with interaction.client.database.session() as session:  # type: ignore[attr-defined]
            repo = TicketRepository(session)
            panel = await repo.get_panel_by_message(interaction.message.id)
            open_ticket_count = await repo.count_open_tickets_for_user(interaction.guild.id, interaction.user.id)

        language = await interaction.client.guild_config.get_language(  # type: ignore[attr-defined]
            interaction.client.database,
            interaction.guild.id,
        )

        if panel is None:
            message = interaction.client.localization.translate("tickets.panel_missing", language=language)  # type: ignore[attr-defined]
            await interaction.response.send_message(message, ephemeral=True)
            return

        if open_ticket_count >= MAX_OPEN_TICKETS_PER_USER:
            message = interaction.client.localization.translate(  # type: ignore[attr-defined]
                "tickets.already_open",
                language=language,
                limit=MAX_OPEN_TICKETS_PER_USER,
            )
            await interaction.response.send_message(message, ephemeral=True)
            return

        categories = _resolve_panel_categories(interaction.guild, panel)
        topics = _get_panel_topic_options(panel)
        if topics:
            await interaction.response.send_message(
                interaction.client.localization.translate("tickets.topic_prompt", language=language),  # type: ignore[attr-defined]
                view=TicketTopicSelectView(panel, topics, categories),
                ephemeral=True,
            )
            return
        if len(categories) > 1:
            await interaction.response.send_message(
                interaction.client.localization.translate("tickets.category_prompt", language=language),  # type: ignore[attr-defined]
                view=TicketCategorySelectView(panel, categories),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        ticket_channel, error = await _create_ticket_from_panel(
            interaction,
            panel,
            category=categories[0] if categories else None,
        )
        if error:
            await interaction.followup.send(error, ephemeral=True)
            return

        response = interaction.client.localization.translate(  # type: ignore[attr-defined]
            "tickets.created_success",
            language=language,
            channel=ticket_channel.mention,
        )
        await interaction.followup.send(response, ephemeral=True)


class TicketManageView(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        from bot.utils.access import allow_guild_interaction

        return await allow_guild_interaction(interaction, feature_key="tickets")

    async def _has_staff_access(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            return False
        return can_manage_guild(interaction.client, interaction.user) or await can_use_moderation(
            interaction.client,
            interaction.user,
            interaction.guild.id,
        )

    @discord.ui.button(label="Claim", style=discord.ButtonStyle.blurple, custom_id="tickets:claim")
    async def claim_ticket(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if interaction.guild is None or not isinstance(interaction.channel, discord.TextChannel):
            await interaction.response.send_message("Das geht nur in einem Server.", ephemeral=True)
            return
        if not await self._has_staff_access(interaction):
            await interaction.response.send_message("Dafuer brauchst du Moderations-Zugriff.", ephemeral=True)
            return

        ticket_service = interaction.client.tickets  # type: ignore[attr-defined]
        ticket, error = await ticket_service.claim_ticket(interaction.client, interaction.channel, interaction.user)
        if error:
            await interaction.response.send_message(error, ephemeral=True)
            return

        await ticket_service.refresh_ticket_status_message(interaction.client, interaction.channel, ticket)

        await interaction.response.send_message(
            f"Ticket uebernommen von {interaction.user.mention}. Status: `claimed`",
            ephemeral=False,
        )

    @discord.ui.button(label="Wartet auf User", style=discord.ButtonStyle.gray, custom_id="tickets:waiting_user")
    async def waiting_user(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if interaction.guild is None or not isinstance(interaction.channel, discord.TextChannel):
            await interaction.response.send_message("Das geht nur in einem Server.", ephemeral=True)
            return
        if not await self._has_staff_access(interaction):
            await interaction.response.send_message("Dafuer brauchst du Moderations-Zugriff.", ephemeral=True)
            return

        ticket_service = interaction.client.tickets  # type: ignore[attr-defined]
        ticket = await ticket_service.set_waiting_user(interaction.client, interaction.channel)
        if ticket is None:
            await interaction.response.send_message("Ticket nicht gefunden.", ephemeral=True)
            return

        await interaction.response.send_message(
            "Ticket-Status auf `waiting_user` gesetzt.",
            ephemeral=False,
        )

    @discord.ui.button(label="Ticket schliessen", style=discord.ButtonStyle.red, custom_id="tickets:close")
    async def close_ticket(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if interaction.guild is None or not isinstance(interaction.channel, discord.TextChannel):
            await interaction.response.send_message("Das geht nur in einem Server.", ephemeral=True)
            return
        ticket_service = interaction.client.tickets  # type: ignore[attr-defined]
        ticket = await ticket_service.get_ticket(interaction.client, interaction.channel.id)
        is_staff = await self._has_staff_access(interaction)
        is_ticket_owner = ticket is not None and ticket.user_id == interaction.user.id
        if not is_staff and not is_ticket_owner:
            await interaction.response.send_message(
                "Nur das Team oder der Ticket-Ersteller kann dieses Ticket schliessen.",
                ephemeral=True,
            )
            return

        language = await interaction.client.guild_config.get_language(  # type: ignore[attr-defined]
            interaction.client.database,
            interaction.guild.id,
        )
        ticket, transcript_path = await ticket_service.close_ticket(interaction.client, interaction.channel, interaction.user)
        if ticket is None:
            message = interaction.client.localization.translate("tickets.not_found", language=language)  # type: ignore[attr-defined]
            await interaction.response.send_message(message, ephemeral=True)
            return

        await interaction.response.send_message(
            f"{interaction.client.localization.translate('tickets.closing', language=language)}\nTranscript: `{transcript_path}`",  # type: ignore[attr-defined]
            ephemeral=False,
        )
        await interaction.channel.delete(reason=f"Ticket closed by {interaction.user}")
