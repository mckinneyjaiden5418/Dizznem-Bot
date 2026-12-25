"""Leaderboard utilities."""

import sqlite3
from contextlib import closing
from pathlib import Path

from discord import Color, Embed
from utils.numbers import format_number

USERS_DB_PATH: Path = Path("data/users.db")

# Match get_user_stocks while keeping users without any priced holdings.
_SCORES = """
    WITH scores AS (
        SELECT u.id, u.name, u.money, u.prestige, u.level,
               u.money + COALESCE(SUM(h.quantity * p.price), 0) AS networth
        FROM users AS u
        LEFT JOIN user_stocks AS h ON h.user_id = u.id AND h.quantity > 0
        LEFT JOIN stock_prices AS p ON p.name = h.stock_name
        GROUP BY u.id
    )
"""


def get_balance_leaderboard(db_path: Path) -> list[tuple[str, float]]:
    """Get top 10 users by balance.

    Args:
        db_path (Path): Path to users.db.

    Returns:
        list[tuple[str, float]]: List of (username, balance).
    """
    with closing(sqlite3.connect(db_path)) as conn:
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute(
            "SELECT name, money FROM users ORDER BY money DESC, id LIMIT 10",
        )
        return cursor.fetchall()


def get_prestige_leaderboard(db_path: Path) -> list[tuple[str, int]]:
    """Get top 10 users by prestige.

    Args:
        db_path (Path): Path to users.db.

    Returns:
        list[tuple[str, int]]: List of (username, prestige).
    """
    with closing(sqlite3.connect(db_path)) as conn:
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute(
            "SELECT name, prestige FROM users ORDER BY prestige DESC, id LIMIT 10",
        )
        return cursor.fetchall()


def get_networth_leaderboard(db_path: Path, limit: int = 10) -> list[tuple[str, float]]:
    """Get top users by net worth (balance + stock value).

    Args:
        db_path (Path): Path to users.db.
        limit (int): Number of results to return. Defaults to 10.

    Returns:
        list[tuple[str, float]]: List of (username, networth).
    """
    with closing(sqlite3.connect(db_path)) as conn:
        rows = conn.execute(
            _SCORES + "SELECT name, networth FROM scores ORDER BY networth DESC, id LIMIT ?",
            (limit,),
        ).fetchall()
    # SQLite treats negative limits as unlimited. Preserve Python slice semantics.
    return rows[:limit] if limit < 0 else rows


def get_level_leaderboard(db_path: Path) -> list[tuple[str, int]]:
    """Get top 10 users by level.

    Args:
        db_path (Path): Path to users.db.

    Returns:
        list[tuple[str, int]]: List of (username, level).
    """
    with closing(sqlite3.connect(db_path)) as conn:
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute(
            "SELECT name, level FROM users ORDER BY level DESC, id LIMIT 10",
        )
        return cursor.fetchall()


def build_leaderboard_embed(category: str) -> Embed:
    """Build a leaderboard embed for the given category.

    Args:
        category (str): One of 'balance', 'networth', 'prestige', 'level'.

    Returns:
        Embed: The leaderboard embed.
    """
    if category == "balance":
        rows = get_balance_leaderboard(USERS_DB_PATH)
        title: str = "💰 Balance Leaderboard"
        color: Color = Color.green()
        value_format = "${}"
    elif category == "networth":
        rows = get_networth_leaderboard(USERS_DB_PATH)
        title = "📊 Net Worth Leaderboard"
        color = Color.gold()
        value_format = "${}"
    elif category == "prestige":
        rows = get_prestige_leaderboard(USERS_DB_PATH)
        title = "⭐ Prestige Leaderboard"
        color = Color.og_blurple()
        value_format = "Prestige {}"
    else:  # level
        rows = get_level_leaderboard(USERS_DB_PATH)
        title = "📈 Level Leaderboard"
        color = Color.blue()
        value_format = "Level {}"

    lines: list[str] = []
    medals = {1: " 🥇", 2: " 🥈", 3: " 🥉"}
    previous = None
    rank = 0
    for position, (name, value) in enumerate(rows, 1):
        if value != previous:
            rank = position
            previous = value
        label = value_format.format(format_number(value))
        lines.append(f"`{rank}.` **{name}** — {label}{medals.get(rank, '')}")

    return Embed(
        title=title,
        color=color,
        description="\n".join(lines) if lines else "No users found.",
    )


def get_balance_rank(db_path: Path, user_id: int) -> int | None:
    """Get a user's rank by balance.

    Args:
        db_path (Path): Path to users.db.
        user_id (int): Discord user ID.

    Returns:
        int | None: Rank (1-indexed), or None if user not found.
    """
    with closing(sqlite3.connect(db_path)) as conn:
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute(
            """
            SELECT 1 + (SELECT COUNT(*) FROM users WHERE money > target.money)
            FROM users AS target WHERE target.id = ?
            """,
            (user_id,),
        )
        row: tuple = cursor.fetchone()
    return row[0] if row else None


def get_networth_rank(db_path: Path, user_id: int) -> int | None:
    """Get a user's rank by net worth.

    Args:
        db_path (Path): Path to users.db.
        user_id (int): Discord user ID.

    Returns:
        int | None: Rank (1-indexed), or None if user not found.
    """
    return get_all_ranks(db_path, user_id)["networth"]


def get_prestige_rank(db_path: Path, user_id: int) -> int | None:
    """Get a user's rank by prestige.

    Args:
        db_path (Path): Path to users.db.
        user_id (int): Discord user ID.

    Returns:
        int | None: Rank (1-indexed), or None if user not found.
    """
    with closing(sqlite3.connect(db_path)) as conn:
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute(
            """
            SELECT 1 + (SELECT COUNT(*) FROM users WHERE prestige > target.prestige)
            FROM users AS target WHERE target.id = ?
            """,
            (user_id,),
        )
        row: tuple = cursor.fetchone()
    return row[0] if row else None


def get_level_rank(db_path: Path, user_id: int) -> int | None:
    """Get a user's rank by level.

    Args:
        db_path (Path): Path to users.db.
        user_id (int): Discord user ID.

    Returns:
        int | None: Rank (1-indexed), or None if user not found.
    """
    with closing(sqlite3.connect(db_path)) as conn:
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute(
            """
            SELECT 1 + (SELECT COUNT(*) FROM users WHERE level > target.level)
            FROM users AS target WHERE target.id = ?
            """,
            (user_id,),
        )
        row: tuple = cursor.fetchone()
    return row[0] if row else None


def get_all_ranks(db_path: Path, user_id: int) -> dict[str, int | None]:
    """Get a user's rank across all leaderboard categories.

    Args:
        db_path (Path): Path to users.db.
        user_id (int): Discord user ID.

    Returns:
        dict[str, int | None]: Ranks keyed by category name.
    """
    # Compare the target to every score once. No target means no group.
    with closing(sqlite3.connect(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            _SCORES + """
            SELECT 1 + COUNT(*) FILTER (WHERE s.money > target.money) AS balance,
                   1 + COUNT(*) FILTER (WHERE s.networth > target.networth) AS networth,
                   1 + COUNT(*) FILTER (WHERE s.prestige > target.prestige) AS prestige,
                   1 + COUNT(*) FILTER (WHERE s.level > target.level) AS level
            FROM scores AS target CROSS JOIN scores AS s
            WHERE target.id = ?
            GROUP BY target.id
            """,
            (user_id,),
        ).fetchone()
    if row is None:
        return dict.fromkeys(("balance", "networth", "prestige", "level"))
    return dict(row)
