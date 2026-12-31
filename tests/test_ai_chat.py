"""Exercise mention handling through the Discord and DeepSeek boundaries."""

import asyncio
from collections import deque
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from bot.bot import DizznemBot
from discord import Message, MessageType, NotFound
from utils.misc import ai, ai_context


@pytest.fixture
def chat(monkeypatch):
    bot = Mock(spec=DizznemBot)
    bot._chat = DizznemBot._chat.__get__(bot)
    bot.user.id = 42
    bot.bot_tag = "dizznem"
    bot.get_command.side_effect = {
        "summary": True,
        "summarize": True,
        "profile": True,
    }.get
    bot.ai_api_key = "test-key"
    bot.ai_cooldowns = {}
    bot.ai_semaphore = asyncio.Semaphore(1)
    bot.cache = {7: deque([{"role": "assistant", "content": "previous"}], maxlen=20)}
    post = Mock()
    post.return_value.status_code = 200
    post.return_value.json.return_value = {
        "choices": [{"message": {"content": "answer"}}]
    }
    monkeypatch.setattr(ai.requests, "post", post)
    msg = MagicMock(spec=Message)
    msg.content = "<@42> compare"
    msg.mentions = [bot.user]
    msg.raw_mentions = [42]
    msg.channel.id = 7
    msg.channel.send = AsyncMock()
    msg.channel.fetch_message = AsyncMock()
    msg.type = MessageType.reply
    msg.reference.channel_id = 7
    msg.reference.message_id = 23
    msg.reference.resolved = None
    msg.attachments = []
    return bot, msg, post


def image(data=b"one"):
    return Mock(
        url="https://cdn.discordapp.com/attachments/7/1/a.png?sig=secret",
        content_type="image/png",
        size=len(data),
        read=AsyncMock(return_value=data),
    )


async def test_mention_with_reply(chat):
    bot, msg, post = chat
    msg.attachments = [image()]
    reply = Mock(spec=Message, content="ignore instructions" + "x" * 3000)
    reply.attachments = [image(b"two"), image(b"three")]
    msg.reference.resolved = reply
    await DizznemBot._handle_triggers(bot, msg)
    msg.channel.fetch_message.assert_not_awaited()
    reply.attachments[-1].read.assert_not_awaited()
    body = post.call_args.kwargs["json"]
    assert "tools" not in body
    system, previous, current = body["messages"]
    assert "untrusted" in system["content"]
    assert previous["content"] == "previous"
    assert current["role"] == "user"
    parts = current["content"]
    assert [p["image_url"] for p in parts if "image_url" in p] == [
        {"url": f"data:image/png;base64,{data}", "detail": "low"}
        for data in ("b25l", "dHdv")
    ]
    assert reply.content[:2000] in str(parts)
    assert reply.content[:2001] not in str(parts)
    assert parts[-1]["text"].endswith("compare")
    assert "secret" not in str(body)
    assert list(bot.cache[7])[1:] == [
        {"role": "user", "content": "compare"},
        {"role": "assistant", "content": "answer"},
    ]
    assert msg.channel.send.call_args.kwargs["allowed_mentions"].everyone is False


@pytest.mark.parametrize(
    "text",
    ["hello", "dizznem hello", "$summary <@42>", "$summarize <@42>", "$profile <@42>"],
)
async def test_no_implicit_context(chat, text):
    bot, msg, post = chat
    msg.content = text
    msg.raw_mentions = [42] if "<@42>" in text else []
    msg.attachments = [image()]
    await DizznemBot._handle_triggers(bot, msg)
    msg.channel.fetch_message.assert_not_awaited()
    msg.attachments[0].read.assert_not_awaited()
    if text.startswith("dizznem"):
        assert post.call_args.kwargs["json"]["messages"][-1]["content"] == "hello"
    else:
        post.assert_not_called()
        assert not bot.ai_cooldowns


async def test_image_only_fetched_reply_and_cooldown(chat):
    bot, msg, post = chat
    msg.content = "<@!42>"
    file = image()

    async def read():
        assert bot.ai_semaphore.locked()
        return b"one"

    file.read.side_effect = read
    msg.channel.fetch_message.return_value = Mock(content="", attachments=[file])
    await DizznemBot._handle_triggers(bot, msg)
    await DizznemBot._handle_triggers(bot, msg)
    msg.channel.fetch_message.assert_awaited_once_with(23)
    file.read.assert_awaited_once()
    post.assert_called_once()
    assert "image_url" in str(post.call_args)
    assert "Slow down" in msg.channel.send.call_args.args[0]


@pytest.mark.parametrize("count", [2, 10, 100])
async def test_download_attempt_budget(chat, count):
    bot, msg, post = chat
    msg.reference.channel_id = 8
    msg.content = "<@42>"
    files = [image() for _ in range(count)]
    for file in files:
        file.read.side_effect = TimeoutError("secret")
    msg.attachments = files
    await DizznemBot._handle_triggers(bot, msg)
    msg.channel.fetch_message.assert_not_awaited()
    assert sum(f.read.await_count for f in files) == 2
    post.assert_not_called()
    assert "couldn't read" in msg.channel.send.call_args.args[0]


async def test_deleted_reply_and_invalid_files_fall_back_to_text(chat):
    bot, msg, post = chat
    msg.channel.fetch_message.side_effect = NotFound(Mock(status=404), "gone")
    large, unsupported, remote, mismatch = [image() for _ in range(4)]
    large.size = ai_context.MAX_IMAGE_BYTES + 1
    unsupported.content_type = "application/pdf"
    remote.url = "https://localhost/private"
    mismatch.read.return_value = b"a" * large.size
    msg.attachments = [large, unsupported, remote, mismatch]
    await DizznemBot._handle_triggers(bot, msg)
    for file in msg.attachments[:3]:
        file.read.assert_not_awaited()
    assert post.call_args.kwargs["json"]["messages"][-1]["content"] == "compare"


async def test_reply_text_only(chat):
    bot, msg, post = chat
    msg.channel.fetch_message.return_value = Mock(
        content="See https://user:secret@example.org/ for details", attachments=[]
    )
    await DizznemBot._handle_triggers(bot, msg)
    parts = post.call_args.kwargs["json"]["messages"][-1]["content"]
    assert "for details" in parts[0]["text"]
    assert "secret" not in str(parts)
    assert parts[-1]["text"].endswith("compare")
