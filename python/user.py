"""User related code."""

import asyncio
import atexit
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any, Self

from log import logger

DB_PATH: Path = Path("data/users.db")

USER_CACHE: dict[int, "User"] = {}
# Reserve the permit for the next waiter during handoff so locked() stays
# true until a new Discord interaction can proceed without queueing.
USER_WRITE_LOCK = asyncio.BoundedSemaphore(1)
SAVE_INTERVAL: int = 60

_Snapshot = tuple[str, float, int, int, int, int]


def _write_user(conn: sqlite3.Connection, row: _Snapshot) -> None:
    cursor = conn.execute(
        """
        UPDATE users
        SET name = ?, money = ?, prestige = ?, level = ?, message_count = ?
        WHERE id = ?
        """,
        row,
    )
    if cursor.rowcount != 1:
        raise sqlite3.IntegrityError("Could not save user.")


def init_db() -> None:
    """Initialize database if not done so already."""
    logger.info("Initiating database...")

    DB_PATH.parent.mkdir(exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                money REAL DEFAULT 0,
                prestige INTEGER DEFAULT 0,
                level INTEGER DEFAULT 0,
                message_count INTEGER DEFAULT 0
            )
        """,
        )

        conn.execute(
            "CREATE TABLE IF NOT EXISTS profile_colors "
            "(user_id INTEGER PRIMARY KEY, color TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS profile_unlocks "
            "(user_id INTEGER, theme TEXT, PRIMARY KEY (user_id, theme))"
        )

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS krillion_clock (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                extra_days INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO krillion_clock VALUES (1, 0);
            CREATE TABLE IF NOT EXISTS krillion_scores (
                day TEXT, player INTEGER, guild INTEGER, rounds INTEGER, score INTEGER,
                deadline REAL,
                PRIMARY KEY (day, player)
            );
            CREATE INDEX IF NOT EXISTS krillion_board
                ON krillion_scores(day, guild, rounds, score DESC, player);
            CREATE TABLE IF NOT EXISTS krillion_ratings (
                prompt TEXT, answer_hash BLOB, tier INTEGER CHECK(tier BETWEEN 0 AND 5),
                PRIMARY KEY (prompt, answer_hash)
            );
        """)
        # Existing dives get their first deadline when the player resumes.
        if not conn.execute(
            "SELECT 1 FROM pragma_table_info('krillion_scores') WHERE name='deadline'"
        ).fetchone():
            conn.execute("ALTER TABLE krillion_scores ADD COLUMN deadline REAL")

    logger.info("Database initialized.")


class User:
    """User class containing user information."""

    def __init__(
        self,
        id: int,  # noqa: A002 -- disabled for clarity, (I prefer id over user_id since user implied).
        name: str,
        money: float,
        prestige: int,
        level: int,
        message_count: int,
    ) -> None:
        """Initialize a user.

        Args:
            id (int): Discord user ID.
            name (str): Discord username.
            money (float): Money count.
            prestige (int): Prestige count.
            level (int): Current level.
            message_count (int): Number of messages sent.
        """
        self._initialized: bool = (
            False  # This is so __setattr__ doesn't get triggered during init.
        )
        self.id: int = id
        self.name: str = name
        self.money: float = money
        self.prestige: int = prestige
        self.level: int = level
        self.message_count: int = message_count
        self.dirty: bool = False
        self._pending_save: _Snapshot | None = None
        self._initialized = True

    def __setattr__(self, key: str, value: Any) -> None:
        """Mark users as dirty whenever an attribute changes.

        Args:
            key (str): Attribute name being set.
            value (Any): New value being assigned to attribute.
        """
        if getattr(self, "_initialized", False) and key not in {
            "dirty",
            "_pending_save",
            "_initialized",
        }:
            object.__setattr__(self, "dirty", True)
        object.__setattr__(self, key, value)

    @classmethod
    def from_db(cls, user_id: int) -> Self | None:
        """Load a user from the database.

        Args:
            user_id (int): Discord user ID.

        Returns:
            User | None: User instance if found, otherwise None.
        """
        with sqlite3.connect(DB_PATH) as conn:
            cursor: sqlite3.Cursor = conn.execute(
                "SELECT * FROM users WHERE id = ?",
                (user_id,),
            )
            row: Any = cursor.fetchone()

        if row is None:
            return None

        return cls(*row)

    @classmethod
    def from_existing_row(cls, row: tuple) -> Self:
        """Reuse live state or cache a full users row already read in a transaction."""
        user_id = row[0]
        if user_id not in USER_CACHE:
            USER_CACHE[user_id] = cls(*row)
        return USER_CACHE[user_id]

    @classmethod
    async def get_or_create(cls, user_id: int, username: str) -> "User":
        """Let uncached Discord requests wait for autosave without blocking the loop."""
        if user_id in USER_CACHE:
            return USER_CACHE[user_id]
        async with USER_WRITE_LOCK:
            return cls.create_if_not_exists(user_id, username)

    @classmethod
    def create_if_not_exists(cls, user_id: int, username: str) -> "User":
        """Create a new user if they don't exist in the database.

        Args:
            user_id (int): Discord user ID.
            username (str): Discord username.

        Returns:
            User: The existing or newly created user instance.
        """
        if user_id in USER_CACHE:
            return USER_CACHE[user_id]

        user: User | None = cls.from_db(user_id=user_id)
        if user is None:
            with sqlite3.connect(DB_PATH) as conn:
                conn.execute(
                    "INSERT INTO users (id, name) VALUES (?, ?)",
                    (user_id, username),
                )
                conn.commit()
            user = cls.from_db(user_id)

        USER_CACHE[user_id] = user  # pyright: ignore[reportArgumentType]
        return user  # pyright: ignore[reportReturnType]

    def _snapshot(self, balance: float) -> _Snapshot:
        return (self.name, balance, self.prestige, self.level, self.message_count, self.id)

    def save(self) -> None:
        """Save user's current state to database."""
        with sqlite3.connect(DB_PATH) as conn:
            User.commit_balances(conn, {self: self.money})

    @staticmethod
    def commit_balances(conn: sqlite3.Connection, balances: dict["User", float]) -> None:
        """Commit user snapshots with pending changes such as stock trades.

        Use the live cache for all fields. Publish new balances and clear dirty
        flags only after the entire transaction succeeds.
        """
        for user, balance in balances.items():
            _write_user(conn, user._snapshot(balance))
            # Invalidate queued autosaves while we still hold SQLite's write lock.
            user._pending_save = None
        conn.commit()
        for user, balance in balances.items():
            user.money = balance
            user.dirty = False

    def level_up_if_able(self) -> bool:
        """Level up user if they have required message count.

        Returns:
            bool: Level up successful.
        """
        required_messages: float = 2 * (self.level**2) + (50 * self.level) + 100
        if self.message_count >= required_messages:
            self.level += 1
            return True
        return False

    def __repr__(self) -> str:
        """__repr__ for object.

        Returns:
            str: All user information.
        """
        return (
            f"<User id={self.id} name={self.name!r} "
            f"money={self.money} level={self.level} prestige={self.prestige} "
            f"messages={self.message_count} unsaved={self.dirty}>"
        )


def _save_batch(path: Path, pending: dict[User, _Snapshot]) -> bool:
    """Write one batch off the event loop without mutating live users."""
    with closing(sqlite3.connect(path, timeout=0)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        # A superseded row may be one side of a transfer. Retry the entire batch.
        if any(user._pending_save is not row for user, row in pending.items()):
            return False
        for row in pending.values():
            _write_user(conn, row)
    return True


async def run_db_worker[T](func: Callable[..., T], *args: Any) -> T:
    """Keep SQLite workers from overlapping stock transactions with timeout=0."""
    async with USER_WRITE_LOCK:
        return await _run_locked_worker(func, *args)


async def _run_locked_worker[T](func: Callable[..., T], *args: Any) -> T:
    worker = asyncio.get_running_loop().run_in_executor(None, func, *args)
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        # Cancelling the caller cannot stop a running SQLite thread. Keep
        # the lock until it exits, even if shutdown cancels us again.
        drained = asyncio.gather(worker, return_exceptions=True)
        while not drained.done():
            try:
                await asyncio.shield(drained)
            except asyncio.CancelledError:
                continue
        raise


async def _save_dirty_users() -> bool:
    """Keep edits made during the worker's transaction dirty for the next cycle."""
    pending = {u: u._snapshot(u.money) for u in USER_CACHE.values() if u.dirty}
    if not pending:
        return True
    for user, row in pending.items():
        user._pending_save = row
    try:
        if not await _run_locked_worker(_save_batch, DB_PATH, pending):
            return False
        for user, row in pending.items():
            if user._pending_save is row and user._snapshot(user.money) == row:
                user.dirty = False
        return True
    finally:
        for user, row in pending.items():
            if user._pending_save is row:
                user._pending_save = None


async def autosave() -> None:
    """Periodically save all unsaved users to the database."""
    while True:
        try:
            # Snapshot after queued trades settle. If an explicit save supersedes
            # the batch, retry once immediately with the remaining live changes.
            async with USER_WRITE_LOCK:
                if not await _save_dirty_users():
                    await _save_dirty_users()
        except (sqlite3.Error, OverflowError):
            logger.exception("Autosave failed. Retrying on the next cycle.")
        await asyncio.sleep(SAVE_INTERVAL)


def save_all_users() -> None:
    """Save all users to database when shutting down bot."""
    for user in USER_CACHE.values():
        if user.dirty:
            user.save()
    logger.info("All users saved.")


atexit.register(save_all_users)
