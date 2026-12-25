"""Tests for user.py."""

import asyncio
import sqlite3
import threading
from collections.abc import Awaitable, Callable
from contextlib import closing
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
import user as user_module
from bot.cogs.money.money import Money
from hypothesis import example, given
from hypothesis import strategies as st
from user import User, init_db
from utils.money.stock_views import ConfirmView
from utils.money.stocks import buy_stock, ensure_stocks_tables, get_user_stocks


@pytest.fixture
def user(users_db: Path) -> User:
    """Return a new account in this test's database."""
    return User.create_if_not_exists(user_id=1, username="karma")


class TestUserCreation:
    """Tests for creating new user records."""

    def test_new_account_defaults(self, user: User) -> None:
        assert user.id == 1
        assert user.name == "karma"
        assert user.money == 0.0
        assert user.level == user.prestige == user.message_count == 0
        assert not user.dirty

    def test_returns_same_user_from_cache(self, user: User) -> None:
        """Test that create_if_not_exists returns cached user instances."""
        same_user: User = User.create_if_not_exists(user_id=1, username="karma")
        assert user is same_user


class TestDirtyTracking:
    """Tests for User dirty tracking behavior."""

    @pytest.mark.parametrize(
        ("field", "value"),
        [("money", 99_999.0), ("level", 5), ("prestige", 3), ("message_count", 10)],
    )
    def test_change_is_dirty_until_saved(
        self, users_db: Path, user: User, field: str, value: float,
    ) -> None:
        """Each change alone must trigger autosave and survive reloading."""
        setattr(user, field, value)
        assert user.dirty
        user.save()
        assert not user.dirty
        with sqlite3.connect(users_db) as conn:
            conn.row_factory = sqlite3.Row
            saved = conn.execute("SELECT * FROM users WHERE id = ?", (user.id,)).fetchone()
        assert saved[field] == value


async def test_autosave_skips_clean_users(
    users_db: Path, autosave_once: Callable[[], Awaitable[None]],
) -> None:
    clean = User.create_if_not_exists(1, "clean")
    changed = [User.create_if_not_exists(i, str(i)) for i in (2, 3)]
    for account in changed:
        account.money = 42.5
        account.message_count = 9
    with sqlite3.connect(users_db) as conn:
        conn.execute("""
            CREATE TRIGGER protect_clean BEFORE UPDATE ON users WHEN OLD.id = 1
            BEGIN SELECT RAISE(ABORT, 'unexpected clean write'); END
        """)
    with patch("sqlite3.connect", wraps=sqlite3.connect) as connect:
        await autosave_once()
    assert connect.call_count == 1
    assert not clean.dirty
    for account in changed:
        saved = User.from_db(account.id)
        assert saved is not None and not account.dirty
        assert (saved.money, saved.message_count) == (42.5, 9)

    with patch("sqlite3.connect", side_effect=AssertionError("Clean cycle opened SQLite")):
        await autosave_once()


@pytest.mark.parametrize("failure", ["write", "commit"])
async def test_autosave_retries_whole_batch_in_same_task(
    users_db: Path, failure: str, caplog: pytest.LogCaptureFixture,
) -> None:
    accounts = [User.create_if_not_exists(i, str(i)) for i in (1, 2, 3)]
    for account in accounts:
        account.money = account.id * 10
    pauses = 0

    async def pause(delay: float) -> None:
        nonlocal pauses
        assert delay == user_module.SAVE_INTERVAL
        pauses += 1
        if pauses == 2:
            raise asyncio.CancelledError
        assert all(a.dirty and a.money == a.id * 10 for a in accounts)
        with sqlite3.connect(users_db) as conn:
            assert dict(conn.execute("SELECT id, money FROM users")) == {1: 0, 2: 0, 3: 0}
            if failure == "write":
                conn.execute("DROP TRIGGER reject_second")
            else:
                reader.rollback()
        accounts[2].money += 5

    with closing(sqlite3.connect(users_db)) as reader:
        if failure == "write":
            reader.execute("""
                CREATE TRIGGER reject_second BEFORE UPDATE ON users WHEN OLD.id = 2
                BEGIN SELECT RAISE(ABORT, 'injected failure'); END
            """)
        else:
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM users").fetchall()
        with patch("user.asyncio.sleep", pause), pytest.raises(asyncio.CancelledError):
            await user_module.autosave()
    assert pauses == 2
    assert "autosave" in caplog.text.lower()
    assert all(not account.dirty for account in accounts)
    with sqlite3.connect(users_db) as conn:
        assert dict(conn.execute("SELECT id, money FROM users")) == {1: 10, 2: 20, 3: 35}


async def test_autosave_keeps_edits_made_during_commit(
    users_db: Path, user: User, autosave_once: Callable[[], Awaitable[None]],
) -> None:
    user.money = 50
    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    edited = threading.Event()
    during_commit = []
    connect = sqlite3.connect

    def edit() -> None:
        user.money += 10
        user.message_count += 1
        edited.set()

    def trace(sql: str) -> None:
        if sql == "COMMIT":
            loop.call_soon_threadsafe(edit)
            during_commit.append(edited.wait(timeout=5))

    def tracked(path: Path, **kwargs) -> sqlite3.Connection:
        assert path == users_db and threading.get_ident() != loop_thread
        conn = connect(path, **kwargs)
        conn.set_trace_callback(trace)
        return conn

    with patch("sqlite3.connect", tracked):
        await autosave_once()
    assert during_commit == [True] and user.dirty
    assert (user.money, user.message_count) == (60, 1)
    await autosave_once()
    saved = User.from_db(user.id)
    assert saved is not None and not user.dirty
    assert (saved.money, saved.message_count) == (60, 1)


async def test_queued_autosave_cannot_undo_stock_purchase(
    users_db: Path, user: User, autosave_once: Callable[[], Awaitable[None]],
) -> None:
    ensure_stocks_tables(users_db)
    recipient = User.create_if_not_exists(2, "recipient")
    user.money = 100
    user.save()
    user.money -= 10
    recipient.money += 10
    loop = asyncio.get_running_loop()
    submit = loop.run_in_executor

    def trade_first(executor, func, *args):
        loop.run_in_executor = submit
        assert buy_stock(users_db, user.id, user.name, "Karma", 1)[0]
        user.message_count += 1
        return submit(executor, func, *args)

    with patch.object(loop, "run_in_executor", trade_first):
        await autosave_once()
    saved = User.from_db(user.id)
    assert saved is not None and saved.money == user.money == 85
    assert saved.message_count == 1 and not user.dirty
    assert User.from_db(recipient.id).money == 10 and not recipient.dirty
    assert get_user_stocks(users_db, user.id) == [("Karma", 1, 5)]


async def test_failed_trade_cannot_split_queued_autosave_transfer(
    users_db: Path, user: User, autosave_once: Callable[[], Awaitable[None]],
) -> None:
    ensure_stocks_tables(users_db)
    recipient = User.create_if_not_exists(2, "recipient")
    user.money = 100
    user.save()
    user.money -= 10
    recipient.money += 10
    loop = asyncio.get_running_loop()
    submit = loop.run_in_executor

    def fail_trade_first(executor, func, *args):
        loop.run_in_executor = submit
        with closing(sqlite3.connect(users_db)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM users").fetchall()
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                buy_stock(users_db, user.id, user.name, "Karma", 1)
        return submit(executor, func, *args)

    with patch.object(loop, "run_in_executor", fail_trade_first):
        await autosave_once()
    assert get_user_stocks(users_db, user.id) == []
    assert not user.dirty and not recipient.dirty
    with sqlite3.connect(users_db) as conn:
        assert dict(conn.execute("SELECT id, money FROM users")) == {1: 90, 2: 10}


@pytest.mark.parametrize("spend", [0, 50], ids=["paid", "insufficient-after-wait"])
async def test_new_recipient_waits_for_autosave_and_rechecks_funds(
    users_db: Path, user: User, autosave_once: Callable[[], Awaitable[None]],
    monkeypatch: pytest.MonkeyPatch, spend: int,
) -> None:
    monkeypatch.setattr(user_module, "USER_WRITE_LOCK", asyncio.Lock())
    user.money = 100
    ctx = Mock(author=user, send=AsyncMock())
    response = ctx.interaction.response
    response.is_done.return_value = False
    response.send_message = AsyncMock()
    recipient = Mock(id=2, display_name="new")
    recipient.name = "new"
    loop = asyncio.get_running_loop()
    writing = asyncio.Event()
    release = threading.Event()
    write = user_module._write_user

    def pause_write(conn, row):
        write(conn, row)
        loop.call_soon_threadsafe(writing.set)
        assert release.wait(timeout=5)

    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        with patch("user._write_user", pause_write):
            tasks.create_task(autosave_once())
            await writing.wait()
        try:
            transfer = tasks.create_task(Money.give.callback(Money(Mock()), ctx, recipient, "80"))
            turn = asyncio.Event()
            loop.call_soon(turn.set)
            await turn.wait()
            assert not transfer.done()
            response.send_message.assert_awaited_once()
            assert response.send_message.await_args.kwargs["ephemeral"]
            assert await User.get_or_create(user.id, user.name) is user
            user.money -= spend
        finally:
            release.set()
    ctx.send.assert_awaited_once()
    if spend:
        assert ctx.send.await_args.kwargs["ephemeral"]
        assert "not have enough" in ctx.send.await_args.kwargs["embed"].description
    else:
        assert not ctx.send.await_args.kwargs.get("ephemeral")
    assert user.money == (50 if spend else 20) and user.dirty
    with sqlite3.connect(users_db) as conn:
        assert dict(conn.execute("SELECT id, money FROM users")) == {1: 100, 2: 0}
    await autosave_once()
    with sqlite3.connect(users_db) as conn:
        expected = {1: 50, 2: 0} if spend else {1: 20, 2: 80}
        assert dict(conn.execute("SELECT id, money FROM users")) == expected


@pytest.mark.parametrize("cancel", [False, True], ids=["normal", "cancelled-twice"])
async def test_stock_confirmation_waits_for_active_autosave(
    users_db: Path, user: User, autosave_once: Callable[[], Awaitable[None]],
    monkeypatch: pytest.MonkeyPatch, cancel: bool,
) -> None:
    # Contended locks bind to the current test's event loop.
    lock = asyncio.Lock()
    monkeypatch.setattr(user_module, "USER_WRITE_LOCK", lock)
    monkeypatch.setattr("utils.money.stock_views.USER_WRITE_LOCK", lock)
    ensure_stocks_tables(users_db)
    user.money = 100
    loop = asyncio.get_running_loop()
    writing = asyncio.Event()
    release = threading.Event()
    write = user_module._write_user

    def pause_write(conn, row):
        write(conn, row)
        loop.call_soon_threadsafe(writing.set)
        assert release.wait(timeout=5)

    view = ConfirmView(
        "Buy", "Karma", 1, 5, lambda qty: buy_stock(users_db, user.id, user.name, "Karma", qty),
    )
    interaction = AsyncMock()
    interaction.response.defer.side_effect = release.set
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        with patch("user._write_user", pause_write):
            task = tasks.create_task(autosave_once())
            await writing.wait()
        try:
            if cancel:
                # Cancel during the write and again while draining the worker.
                for _ in range(2):
                    task.cancel()
                    turn = asyncio.Event()
                    loop.call_soon(turn.set)
                    await turn.wait()
            assert not task.done()
            await view.confirm.callback(interaction)
        finally:
            release.set()
    assert task.cancelled() == cancel
    interaction.response.defer.assert_awaited_once()
    interaction.edit_original_response.assert_awaited_once()
    saved = User.from_db(user.id)
    assert saved is not None and saved.money == user.money == 95
    assert get_user_stocks(users_db, user.id) == [("Karma", 1, 5)]


async def test_cancelled_autosave_cannot_overwrite_shutdown_save(user: User) -> None:
    user.money = 50
    started = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    save = user_module._save_batch

    def delayed(*args):
        loop.call_soon_threadsafe(started.set)
        assert release.wait(timeout=5)
        return save(*args)

    with patch("user._save_batch", delayed):
        async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
            task = tasks.create_task(user_module.autosave())
            await started.wait()
            task.cancel()
            user.money = 75
            user_module.save_all_users()
            release.set()
    assert task.cancelled()
    saved = User.from_db(user.id)
    assert saved is not None and saved.money == user.money == 75
    assert not user.dirty


@given(
    user_id=st.integers(1, 2**63 - 1),
    name=st.text(min_size=1, max_size=32),
    money=st.floats(-1e12, 1e12),
    prestige=st.integers(0, 1_000),
    level=st.integers(0, 1_000),
    messages=st.integers(0, 1_000_000_000),
)
@example(user_id=2**63 - 1, name="O'Brien", money=32.12352532, prestige=2, level=5, messages=81)
def test_account_survives_cache_reload(
    user_id: int, name: str, money: float, prestige: int, level: int, messages: int,
) -> None:
    """Keep all fields together through a save, cache clear and fresh lookup."""
    with (
        closing(sqlite3.connect(":memory:")) as conn,
        patch("sqlite3.connect", return_value=conn),
        patch("user.DB_PATH", Path(":memory:")),
        patch("user.USER_CACHE", {}) as cache,
    ):
        init_db()
        other_id = 2 if user_id == 1 else 1
        User.create_if_not_exists(other_id, "other")
        account = User.create_if_not_exists(user_id, "initial")
        account.name = name
        account.money = money
        account.prestige = prestige
        account.level = level
        account.message_count = messages
        account.save()
        assert not account.dirty
        assert not conn.in_transaction

        cache.clear()
        loaded = User.create_if_not_exists(user_id, "fallback")
        assert loaded is not account and not loaded.dirty
        assert (loaded.id, loaded.name, loaded.money) == (user_id, name, money)
        assert (loaded.prestige, loaded.level, loaded.message_count) == (prestige, level, messages)
        other = User.from_db(other_id)
        assert other is not None
        assert (other.name, other.money, other.prestige, other.level, other.message_count) == (
            "other", 0, 0, 0, 0,
        )


@given(level=st.integers(min_value=0, max_value=1_000))
@example(level=0)
@example(level=1)
def test_level_up_boundary(level: int) -> None:
    """Thresholds start at 100 and increase by 52, 56, 60, ... messages."""
    threshold = 100 + sum(52 + 4 * step for step in range(level))
    user = User(1, "karma", money=0, prestige=0, level=level, message_count=threshold - 1)
    assert user.level_up_if_able() is False
    assert user.level == level

    user.message_count += 1
    assert user.level_up_if_able() is True
    assert user.level == level + 1
