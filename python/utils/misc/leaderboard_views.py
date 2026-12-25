"""Leaderboard view."""

import asyncio

from discord import Embed, Interaction, Message, SelectOption
from discord.ui import View, select
from utils.misc.leaderboard import build_leaderboard_embed


class LeaderboardView(View):
    """View for switching between leaderboard categories."""

    def __init__(self) -> None:
        """Initialize the leaderboard view."""
        super().__init__(timeout=120)
        self.message: Message | None = None
        self._selection = 0
        self._edit_lock = asyncio.Lock()

    async def on_timeout(self) -> None:
        """Disable select on timeout."""
        async with self._edit_lock:
            for item in self.children:
                item.disabled = True  # type: ignore[union-attr]
            if self.message:
                await self.message.edit(view=self)

    @select(
        placeholder="Select a category...",
        options=[
            SelectOption(label="Balance", value="balance", emoji="💰", default=True),
            SelectOption(label="Net Worth", value="networth", emoji="📊"),
            SelectOption(label="Prestige", value="prestige", emoji="⭐"),
            SelectOption(label="Level", value="level", emoji="📈"),
        ],
    )
    async def select_category(self, interaction: Interaction, select: select) -> None:
        """Handle category selection.

        Args:
            interaction (Interaction): The interaction.
            select (select): The select menu.
        """
        category: str = select.values[0]
        self._selection += 1
        selection = self._selection
        await interaction.response.defer()
        embed: Embed = await asyncio.to_thread(build_leaderboard_embed, category)

        # Queries can finish out of order. Only the latest choice may edit the view.
        async with self._edit_lock:
            if selection != self._selection or self.is_finished():
                return
            for option in select.options:
                option.default = option.value == category
            await interaction.edit_original_response(embed=embed, view=self)
