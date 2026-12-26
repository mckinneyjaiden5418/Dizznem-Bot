"""Krillion integration checks with real temporary SQLite and mocked Discord/AI."""

import asyncio
import sqlite3
import threading
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import user
from bot.cogs.misc.admin import Admin
from bot.cogs.misc.games import Games
from utils.misc import krillion as k
from utils.misc import krillion_views as views
from utils.misc.krillion_questions import BANK, EXAMPLES, prompts

DAY = date(2026, 12, 25)
START = k.Game(DAY, 123, 456, deadline=1030)


@pytest.fixture
def bot(users_db, monkeypatch):
    monkeypatch.setattr(k, "today", lambda: DAY)
    monkeypatch.setattr(k, "time", lambda: 1000)
    monkeypatch.setattr(views, "time", lambda: k.time())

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


async def play(bot, tiers, game=None):
    game = game or k.load(123, 456)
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
    assert k.load(123, 456) == almost
    assert k.standings(456) == (DAY, [])
    assert account.money == 23.25
    account.money += 10
    final = await play(bot, [tier], almost)
    assert k.standings(456) == (DAY, [(123, tier * 10)])
    assert account.money == 33.25 + tier * 50_000
    if tier:
        assert user.User.from_db(123).money == account.money
    user.USER_CACHE.clear()
    assert k.load(123, 456) == final
    with pytest.raises(k.GameError):
        await k.submit(almost, "another", "player", bot)
    with pytest.raises(k.GameError):
        k.load(123, 999)
    assert k.standings(999) == (DAY, [])


async def test_failed_credit_rolls_back(bot, users_db):
    almost = await play(bot, [1, 2, 3, 4])
    account = user.USER_CACHE[123]
    original = account.money
    with sqlite3.connect(users_db) as conn:
        conn.execute("""CREATE TRIGGER reject BEFORE UPDATE ON users
                        BEGIN SELECT RAISE(ABORT, 'fail'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        await k.submit(almost, None, "player", bot)
    assert k.load(123, 456) == almost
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
    assert k.load(123, 456) == START
    remote = Mock(side_effect=["99", "3", "5"])
    monkeypatch.setattr(k.ai, "complete", remote)
    with pytest.raises(k.GameError):
        await k.submit(START, "new term", "player", bot)
    assert k.load(123, 456) == START
    state, tier = await k.submit(START, "new term", "player", bot)
    assert tier == 3 and state.score == 6
    monkeypatch.setattr(k, "today", lambda: DAY + timedelta(days=1))
    with pytest.raises(k.GameError):
        await k.submit(state, None, "player", bot)
    monkeypatch.setattr(k, "today", lambda: DAY)
    assert k.load(123, 456) == state
    monkeypatch.setattr(k, "today", lambda: DAY + timedelta(days=1))
    await play(bot, [0], k.load(123, 999))


async def test_board_limits_and_ties(bot, users_db):
    with sqlite3.connect(users_db) as conn:
        conn.executemany(
            "INSERT INTO krillion_scores(day, player, guild, rounds, score) VALUES (?, ?, 456, 5, ?)",
            [(DAY.isoformat(), i, 40 if i < 3 else 40 - i * 2) for i in range(1, 15)],
        )
    embed = await views.board(456)
    lines = embed.fields[0].value.splitlines()
    assert len(lines) == 10
    assert [line.split()[0] for line in lines[:3]] == ["**1.**", "**1.**", "**3.**"]
    assert "<@10>" in lines[-1]
    k.advance_day()
    assert k.standings(456) == (DAY, [])
    assert (await views.board(456)).title == embed.title


async def test_private_round(bot):
    ctx = SimpleNamespace(
        guild=SimpleNamespace(id=456), defer=AsyncMock(), send=AsyncMock()
    )
    await Games.krillion.callback(Games(bot), ctx)
    lobby = ctx.send.await_args.kwargs["view"]
    interaction = SimpleNamespace(
        user=SimpleNamespace(id=123, name="player"),
        created_at=SimpleNamespace(timestamp=k.time),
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
    assert k.load(123, 456) == START
    interaction.user.id = 123
    await views.respond(interaction, START, example(START, 5))
    assert k.load(123, 456).score == 10
    assert interaction.edit_original_response.await_args.kwargs["view"].game.rounds == 1


@pytest.mark.parametrize("raw", ["", "    ", "x" * 61, "<@123>", "!!!"])
async def test_reject_invalid_answer_before_scoring(bot, raw):
    assert k.load(123, 456) == START
    with pytest.raises(k.GameError):
        await k.submit(START, raw, "player", bot)
    assert k.load(123, 456) == START


async def test_no_key_still_allows_local_play(bot):
    assert k.load(123, 456) == START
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
    monkeypatch.setattr(k, "today", lambda: DAY)
    assert k.load(123, 456) == almost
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


async def test_reset_admin_only_and_new_payout(bot, users_db, monkeypatch):
    bot.admin_id = 42
    ctx = SimpleNamespace(
        author=SimpleNamespace(id=123), send=AsyncMock(), defer=AsyncMock()
    )
    reset = Admin.reset_krillion.callback
    admin = Admin(bot)
    await play(bot, [5] * 5)
    await reset(admin, ctx)
    assert k.standings(456) == (DAY, [(123, 50)])
    ctx.send.assert_awaited_once()
    ctx.author.id = 42
    await reset(admin, ctx)
    tomorrow = DAY + timedelta(days=1)
    assert k.standings(456) == (DAY, [])
    assert k.standings(999) == (DAY, [])
    assert tomorrow.strftime("%b %d") not in ctx.send.await_args.args[0]
    assert user.User.from_db(123).money == 250_000
    user.init_db()
    fresh = k.load(123, 999)
    assert fresh == k.Game(tomorrow, 123, 999, deadline=1030)
    assert set(prompts(fresh.day)).isdisjoint(prompts(DAY))
    assert prompts(tomorrow)[0] in views.panel(fresh)["embed"].description
    await play(bot, [1] * 5, fresh)
    assert user.User.from_db(123).money == 300_000
    with sqlite3.connect(users_db) as conn:
        assert conn.execute(
            "SELECT score FROM krillion_scores ORDER BY day"
        ).fetchall() == [(50,), (10,)]
    monkeypatch.setattr(k, "today", lambda: tomorrow)
    assert k.load(123, 456) == k.Game(DAY + timedelta(days=2), 123, 456, deadline=1030)
    assert k.standings(456) == (tomorrow, [])


async def test_manual_reset_during_last_answer(bot, monkeypatch):
    almost = await play(bot, [5] * 4)

    async def advance_while_waiting(*args):
        await user.run_db_worker(k.advance_day)
        fresh, _ = await k.submit(k.load(123, 456), None, "player", bot)
        assert fresh.rounds == 1
        return 5

    monkeypatch.setattr(k, "rate", advance_while_waiting)
    with pytest.raises(k.GameError):
        await k.submit(almost, "pending", "player", bot)
    assert user.User.from_db(123).money == 0
    assert k.load(123, 456).rounds == 1
    with pytest.raises(k.GameError):
        await k.submit(START, None, "player", bot)


async def test_multiple_advances_do_not_lose_days(bot):
    days = await asyncio.gather(*(user.run_db_worker(k.advance_day) for _ in range(5)))
    assert sorted(days) == [DAY + timedelta(days=i) for i in range(1, 6)]
    assert k.load(123, 456).day == max(days)


@pytest.mark.parametrize("elapsed", [0, 29.999, 30, 30.001, 600])
async def test_deadline_survives_reopening_and_restart(bot, monkeypatch, elapsed):
    game = k.load(123, 456)
    assert game.deadline == 1030
    monkeypatch.setattr(k, "time", lambda: 1000 + elapsed)
    user.init_db()
    assert k.load(123, 456) == game
    state, tier = await k.submit(game, example(game, 5), "player", bot)
    assert tier == (5 if elapsed < 30 else 0)
    assert state.rounds == 1 and state.score == tier * 2
    assert state.deadline == k.time() + 30
    with pytest.raises(k.GameError):
        await k.submit(game, "stale", "player", bot)


async def test_slow_judgment_does_not_consume_next_timer(bot, monkeypatch):
    game = k.load(123, 456)
    monkeypatch.setattr(k, "time", lambda: 1031)

    async def slow_rate(*args):
        monkeypatch.setattr(k, "time", lambda: 1050)
        return 4

    monkeypatch.setattr(k, "rate", slow_rate)
    state, tier = await k.submit(game, "unknown", "player", bot, submitted_at=1029)
    assert tier == 4 and state.score == 8 and state.deadline == 1080


async def test_expired_final_modal_pays_only_previous_rounds_once(bot, monkeypatch):
    final = await play(bot, [5] * 4)
    monkeypatch.setattr(k, "time", lambda: 1030)
    interaction = SimpleNamespace(
        user=SimpleNamespace(id=123, name="player"),
        guild_id=456,
        client=bot,
        response=AsyncMock(),
        edit_original_response=AsyncMock(),
        followup=AsyncMock(),
        created_at=SimpleNamespace(timestamp=k.time),
    )
    await views.respond(interaction, final, "unknown")
    panel = interaction.edit_original_response.await_args.kwargs
    assert "Time's up" in panel["embed"].description and panel["view"] is None
    assert k.standings(456) == (DAY, [(123, 40)])
    await views.respond(interaction, final, "unknown")
    assert user.User.from_db(123).money == 200_000


async def test_idle_resume_only_loses_the_displayed_round(bot, monkeypatch):
    k.load(123, 456)
    monkeypatch.setattr(k, "time", lambda: 2000)
    interaction = SimpleNamespace(
        user=SimpleNamespace(id=123, name="player"),
        guild_id=456,
        client=bot,
        response=AsyncMock(),
        edit_original_response=AsyncMock(),
    )
    await views.Lobby().start.callback(interaction)
    panel = interaction.edit_original_response.await_args.kwargs
    assert panel["view"].game == k.Game(DAY, 123, 456, 1, 0, 2030)
    assert "<t:2030:R>" in panel["embed"].description


def test_existing_scores_get_deadlines_on_resume(bot, users_db):
    with sqlite3.connect(users_db) as conn:
        conn.execute("ALTER TABLE krillion_scores DROP COLUMN deadline")
        conn.execute(
            "INSERT INTO krillion_scores VALUES (?, 123, 456, 2, 12)",
            (DAY.isoformat(),),
        )
    user.init_db()
    assert k.load(123, 456) == k.Game(DAY, 123, 456, 2, 12, 1030)


async def test_on_time_answer_beats_expired_resume_during_defer(bot, monkeypatch):
    """A Discord acknowledgement delay cannot turn a timely answer into a timeout."""
    final = await play(bot, [5] * 4)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def defer():
        entered.set()
        await release.wait()

    player = SimpleNamespace(id=123, name="player")
    answer = SimpleNamespace(
        user=player,
        guild_id=456,
        client=bot,
        response=SimpleNamespace(defer=defer),
        created_at=SimpleNamespace(timestamp=lambda: 1029),
        edit_original_response=AsyncMock(),
        followup=AsyncMock(),
    )
    resume = SimpleNamespace(
        user=player,
        guild_id=456,
        client=bot,
        response=AsyncMock(),
        edit_original_response=AsyncMock(),
    )
    pending = asyncio.create_task(views.respond(answer, final, example(final, 5)))
    try:
        await asyncio.wait_for(entered.wait(), timeout=3)
        monkeypatch.setattr(k, "time", lambda: 1031)
        await views.Lobby().start.callback(resume)
    finally:
        release.set()
        await pending
    assert k.standings(456) == (DAY, [(123, 50)])
    assert user.User.from_db(123).money == 250_000
