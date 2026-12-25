"""Tests for utils/money/stocks.py."""

import asyncio
import sqlite3
import threading
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
import user as user_module
from bot.cogs.misc.admin import Admin
from bot.cogs.money.money import Money
from bot.cogs.money.stocks import Stocks
from hypothesis import given
from hypothesis import strategies as st
from user import User, init_db
from utils.money.stock_views import ConfirmView
from utils.money.stocks import (
    DEFAULT_PRICES,
    STOCK_MAP,
    buy_stock,
    ensure_stocks_tables,
    get_all_prices,
    get_price,
    get_user_stocks,
    is_market_open,
    liquidate_stock,
    refresh_prices,
    sell_stock,
)


@pytest.fixture
def db(users_db: Path) -> Path:
    """Add stock tables to the isolated users database."""
    ensure_stocks_tables(users_db)
    return users_db


@pytest.fixture
def funded_user(db: Path) -> tuple[Path, int, str]:
    """Insert a user with money and return (db_path, user_id, username)."""
    user_id: int = 999
    username: str = "karma"

    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO users (id, name, money) VALUES (?, ?, ?)",
            (user_id, username, 100_000.0),
        )

    return db, user_id, username


@pytest.mark.filterwarnings("error::DeprecationWarning")
def test_refresh_prices_preserves_prices_on_bad_quotes_and_timeouts(db: Path) -> None:
    quotes = {
        "TSLA": {"regularMarketPrice": 123.5, "regularMarketOpen": 120},
        "NVDA": {"currentPrice": 90},
        "AAPL": {"currentPrice": float("nan"), "open": 80},
        "BTC-USD": {"currentPrice": 95000, "open": 94000},
    }

    def get_info(ticker):
        if ticker.ticker == "MSFT":
            raise TimeoutError
        return quotes.get(ticker.ticker, {})

    with patch("utils.money.stocks.yf.Ticker.get_info", autospec=True, side_effect=get_info):
        refresh_prices(db)

    prices = {name: (price, opening) for name, price, opening in get_all_prices(db)}
    assert prices["Dizznem"] == (123.5, 120)
    assert prices["Karma"] == (DEFAULT_PRICES["Karma"],) * 2
    assert prices["So6"] == (DEFAULT_PRICES["So6"],) * 2
    assert prices["BigH"] == (DEFAULT_PRICES["BigH"],) * 2
    assert prices["Subaru"] == (95000, 94000)


async def test_market_displays_direction_at_visible_precision(db: Path) -> None:
    with sqlite3.connect(db) as conn:
        conn.executemany(
            "UPDATE stock_prices SET price = ?, open_price = ? WHERE name = ?",
            [(12.5, 10, "Karma"), (9, 10, "So6"), (999.99, 1000, "Luffy"), (5, 0, "Goku")],
        )
    ctx = Mock(interaction=None, send=AsyncMock())
    with patch("bot.cogs.money.stocks.USERS_DB_PATH", db):
        await Stocks.stockmarket.callback(Mock(), ctx)
    fields = {f.name: f.value for f in ctx.send.await_args.kwargs["embed"].fields}
    assert fields["🟢 Karma"] == "**$12.50**\n`+25.00%`"
    assert fields["🔴 So6"] == "**$9**\n`-10.00%`"
    assert fields["⚪ Luffy"] == "**$999.99**\n`0.00%`"
    assert fields["⚪ Goku"] == "**$5**\n`N/A`"


async def test_portfolio_matches_member_net_worth(funded_user: tuple) -> None:
    db, uid, name = funded_user
    with sqlite3.connect(db) as conn:
        conn.executemany(
            "INSERT INTO user_stocks VALUES (?, ?, ?)",
            [(uid, "Karma", 1), (uid, "So6", 1000)],
        )
    member = Mock(id=uid, display_name="Karma")
    member.name = name
    member.display_avatar.url = "https://example.com/karma.png"
    ctx = Mock(author=member, interaction=None, send=AsyncMock())
    with patch("bot.cogs.money.stocks.USERS_DB_PATH", db):
        await Stocks.stocks.callback(Mock(), ctx)
    portfolio = ctx.send.await_args.kwargs["embed"]
    assert portfolio.description == "## $7,505"
    assert {f.name: f.value for f in portfolio.fields} == {
        "Karma": "**$5**\n1 share",
        "So6": "**$7,500**\n1,000 shares",
    }

    ctx.author = Mock(id=123)
    with patch("bot.cogs.money.money.USERS_DB_PATH", db):
        await Money.networth.callback(Mock(), ctx, member)
    worth = ctx.send.await_args.kwargs["embed"]
    assert member.display_name in worth.title
    assert worth.thumbnail.url == member.display_avatar.url
    assert worth.description == "## $107,505"
    assert [f.value for f in worth.fields] == ["**$100,000**", "**$7,505**"]


@pytest.mark.parametrize("command", ["buystock", "sellstock", "stocks", "stockmarket"])
async def test_stock_reads_acknowledge_while_autosave_holds_exclusive_lock(
    funded_user: tuple, command: str,
) -> None:
    db, uid, name = funded_user
    assert buy_stock(db, uid, name, "Karma", 1)[0]
    ctx = Mock(author=Mock(id=uid, display_name=name), send=AsyncMock())
    ctx.author.name = name
    response = ctx.interaction.response
    response.is_done.return_value = False
    acknowledged = asyncio.Event()
    response.send_message = AsyncMock(side_effect=lambda *args, **kwargs: acknowledged.set())
    lock = asyncio.Lock()
    loop_thread = threading.get_ident()
    connect = sqlite3.connect

    def read(path):
        assert path == db and threading.get_ident() != loop_thread
        return connect(path)

    args = ("Karma",) if command in ("buystock", "sellstock") else ()
    with (
        patch("user.USER_WRITE_LOCK", lock),
        patch("bot.cogs.money.stocks.USERS_DB_PATH", db),
        patch("sqlite3.connect", read),
    ):
        async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
            async with lock:
                with closing(connect(db)) as writer:
                    writer.execute("BEGIN EXCLUSIVE")
                    tasks.create_task(getattr(Stocks, command).callback(Mock(), ctx, *args))
                    await acknowledged.wait()
                    ctx.send.assert_not_awaited()
    ctx.send.assert_awaited_once()
    assert ctx.send.await_args.kwargs["embed"].title


async def test_stock_slash_acknowledges_before_worker_dispatch(db: Path) -> None:
    ctx = Mock(send=AsyncMock())
    response = ctx.interaction.response
    response.is_done.return_value = False
    response.send_message = AsyncMock()
    loop = asyncio.get_running_loop()
    queued = asyncio.Event()
    result = loop.create_future()

    def submit(executor, func, *args):
        queued.set()
        return result

    with patch.object(loop, "run_in_executor", submit), patch("bot.cogs.money.stocks.USERS_DB_PATH", db):
        async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
            tasks.create_task(Stocks.stockmarket.callback(Mock(), ctx))
            await queued.wait()
            try:
                response.send_message.assert_awaited_once()
                assert response.send_message.await_args.kwargs["ephemeral"]
                ctx.send.assert_not_awaited()
            finally:
                result.set_result([("Karma", 5, 5)])
    ctx.send.assert_awaited_once()
    assert not ctx.send.await_args.kwargs.get("ephemeral")


async def test_purchase_waits_for_stock_reader(funded_user: tuple) -> None:
    db, uid, name = funded_user
    lock = asyncio.Lock()
    loop = asyncio.get_running_loop()
    reading = asyncio.Event()
    release = threading.Event()

    def hold_read(path: Path):
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("BEGIN")
            conn.execute("SELECT * FROM stock_prices").fetchall()
            loop.call_soon_threadsafe(reading.set)
            assert release.wait(timeout=5)
        return get_all_prices(path)

    ctx = Mock(send=AsyncMock())
    interaction = AsyncMock()
    interaction.response.defer.side_effect = release.set
    view = ConfirmView("Buy", "Karma", 1, 5, lambda qty: buy_stock(db, uid, name, "Karma", qty))
    with (
        patch("user.USER_WRITE_LOCK", lock),
        patch("utils.money.stock_views.USER_WRITE_LOCK", lock),
        patch("bot.cogs.money.stocks.USERS_DB_PATH", db),
        patch("bot.cogs.money.stocks.get_all_prices", hold_read),
    ):
        async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
            tasks.create_task(Stocks.stockmarket.callback(Mock(), ctx))
            await reading.wait()
            try:
                await view.confirm.callback(interaction)
            finally:
                release.set()
    interaction.response.defer.assert_awaited_once()
    assert get_user_stocks(db, uid) == [("Karma", 1, 5)]
    assert User.from_db(uid).money == 99_995


class TestEnsureStocksTables:
    """Tests for ensure_stocks_tables."""

    def test_creates_both_stock_tables(self, db: Path) -> None:
        with sqlite3.connect(db) as conn:
            tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            assert {"stock_prices", "user_stocks"} <= {name for (name,) in tables}

    def test_seeds_default_prices(self, db: Path) -> None:
        """Test that default stock prices are seeded into the database."""
        prices: list[tuple[str, float]] = get_all_prices(db)
        names: list[str] = [p[0] for p in prices]
        for stock_name in DEFAULT_PRICES:
            assert stock_name in names


class TestGetPrice:
    """Tests for get_price."""

    def test_returns_price_for_valid_stock(self, db: Path) -> None:
        """Test that get_price returns a valid stock price."""
        price: float | None = get_price(db, "Dizznem")
        assert price == DEFAULT_PRICES["Dizznem"]

    def test_returns_none_for_invalid_stock(self, db: Path) -> None:
        """Test that get_price returns None for an invalid stock."""
        price: float | None = get_price(db, "FakeStock")
        assert price is None


class TestGetAllPrices:
    """Tests for get_all_prices."""

    def test_returns_all_stocks(self, db: Path) -> None:
        """Test that get_all_prices returns every available stock."""
        prices: list[tuple[str, float]] = get_all_prices(db)
        assert len(prices) == len(DEFAULT_PRICES)

    def test_each_row_has_three_values(self, db: Path) -> None:
        """Test that each returned price row contains three values."""
        prices: list[tuple[str, float]] = get_all_prices(db)
        for row in prices:
            assert len(row) == 3  # noqa: PLR2004


class TestIsMarketOpen:
    """Tests for is_market_open."""

    @pytest.mark.parametrize(
        ("instant", "expected"),
        [
            ("2026-02-02T14:29:59", False),  # Monday
            ("2026-02-02T14:30:00", True),
            ("2026-02-06T18:00:00", True),  # Friday
            ("2026-02-06T21:00:00", True),
            ("2026-02-06T21:00:01", False),
            ("2026-02-07T18:00:00", False),  # Saturday
            ("2026-02-08T18:00:00", False),  # Sunday
        ],
    )
    def test_weekday_window_utc(self, instant: str, expected: bool) -> None:
        """Characterize the bot's current fixed UTC window, including both endpoints."""
        with patch("utils.money.stocks.datetime") as clock:
            current = datetime.fromisoformat(instant).replace(tzinfo=UTC)
            clock.now.side_effect = lambda tz: current.astimezone(tz)
            assert is_market_open() is expected


class TestStockMap:
    """Tests for STOCK_MAP."""

    def test_all_stocks_have_entries(self) -> None:
        """Test that every default stock exists in STOCK_MAP."""
        for name in DEFAULT_PRICES:
            assert name in STOCK_MAP

    def test_stock_map_not_empty(self) -> None:
        """Test that STOCK_MAP is not empty."""
        assert len(STOCK_MAP) > 0


class TestBuyStock:
    """Tests for buy_stock."""

    def test_successful_purchase(self, funded_user: tuple) -> None:
        """Test that buying a stock succeeds under normal conditions."""
        db, user_id, username = funded_user
        success, msg = buy_stock(db, user_id, username, "Dizznem", 1)
        assert success is True
        assert "Dizznem" in msg

    def test_insufficient_funds_fails(self, db: Path) -> None:
        """Test that stock purchase fails when the user has insufficient funds."""
        with sqlite3.connect(db) as conn:
            conn.execute(
                "INSERT INTO users (id, name, money) VALUES (?, ?, ?)",
                (1, "broke", 0.0),
            )
        success, msg = buy_stock(db, 1, "broke", "Dizznem", 1)
        assert success is False
        assert "Insufficient" in msg

    def test_invalid_stock_fails(self, funded_user: tuple) -> None:
        """Test that purchasing an invalid stock fails."""
        db, user_id, username = funded_user
        success, msg = buy_stock(db, user_id, username, "FakeStock", 1)
        assert success is False
        assert "does not exist" in msg

    def test_deducts_money_on_purchase(self, funded_user: tuple) -> None:
        """Test that the user's balance is reduced after purchasing a stock."""
        from user import USER_CACHE  # noqa: PLC0415

        db, user_id, username = funded_user
        price: float = get_price(db, "Dizznem")  # type: ignore[assignment]
        buy_stock(db, user_id, username, "Dizznem", 1)

        user: User = USER_CACHE[user_id]
        assert user.money == pytest.approx(100_000.0 - price)


class TestSellStock:
    """Tests for sell_stock."""

    def test_cannot_sell_stock_not_owned(self, funded_user: tuple) -> None:
        """Test that selling a stock not owned fails."""
        db, user_id, username = funded_user
        success, msg = sell_stock(db, user_id, username, "Dizznem", 1)
        assert success is False
        assert "only own" in msg

    def test_sell_after_buy_succeeds(self, funded_user: tuple) -> None:
        """Test that selling a stock after purchase succeeds."""
        db, user_id, username = funded_user
        buy_stock(db, user_id, username, "Dizznem", 5)
        success, msg = sell_stock(db, user_id, username, "Dizznem", 5)
        assert success is True
        assert "Dizznem" in msg

    def test_cannot_sell_more_than_owned(self, funded_user: tuple) -> None:
        """Test that selling more shares than are owned fails."""
        db, user_id, username = funded_user
        buy_stock(db, user_id, username, "Dizznem", 2)
        success, _msg = sell_stock(db, user_id, username, "Dizznem", 10)
        assert success is False


class TestStockTransactions:
    """Cash and holdings must settle together, including after a restart."""

    @pytest.mark.parametrize("trade", [buy_stock, sell_stock])
    @pytest.mark.parametrize("quantity", [0, -1, True, 1.5, 2**63])
    def test_invalid_quantity(
        self, funded_user: tuple, trade: Callable, quantity: int | float,
    ) -> None:
        """Even direct calls must reject nonpositive, fractional or oversized orders."""
        db, uid, name = funded_user
        user = User.create_if_not_exists(uid, name)
        assert buy_stock(db, uid, name, "Dizznem", 2)[0]
        before = user.money, user.dirty, get_user_stocks(db, uid)

        assert not trade(db, uid, name, "Dizznem", quantity)[0]
        assert (user.money, user.dirty, get_user_stocks(db, uid)) == before

    def test_accumulated_shares_cannot_overflow(self, funded_user: tuple) -> None:
        db, uid, name = funded_user
        user = User.create_if_not_exists(uid, name)
        with sqlite3.connect(db) as conn:
            conn.execute("INSERT INTO user_stocks VALUES (?, 'Karma', ?)", (uid, 2**63 - 1))
        assert not buy_stock(db, uid, name, "Karma", 1)[0]
        assert get_user_stocks(db, uid)[0][1] == 2**63 - 1
        assert user.money == 100_000 and not user.dirty

    @pytest.mark.parametrize("shares", [-1, 1.5])
    def test_invalid_holding_cannot_be_traded(self, funded_user: tuple, shares: float) -> None:
        db, uid, name = funded_user
        user = User.create_if_not_exists(uid, name)
        with sqlite3.connect(db) as conn:
            conn.execute("INSERT INTO user_stocks VALUES (?, 'Karma', ?)", (uid, shares))
        assert not buy_stock(db, uid, name, "Karma", 1)[0]
        assert not sell_stock(db, uid, name, "Karma", 1)[0]
        with pytest.raises(ValueError, match="share count"):
            liquidate_stock(db, "Karma")
        with sqlite3.connect(db) as conn:
            assert conn.execute("SELECT quantity FROM user_stocks").fetchall() == [(shares,)]
        assert user.money == 100_000 and not user.dirty

    @pytest.mark.parametrize(
        ("price", "cash", "shares"),
        [(5, 5 * 2**53, 2**53 + 1), (1e-7, 2**32, 42_949_672_960_000_001)],
    )
    def test_rounded_share_count_cannot_grant_a_free_share(
        self, funded_user: tuple, price: float, cash: int, shares: int,
    ) -> None:
        db, uid, name = funded_user
        user = User.create_if_not_exists(uid, name)
        with sqlite3.connect(db) as conn:
            conn.execute("UPDATE stock_prices SET price = ? WHERE name = 'Karma'", (price,))
        user.money = float(cash)
        assert not buy_stock(db, uid, name, "Karma", shares)[0]
        assert user.money == cash
        assert get_user_stocks(db, uid) == []

    def test_exact_funds_at_large_balance(self, funded_user: tuple) -> None:
        db, uid, name = funded_user
        user = User.create_if_not_exists(uid, name)
        shares = 2**58
        user.money = float(5 * shares)
        assert buy_stock(db, uid, name, "Karma", shares)[0]
        assert user.money == User.from_db(uid).money == 0
        assert get_user_stocks(db, uid) == [("Karma", shares, 5 * shares)]

    def test_retirement_removes_sold_out_rows(self, funded_user: tuple) -> None:
        db, uid, name = funded_user
        assert buy_stock(db, uid, name, "Karma", 1)[0]
        assert sell_stock(db, uid, name, "Karma", 1)[0]
        assert liquidate_stock(db, "Karma") == []
        with sqlite3.connect(db) as conn:
            assert not conn.execute("SELECT * FROM user_stocks").fetchall()

    @pytest.mark.parametrize("shares", [2**53 + 1, 200_000_000_000_000])
    def test_large_payout_preserves_shares_and_existing_cent(
        self, funded_user: tuple, shares: int,
    ) -> None:
        db, uid, name = funded_user
        user = User.create_if_not_exists(uid, name)
        user.money = 0.01
        with sqlite3.connect(db) as conn:
            conn.execute("INSERT INTO user_stocks VALUES (?, 'Karma', ?)", (uid, shares))
        assert not sell_stock(db, uid, name, "Karma", shares)[0]
        with pytest.raises(ValueError, match="accurately"):
            liquidate_stock(db, "Karma")
        assert user.money == 0.01 and user.dirty
        assert get_user_stocks(db, uid)[0][1] == shares

    @pytest.mark.parametrize("holders", [1, 100])
    def test_cold_liquidation_uses_one_connection(self, db: Path, holders: int) -> None:
        """Settle uncached holders without opening a connection for each account."""
        with sqlite3.connect(db) as conn:
            conn.executemany(
                "INSERT INTO users (id, name) VALUES (?, 'holder')", [(i,) for i in range(holders)],
            )
            conn.execute("INSERT INTO user_stocks SELECT id, 'Karma', 2 FROM users")
        with patch("sqlite3.connect", wraps=sqlite3.connect) as connect:
            assert len(liquidate_stock(db, "Karma")) == holders
            assert connect.call_count == 1
        with sqlite3.connect(db) as conn:
            rows = conn.execute("SELECT COUNT(*) FROM users WHERE money = 10").fetchone()
            assert rows == (holders,)
            assert not conn.execute("SELECT * FROM user_stocks").fetchall()

    def test_missing_holder_aborts_without_creating_account(self, funded_user: tuple) -> None:
        db, uid, name = funded_user
        user = User.create_if_not_exists(uid, name)
        with sqlite3.connect(db) as conn:
            conn.executemany(
                "INSERT INTO user_stocks VALUES (?, 'Karma', 1)", [(uid,), (uid + 1,)],
            )
        with pytest.raises(ValueError, match="missing"):
            liquidate_stock(db, "Karma")
        assert User.from_db(uid + 1) is None
        assert user.money == 100_000 and not user.dirty
        for holder in (uid, uid + 1):
            assert get_user_stocks(db, holder) == [("Karma", 1, 5)]

    async def test_commit_blocked_by_reader(self, funded_user: tuple) -> None:
        """A lock at commit rolls back the trade and gives the buyer a retry message."""
        db, uid, name = funded_user
        user = User.create_if_not_exists(uid, name)
        user.money = 50
        user.message_count += 1
        view = ConfirmView(
            "Buy", "Karma", 1, 5, lambda qty: buy_stock(db, uid, name, "Karma", qty),
        )
        interaction = Mock(response=AsyncMock())
        with closing(sqlite3.connect(db)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM users").fetchall()
            await view.confirm.callback(interaction)
        response = interaction.response.edit_message.await_args.kwargs
        assert "try again" in response["embed"].description
        assert get_user_stocks(db, uid) == []
        assert user.money == 50 and user.dirty
        assert User.from_db(uid).money == 100_000
        assert buy_stock(db, uid, name, "Karma", 1)[0]
        saved = User.from_db(uid)
        assert saved.money == user.money == 45
        assert saved.message_count == 1 and not user.dirty

    async def test_retirement_acknowledges_before_waiting_for_autosave(
        self, funded_user: tuple,
    ) -> None:
        db, uid, name = funded_user
        assert buy_stock(db, uid, name, "Karma", 1)[0]
        ctx = Mock(author=Mock(id=uid), send=AsyncMock(), defer=AsyncMock())
        acknowledged = asyncio.Event()
        ctx.defer.side_effect = acknowledged.set
        lock = asyncio.Lock()
        with (
            patch("bot.cogs.misc.admin.USERS_DB_PATH", db),
            patch("bot.cogs.misc.admin.USER_WRITE_LOCK", lock),
        ):
            async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
                async with lock:
                    admin = Admin(Mock(admin_id=uid))
                    tasks.create_task(Admin.retire_stock.callback(admin, ctx, "Karma"))
                    await acknowledged.wait()
                    assert get_user_stocks(db, uid) == [("Karma", 1, 5)]
        ctx.send.assert_awaited_once()
        assert get_user_stocks(db, uid) == []
        assert User.from_db(uid).money == 100_000

    async def test_confirmation_acknowledges_during_database_lock_handoff(self) -> None:
        lock = type(user_module.USER_WRITE_LOCK)()
        interaction = AsyncMock()
        execute = Mock(return_value=(True, "Bought"))
        view = ConfirmView("Buy", "Karma", 1, 5, execute)
        entered = asyncio.Event()

        async def queued_write():
            entered.set()
            async with lock:
                interaction.response.defer.assert_awaited_once()
                execute.assert_not_called()

        with patch("utils.money.stock_views.USER_WRITE_LOCK", lock):
            async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
                async with lock:
                    tasks.create_task(queued_write())
                    await entered.wait()
                # The queued writer has the permit but has not resumed yet.
                await view.confirm.callback(interaction)
        execute.assert_called_once_with(1)

    async def test_retirement_reports_database_failure(self, funded_user: tuple) -> None:
        db, uid, name = funded_user
        assert buy_stock(db, uid, name, "Karma", 1)[0]
        ctx = Mock(author=Mock(id=uid), send=AsyncMock())
        with patch("bot.cogs.misc.admin.USERS_DB_PATH", db), sqlite3.connect(db) as writer:
            writer.execute("BEGIN IMMEDIATE")
            await Admin.retire_stock.callback(Admin(Mock(admin_id=uid)), ctx, "Karma")
        assert "try again" in ctx.send.await_args.args[0]
        assert get_user_stocks(db, uid) == [("Karma", 1, 5)]

    @pytest.mark.parametrize("price", [0, -1, float("inf"), 1e-20])
    def test_invalid_or_unrepresentable_trade(self, funded_user: tuple, price: float) -> None:
        db, uid, name = funded_user
        user = User.create_if_not_exists(uid, name)
        assert buy_stock(db, uid, name, "Karma", 1)[0]
        with sqlite3.connect(db) as conn:
            conn.execute("UPDATE stock_prices SET price = ? WHERE name = 'Karma'", (price,))
        assert not buy_stock(db, uid, name, "Karma", 1)[0]
        assert not sell_stock(db, uid, name, "Karma", 1)[0]
        with pytest.raises(ValueError, match="accurately"):
            liquidate_stock(db, "Karma")
        assert user.money == User.from_db(uid).money == 99_995
        assert get_user_stocks(db, uid) == [("Karma", 1, price)]

    @pytest.mark.parametrize("operation", ["buy", "sell", "liquidate"])
    def test_failed_write_preserves_state_and_retry(self, db: Path, operation: str) -> None:
        """Abort a real SQLite write with both clean and unsaved accounts."""
        alice = User.create_if_not_exists(1, "alice")
        bob = User.create_if_not_exists(2, "bob")
        for user in (alice, bob):
            user.money = 100
            user.save()
            assert buy_stock(db, user.id, user.name, "Dizznem", 2)[0]
            user.save()
        bob.money += 5

        statement = {"buy": "INSERT", "sell": "UPDATE", "liquidate": "DELETE"}[operation]
        with sqlite3.connect(db) as conn:
            conn.execute(f"""
                CREATE TRIGGER fail_trade BEFORE {statement} ON user_stocks
                BEGIN SELECT RAISE(ABORT, 'write failed'); END
            """)

        def execute() -> None:
            if operation == "liquidate":
                liquidate_stock(db, "Dizznem")
            else:
                trade = buy_stock if operation == "buy" else sell_stock
                assert trade(db, alice.id, alice.name, "Dizznem", 1)[0]

        with pytest.raises(sqlite3.IntegrityError, match="write failed"):
            execute()
        assert (alice.money, alice.dirty) == (80, False)
        assert (bob.money, bob.dirty) == (85, True)
        for user in (alice, bob):
            assert User.from_db(user.id).money == 80
            assert get_user_stocks(db, user.id) == [("Dizznem", 2, 20)]

        with sqlite3.connect(db) as conn:
            conn.execute("DROP TRIGGER fail_trade")
        execute()
        shares = {"buy": 3, "sell": 1, "liquidate": 0}[operation]
        assert alice.money == User.from_db(alice.id).money == 100 - 10 * shares
        assert get_user_stocks(db, alice.id) == (
            [("Dizznem", shares, shares * 10)] if shares else []
        )
        if operation == "liquidate":
            assert bob.money == User.from_db(bob.id).money == 105
            assert get_user_stocks(db, bob.id) == []

    def test_late_liquidation_failure_rolls_back_every_holder(self, db: Path) -> None:
        for uid in (1, 2):
            user = User.create_if_not_exists(uid, str(uid))
            user.money = 100
            assert buy_stock(db, uid, user.name, "Dizznem", 1)[0]
        with sqlite3.connect(db) as conn:
            conn.execute("""
                CREATE TRIGGER fail_payout BEFORE UPDATE OF money ON users
                WHEN (SELECT COUNT(*) FROM users WHERE money = 100) = 1
                BEGIN SELECT RAISE(ABORT, 'second payout'); END
            """)
        with pytest.raises(sqlite3.IntegrityError, match="second payout"):
            liquidate_stock(db, "Dizznem")
        for uid in (1, 2):
            assert User.create_if_not_exists(uid, "").money == User.from_db(uid).money == 90
            assert get_user_stocks(db, uid) == [("Dizznem", 1, 10)]

    @given(
        cents=st.integers(1, 100_000),
        shares=st.integers(1, 10_000),
    )
    def test_fixed_price_round_trip(self, cents: int, shares: int) -> None:
        """Rejected trades preserve state and selling at the buy price restores cash."""
        db = Path(":memory:")
        with (
            closing(sqlite3.connect(":memory:")) as conn,
            patch("sqlite3.connect", return_value=conn),
            patch("user.DB_PATH", db),
            patch("user.USER_CACHE", {}),
        ):
            init_db()
            ensure_stocks_tables(db)
            with conn:
                conn.execute(
                    "UPDATE stock_prices SET price = ? WHERE name = 'Karma'", (cents / 100,),
                )
            user = User.create_if_not_exists(1, "alice")
            start = (cents * shares + 1) / 100
            user.money = start
            assert buy_stock(db, 1, "alice", "Karma", shares)[0]
            assert user.money == pytest.approx(0.01, abs=1e-8)
            assert not sell_stock(db, 1, "alice", "Karma", shares + 1)[0]
            assert not buy_stock(db, 1, "alice", "Karma", 2)[0]
            assert user.money == pytest.approx(0.01, abs=1e-8)
            [(name, held, value)] = get_user_stocks(db, 1)
            assert (name, held) == ("Karma", shares)
            assert value == pytest.approx(cents * shares / 100, abs=1e-8)
            assert sell_stock(db, 1, "alice", "Karma", shares)[0]
            assert user.money == pytest.approx(start, abs=1e-8)
            assert User.from_db(1).money == pytest.approx(start, abs=1e-8)
            assert get_user_stocks(db, 1) == []


class TestGetUserStocks:
    """Tests for get_user_stocks."""

    def test_empty_portfolio(self, funded_user: tuple) -> None:
        """Test that a new user has an empty stock portfolio."""
        db, user_id, _ = funded_user
        holdings = get_user_stocks(db, user_id)
        assert holdings == []

    def test_portfolio_after_purchase(self, funded_user: tuple) -> None:
        """Test that the portfolio reflects purchased stocks."""
        db, user_id, username = funded_user
        buy_stock(db, user_id, username, "Dizznem", 3)
        holdings = get_user_stocks(db, user_id)
        assert len(holdings) == 1
        name, qty, value = holdings[0]
        assert name == "Dizznem"
        assert qty == 3  # noqa: PLR2004
        assert value > 0


class TestLiquidateStock:
    """Tests for liquidate_stock."""

    def test_invalid_stock_raises(self, db: Path) -> None:
        """Test that liquidating a nonexistent stock raises ValueError."""
        with pytest.raises(ValueError, match="does not exist"):
            liquidate_stock(db, "FakeStock")

    def test_no_holders_returns_empty(self, db: Path) -> None:
        """Test that a stock with no holders returns an empty list."""
        assert liquidate_stock(db, "Dizznem") == []

    def test_pays_out_holder_at_current_price(self, funded_user: tuple) -> None:
        """Test that a holder is paid quantity * price and settlement is reported."""
        from user import USER_CACHE  # noqa: PLC0415

        db, user_id, username = funded_user
        price: float = get_price(db, "Dizznem")  # type: ignore[assignment]
        buy_stock(db, user_id, username, "Dizznem", 4)

        settlements = liquidate_stock(db, "Dizznem")

        assert settlements == [(user_id, 4, price, price * 4)]
        user: User = USER_CACHE[user_id]
        assert user.money == pytest.approx(100_000.0 - price * 4 + price * 4)

    def test_clears_holdings_after_liquidation(self, funded_user: tuple) -> None:
        """Test that holders own nothing after their stock is liquidated."""
        db, user_id, username = funded_user
        buy_stock(db, user_id, username, "Dizznem", 4)
        liquidate_stock(db, "Dizznem")
        assert get_user_stocks(db, user_id) == []

    def test_second_liquidation_is_a_no_op(self, funded_user: tuple) -> None:
        """Test that liquidating an already-empty stock returns no settlements."""
        db, user_id, username = funded_user
        buy_stock(db, user_id, username, "Dizznem", 4)
        liquidate_stock(db, "Dizznem")
        assert liquidate_stock(db, "Dizznem") == []

    def test_only_liquidates_named_stock(self, funded_user: tuple) -> None:
        """Test that other stocks the user owns are left untouched."""
        db, user_id, username = funded_user
        buy_stock(db, user_id, username, "Dizznem", 2)
        buy_stock(db, user_id, username, "Karma", 2)

        liquidate_stock(db, "Dizznem")

        holdings = get_user_stocks(db, user_id)
        assert len(holdings) == 1
        assert holdings[0][0] == "Karma"

    def test_settles_multiple_holders(self, db: Path) -> None:
        """Test that every holder of a stock is included in the settlement."""
        with sqlite3.connect(db) as conn:
            conn.execute(
                "INSERT INTO users (id, name, money) VALUES (?, ?, ?)",
                (1, "alice", 100_000.0),
            )
            conn.execute(
                "INSERT INTO users (id, name, money) VALUES (?, ?, ?)",
                (2, "bob", 100_000.0),
            )
        buy_stock(db, 1, "alice", "Dizznem", 3)
        buy_stock(db, 2, "bob", "Dizznem", 5)

        settlements = liquidate_stock(db, "Dizznem")

        settled_user_ids = {s[0] for s in settlements}
        assert settled_user_ids == {1, 2}
