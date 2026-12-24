"""Exercise the real give/transfer callback with isolated cached users."""

import math
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from bot.cogs.money.money import Money
from hypothesis import example, given
from hypothesis import strategies as st
from user import User


def account(user_id: int, balance: float) -> User:
    """Create a clean user for one example without touching SQLite."""
    return User(user_id, f"user{user_id}", balance, prestige=0, level=0, message_count=0)


async def give(sender: User, recipient: User, amount: str) -> Mock:
    """Run a transfer with Discord mocked and a fresh cache for every example."""
    ctx = Mock(author=sender, send=AsyncMock())
    member = SimpleNamespace(
        id=recipient.id, name=recipient.name, display_name=recipient.name,
    )
    with (
        patch("user.USER_CACHE", {sender.id: sender, recipient.id: recipient}),
        patch("user.DB_PATH", ":memory:"),
    ):
        await Money.give.callback(Money(Mock()), ctx, member, amount)
    ctx.send.assert_awaited_once()
    return ctx


@given(
    cents=st.integers(1, 500_000_000),
    remaining=st.integers(0, 1_000_000_000),
    received=st.integers(0, 1_000_000_000),
)
@example(cents=500_000_000, remaining=0, received=0)
@example(cents=1, remaining=0, received=1)
async def test_transfer_conserves_money(cents: int, remaining: int, received: int) -> None:
    """A successful transfer moves the requested amount exactly once."""
    sender = account(1, (cents + remaining) / 100)
    recipient = account(2, received / 100)
    before = sender.money + recipient.money

    ctx = await give(sender, recipient, f"${cents / 100:,.2f}")

    assert sender.money == pytest.approx(remaining / 100, abs=1e-8)
    assert recipient.money == pytest.approx((received + cents) / 100, abs=1e-8)
    assert sender.money + recipient.money == pytest.approx(before, abs=1e-8)
    assert sender.dirty and recipient.dirty
    ctx.command.reset_cooldown.assert_not_called()


@pytest.mark.parametrize(
    ("balance", "other_balance", "amount"),
    [
        (100, 25, "NaN"),
        (100, 25, "Infinity"),
        (100, 25, "1e999"),
        (100, 25, "invalid"),
        (100, 25, "0"),
        (100, 25, "-1"),
        (100, 25, "100.01"),
        (6_000_000, 25, "5,000,000.01"),
        (math.nan, 25, "1"),
        (100, math.inf, "1"),
        (1e20, 25, "1"),
        (100, 1e20, "1"),
        (1e16, 25, "3"),
        (1e14, 5e13, "0.02"),
        (2e10, 25, "0.000003"),
        (100, 2e10, "0.000003"),
        (100, 1e-30, "1"),
    ],
)
async def test_rejected_transfer_preserves_both_accounts(
    balance: float, other_balance: float, amount: str,
) -> None:
    """Invalid or unrepresentable transfers must not debit or credit either side."""
    sender = account(1, balance)
    recipient = account(2, other_balance)

    ctx = await give(sender, recipient, amount)

    assert sender.money == pytest.approx(balance, abs=0, nan_ok=True)
    assert recipient.money == pytest.approx(other_balance, abs=0, nan_ok=True)
    assert not sender.dirty and not recipient.dirty
    assert ctx.send.await_args.kwargs["ephemeral"] is True
    ctx.command.reset_cooldown.assert_called_once_with(ctx)


@pytest.mark.parametrize("reverse", [False, True], ids=["large_sender", "large_recipient"])
async def test_repeated_payments_cannot_accumulate_rounding_errors(reverse: bool) -> None:
    """At 1e14 a two-cent payment moves only 0.015625 on the large account."""
    large = account(1, 1e14)
    small = account(2, 100.0)
    sender, recipient = (small, large) if reverse else (large, small)

    first = await give(sender, recipient, "0.02")
    first.command.reset_cooldown.assert_called_once_with(first)
    assert "accurately" in first.send.await_args.kwargs["embed"].description
    for _ in range(63):
        await give(sender, recipient, "0.02")

    assert large.money == 1e14 and small.money == 100.0
    assert not large.dirty and not small.dirty


async def test_repeated_dimes_move_exactly_one_dollar() -> None:
    """Repeated payments must not compound rounding errors on large accounts."""
    sender = account(1, 1_500_000_000.0)
    recipient = account(2, 0.0)
    for _ in range(10):
        await give(sender, recipient, "0.10")
    assert sender.money == 1_499_999_999.0
    assert recipient.money == 1.0


async def test_self_transfer_is_rejected() -> None:
    """A self-transfer must not dirty the account or consume the cooldown."""
    sender = account(1, 50)
    ctx = await give(sender, sender, "25")
    assert sender.money == 50 and not sender.dirty
    ctx.command.reset_cooldown.assert_called_once_with(ctx)
