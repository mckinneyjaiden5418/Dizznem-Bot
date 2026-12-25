"""Tests for utils/money/store_views.py."""

import asyncio
import sqlite3
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from user import User
from utils.money.stocks import ensure_stocks_tables
from utils.money.store_views import GalaxyConfirmView, PrestigeConfirmView, StoreView


@pytest.fixture
def db(users_db: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep prestige resets and quote submissions in the test directory."""
    monkeypatch.setattr("utils.money.store_views.USERS_DB_PATH", users_db)
    monkeypatch.setattr(
        "utils.money.store_views.INSPIRATION_DB_PATH", users_db.with_name("inspiration.db"),
    )
    ensure_stocks_tables(users_db)
    return users_db


def owns_galaxy(db: Path) -> bool:
    with sqlite3.connect(db) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM profile_unlocks WHERE user_id = 1 AND theme = 'Galaxy'"
        ).fetchone()[0] == 1


@pytest.mark.parametrize("balance", [50_000_000, 50_000_000.01, 125_000_000])
async def test_galaxy_charges_once_across_confirmations(db: Path, balance: float) -> None:
    buyer = User.create_if_not_exists(1, "Alice")
    buyer.money = balance
    store = StoreView(1, 0, 0, Mock())
    owner = AsyncMock()
    owner.user.id = 1
    await store.galaxy.callback(owner)
    prompt = owner.response.send_message.await_args
    assert "$50,000,000" in prompt.args[0] and prompt.kwargs["ephemeral"]
    confirm = prompt.kwargs["view"]
    assert await confirm.interaction_check(owner)
    assert buyer.money == balance and not owns_galaxy(db)
    await asyncio.gather(
        confirm.confirm.callback(owner),
        GalaxyConfirmView(1).confirm.callback(AsyncMock()),
    )
    assert owns_galaxy(db)
    assert buyer.money == User.from_db(1).money == balance - 50_000_000


async def test_galaxy_cancel_and_balance_drop(db: Path) -> None:
    buyer = User.create_if_not_exists(1, "Alice")
    buyer.money = 50_000_000
    confirm = GalaxyConfirmView(1)
    stranger = AsyncMock()
    stranger.user.id = 2
    assert not await confirm.interaction_check(stranger)
    await confirm.cancel.callback(AsyncMock())
    await confirm.confirm.callback(AsyncMock())
    assert not owns_galaxy(db) and buyer.money == 50_000_000
    pending = GalaxyConfirmView(1)
    buyer.money -= 0.01
    await pending.confirm.callback(AsyncMock())
    assert not owns_galaxy(db) and buyer.money == 49_999_999.99


async def test_galaxy_failed_debit_rolls_back_unlock(db: Path) -> None:
    buyer = User.create_if_not_exists(1, "Alice")
    buyer.money = 60_000_000
    buyer.save()
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TRIGGER reject BEFORE UPDATE ON users "
            "BEGIN SELECT RAISE(ABORT, 'write failed'); END"
        )
    await GalaxyConfirmView(1).confirm.callback(AsyncMock())
    assert not owns_galaxy(db)
    assert buyer.money == User.from_db(1).money == 60_000_000


class TestStoreViewCheckBalance:
    """Tests for StoreView._check_balance."""

    def test_uses_live_balance_not_stale_snapshot(self, db: Path) -> None:
        """Test that a low live balance fails the check despite a rich snapshot."""
        user: User = User.create_if_not_exists(user_id=1, username="test")
        user.money = 5
        view: StoreView = StoreView(user_id=1, balance=999_999, prestige=0, bot=None)
        assert view._check_balance(10_000) is False  # noqa: SLF001

    def test_passes_when_live_balance_covers_cost(self, db: Path) -> None:
        """Test that a sufficient live balance passes the check."""
        user: User = User.create_if_not_exists(user_id=2, username="test")
        user.money = 50_000
        view: StoreView = StoreView(user_id=2, balance=0, prestige=0, bot=None)
        assert view._check_balance(10_000) is True  # noqa: SLF001

    def test_fails_when_live_balance_dropped_below_stale_snapshot(
        self,
        db: Path,
    ) -> None:
        """Test the exact stale-balance bug: snapshot said rich, live is now poor."""
        user: User = User.create_if_not_exists(user_id=3, username="test")
        user.money = 100_000
        view: StoreView = StoreView(user_id=3, balance=100_000, prestige=0, bot=None)
        # Balance drops elsewhere while this view is still open (e.g. gambling).
        user.money = 1_000
        assert view._check_balance(10_000) is False  # noqa: SLF001


class TestStoreViewDeduct:
    """Tests for StoreView._deduct."""

    pytestmark = pytest.mark.asyncio

    async def test_deducts_from_live_balance(self, db: Path) -> None:
        """Test that deduct subtracts from the user's live money, not the snapshot."""
        user: User = User.create_if_not_exists(user_id=4, username="test")
        user.money = 100
        view: StoreView = StoreView(user_id=4, balance=100, prestige=0, bot=None)
        assert await view._deduct(30)  # noqa: SLF001
        assert user.money == 70  # noqa: PLR2004

    async def test_deduct_cannot_be_tricked_by_stale_snapshot(self, db: Path) -> None:
        """Test that deducting twice against a stale snapshot doesn't double count."""
        user: User = User.create_if_not_exists(user_id=5, username="test")
        user.money = 50
        view: StoreView = StoreView(user_id=5, balance=999_999, prestige=0, bot=None)
        assert await view._deduct(30)  # noqa: SLF001
        assert not await view._deduct(30)  # noqa: SLF001
        assert user.money == 20  # noqa: PLR2004
        assert view.balance == 20  # noqa: PLR2004, SLF001


# Price in dollars, recipient and number of messages at prestige zero.
DIRECT_PURCHASES = {
    "ask_spark": (50_000, StoreView.DIZZNEM_ID, 1),
    "inspo_video": (500_000, StoreView.KARMA_ID, 1),
    "ping_cuckdiff": (10_000, StoreView.CUCKDIFF_ID, 5),
}


@given(
    balance_cents=st.integers(0, 150_000_000),
    snapshot=st.integers(0, 1_500_000),
    orders=st.lists(st.sampled_from(tuple(DIRECT_PURCHASES)), min_size=1, max_size=6),
)
@example(balance_cents=5_000_000, snapshot=0, orders=["ask_spark", "ask_spark"])
@example(balance_cents=49_999_999, snapshot=500_000, orders=["inspo_video", "ping_cuckdiff"])
@example(balance_cents=56_000_001, snapshot=0, orders=["inspo_video", "ask_spark", "ping_cuckdiff"])
async def test_direct_purchases_charge_once_and_only_when_fulfilled(
    balance_cents: int, snapshot: int, orders: list[str],
) -> None:
    """Track cash independently in cents across purchases on the same open view."""
    buyer = User(1, "buyer", balance_cents / 100, prestige=0, level=0, message_count=0)
    view = StoreView(user_id=buyer.id, balance=snapshot, prestige=0, bot=Mock())
    with patch("user.USER_CACHE", {buyer.id: buyer}), patch("user.DB_PATH", ":memory:"):
        for action in orders:
            price, recipient, deliveries = DIRECT_PURCHASES[action]
            affordable = balance_cents >= price * 100
            was_dirty = buyer.dirty
            interaction = Mock(response=AsyncMock(), channel=AsyncMock())
            await getattr(view, action).callback(interaction)

            interaction.response.send_message.assert_awaited_once()
            if affordable:
                balance_cents -= price * 100
                assert interaction.channel.send.await_count == deliveries
                for delivery in interaction.channel.send.await_args_list:
                    assert f"<@{recipient}>" in delivery.args[0]
                assert view.balance == buyer.money
                assert buyer.dirty
            else:
                interaction.channel.send.assert_not_awaited()
                assert buyer.dirty == was_dirty
                assert interaction.response.send_message.await_args.kwargs["ephemeral"] is True
            assert buyer.money == pytest.approx(balance_cents / 100, abs=1e-8)


class TestStoreModals:
    """Exercise the callbacks registered when a purchase modal opens."""

    @pytest.mark.parametrize(
        ("action", "cost"),
        [("add_quote", 100_000), ("send_inspo", 1_000_000), ("send_qotd", 10_000_000)],
    )
    @pytest.mark.parametrize("shortfall", [0, 1], ids=["exact_cost", "balance_dropped"])
    async def test_charge_at_submission(
        self,
        db: Path,
        monkeypatch: pytest.MonkeyPatch,
        action: str,
        cost: int,
        shortfall: int,
    ) -> None:
        """Only fulfill the purchase if the live balance still covers the price."""
        save_quote = Mock()
        monkeypatch.setattr("utils.money.store_views.add_quote", save_quote)
        channel = Mock(send=AsyncMock())
        bot = Mock()
        bot.get_channel.return_value = channel
        user = User.create_if_not_exists(user_id=1, username="test")
        user.money = cost * 2
        view = StoreView(user_id=user.id, balance=user.money, prestige=0, bot=bot)
        opening = Mock(response=AsyncMock())
        await getattr(view, action).callback(opening)
        modal = opening.response.send_modal.await_args.args[0]
        assert user.money == cost * 2

        user.money = cost - shortfall
        submit = Mock(response=AsyncMock())
        submit.user.display_name = "test"
        text = "A little progress every day adds up."
        await modal.on_submit_fn(submit, text)

        submit.response.send_message.assert_awaited_once()
        if shortfall:
            assert user.money == cost - shortfall
            save_quote.assert_not_called()
            channel.send.assert_not_awaited()
            reply = submit.response.send_message.await_args.kwargs
            assert reply["ephemeral"] is True
            assert "Insufficient Funds" in reply["embed"].title
            return

        assert user.money == view.balance == 0
        if action == "add_quote":
            save_quote.assert_called_once()
            assert save_quote.call_args.args[1] == text
        else:
            channel.send.assert_awaited_once()
            assert channel.send.await_args.kwargs["embed"].description == text

    async def test_invalid_quote_is_free(
        self,
        db: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Reject invalid text without charging or saving it."""
        save_quote = Mock()
        monkeypatch.setattr("utils.money.store_views.add_quote", save_quote)
        user = User.create_if_not_exists(user_id=1, username="test")
        user.money = 100_000
        view = StoreView(user_id=user.id, balance=user.money, prestige=0, bot=Mock())
        opening = Mock(response=AsyncMock())
        await view.add_quote.callback(opening)
        modal = opening.response.send_modal.await_args.args[0]

        submit = Mock(response=AsyncMock())
        await modal.on_submit_fn(submit, "x")

        assert user.money == view.balance == 100_000
        save_quote.assert_not_called()
        reply = submit.response.send_message.await_args.kwargs
        assert reply["ephemeral"] is True
        assert "Invalid Quote" in reply["embed"].title


class TestPrestigeConfirmViewLiveCheck:
    """Tests for PrestigeConfirmView's live balance re-check on confirm."""

    pytestmark = pytest.mark.asyncio

    async def test_prestige_rejected_when_balance_dropped(self, db: Path) -> None:
        """Test that prestige is refused if the live balance no longer covers cost."""
        user: User = User.create_if_not_exists(user_id=6, username="test")
        user.money = 100_000_000
        view: PrestigeConfirmView = PrestigeConfirmView(
            user_id=6,
            bot=None,
            cost=100_000_000,
        )
        # Balance drops below the prestige cost before confirming.
        user.money = 1_000

        class FakeResponse:
            async def edit_message(self, **_kwargs: object) -> None:
                pass

        class FakeInteraction:
            response = FakeResponse()

        await view.confirm.callback(FakeInteraction())

        assert user.money == 1_000  # noqa: PLR2004 -- unchanged, not reset to 0
        assert user.prestige == 0

    async def test_prestige_succeeds_when_balance_still_covers_cost(
        self,
        db: Path,
    ) -> None:
        """Test that prestige still works normally when the balance is sufficient."""
        user: User = User.create_if_not_exists(user_id=7, username="test")
        user.money = 150_000_000
        view: PrestigeConfirmView = PrestigeConfirmView(
            user_id=7,
            bot=None,
            cost=100_000_000,
        )

        class FakeResponse:
            async def edit_message(self, **_kwargs: object) -> None:
                pass

        class FakeInteraction:
            response = FakeResponse()

        await view.confirm.callback(FakeInteraction())

        assert user.money == 0
        assert user.prestige == 1
