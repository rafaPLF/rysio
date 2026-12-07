from __future__ import annotations

import logging

from discord.ext import commands, tasks
from sqlalchemy.exc import SQLAlchemyError

from bot.modules.game_patches.service import poll_patch_updates

logger = logging.getLogger(__name__)


class GamePatchesCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.poll.start()

    async def cog_unload(self) -> None:
        self.poll.cancel()

    @tasks.loop(minutes=10)
    async def poll(self) -> None:
        try:
            await poll_patch_updates(self.bot)
        except SQLAlchemyError:
            logger.exception("Could not persist game patch delivery. Will retry on the next poll.")

    @poll.before_loop
    async def wait_for_discord(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(GamePatchesCog(bot))
