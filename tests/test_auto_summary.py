"""Exercise the daily job with real SQLite, mocked Discord and mocked HTTP."""

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest
import requests
from utils.misc import ai
from utils.misc import auto_summary as daily

CONFIG = daily.Config(11, 22, 10)
TODAY = date(2026, 3, 9)


def test_configuration(monkeypatch):
    for name in ("SOURCE_ID", "DESTINATION_ID", "MIN_MESSAGES"):
        monkeypatch.delenv(f"AUTO_SUMMARY_{name}", raising=False)
    assert daily.read_config("key") is None
    monkeypatch.setenv("AUTO_SUMMARY_SOURCE_ID", "11")
    for bad in ("", "11", "-1", "invalid", "0", str(2**63)):
        monkeypatch.setenv("AUTO_SUMMARY_DESTINATION_ID", bad)
        assert daily.read_config("key") is None
    monkeypatch.setenv("AUTO_SUMMARY_DESTINATION_ID", "22")
    assert daily.read_config("") is None
    assert daily.read_config("key") == CONFIG
    for minimum in range(302):
        monkeypatch.setenv("AUTO_SUMMARY_MIN_MESSAGES", str(minimum))
        expected = daily.Config(11, 22, minimum) if 1 <= minimum <= 300 else None
        assert daily.read_config("key") == expected


def message(text, *, bot=False, webhook=None):
    return SimpleNamespace(
        author=SimpleNamespace(display_name="Sam", bot=bot, id=99 if bot else 42),
        content=text,
        webhook_id=webhook,
        is_system=lambda: False,
    )


@pytest.fixture
def chat(tmp_path, monkeypatch):
    monkeypatch.setattr(daily, "DB_PATH", tmp_path / "summary.db")
    guild = Mock()
    guild.default_role.permissions.read_message_history = True
    source, dest = Mock(spec=discord.TextChannel), Mock(spec=discord.TextChannel)
    for channel in (source, dest):
        channel.guild = guild
        channel.overwrites = {}
        channel.is_news.return_value = channel.is_nsfw.return_value = False
        channel.messages = []
        channel.scanned = 0

        async def history(channel=channel, **kwargs):
            for msg in channel.messages:
                channel.scanned += 1
                yield msg

        channel.history = Mock(side_effect=history)
    source.messages = [message(str(i)) for i in reversed(range(10))]
    dest.send = AsyncMock()
    bot = SimpleNamespace(
        user=SimpleNamespace(id=99),
        ai_api_key="key",
        get_channel={11: source, 22: dest}.get,
    )
    post = Mock()
    post.return_value.status_code = 200
    post.return_value.json.return_value = {
        "choices": [
            {"message": {"content": "@everyone <@123456789012345678> highlights"}}
        ]
    }
    monkeypatch.setattr(ai.requests, "post", post)

    async def run(today=TODAY):
        await daily.run_once(bot, CONFIG, today)

    return SimpleNamespace(source=source, dest=dest, post=post, run=run)


@pytest.mark.parametrize(
    "today,hour,hours", [(TODAY, 5, 23), (date(2026, 11, 2), 4, 25)]
)
async def test_calendar_window_and_delivery(chat, today, hour, hours):
    await chat.run(today)
    await chat.run(today)
    window = chat.source.history.call_args.kwargs
    start = datetime(today.year, today.month, today.day - 1, hour, tzinfo=UTC)
    assert window["after"].id == discord.utils.time_snowflake(start) - 1
    assert window["before"].astimezone(UTC) == start + timedelta(hours=hours)
    assert window["oldest_first"] is False
    chat.post.assert_called_once()
    body = chat.post.call_args.kwargs["json"]
    assert body["max_tokens"] == 400
    assert body["messages"][1]["content"].endswith(
        "\n".join(f"Sam: {i}" for i in range(10))
    )
    chat.dest.send.assert_awaited_once()
    args, kwargs = chat.dest.send.await_args
    assert str(start.date()) in args[0] and "partial" not in args[0]
    assert "@everyone" not in args[0] and "<@123456789012345678>" not in args[0]
    assert kwargs["allowed_mentions"].to_dict() == {"parse": []}
    assert kwargs["suppress_embeds"]


async def test_quiet_day_and_catch_up(chat):
    chat.source.messages[0:1] = [
        message("bot", bot=True),
        message("  "),
        message("hook", webhook=1),
    ]
    await chat.run()
    chat.post.assert_not_called()
    chat.dest.send.assert_not_awaited()
    chat.source.messages.append(message("hello"))
    for _ in range(4):
        await chat.run(TODAY + timedelta(days=3))
    assert chat.post.call_count == 3
    assert [
        call.kwargs["before"].date() for call in chat.source.history.call_args_list
    ] == [TODAY + timedelta(days=i) for i in range(4)]
    assert all(
        "hook" not in call.kwargs["json"]["messages"][1]["content"]
        for call in chat.post.call_args_list
    )


@pytest.mark.parametrize("count", [300, 301, 10000])
async def test_busy_day_stops_after_one_extra_human(chat, count):
    chat.source.messages = [message(str(i)) for i in reversed(range(count))]
    await chat.run()
    assert chat.source.scanned == min(count, 301)
    transcript = chat.post.call_args.kwargs["json"]["messages"][1]["content"].split(
        "\n\n", 1
    )[1]
    assert transcript.splitlines() == [f"Sam: {i}" for i in range(count - 300, count)]
    assert ("partial" in chat.dest.send.await_args.args[0]) == (count > 300)


async def test_character_cap_still_requires_threshold(chat):
    chat.source.messages = [message("x" * 4000)] * 9
    await chat.run()
    chat.post.assert_not_called()
    chat.source.messages.append(message("tenth"))
    await chat.run(TODAY + daily.DAY)
    prompt = chat.post.call_args.kwargs["json"]["messages"][1]["content"]
    assert prompt.count("x" * 4000) == 7
    assert len(prompt) < 30000
    assert "partial" in chat.dest.send.await_args.args[0]


@pytest.mark.parametrize("case", ["guild", "role", "member", "history", "nsfw", "news"])
async def test_unsafe_destination_blocks_processing(chat, case):
    if case == "guild":
        chat.dest.guild = Mock()
    elif case == "role":
        chat.dest.overwrites[discord.Object(5)] = discord.PermissionOverwrite(
            view_channel=True
        )
    elif case == "member":
        chat.source.overwrites[discord.Object(6)] = discord.PermissionOverwrite(
            read_message_history=False
        )
    elif case == "history":
        chat.dest.permissions_for.return_value.read_message_history = False
    elif case == "nsfw":
        chat.source.is_nsfw.return_value = True
    else:
        chat.dest.is_news.return_value = True
    await chat.run()
    chat.source.history.assert_not_called()
    chat.post.assert_not_called()
    chat.dest.send.assert_not_awaited()


@pytest.mark.parametrize("deny_override", [True, False])
async def test_live_recap_cannot_bypass_history_restrictions(chat, deny_override):
    if deny_override:
        for channel in (chat.source, chat.dest):
            channel.overwrites[discord.Object(5)] = discord.PermissionOverwrite(
                read_message_history=False
            )
    else:
        chat.source.guild.default_role.permissions.read_message_history = False
    await chat.run()
    chat.source.history.assert_not_called()
    chat.dest.send.assert_not_awaited()


async def test_recheck_before_delivery(chat):
    def change_permissions(*args, **kwargs):
        chat.dest.overwrites[discord.Object(7)] = discord.PermissionOverwrite(
            view_channel=True
        )
        return chat.post.return_value

    chat.post.side_effect = change_permissions
    await chat.run()
    chat.dest.send.assert_not_awaited()


async def test_provider_exhaustion_does_not_publish_errors_or_block_tomorrow(chat):
    chat.post.side_effect = requests.Timeout
    for _ in range(5):
        await chat.run()
    assert chat.post.call_count == 3
    chat.dest.send.assert_not_awaited()
    chat.post.side_effect = None
    await chat.run(TODAY + daily.DAY)
    assert str(TODAY) in chat.dest.send.await_args.args[0]


@pytest.mark.parametrize("accepted", [True, False])
async def test_restart_after_uncertain_send(chat, accepted):
    chat.dest.send.side_effect = TimeoutError
    await chat.run()
    draft = chat.dest.send.await_args.args[0]
    chat.dest.messages.append(message(draft, bot=accepted))
    chat.dest.send.side_effect = None
    await chat.run()
    await chat.run()
    chat.post.assert_called_once()
    assert chat.dest.send.await_count == (1 if accepted else 2)
    assert chat.dest.send.await_args.args[0] == draft


async def test_send_retries_are_bounded_across_restarts(chat):
    chat.dest.send.side_effect = TimeoutError
    for _ in range(5):
        await chat.run()
    chat.post.assert_called_once()
    assert chat.dest.send.await_count == 3
    chat.dest.send.side_effect = None
    await chat.run(TODAY + daily.DAY)
    assert str(TODAY) in chat.dest.send.await_args.args[0]
