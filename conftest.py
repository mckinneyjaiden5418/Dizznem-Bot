"""Configure test imports and shared database fixtures."""

import logging
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from unittest.mock import patch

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


@pytest.fixture
def autosave_once(users_db: Path) -> Callable[[], Awaitable[None]]:
    """Run the real autosave loop up to its first scheduled pause."""
    import user

    class EndOfCycle(Exception):
        pass

    async def stop(delay: float) -> None:
        assert delay == user.SAVE_INTERVAL
        raise EndOfCycle

    async def run() -> None:
        with patch("user.asyncio.sleep", stop):
            with pytest.raises(EndOfCycle):
                await user.autosave()

    return run
