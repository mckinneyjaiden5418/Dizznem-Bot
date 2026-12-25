"""Stock market utilities."""

import math
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from pathlib import Path

import yfinance as yf
from log import logger
from user import User
from yfinance.exceptions import YFException

USERS_DB_PATH: Path = Path("data/users.db")
WEEKDAY: int = 4  # 0 - 4 for Monday - Friday
MAX_SHARES = 2**63 - 1  # SQLite INTEGER limit

STOCK_MAP: dict[str, str | None] = {
    "Dizznem": "TSLA",
    "Karma": "NVDA",
    "So6": "AAPL",
    "BigH": "MSFT",
    "Luffy": "NFLX",
    "Naruto": "SPCX",
    "Ichigo": "INTC",
    "Goku": "DIS",
    "Subaru": "BTC-USD",
}

DEFAULT_PRICES: dict[str, float] = {
    "Dizznem": 10.00,
    "Karma": 5.00,
    "So6": 7.50,
    "BigH": 15.00,
    "Luffy": 8.00,
    "Naruto": 6.00,
    "Ichigo": 9.00,
    "Goku": 12.00,
    "Subaru": 20.00,
}


def ensure_stocks_tables(db_path: Path) -> None:
    """Create stock_prices and user_stocks tables if they don't exist.

    Args:
        db_path (Path): Path to users.db.
    """
    with sqlite3.connect(db_path) as conn:
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS stock_prices (
                name         TEXT PRIMARY KEY,
                price        REAL NOT NULL,
                open_price   REAL NOT NULL,
                last_updated TEXT NOT NULL
            )
            """,
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS user_stocks (
                user_id    INTEGER NOT NULL,
                stock_name TEXT NOT NULL,
                quantity   INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, stock_name)
            )
            """,
        )
        for name, price in DEFAULT_PRICES.items():
            cursor.execute(
                """
                INSERT OR IGNORE INTO stock_prices (name, price, open_price, last_updated)
                VALUES (?, ?, ?, ?)
                """,
                (name, price, price, datetime.now(timezone.utc).isoformat()),
            )
        conn.commit()


def is_market_open() -> bool:
    """Check if the US stock market is currently open.

    Returns:
        bool: True if the market is open.
    """
    now: datetime = datetime.now(timezone.utc)
    if now.weekday() > WEEKDAY:
        return False
    market_open: datetime = now.replace(hour=14, minute=30, second=0, microsecond=0)
    market_close: datetime = now.replace(hour=21, minute=0, second=0, microsecond=0)
    return market_open <= now <= market_close


def refresh_prices(db_path: Path) -> None:
    """Fetch latest prices from Yahoo Finance for mapped stocks.

    Args:
        db_path (Path): Path to users.db.
    """
    with sqlite3.connect(db_path) as conn:
        cursor: sqlite3.Cursor = conn.cursor()
        for name, ticker in STOCK_MAP.items():
            if ticker is None:
                continue
            try:
                info = yf.Ticker(ticker).info
                price = float(info.get("regularMarketPrice") or info.get("currentPrice"))
                open_price = float(info.get("regularMarketOpen") or info.get("open"))
                if not all(math.isfinite(p) and p > 0 for p in (price, open_price)):
                    raise ValueError("Invalid stock quote")
                cursor.execute(
                    """
                    UPDATE stock_prices
                    SET price = ?, open_price = ?, last_updated = ?
                    WHERE name = ?
                    """,
                    (price, open_price, datetime.now(timezone.utc).isoformat(), name),
                )
            except (ValueError, TypeError, AttributeError, OSError, YFException) as exc:
                logger.exception(
                    f"Failed to fetch price for {name} ({ticker})",
                    exc_info=exc,
                )
        conn.commit()


def get_all_prices(db_path: Path) -> list[tuple[str, float, float]]:
    """Get all stock names, current prices, and open prices.

    Args:
        db_path (Path): Path to users.db.

    Returns:
        list[tuple[str, float, float]]: List of (name, price, open_price).
    """
    with sqlite3.connect(db_path) as conn:
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute("SELECT name, price, open_price FROM stock_prices")
        return cursor.fetchall()


def get_price(db_path: Path, stock_name: str) -> float | None:
    """Get the current price of a stock.

    Args:
        db_path (Path): Path to users.db.
        stock_name (str): Name of the stock.

    Returns:
        float | None: Current price, or None if stock doesn't exist.
    """
    with sqlite3.connect(db_path) as conn:
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute("SELECT price FROM stock_prices WHERE name = ?", (stock_name,))
        row: tuple = cursor.fetchone()
    return row[0] if row else None


def get_user_balance(user_id: int, username: str) -> float:
    """Get a user's current money balance via the User cache.

    Args:
        user_id (int): Discord user ID.
        username (str): Discord username.

    Returns:
        float: User's current balance.
    """
    user: User = User.create_if_not_exists(user_id=user_id, username=username)
    return user.money


def get_user_stocks(db_path: Path, user_id: int) -> list[tuple[str, int, float]]:
    """Get all stocks owned by a user with current value.

    Args:
        db_path (Path): Path to users.db.
        user_id (int): Discord user ID.

    Returns:
        list[tuple[str, int, float]]: List of (stock_name, quantity, total_value).
    """
    with sqlite3.connect(db_path) as conn:
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute(
            """
            SELECT us.stock_name, us.quantity, sp.price
            FROM user_stocks us
            JOIN stock_prices sp ON us.stock_name = sp.name
            WHERE us.user_id = ? AND us.quantity > 0
            """,
            (user_id,),
        )
        rows: list[tuple] = cursor.fetchall()
    return [(name, qty, qty * price) for name, qty, price in rows]


def _valid_quantity(quantity: int) -> bool:
    """Only whole shares fit the ledger. Booleans are not share counts."""
    return type(quantity) is int and 0 < quantity <= MAX_SHARES


def _trade_amounts(
    user: User, price: float, quantity: int, *, buy: bool = False,
) -> tuple[Decimal, float] | None:
    """Return total and new cash only if the exact share count can be settled."""
    if not math.isfinite(price) or price <= 0 or not math.isfinite(user.money):
        return None
    with localcontext() as context:
        # A float price has at most 17 significant digits, a SQLite count has 19.
        context.prec = 40
        unit_price = Decimal(str(price))
        exact = unit_price * quantity
        total = float(exact)
        # Keep rounding below a millionth of a dollar and of a single share.
        tolerance = min(Decimal(1), unit_price) * Decimal("1e-6")
        if not math.isfinite(total) or abs(Decimal.from_float(total) - exact) > tolerance:
            return None
    change = -total if buy else total
    balance = user.money + change
    if not math.isfinite(balance) or balance == user.money:
        return None
    # Check both directions so neither the payment nor existing cash disappears.
    if not math.isclose(balance - user.money, change, rel_tol=0, abs_tol=float(tolerance)):
        return None
    if not math.isclose(balance - change, user.money, rel_tol=0, abs_tol=float(tolerance)):
        return None
    return exact, balance


def buy_stock(
    db_path: Path,
    user_id: int,
    username: str,
    stock_name: str,
    quantity: int,
) -> tuple[bool, str]:
    """Buy stocks for a user, deducting from their money balance.

    Args:
        db_path (Path): Path to users.db.
        user_id (int): Discord user ID.
        username (str): Discord username.
        stock_name (str): Name of the stock to buy.
        quantity (int): Number of shares to buy.

    Returns:
        tuple[bool, str]: (success, message)
    """
    if not _valid_quantity(quantity):
        return False, "Enter a positive whole number of shares within the supported range."
    user: User = User.create_if_not_exists(user_id=user_id, username=username)

    with sqlite3.connect(db_path, timeout=0) as conn:
        conn.execute("BEGIN IMMEDIATE")
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute("SELECT price FROM stock_prices WHERE name = ?", (stock_name,))
        row: tuple = cursor.fetchone()
        if row is None:
            return False, f"Stock `{stock_name}` does not exist."

        price: float = row[0]
        amounts = _trade_amounts(user, price, quantity, buy=True)
        if amounts is None:
            return False, "Cannot charge this purchase accurately."
        total_cost, balance = amounts

        if balance < 0:
            return (
                False,
                f"Insufficient funds. You need **${total_cost:,.2f}** but have **${user.money:,.2f}**.",  # noqa: E501
            )

        cursor.execute(
            """
            INSERT INTO user_stocks (user_id, stock_name, quantity)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id, stock_name) DO UPDATE
            SET quantity = quantity + excluded.quantity
            WHERE typeof(quantity) = 'integer' AND quantity BETWEEN 0 AND ? - excluded.quantity
            """,
            (user_id, stock_name, quantity, MAX_SHARES),
        )
        if cursor.rowcount != 1:
            return False, "Cannot store this number of shares."
        User.commit_balances(conn, {user: balance})

    return True, f"Bought **{quantity}x {stock_name}** for **${total_cost:,.2f}**."


def sell_stock(
    db_path: Path,
    user_id: int,
    username: str,
    stock_name: str,
    quantity: int,
) -> tuple[bool, str]:
    """Sell stocks for a user, adding to their money balance.

    Args:
        db_path (Path): Path to users.db.
        user_id (int): Discord user ID.
        username (str): Discord username.
        stock_name (str): Name of the stock to sell.
        quantity (int): Number of shares to sell.

    Returns:
        tuple[bool, str]: (success, message)
    """
    if not _valid_quantity(quantity):
        return False, "Enter a positive whole number of shares within the supported range."
    user: User = User.create_if_not_exists(user_id=user_id, username=username)

    with sqlite3.connect(db_path, timeout=0) as conn:
        conn.execute("BEGIN IMMEDIATE")
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute(
            "SELECT quantity FROM user_stocks WHERE user_id = ? AND stock_name = ?",
            (user_id, stock_name),
        )
        row: tuple = cursor.fetchone()
        if row is None or not _valid_quantity(row[0]) or row[0] < quantity:
            owned: int = row[0] if row else 0
            return False, f"You only own **{owned}x {stock_name}**."

        cursor.execute("SELECT price FROM stock_prices WHERE name = ?", (stock_name,))
        row = cursor.fetchone()
        if row is None:
            return False, f"Stock `{stock_name}` does not exist."
        price: float = row[0]
        amounts = _trade_amounts(user, price, quantity)
        if amounts is None:
            return False, "Cannot credit this sale accurately."
        total_value, balance = amounts

        cursor.execute(
            """
            UPDATE user_stocks SET quantity = quantity - ?
            WHERE user_id = ? AND stock_name = ?
            """,
            (quantity, user_id, stock_name),
        )
        if cursor.rowcount != 1:
            return False, "Could not update your holdings."
        User.commit_balances(conn, {user: balance})

    return True, f"Sold **{quantity}x {stock_name}** for **${total_value:,.2f}**."


def liquidate_stock(
    db_path: Path,
    stock_name: str,
) -> list[tuple[int, int, float, float]]:
    """Force-sell every holder's shares of a stock at its current price.

    Intended to be run once, manually, right before a stock's underlying
    STOCK_MAP ticker is changed. Since a stock's price is the live ticker
    price with no continuity between tickers, repointing the ticker while
    people hold shares would instantly reprice their position for free
    (a windfall or a wipeout unrelated to any trade). Settling everyone
    at the pre-swap price first means the ticker change can't move
    anyone's money.

    Args:
        db_path (Path): Path to users.db.
        stock_name (str): Name of the stock to liquidate.

    Returns:
        list[tuple[int, int, float, float]]: (user_id, quantity, price, payout)
        for each holder settled, in no particular order. Empty if the
        stock currently has no holders.

    Raises:
        ValueError: If the stock or a holder is missing or settlement is inaccurate.
    """
    with sqlite3.connect(db_path, timeout=0) as conn:
        conn.execute("BEGIN IMMEDIATE")
        cursor: sqlite3.Cursor = conn.cursor()
        cursor.execute("SELECT price FROM stock_prices WHERE name = ?", (stock_name,))
        row: tuple | None = cursor.fetchone()
        if row is None:
            msg: str = f"Stock `{stock_name}` does not exist."
            raise ValueError(msg)
        price: float = row[0]

        # Load uncached holders in the same transaction. Never create a missing
        # account on a second connection while holding the write lock.
        cursor.execute(
            """
            SELECT s.quantity, u.* FROM user_stocks s
            LEFT JOIN users u ON u.id = s.user_id
            WHERE s.stock_name = ? AND s.quantity != 0
            """,
            (stock_name,),
        )

        settlements: list[tuple[int, int, float, float]] = []
        balances: dict[User, float] = {}
        for row in cursor:
            quantity, user_id = row[:2]
            if user_id is None:
                raise ValueError("Cannot settle this stock because a holder is missing.")
            if not _valid_quantity(quantity):
                raise ValueError("Cannot settle an invalid share count.")
            user = User.from_existing_row(row[1:])
            amounts = _trade_amounts(user, price, quantity)
            if amounts is None:
                raise ValueError("Cannot settle this stock accurately.")
            payout, balance = amounts
            balances[user] = balance
            settlements.append((user_id, quantity, price, float(payout)))

        cursor.execute(
            "DELETE FROM user_stocks WHERE stock_name = ? AND quantity != 0", (stock_name,),
        )
        if cursor.rowcount != len(settlements):
            raise sqlite3.IntegrityError("Could not settle all holdings.")
        cursor.execute(
            "DELETE FROM user_stocks WHERE stock_name = ? AND quantity = 0", (stock_name,),
        )
        User.commit_balances(conn, balances)

    return settlements
