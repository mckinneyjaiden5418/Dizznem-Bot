"""Tests for main.py."""

import sqlite3
from pathlib import Path

import pytest
from main import handle_sigterm
from user import User


class TestHandleSigterm:
    """SIGTERM must flush pending changes and exit successfully even when idle."""

    def test_saves_dirty_users_before_exiting(self, users_db: Path) -> None:
        user = User.create_if_not_exists(user_id=1, username="karma")
        user.money = 5_000
        assert user.dirty

        with pytest.raises(SystemExit) as exit_info:
            handle_sigterm(15, None)

        assert exit_info.value.code == 0
        with sqlite3.connect(users_db) as conn:
            assert conn.execute("SELECT money FROM users WHERE id = 1").fetchone() == (5_000,)

    def test_no_dirty_users_still_exits_cleanly(self, users_db: Path) -> None:
        with pytest.raises(SystemExit) as exit_info:
            handle_sigterm(15, None)
        assert exit_info.value.code == 0
