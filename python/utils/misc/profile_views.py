"""Owner-only color selection and persistence for profile cards."""

import asyncio
import sqlite3
from contextlib import closing, suppress
from pathlib import Path

import user
from discord import HTTPException, Interaction, Message, SelectOption
from discord.ui import Select, View, select
from log import logger
from utils.misc.profile_card import COLORS, DEFAULT_COLOR, ProfileCard


def get_profile_options(db: Path, user_id: int, prestige: int) -> tuple[str, list[str]]:
    """Resolve saved style and unlocked options for the displayed member."""
    with closing(sqlite3.connect(db)) as conn:
        row = conn.execute(
            "SELECT color FROM profile_colors WHERE user_id = ?", (user_id,)
        ).fetchone()
        galaxy = conn.execute(
            "SELECT 1 FROM profile_unlocks WHERE user_id = ? AND theme = 'Galaxy'",
            (user_id,),
        ).fetchone()
    options = list(COLORS)
    if prestige < 1:
        options.remove("Royal Gold")
    if not galaxy:
        options.remove("Galaxy")
    selected = row[0] if row and row[0] in options else DEFAULT_COLOR
    return selected, options


def _save_color(db: Path, user_id: int, color: str) -> None:
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "INSERT INTO profile_colors (user_id, color) VALUES (?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET color = excluded.color",
            (user_id, color),
        )


class ProfileView(View):
    """Reuse the original avatar and stats while the menu is active."""

    def __init__(
        self,
        db: Path,
        owner_id: int,
        card: ProfileCard,
        avatar: bytes,
        color: str,
        options: list[str],
    ) -> None:
        super().__init__(timeout=120)
        self.db = db
        self.owner_id = owner_id
        self.card = card
        self.avatar = avatar
        self.message: Message | None = None
        self._lock = asyncio.Lock()
        self._selection = 0
        self.choose_color.options = [
            SelectOption(label=name, emoji=COLORS[name][0], default=name == color)
            for name in options
        ]

    async def interaction_check(self, interaction: Interaction) -> bool:
        """Only the owner can change this card."""
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "Run /profile to change your own color.", ephemeral=True
        )
        return False

    @select(placeholder="Choose a profile color or theme")
    async def choose_color(self, interaction: Interaction, menu: Select) -> None:
        """Replace the attachment in place and remember the selection."""
        color = menu.values[0]
        if color not in {option.value for option in menu.options}:
            await interaction.response.send_message(
                "That style is unavailable.", ephemeral=True
            )
            return
        self._selection += 1
        selection = self._selection
        await interaction.response.defer()
        async with self._lock:
            if self.is_finished() or selection != self._selection:
                return
            try:
                file = await asyncio.to_thread(self.card.render, self.avatar, color)
                await user.run_db_worker(_save_color, self.db, self.owner_id, color)
            except Exception:
                logger.exception("Could not update profile color for %s", self.owner_id)
                await interaction.followup.send(
                    "Could not save your color. Try again.", ephemeral=True
                )
                return
            for option in menu.options:
                option.default = option.value == color
            try:
                await interaction.edit_original_response(attachments=[file], view=self)
            except HTTPException:
                await interaction.followup.send(
                    "Color saved. Run /profile again to see it.", ephemeral=True
                )

    async def on_timeout(self) -> None:
        """Remove the expired menu without removing the card."""
        async with self._lock:
            if self.message:
                with suppress(HTTPException):
                    await self.message.edit(view=None)
