"""Krillion integration checks with real temporary SQLite and mocked Discord/AI."""

import asyncio
import sqlite3
import threading
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import user
from bot.cogs.misc.games import Games
from utils.misc import krillion as k
from utils.misc import krillion_views as views
from utils.misc.krillion_questions import BANK, EXAMPLES, prompts

DAY = date(2026, 12, 25)
START = k.Game(DAY, 123, 456)


@pytest.fixture
def bot(users_db, monkeypatch):
    monkeypatch.setattr(k, "today", lambda: DAY)
    monkeypatch.setattr(views, "today", lambda: DAY)
    monkeypatch.setattr(user, "USER_WRITE_LOCK", asyncio.BoundedSemaphore(1))
    monkeypatch.setattr(
        k.ai, "complete", Mock(side_effect=AssertionError("Unexpected judge call"))
    )
    return SimpleNamespace(ai_api_key="mock", ai_semaphore=asyncio.Semaphore(3))


def example(game, tier):
    return next(
        name
        for name, value in EXAMPLES[prompts(game.day)[game.rounds]].items()
        if value == tier
    )


async def play(bot, tiers, game=START):
    for tier in tiers:
        game, awarded = await k.submit(
            game, example(game, tier) if tier else None, "player", bot
        )
        assert awarded == tier
    return game


def test_daily_rotation():
    """Start mid-cycle. Check every rolling window, including New Year and leap day."""
    start = date(2027, 11, 21)
    seen = {}
    for offset in range(400):
        day = start + timedelta(days=offset)
        daily = prompts(day)
        assert len(daily) == len(set(daily)) == k.ROUNDS == 5
        assert daily == prompts(day + timedelta(days=200))
        for prompt in daily:
            if prompt in seen:
                assert offset - seen[prompt] == 200, prompt
            seen[prompt] = offset
    assert len(seen) == 1_000
    assert seen.keys() == EXAMPLES.keys()


async def test_ranked_answers_are_playable_locally(bot, monkeypatch):
    """All JSON entries must be reachable from the modal without SQL or AI."""
    monkeypatch.setattr(user, "run_db_worker", AsyncMock(side_effect=AssertionError))
    normalized = set()
    for topic in BANK.values():
        assert len(topic) == 200
        for prompt, *tiers in topic:
            assert 0 < len(prompt) <= 100  # Discord input placeholder
            normalized.add("".join(c for c in prompt.casefold() if c.isalnum()))
            assert len(tiers) == 5
            assert len(EXAMPLES[prompt]) == sum(map(len, tiers)), prompt
            for tier, answers in enumerate(tiers, 1):
                assert isinstance(answers, list) and answers
                for answer in answers:
                    assert len(answer) <= 60
                    assert await k.rate(prompt, answer, bot) == tier, (prompt, answer)
    assert len(normalized) == 1_000


def test_community_questions_and_profile_colors():
    from utils.misc.profile_card import COLORS

    for topic in ("ABA", "Rogue Lineage", "Deepwoken", "Dizznem Bot"):
        assert sum(topic in prompt for prompt in EXAMPLES) >= 3
    themes = EXAMPLES["Name a Dizznem Bot profile theme or color"]
    assert all(color.casefold() in themes for color in COLORS)


@pytest.mark.parametrize("tier", range(6))
async def test_daily_award_once(bot, tier):
    account = user.User.create_if_not_exists(123, "player")
    account.money = 23.25
    almost = await play(bot, [tier] * 4)
    assert k.load(START) == almost
    assert not k.standings(DAY, 456)
    assert account.money == 23.25
    account.money += 10
    final = await play(bot, [tier], almost)
    assert k.standings(DAY, 456) == [(123, tier * 10)]
    assert account.money == 33.25 + tier * 50_000
    if tier:
        assert user.User.from_db(123).money == account.money
    user.USER_CACHE.clear()
    assert k.load(START) == final
    with pytest.raises(k.GameError):
        await k.submit(almost, "another", "player", bot)
    with pytest.raises(k.GameError):
        await k.submit(k.Game(DAY, 123, 999), None, "player", bot)
    assert not k.standings(DAY, 999)


async def test_failed_credit_rolls_back(bot, users_db):
    almost = await play(bot, [1, 2, 3, 4])
    account = user.USER_CACHE[123]
    original = account.money
    with sqlite3.connect(users_db) as conn:
        conn.execute("""CREATE TRIGGER reject BEFORE UPDATE ON users
                        BEGIN SELECT RAISE(ABORT, 'fail'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        await k.submit(almost, None, "player", bot)
    assert k.load(START) == almost
    assert account.money == original
    with sqlite3.connect(users_db) as conn:
        conn.execute("DROP TRIGGER reject")
    await k.submit(almost, None, "player", bot)
    assert account.money == original + 100_000


async def test_duplicate_final_submission(bot):
    almost = await play(bot, [5, 5, 5, 5])
    results = await asyncio.gather(
        *(k.submit(almost, None, "player", bot) for _ in range(8)),
        return_exceptions=True,
    )
    assert sum(isinstance(item, k.GameError) for item in results) == 7
    assert user.User.from_db(123).money == 200_000


@pytest.mark.parametrize("players", [5, 100])
async def test_one_judge_call_per_unknown_answer(bot, monkeypatch, players):
    loop_thread = threading.get_ident()

    def judge(messages, key, subject, *, max_tokens):
        assert max_tokens == 8
        assert threading.get_ident() != loop_thread
        assert "example answer" in messages[1]["content"]
        return "0"

    remote = Mock(side_effect=judge)
    monkeypatch.setattr(k.ai, "complete", remote)
    first, second = prompts(DAY)[:2]
    answers = await asyncio.gather(
        *(k.rate(first, " Example   ANSWER ", bot) for _ in range(players))
    )
    assert answers == [0] * players
    remote.assert_called_once()
    assert await k.rate(first, "example answer", bot) == 0
    assert remote.call_count == 1
    assert await k.rate(second, "example answer", bot) == 0
    assert remote.call_count == 2


async def test_retry_and_reset(bot, monkeypatch):
    remote = Mock(side_effect=["99", "3", "5"])
    monkeypatch.setattr(k.ai, "complete", remote)
    with pytest.raises(k.GameError):
        await k.submit(START, "new term", "player", bot)
    assert k.load(START) == START
    state, tier = await k.submit(START, "new term", "player", bot)
    assert tier == 3 and state.score == 6
    monkeypatch.setattr(k, "today", lambda: DAY + timedelta(days=1))
    with pytest.raises(k.GameError):
        await k.submit(state, None, "player", bot)
    assert k.load(START) == state
    await play(bot, [0], k.Game(k.today(), 123, 999))


async def test_board_limits_and_ties(bot, users_db):
    with sqlite3.connect(users_db) as conn:
        conn.executemany(
            "INSERT INTO krillion_scores VALUES (?, ?, 456, 5, ?)",
            [(DAY.isoformat(), i, 40 if i < 3 else 40 - i * 2) for i in range(1, 15)],
        )
    embed = await views.board(456)
    lines = embed.fields[0].value.splitlines()
    assert len(lines) == 10
    assert [line.split()[0] for line in lines[:3]] == ["**1.**", "**1.**", "**3.**"]
    assert "<@10>" in lines[-1]
    assert not k.standings(DAY + timedelta(days=1), 456)


async def test_private_round(bot):
    ctx = SimpleNamespace(
        guild=SimpleNamespace(id=456), defer=AsyncMock(), send=AsyncMock()
    )
    await Games.krillion.callback(Games(bot), ctx)
    lobby = ctx.send.await_args.kwargs["view"]
    interaction = SimpleNamespace(
        user=SimpleNamespace(id=123, name="player"),
        guild_id=456,
        response=AsyncMock(),
        edit_original_response=AsyncMock(),
        client=bot,
    )
    await lobby.start.callback(interaction)
    interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
    view = interaction.edit_original_response.await_args.kwargs["view"]
    await view.answer.callback(interaction)
    modal = interaction.response.send_modal.await_args.args[0]
    assert modal.answer.placeholder == prompts(DAY)[0]
    interaction.user.id = 222
    assert not await view.interaction_check(interaction)
    await views.respond(interaction, START, None)
    assert k.load(START) == START
    interaction.user.id = 123
    await views.respond(interaction, START, example(START, 5))
    assert k.load(START).score == 10
    assert interaction.edit_original_response.await_args.kwargs["view"].game.rounds == 1


@pytest.mark.parametrize("raw", ["", "    ", "x" * 61, "<@123>", "!!!"])
async def test_reject_invalid_answer_before_scoring(bot, raw):
    with pytest.raises(k.GameError):
        await k.submit(START, raw, "player", bot)
    assert k.load(START) == START


async def test_no_key_still_allows_local_play(bot):
    bot.ai_api_key = ""
    with pytest.raises(k.GameError):
        await k.submit(START, "not in bank", "player", bot)
    await play(bot, [1, 2, 3, 4, 5])
    assert user.User.from_db(123).money == 150_000


async def test_rollover_while_judging(bot, monkeypatch):
    def judge(*args, **kwargs):
        monkeypatch.setattr(k, "today", lambda: DAY + timedelta(days=1))
        return "5"

    almost = await play(bot, [5] * 4)
    monkeypatch.setattr(k.ai, "complete", judge)
    with pytest.raises(k.GameError):
        await k.submit(almost, "late entry", "player", bot)
    assert k.load(START) == almost
    assert user.User.from_db(123).money == 0


async def test_judge_outage_shared_then_retry(bot, monkeypatch):
    """One failed request should release every waiting player for a retry."""
    remote = Mock(side_effect=["invalid", "4"])
    monkeypatch.setattr(k.ai, "complete", remote)
    prompt = prompts(DAY)[0]
    results = await asyncio.gather(
        *(k.rate(prompt, "new answer", bot) for _ in range(100)),
        return_exceptions=True,
    )
    assert all(isinstance(result, k.GameError) for result in results)
    remote.assert_called_once()
    assert await k.rate(prompt, "new answer", bot) == 4
    assert remote.call_count == 2
