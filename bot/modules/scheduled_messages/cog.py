from __future__ import annotations

import logging

from discord.ext import commands, tasks
from sqlalchemy.exc import SQLAlchemyError

from bot.modules.scheduled_messages.service import deliver_scheduled_messages

logger = logging.getLogger(__name__)


class ScheduledMessagesCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.dispatch_due.start()

    async def cog_unload(self) -> None:
        self.dispatch_due.cancel()

    @tasks.loop(seconds=15)
    async def dispatch_due(self) -> None:
        try:
            await deliver_scheduled_messages(self.bot)
        except SQLAlchemyError:
            logger.exception("Could not update scheduled messages. Will retry on the next poll.")

    @dispatch_due.before_loop
    async def wait_for_discord(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ScheduledMessagesCog(bot))
