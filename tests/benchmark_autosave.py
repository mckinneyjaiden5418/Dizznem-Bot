"""Run explicitly with pytest -q -s tests/benchmark_autosave.py.

Use real temporary SQLite files and exclude seeding and verification from timing.
The batch comparison measures successful writes only, not equivalent fault handling.
"""

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

import pytest
import user


async def save_batch() -> None:
    """Compare with the existing single-transaction helper on the same event loop."""
    balances = {u: u.money for u in user.USER_CACHE.values() if u.dirty}
    if balances:
        with sqlite3.connect(user.DB_PATH) as conn:
            user.User.commit_balances(conn, balances)


async def measure(
    db: Path, save: Callable[[], Awaitable[None]],
) -> tuple[float, float, int, int]:
    """Time one cycle and the delay before an already-ready callback can run."""
    connect = sqlite3.connect
    connections = commits = 0

    def trace(statement: str) -> None:
        nonlocal commits
        if statement.strip().upper() == "COMMIT":
            commits += 1

    def tracked_connect(path: Path) -> sqlite3.Connection:
        nonlocal connections
        assert path == db
        connections += 1
        conn = connect(path)
        conn.set_trace_callback(trace)
        return conn

    loop = asyncio.get_running_loop()
    ready = loop.create_future()
    with patch("sqlite3.connect", tracked_connect):
        loop.call_soon(lambda: ready.set_result(perf_counter()))
        start = perf_counter()
        await save()
        elapsed = perf_counter() - start
        delay = (await ready) - start
    return elapsed * 1000, delay * 1000, connections, commits


@pytest.mark.parametrize("total, dirty", [(500, 0), (10, 10), (100, 100), (500, 100), (500, 500)])
@pytest.mark.parametrize("batch", [False, True], ids=["autosave", "batch"])
async def test_save_cycle(
    users_db: Path,
    autosave_once: Callable[[], Awaitable[None]],
    total: int,
    dirty: int,
    batch: bool,
) -> None:
    with sqlite3.connect(users_db) as conn:
        conn.executemany(
            "INSERT INTO users (id, name) VALUES (?, ?)",
            [(i, str(i)) for i in range(1, total + 1)],
        )
        rows = conn.execute("SELECT * FROM users ORDER BY id")
        accounts = [user.User.from_existing_row(row) for row in rows]

    samples = []
    for cycle in range(1, 7):  # One warmup, then five measured cycles.
        for account in accounts[:dirty]:
            account.money = account.id + cycle
            account.message_count = cycle
        sample = await measure(users_db, save_batch if batch else autosave_once)
        if cycle > 1:
            samples.append(sample)

        assert all(not account.dirty for account in accounts)
        with sqlite3.connect(users_db) as conn:
            saved = conn.execute("SELECT id, money, message_count FROM users ORDER BY id").fetchall()
        assert saved == [
            (i, i + cycle, cycle) if i <= dirty else (i, 0, 0)
            for i in range(1, total + 1)
        ]
        _, _, connections, commits = sample
        assert int(dirty > 0) <= commits <= dirty
        assert int(dirty > 0) <= connections <= dirty

    elapsed, delay, connections, commits = map(median, zip(*samples, strict=True))
    print(
        f"{'batch' if batch else 'autosave'} {dirty}/{total} dirty | "
        f"median {elapsed:.2f} ms | ready callback {delay:.2f} ms | "
        f"{connections} connections | {commits} commits"
    )
