"""Tests for user.py."""

import sqlite3
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from user import User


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
