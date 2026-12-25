"""General util."""
import asyncio

import user
from discord import Message
from discord.ext import commands


async def wait_for_autosave(ctx: commands.Context) -> None:
    """Let a pending write finish before a command accesses the users database."""
    if not user.USER_WRITE_LOCK.locked():
        return
    if ctx.interaction and not ctx.interaction.response.is_done():
        # A separate acknowledgement keeps the final response's visibility intact.
        await ctx.interaction.response.send_message(
            "Waiting for the database…", ephemeral=True, delete_after=3,
        )
    async with user.USER_WRITE_LOCK:
        pass


async def get_command_user(ctx: commands.Context, user_id: int, username: str) -> user.User:
    """Acknowledge a contended slash command before waiting for account creation."""
    if user_id not in user.USER_CACHE:
        await wait_for_autosave(ctx)
    return await user.User.get_or_create(user_id, username)


def reset_cd(ctx: commands.Context) -> None:
    """Reset command cooldown.

    Args:
        ctx (commands.Context): Context.
    """
    if ctx.command is not None:
        ctx.command.reset_cooldown(ctx)

async def get_user_answer(
    bot: commands.Bot,
    ctx: commands.Context,
    timeout: int = 15,
) -> str | None:
    """Wait for a user's message answer.

    Returns:
        str | None: User's message content or None if timed out.
    """
    def check(message: Message) -> bool:
        return message.author == ctx.author and message.channel == ctx.channel

    try:
        msg: Message = await bot.wait_for("message", check=check, timeout=timeout)
        return msg.content  # noqa: TRY300
    except asyncio.TimeoutError:
        return None
