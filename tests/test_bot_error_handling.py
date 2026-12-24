"""Exercise startup without connecting to Discord or starting a background loop."""

import logging
from unittest.mock import AsyncMock, Mock, patch, sentinel

import pytest
from bot.bot import DizznemBot
from discord import Forbidden, HTTPException
from discord.app_commands import CommandSyncFailure, TranslationError
from discord.errors import MissingApplicationID


@pytest.mark.parametrize(
    "error",
    [
        None,
        HTTPException(Mock(status=500, reason="Server Error"), "sync failed"),
        Forbidden(Mock(status=403, reason="Forbidden"), "missing scope"),
        CommandSyncFailure(
            HTTPException(Mock(status=400, reason="Bad Request"), {"message": "invalid"}), [],
        ),
        TranslationError("translation failed", context=Mock()),
        MissingApplicationID(),
    ],
    ids=["success", "http", "forbidden", "invalid-command", "translation", "missing-app-id"],
)
async def test_startup_schedules_autosave_after_sync(
    error: Exception | None, caplog: pytest.LogCaptureFixture,
) -> None:
    bot = Mock(load_extension=AsyncMock())
    bot.tree.sync = AsyncMock(return_value=[], side_effect=error)

    with patch("bot.bot.autosave", new=Mock(return_value=sentinel.autosave)):
        await DizznemBot.setup_hook(bot)

    bot.tree.sync.assert_awaited_once()
    errors = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    if error is None:
        assert not errors
    else:
        assert any(str(error) in message for message in errors)
    bot.loop.create_task.assert_called_once_with(sentinel.autosave)
