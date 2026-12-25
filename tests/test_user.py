"""Tests for user.py."""

import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from user import User, init_db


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
