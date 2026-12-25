"""Tests for utils/misc/inspiration.py."""

import sqlite3
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from utils.misc.inspiration import (
    DEFAULT_QUOTES,
    add_quote,
    ensure_inspiration_db,
    get_random_quote,
    validate_quote,
)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    """Create a temporary inspiration database."""
    db_path: Path = tmp_path / "inspiration.db"
    ensure_inspiration_db(db_path)
    return db_path


class TestEnsureInspirationDb:
    """Tests for ensure_inspiration_db."""

    def test_creates_db_file(self, tmp_path: Path) -> None:
        """Test that the inspiration database file is created."""
        db_path: Path = tmp_path / "inspiration.db"
        ensure_inspiration_db(db_path)
        assert db_path.exists()

    def test_seeds_each_default_once(self, db: Path) -> None:
        """Check the entire seed set both before and after reinitialization."""
        with sqlite3.connect(db) as conn:
            seeded = [row[0] for row in conn.execute("SELECT message FROM messages")]
            assert sorted(seeded) == sorted(DEFAULT_QUOTES)
            ensure_inspiration_db(db)
            repeated = [row[0] for row in conn.execute("SELECT message FROM messages")]
            assert sorted(repeated) == sorted(DEFAULT_QUOTES)


class TestGetRandomQuote:
    """Tests for get_random_quote."""

    def test_returns_none_on_empty_db(self, tmp_path: Path) -> None:
        """Test that get_random_quote returns None when the database has no quotes."""
        db_path: Path = tmp_path / "empty.db"
        ensure_inspiration_db(db_path)

        with sqlite3.connect(db_path) as conn:
            conn.execute("DELETE FROM messages")

        assert get_random_quote(db_path) is None

    def test_returns_a_known_quote(self, db: Path) -> None:
        """Test that get_random_quote returns one of the seeded quotes."""
        quote: str | None = get_random_quote(db)
        assert isinstance(quote, str)
        assert quote in DEFAULT_QUOTES


class TestAddQuote:
    """Tests for add_quote."""

    def test_adds_one_quote_and_keeps_defaults(self, db: Path) -> None:
        quote = "Test quote for testing purposes."
        add_quote(db, quote)
        with sqlite3.connect(db) as conn:
            saved = [row[0] for row in conn.execute("SELECT message FROM messages")]
        assert sorted(saved) == sorted([*DEFAULT_QUOTES, quote])


class TestValidateQuote:
    """Tests for validate_quote."""

    @given(
        letters=st.integers(1, 300),
        symbols=st.integers(1, 200),
        breaks=st.integers(0, 5),
        padding=st.text(alphabet=" \t\n\r\u2003", max_size=10),
    )
    @example(letters=4, symbols=3, breaks=3, padding="\n ")
    @example(letters=3, symbols=7, breaks=0, padding="")
    @example(letters=120, symbols=180, breaks=0, padding="\t")
    @example(letters=300, symbols=1, breaks=0, padding="")
    @example(letters=8, symbols=1, breaks=0, padding="  ")
    @example(letters=10, symbols=1, breaks=4, padding="")
    def test_quote_boundaries_ignore_outer_whitespace(
        self, letters: int, symbols: int, breaks: int, padding: str,
    ) -> None:
        """Vary length, internal newlines and the 40% Unicode letter threshold."""
        text = "é" * letters + "\n" * breaks + "!" * symbols
        length = letters + breaks + symbols
        readable = 5 * letters >= 2 * length
        expected = 10 <= length <= 300 and breaks <= 3 and readable
        valid, message = validate_quote(text)
        assert valid is expected
        assert (message == "") is expected
        assert validate_quote(padding + text + padding) == (valid, message)

    def test_valid_quote_passes(self) -> None:
        """Test that a valid quote passes validation."""
        assert validate_quote("This is a perfectly fine quote.") == (True, "")

    def test_too_short_fails(self) -> None:
        """Test that quotes that are too short fail validation."""
        valid, msg = validate_quote("short")
        assert valid is False
        assert "short" in msg.lower()

    def test_too_long_fails(self) -> None:
        """Test that quotes that are too long fail validation."""
        valid, msg = validate_quote("a" * 301)
        assert valid is False
        assert "long" in msg.lower()

    def test_too_many_line_breaks_fails(self) -> None:
        """Test that quotes with too many line breaks fail validation."""
        valid, msg = validate_quote("line\nline\nline\nline\nline")
        assert valid is False
        assert "line break" in msg.lower()

    def test_mostly_symbols_fails(self) -> None:
        """Test that quotes made mostly of symbols fail validation."""
        valid, _ = validate_quote("!@#$%^&*()!@#$%^&*()")
        assert valid is False

    def test_strips_whitespace_before_validation(self) -> None:
        """Whitespace alone cannot bring a short quote up to the minimum length."""
        assert validate_quote("   This is a perfectly fine quote.   ") == (True, "")
        valid, _ = validate_quote("   too short   ")
        assert valid is False
