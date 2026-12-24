"""Configure test imports and shared database fixtures."""

import logging
import sys
from pathlib import Path

import pytest

logging.raiseExceptions = False

sys.path.insert(0, str(Path(__file__).parent / "python"))


@pytest.fixture
def users_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create the real users schema and an isolated user cache for each test."""
    import user

    path = tmp_path / "users.db"
    monkeypatch.setattr(user, "DB_PATH", path)
    monkeypatch.setattr(user, "USER_CACHE", {})
    user.init_db()
    return path
