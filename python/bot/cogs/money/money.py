"""Money bot commands."""

import math
from decimal import Decimal, Inexact, localcontext
from typing import Final

from bot.bot import DizznemBot
from discord import Asset, Color, Embed, Member, Message
from discord.ext import commands
from log import logger  # noqa: F401
from user import User
from utils.general import get_command_user, reset_cd, wait_for_autosave
from utils.money.stocks import USERS_DB_PATH
from utils.money.store_views import StoreView
from utils.numbers import convert_money_str, format_number, get_net_worth


def _balance_after_transfer(balance: float, change: Decimal) -> float | None:
    """Return the updated balance only if it can represent the signed payment."""
    if not math.isfinite(balance):
        return None

    # Carry out the payment in decimal, then verify the float we would store.
    with localcontext() as context:
        context.clear_flags()
        target = Decimal(str(balance)) + change
        if context.flags[Inexact]:
            return None
    after = float(target)
    if Decimal(str(after)) != target:
        return None
    # Even when the decimal text round-trips, a large float can move by
    # noticeably more or less than the payment in other balance calculations.
    if not math.isclose(after - balance, float(change), rel_tol=0, abs_tol=1e-6):
        return None
    return after


class Money(commands.Cog):
    """Money bot commands."""

    def __init__(self, bot: DizznemBot) -> None:
        """Initiate Money.

        Args:
            bot (commands.Bot): Dizznem Bot.
        """
        self.bot: commands.Bot = bot

    @commands.hybrid_command(
        name="balance",
        description="Get your balance",
        aliases=["bal"],
    )
    async def balance(self, ctx: commands.Context, member: Member | None = None) -> None:
        """Balance command.

        Args:
            ctx (commands.Context): Context.
            member (Member | None): Member if mentioned.
        """
        user_id: int = member.id if member else ctx.author.id
        username: str = member.name if member else ctx.author.name
        display_name: str = member.display_name if member else ctx.author.display_name
        avatar_url: str = (
            member.display_avatar.url if member else ctx.author.display_avatar.url
        )

        user: User = await get_command_user(ctx, user_id=user_id, username=username)

        embed: Embed = Embed(
            title=f"💰 {display_name}'s Balance",
            color=Color.og_blurple(),
            description=f"## ${format_number(user.money)}",
        )
        embed.set_thumbnail(url=avatar_url)
        embed.set_footer(text=f"User ID: {user_id}")
        await ctx.send(embed=embed)

    @commands.hybrid_command(
        name="give",
        description="Give your money to another user",
        aliases=["transfer"],
    )
    @commands.cooldown(rate=1, per=3600, type=commands.BucketType.user)
    async def give(
        self,
        ctx: commands.Context,
        member: Member,
        amount: str,
    ) -> None:
        """Give command.

        Args:
            ctx (commands.Context): Context.
            member (Member | None): Member to give money to.
            amount (str): Amount to give.
        """
        try:
            amount_float: float = convert_money_str(money_str=amount)
        except ValueError:
            reset_cd(ctx=ctx)
            await ctx.send(
                embed=Embed(
                    title="Error",
                    color=Color.red(),
                    description="Invalid money format.",
                ),
                ephemeral=True,
            )
            return

        if amount_float <= 0:
            reset_cd(ctx=ctx)
            embed: Embed = Embed(
                title="Error",
                color=Color.red(),
                description="Amount must be greater than 0.",
            )
            await ctx.send(embed=embed, ephemeral=True)
            return

        MAX_TRANSFER_AMOUNT: Final[int] = 5_000_000

        if amount_float > MAX_TRANSFER_AMOUNT:
            reset_cd(ctx=ctx)
            embed: Embed = Embed(
                title="Error",
                color=Color.red(),
                description="Amount must be less than or equal to 5 Million.",
            )
            await ctx.send(embed=embed, ephemeral=True)
            return

        if member.id == ctx.author.id:
            reset_cd(ctx=ctx)
            await ctx.send(
                embed=Embed(
                    title="Error",
                    color=Color.red(),
                    description="You cannot give money to yourself.",
                ),
                ephemeral=True,
            )
            return

        formatted_amount: str = format_number(number=amount_float)
        sender_id: int = ctx.author.id
        sender_username: str = ctx.author.name
        recipient_id: int = member.id
        recipient_username: str = member.name
        recipient_display_name: str = member.display_name

        sender_user: User = await get_command_user(
            ctx,
            user_id=sender_id,
            username=sender_username,
        )

        recipient_user = None
        if sender_user.money >= amount_float:
            recipient_user = await get_command_user(
                ctx,
                user_id=recipient_id,
                username=recipient_username,
            )

        # The sender can spend money while an uncached recipient waits for autosave.
        if recipient_user is None or sender_user.money < amount_float:
            reset_cd(ctx=ctx)
            embed: Embed = Embed(
                title="Error",
                color=Color.red(),
                description="You do not have enough money to send this amount.",
            )
            await ctx.send(embed=embed, ephemeral=True)
            return

        payment = Decimal(str(amount_float))
        sender_after = _balance_after_transfer(sender_user.money, -payment)
        recipient_after = _balance_after_transfer(recipient_user.money, payment)
        if sender_after is None or recipient_after is None:
            reset_cd(ctx=ctx)
            await ctx.send(
                embed=Embed(
                    title="Error",
                    color=Color.red(),
                    description="Cannot transfer this amount accurately. No money was moved.",
                ),
                ephemeral=True,
            )
            return

        sender_user.money = sender_after
        recipient_user.money = recipient_after

        embed: Embed = Embed(
            title="💸 Success",
            color=Color.green(),
            description=f"Successfully gave {recipient_display_name} ${formatted_amount}",
        )

        await ctx.send(embed=embed)

    @commands.hybrid_command(
        name="networth",
        description="Get your net worth",
    )
    async def networth(
        self,
        ctx: commands.Context,
        member: Member | None = None,
    ) -> None:
        """Net worth command.

        Args:
            ctx (commands.Context): Context.
            member (Member | None): Member if mentioned.
        """
        user_id: int = member.id if member else ctx.author.id
        username: str = member.name if member else ctx.author.name
        display_name: str = member.display_name if member else ctx.author.display_name
        avatar: Asset | None = member.avatar if member else ctx.author.avatar

        user: User = await get_command_user(ctx, user_id=user_id, username=username)
        await wait_for_autosave(ctx)
        total_networth: float = get_net_worth(user=user, db_path=USERS_DB_PATH)
        stock_value: float = total_networth - user.money

        embed: Embed = Embed(
            title="Net Worth",
            color=Color.og_blurple(),
            description=f"${format_number(number=total_networth)}",
        )
        embed.add_field(
            name="Balance",
            value=f"${format_number(number=user.money)}",
            inline=True,
        )
        embed.add_field(
            name="Stocks",
            value=f"${format_number(number=stock_value)}",
            inline=True,
        )
        embed.set_author(name=display_name, icon_url=avatar)

        await ctx.send(embed=embed)

    @commands.hybrid_command(
        name="store",
        description="View the store",
        aliases=["shop"],
    )
    async def store(self, ctx: commands.Context) -> None:
        """Store command.

        Args:
            ctx (commands.Context): Context.
        """
        user: User = await get_command_user(
            ctx,
            user_id=ctx.author.id,
            username=ctx.author.name,
        )

        view = StoreView(
            user_id=ctx.author.id,
            balance=user.money,
            prestige=user.prestige,
            bot=self.bot,
        )
        embed: Embed = StoreView.build_embed(
            balance=user.money,
            prestige=user.prestige,
        )
        message: Message = await ctx.send(embed=embed, view=view)
        view.message = message


async def setup(bot: DizznemBot) -> None:
    """Setup for money.

    Args:
        bot (commands.Bot): Dizznem Bot
    """
    await bot.add_cog(Money(bot))
