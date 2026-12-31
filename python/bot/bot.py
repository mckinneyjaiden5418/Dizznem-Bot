"""Main file for bot."""

import asyncio
import os
import time
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, cast

from discord import (
    AllowedMentions,
    Color,
    Embed,
    Forbidden,
    HTTPException,
    Intents,
    Message,
    TextChannel,
)
from discord.app_commands import AppCommandError
from discord.ext import commands
from log import logger
from user import User, autosave
from utils.misc.ai import get_ai_response
from utils.misc.ai_context import mention_content
from utils.misc.ai_links import LINK
from utils.numbers import format_duration

if TYPE_CHECKING:
    from discord.app_commands.models import AppCommand

AI_COOLDOWN: float = 5.0
MAX_PROMPT_LENGTH: int = 1000


class DizznemBot(commands.Bot):
    """Dizznem Bot class."""

    def __init__(self) -> None:
        """Initiate Dizznem Bot config/intents."""
        intents: Intents = Intents.default()
        intents.message_content = True

        super().__init__(command_prefix="$", intents=intents, help_command=None)

        self.token: str = cast("str", os.getenv("DISCORD_BOT_TOKEN"))
        self.bot_tag: str = cast("str", os.getenv("DISCORD_BOT_TAG", "dizznem"))
        self.test_channel_id: int = int(cast("str", os.getenv("TEST_CHANNEL_ID", "0")))
        self.inspiration_channel_id: int = int(
            cast("str", os.getenv("INSPIRATION_CHANNEL_ID", "0")),
        )
        self.qotd_channel_id: int = int(
            cast("str", os.getenv("QOTD_CHANNEL_ID", "0")),
        )
        self.admin_id: int = int(
            cast("str", os.getenv("ADMIN_ID", "222002830964162561")),
        )
        self.ai_api_key: str = cast("str", os.getenv("AI_API_KEY", ""))
        self.cache: dict[int, deque] = {}
        self.ai_cooldowns: dict[int, float] = {}
        self.ai_semaphore: asyncio.Semaphore = asyncio.Semaphore(3)
        self._sent_ready_message: bool = False

    async def setup_hook(self) -> None:
        """Load all cogs and start autosave for database."""
        logger.info("Loading cogs...")
        cogs_path: Path = Path(__file__).parent / "cogs"
        for file in cogs_path.rglob("*.py"):
            if file.name.startswith("_"):
                continue

            relative: Path = file.relative_to(Path(__file__).parent.parent)
            ext: str = ".".join(relative.with_suffix("").parts)

            try:
                await self.load_extension(ext)
                logger.info(f"Loaded cog {ext}.")
            except commands.NoEntryPointError:
                logger.debug(f"Cog {ext} does not have a setup function, skipping.")
            except (commands.ExtensionError, commands.ExtensionFailed) as e:
                logger.error(f"Failed to load cog {ext}: {e}.")

        try:
            logger.info("Syncing slash commands...")
            synced: list[AppCommand] = await self.tree.sync()
            logger.info(f"Successfully synced {len(synced)} commands.")
        except (HTTPException, AppCommandError) as e:
            logger.error(f"Failed to sync commands: {e}")

        self.loop.create_task(autosave())
        logger.info("Autosave task started.")

    async def on_ready(self) -> None:
        """Bot startup."""
        if self._sent_ready_message:
            logger.info("Bot reconnected.")
            return

        channel: TextChannel | None = self.get_channel(self.test_channel_id)  # type: ignore[assignment]
        if channel is None:
            logger.error(
                f"Test channel {self.test_channel_id} not found; skipping startup message.",  # noqa: E501
            )
        else:
            await channel.send("Hello")

        self._sent_ready_message = True
        logger.info("Bot started.")

    async def on_command_error(self, ctx: commands.Context, error: Exception) -> None:
        """Command error messages.

        Args:
            ctx (commands.Context): Context.
            error (Exception): The error.

        Raises:
            error: Any unexpected error.
        """
        if ctx.command and hasattr(ctx.command, "on_error"):
            return

        error = getattr(error, "original", error)

        if (
            isinstance(
                error,
                (
                    commands.BadArgument,
                    commands.MissingRequiredArgument,
                    commands.UserInputError,
                ),
            )
            and ctx.command
        ):
            ctx.command.reset_cooldown(ctx)

        if isinstance(error, commands.CommandOnCooldown):
            formatted_time: str = format_duration(error.retry_after)
            embed = Embed(
                title="Cooldown",
                color=Color.orange(),
                description=(f"Try again in **{formatted_time}**."),
            )

        elif isinstance(error, commands.MissingRequiredArgument):
            embed = Embed(
                title="Missing Argument",
                color=Color.red(),
                description=f"Missing argument: `{error.param.name}`",
            )

        elif isinstance(error, commands.BadArgument):
            embed = Embed(
                title="Invalid Argument",
                color=Color.red(),
                description="One or more arguments are invalid.",
            )

        elif isinstance(error, commands.MissingPermissions):
            embed = Embed(
                title="Missing Permissions",
                color=Color.red(),
                description="You do not have permission to use this command.",
            )

        elif isinstance(error, commands.CommandNotFound):
            return

        else:
            logger.error(f"Unhandled error in {ctx.command}: {error!r}")
            embed = Embed(
                title="⚠️ Something Went Wrong",
                color=Color.red(),
                description="An unexpected error occurred. Please try again.",
            )
            await ctx.send(embed=embed)
            raise error

        await ctx.send(embed=embed)

    async def _handle_level_up(self, message: Message, user: User) -> None:
        """Notify user of level up via channel, falling back to DM.

        Args:
            message (Message): The message that triggered the level up.
            user (User): The user who leveled up.
        """
        level_up_message: str = (
            f"Congratulations {message.author.mention}, you "
            f"leveled up to **level {user.level}**!"
        )

        try:
            await message.channel.send(level_up_message)
        except Forbidden:
            try:
                await message.author.send(level_up_message)
            except Forbidden:
                logger.debug(
                    f"Could not notify {message.author} of level up "
                    f"(no channel or DM permission)",
                )
        except HTTPException as e:
            logger.error(f"Failed to send level up message to {message.author}: {e}")

    async def _handle_triggers(self, message: Message) -> None:
        """Check message content against triggers and respond accordingly.

        Args:
            message (Message): The message to check.
        """
        content = message.content.lower()
        # A mention used as a command argument isn't an AI request.
        if content.startswith("$") and self.get_command(content.split(maxsplit=1)[0][1:]):
            return

        # Reply notifications also populate mentions. Require a literal tag.
        if (
            self.user
            and self.user.id in message.raw_mentions
            and self.user in message.mentions
        ):
            prompt = message.content.replace(f"<@{self.user.id}>", "").replace(
                f"<@!{self.user.id}>", ""
            )
            await self._chat(message, prompt.strip(), mentioned=True)
            return
        if self.bot_tag and self.bot_tag in content:
            await self._chat(message, message.content.replace(self.bot_tag, "").strip())
            return

        triggers: list[tuple[str, str]] = [
            ("wackdiff", "cuckdiff*"),
            ("wack", "cuck*"),
            ("minor", "A MINORRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRR"),
            ("spark", "Please spark Dizznem please!!!!!!"),
            ("dizznem", "dihhnem*"),
            ("cook", "We need to cook."),
            ("call", "Better Call Saul!"),
            # ("gay", "Dizznem Bot is an LGBTQ+ ally!"),  # Vaulted pride month command
            (
                "pride",
                "https://tenor.com/view/subaru-edit-pride-subaru-rezero-pride-rezero-edit-subaru-natsuki-gif-11978560993207825692",
            ),
            ("limit", "WE SAIYANS HAVE NO LIMITS!!!"),
            (
                "super speed clicker",
                "https://www.roblox.com/games/139600379808227/Super-Speed-Clicker",
            ),
            ("good bot", "Thank you! I try my best!"),
            ("monster", "Aura Monster."),
            ("all girls", "All girls are the same bro..."),
            ("67", "67"),
            ("six seven", "SIX SEVEN!"),
            ("wallahi", "Say wallahi bro, say wallahi!"),
        ]

        for trigger, response in triggers:
            if trigger in content:
                await message.channel.send(response)
                break

    async def _chat(
        self, message: Message, prompt: str, *, mentioned: bool = False
    ) -> None:
        """Apply the same cooldown and concurrency limit to all chat requests."""
        now: float = time.monotonic()
        last: float = self.ai_cooldowns.get(message.author.id, 0)
        if now - last < AI_COOLDOWN:
            remaining: float = AI_COOLDOWN - (now - last)
            await message.channel.send(
                f"Slow down! Try again in **{remaining:.1f}** seconds.",
            )
            return

        self.ai_cooldowns[message.author.id] = now
        if len(prompt) > MAX_PROMPT_LENGTH:
            await message.channel.send(
                f"Your prompt is too long! Keep it under **{MAX_PROMPT_LENGTH}** characters.",
            )
            return
        if not prompt and not (mentioned and (message.attachments or message.reference)):
            await message.channel.send("Ask me something!")
            return

        async with self.ai_semaphore, message.channel.typing():
            content: str | list[dict] = prompt
            if mentioned:
                content = await mention_content(message, prompt, self.ai_api_key)
                prompt = LINK.sub("[link]", prompt)
            if not content:
                await message.channel.send(
                    "I couldn't read that. Send text or a JPEG, PNG, GIF or WebP up to 4 MiB."
                )
                return
            cache = self.cache.setdefault(message.channel.id, deque(maxlen=20))
            answer = await asyncio.to_thread(
                get_ai_response, content, self.ai_api_key, list(cache)
            )

        # Keep the channel history text-only, including after an image-only turn.
        answer = answer[:2000]
        cache.append({"role": "user", "content": prompt or "[Shared context]"})
        cache.append({"role": "assistant", "content": answer})
        await message.channel.send(
            answer, allowed_mentions=AllowedMentions.none(), suppress_embeds=mentioned
        )

    async def on_message(self, message: Message) -> None:
        """Handle message events.

        Args:
            message (Message): User message.
        """
        if message.author == self.user or message.author.bot:
            return

        user_id: int = message.author.id
        username: str = message.author.name
        user: User = await User.get_or_create(user_id=user_id, username=username)
        user.message_count += 1

        if user.level_up_if_able():
            await self._handle_level_up(message, user)

        await self._handle_triggers(message)
        await self.process_commands(message)

    def run_bot(self) -> None:
        """Run bot."""
        super().run(self.token)
