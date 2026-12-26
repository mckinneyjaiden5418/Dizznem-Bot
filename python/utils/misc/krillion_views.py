"""Shared standings and private, resumable Krillion controls."""

import sqlite3
from math import ceil
from time import time

import discord
import user
from utils.misc.krillion import (
    LABELS,
    RATE,
    ROUND_SECONDS,
    ROUNDS,
    Game,
    GameError,
    load,
    standings,
    submit,
)
from utils.misc.krillion_questions import prompts
from utils.numbers import format_number

BUSY = "Could not save or load your dive. Run /krillion to resume."


async def board(guild: int) -> discord.Embed:
    """Public standings never contain any answers or prompts."""
    day, rows = await user.run_db_worker(standings, guild)
    lines = []
    previous = None
    for index, (player, score) in enumerate(rows, 1):
        if score != previous:
            rank = index
        lines.append(f"**{rank}.** <@{player}> · **{score}** points")
        previous = score
    embed = discord.Embed(
        title=f"🌊 Krillion • {day:%b %d, %Y}",
        description=(
            f"Give uncommon answers to {ROUNDS} private prompts. **{ROUND_SECONDS} seconds each.** "
            "Score 2–10 points per hit. "
            f"Earn **${format_number(RATE)} per point** when you finish.\n\n"
            "One entry across all servers per challenge. Unrecognized answers go to DeepSeek for scoring."
        ),
        color=0x087E99,
    )
    embed.add_field(
        name="Current top 10", value="\n".join(lines) or "Be the first to finish!"
    )
    embed.set_footer(text="Resets at midnight Eastern • Run /krillion to refresh")
    return embed


def panel(game: Game, feedback: str = "") -> dict:
    """Render a private round or receipt without disclosing the submitted text."""
    done = game.rounds == ROUNDS
    if done:
        title = "🐚 Dive complete"
        body = f"Payout • **${format_number(game.score * RATE)}**\nRun /krillion to refresh the standings."
    else:
        title = f"🤿 Round {game.rounds + 1} of {ROUNDS}"
        body = (
            f"**{prompts(game.day)[game.rounds]}**\n"
            f"⏳ Deadline <t:{ceil(game.deadline)}:R> • Skips and timeouts score zero.\n"
            "If time runs out, click either button to continue."
        )
    embed = discord.Embed(title=title, description=feedback + body, color=0x094A78)
    embed.set_footer(
        text=f"{game.score} points • {'●' * game.rounds}{'○' * (ROUNDS - game.rounds)}"
    )
    return {"embed": embed, "view": None if done else Round(game)}


class Lobby(discord.ui.View):
    """Each click opens the clicking player's own ephemeral game."""

    @discord.ui.button(
        label="Start or resume", emoji="🤿", style=discord.ButtonStyle.primary
    )
    async def start(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            state = await user.run_db_worker(
                load, interaction.user.id, interaction.guild_id
            )
            feedback = ""
            if state.expired(time()):
                state, _ = await submit(
                    state, None, interaction.user.name, interaction.client
                )
                feedback = "Time's up • +0 points\n\n"
            await interaction.edit_original_response(**panel(state, feedback))
        except (GameError, sqlite3.Error) as exc:
            await interaction.edit_original_response(
                content=str(exc) if isinstance(exc, GameError) else BUSY
            )


async def respond(
    interaction: discord.Interaction, game: Game, answer: str | None
) -> None:
    """Update only the ephemeral message that launched the button or modal."""
    if interaction.user.id != game.player or interaction.guild_id != game.guild:
        await interaction.response.send_message("Open your own dive.", ephemeral=True)
        return
    submitted_at = interaction.created_at.timestamp()
    try:
        state, tier = await submit(
            game,
            answer,
            interaction.user.name,
            interaction.client,
            submitted_at=submitted_at,
            acknowledge=interaction.response.defer,
        )
    except (GameError, sqlite3.Error) as exc:
        await interaction.followup.send(
            str(exc) if isinstance(exc, GameError) else BUSY, ephemeral=True
        )
        return
    label = "Skipped" if answer is None else LABELS[tier]
    if game.expired(submitted_at):
        label = "Time's up"
    await interaction.edit_original_response(
        **panel(state, f"{label} • +{tier * 2} points\n\n")
    )


class Answer(discord.ui.Modal, title="Krillion • Private answer"):
    answer = discord.ui.TextInput(label="Your answer", max_length=60)

    def __init__(self, game: Game) -> None:
        super().__init__(timeout=300)
        self.game = game
        self.answer.placeholder = prompts(game.day)[game.rounds]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await respond(interaction, self.game, self.answer.value)


class Round(discord.ui.View):
    def __init__(self, game: Game) -> None:
        super().__init__(timeout=600)
        self.game = game

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if (
            interaction.user.id != self.game.player
            or interaction.guild_id != self.game.guild
        ):
            await interaction.response.send_message(
                "Open your own dive.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Answer", style=discord.ButtonStyle.primary)
    async def answer(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if self.game.expired(time()):
            await respond(interaction, self.game, None)
        else:
            await interaction.response.send_modal(Answer(self.game))

    @discord.ui.button(label="Skip", style=discord.ButtonStyle.secondary)
    async def skip(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await respond(interaction, self.game, None)
