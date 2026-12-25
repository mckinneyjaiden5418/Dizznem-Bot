"""Ranking correctness and query growth on isolated users databases."""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import get_ident
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import pytest
from bot.cogs.misc import user_info
from hypothesis import given
from hypothesis import strategies as st
from user import init_db
from utils.misc import leaderboard, leaderboard_views
from utils.money.stocks import ensure_stocks_tables


@pytest.fixture
def db(users_db: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(users_db.parent)
    ensure_stocks_tables(users_db)
    with sqlite3.connect(users_db) as conn:
        conn.execute("UPDATE stock_prices SET price = 5 WHERE name = 'Karma'")
    monkeypatch.setattr(leaderboard, "USERS_DB_PATH", users_db)
    return users_db


@pytest.mark.parametrize("populated", [False, True])
def test_missing_user_is_unranked(db: Path, populated: bool) -> None:
    if populated:
        with sqlite3.connect(db) as conn:
            conn.execute("INSERT INTO users (id, name) VALUES (1, 'Alice')")

    assert leaderboard.get_balance_rank(db, 99) is None
    assert leaderboard.get_prestige_rank(db, 99) is None
    assert leaderboard.get_level_rank(db, 99) is None
    assert leaderboard.get_networth_rank(db, 99) is None
    assert leaderboard.get_all_ranks(db, 99) == {
        "balance": None, "networth": None, "prestige": None, "level": None,
    }


@pytest.mark.parametrize("category", ["balance", "networth", "prestige", "level"])
def test_leaderboard_and_profile_share_tied_ranks(db: Path, category: str) -> None:
    with sqlite3.connect(db) as conn:
        conn.executemany(
            "INSERT INTO users (id, name, money, prestige, level) VALUES (?, ?, ?, ?, ?)",
            [(2, "Bob", 5, 2, 4), (1, "Alice", 5, 2, 4),
             (3, "Carol", 1, 1, 1), (4, "Dan", 0, 0, 0)],
        )

    description = leaderboard.build_leaderboard_embed(category).description
    assert description is not None
    expected = [(1, "Alice", 1), (2, "Bob", 1), (3, "Carol", 3), (4, "Dan", 4)]
    assert [m for m in description if m in "🥇🥈🥉"] == ["🥇", "🥇", "🥉"]
    for line, (uid, name, rank) in zip(description.splitlines(), expected, strict=True):
        assert line.startswith(f"`{rank}.` **{name}**")
        assert leaderboard.get_all_ranks(db, uid)[category] == rank


def test_networth_uses_only_current_priced_holdings_in_requested_db(
    db: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    other_db = db.with_name("other.db")
    ensure_stocks_tables(other_db)
    monkeypatch.setattr(leaderboard, "USERS_DB_PATH", other_db)
    with sqlite3.connect(db) as conn:
        conn.executemany(
            "INSERT INTO users (id, name, money) VALUES (?, ?, ?)",
            [(1, "Alice", 10), (2, "Bob", 30), (3, "Carol", 25)],
        )
        conn.executemany(
            "INSERT INTO user_stocks VALUES (?, ?, ?)",
            [(1, "Karma", 2), (1, "So6", 1), (2, "Karma", -1), (2, "Unknown", 5)],
        )
        conn.execute("UPDATE stock_prices SET price = 8.25 WHERE name = 'Karma'")
        conn.execute("UPDATE stock_prices SET price = 7.5 WHERE name = 'So6'")

    assert leaderboard.get_networth_leaderboard(db, limit=2) == [
        ("Alice", 34), ("Bob", 30),
    ]
    assert leaderboard.get_networth_leaderboard(db, limit=0) == []
    assert leaderboard.get_networth_leaderboard(db, limit=-1) == [("Alice", 34), ("Bob", 30)]
    assert leaderboard.get_networth_rank(db, 3) == 3
    assert leaderboard.get_all_ranks(db, 1)["networth"] == 1


async def test_discord_rankings_run_off_event_loop(
    db: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    with sqlite3.connect(db) as conn:
        conn.executemany(
            "INSERT INTO users (id, name, money, level) VALUES (?, ?, ?, ?)",
            [(1, "Alice", 10, 2), (2, "Bob", 5, 1)],
        )
        conn.execute("INSERT INTO user_stocks VALUES (2, 'Karma', 2)")

    loop_thread = get_ident()
    monkeypatch.setattr(user_info, "USERS_DB_PATH", db)

    def off_loop(func):
        def checked(*args, **kwargs):
            assert get_ident() != loop_thread
            return func(*args, **kwargs)

        return checked

    for module, func in (
        (user_info, leaderboard.get_level_rank),
        (user_info, leaderboard.get_all_ranks),
        (user_info, leaderboard.build_leaderboard_embed),
        (leaderboard_views, leaderboard.build_leaderboard_embed),
    ):
        monkeypatch.setattr(module, func.__name__, off_loop(func))

    cog = user_info.UserInfo(Mock())
    ctx = Mock(author=Mock(id=2, display_name="Bob"), send=AsyncMock())
    ctx.author.name = "Bob"
    await cog.level.callback(cog, ctx)
    level_fields = ctx.send.await_args.kwargs["embed"].fields
    assert any("Server Rank" in f.name and "#2" in f.value for f in level_fields)
    # Avatar failure must preserve the original embed and its rankings.
    ctx.author.display_avatar.replace.return_value.read = AsyncMock(side_effect=TimeoutError)
    await cog.profile.callback(cog, ctx)
    profile_fields = ctx.send.await_args.kwargs["embed"].fields
    rankings = next(f.value for f in profile_fields if "Server Rankings" in f.name)
    assert "Balance: **#2**" in rankings
    assert "Net Worth: **#1**" in rankings

    await cog.leaderboard.callback(cog, ctx)
    response = ctx.send.await_args.kwargs
    assert response["embed"].description.startswith("`1.` **Alice**")
    assert response["embed"].description.splitlines()[1].endswith("🥈")
    view = response["view"]
    interaction = AsyncMock()
    with patch.object(type(view.select_category), "values", ["networth"]):
        await view.select_category.callback(interaction)
    edited = interaction.edit_original_response.await_args.kwargs
    assert edited["embed"].description.startswith("`1.` **Bob**")
    assert [o.value for o in view.select_category.options if o.default] == ["networth"]


async def test_slow_category_does_not_overwrite_newer_selection(db: Path) -> None:
    view = leaderboard_views.LeaderboardView()
    first = AsyncMock()
    latest = AsyncMock()
    started = asyncio.Event()
    release = asyncio.Event()

    async def query(func, category):
        if category == "networth":
            started.set()
            await release.wait()
        return func(category)

    menu = view.select_category
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        with patch("asyncio.to_thread", query):
            with patch.object(type(menu), "values", ["networth"]):
                pending = tasks.create_task(menu.callback(first))
                await started.wait()
                first.response.defer.assert_awaited_once()
            with patch.object(type(menu), "values", ["level"]):
                await menu.callback(latest)
            release.set()
            await pending

    first.edit_original_response.assert_not_awaited()
    assert "Level" in latest.edit_original_response.await_args.kwargs["embed"].title
    assert [o.value for o in menu.options if o.default] == ["level"]


async def test_category_acknowledged_while_previous_edit_is_pending(
    db: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    menu = leaderboard_views.LeaderboardView().select_category
    editing = asyncio.Event()
    acknowledged = asyncio.Event()
    release = asyncio.Event()

    async def slow_edit(**kwargs):
        editing.set()
        await release.wait()

    # Finish the query without yielding so only the edit lock can delay the edit.
    async def immediate_query(func, category):
        return func(category)

    monkeypatch.setattr(asyncio, "to_thread", immediate_query)
    first, latest = AsyncMock(), AsyncMock()
    first.edit_original_response.side_effect = slow_edit
    latest.response.defer.side_effect = acknowledged.set
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        with patch.object(type(menu), "values", ["balance"]):
            tasks.create_task(menu.callback(first))
            await editing.wait()
        with patch.object(type(menu), "values", ["level"]):
            tasks.create_task(menu.callback(latest))
            await acknowledged.wait()
        latest.edit_original_response.assert_not_awaited()
        release.set()

    assert "Level" in latest.edit_original_response.await_args.kwargs["embed"].title


@given(
    accounts=st.lists(
        st.tuples(st.integers(0, 50), st.integers(0, 5), st.integers(0, 3), st.integers(0, 8)),
        min_size=1,
        max_size=15,
    ),
)
def test_rankings_match_balances_and_holdings(
    accounts: list[tuple[int, int, int, int]],
) -> None:
    # Keep one private in-memory database alive across the helpers' connections.
    db = Path(f"file:{uuid4().hex}?mode=memory&cache=shared")
    connect = sqlite3.connect

    def connect_example(path: Path) -> sqlite3.Connection:
        assert path == db
        return connect(db, uri=True)

    with (
        patch("sqlite3.connect", connect_example),
        closing(sqlite3.connect(db)) as conn,
        patch("user.DB_PATH", db),
        patch("user.USER_CACHE", {}),
    ):
        init_db()
        ensure_stocks_tables(db)
        conn.execute("UPDATE stock_prices SET price = 5 WHERE name = 'Karma'")
        scores = {"balance": [], "networth": [], "prestige": [], "level": []}
        for uid, (balance, shares, prestige, level) in enumerate(accounts, 1):
            conn.execute(
                "INSERT INTO users (id, name, money, prestige, level) VALUES (?, ?, ?, ?, ?)",
                (uid, str(uid), balance, prestige, level),
            )
            if shares:
                conn.execute("INSERT INTO user_stocks VALUES (?, 'Karma', ?)", (uid, shares))
            scores["balance"].append(balance)
            scores["networth"].append(balance + 5 * shares)
            scores["prestige"].append(prestige)
            scores["level"].append(level)

        conn.commit()
        boards = {
            "balance": leaderboard.get_balance_leaderboard(db),
            "networth": leaderboard.get_networth_leaderboard(db),
            "prestige": leaderboard.get_prestige_leaderboard(db),
            "level": leaderboard.get_level_leaderboard(db),
        }
        for category, values in scores.items():
            ordered = sorted(enumerate(values, 1), key=lambda pair: -pair[1])
            assert boards[category] == [(str(uid), value) for uid, value in ordered[:10]]

        for uid in range(1, len(accounts) + 1):
            expected = {
                key: 1 + sum(value > values[uid - 1] for value in values)
                for key, values in scores.items()
            }
            assert leaderboard.get_all_ranks(db, uid) == expected
            assert leaderboard.get_balance_rank(db, uid) == expected["balance"]
            assert leaderboard.get_networth_rank(db, uid) == expected["networth"]
            assert leaderboard.get_prestige_rank(db, uid) == expected["prestige"]
            assert leaderboard.get_level_rank(db, uid) == expected["level"]


@pytest.mark.parametrize("size", [10, 500])
def test_leaderboard_and_profile_query_counts(db: Path, size: int) -> None:
    with sqlite3.connect(db) as conn:
        conn.executemany(
            "INSERT INTO users (id, name, money) VALUES (?, ?, ?)",
            [(i, str(i), i) for i in range(1, size + 1)],
        )
        conn.executemany(
            "INSERT INTO user_stocks VALUES (?, 'Karma', 1)",
            [(i,) for i in range(1, size + 1)],
        )

    statements: list[str] = []
    connect = sqlite3.connect

    def traced_connect(path: Path) -> sqlite3.Connection:
        connection = connect(path)
        connection.set_trace_callback(statements.append)
        return connection

    with patch("sqlite3.connect", traced_connect):
        assert leaderboard.get_networth_leaderboard(db) == [
            (str(i), i + 5) for i in range(size, size - 10, -1)
        ]
        assert len(statements) == 1
        statements.clear()
        assert leaderboard.get_all_ranks(db, 1) == {
            "balance": size, "networth": size, "prestige": 1, "level": 1,
        }
        assert len(statements) == 1
