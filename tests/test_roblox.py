"""Tests for utils/money/roblox.py."""

import asyncio
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest
import requests
import utils.money.roblox as roblox_util
from utils.money.roblox import (
    CACHE_TTL,
    CharacterEntry,
    GameCache,
    build_entries,
    check_answer,
    clear_cache,
    ensure_cache,
    fetch_category_members,
    fetch_image_url,
    get_cache,
    nicknames,
    populate_cache_blocking,
    question,
    resolve_image_blocking,
    set_cache,
)


def make_entry(
    name: str,
    image_url: str | None = None,
    confirmed_no_image: bool = False,
) -> CharacterEntry:
    """Create a CharacterEntry for testing.

    Args:
        name (str): Character name.
        image_url (str | None): Optional image URL.
        confirmed_no_image (bool): Whether the entry is confirmed imageless.

    Returns:
        CharacterEntry: Test entry.
    """
    return CharacterEntry(
        name=name,
        image_url=image_url,
        confirmed_no_image=confirmed_no_image,
    )


@pytest.fixture(autouse=True)
def isolate_cache(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep cached characters local to each test and fail on unexpected network calls."""
    clear_cache()
    unexpected_request = Mock(side_effect=AssertionError("Unexpected wiki request"))
    monkeypatch.setattr(roblox_util, "api_get", unexpected_request)
    yield
    clear_cache()


def inject_cache(game: str, data: dict) -> None:
    """Seed a fresh cache without contacting the wiki."""
    set_cache(game, GameCache(data=data, cached_at=datetime.now(tz=UTC)))


class TestCheckAnswer:
    """Tests for check_answer."""

    def test_correct_exact_answer(self) -> None:
        """Test that exact answers are recognized as correct."""
        assert check_answer("fischeran", "fischeran") is True

    def test_wrong_answer(self) -> None:
        """Test that an incorrect answer is rejected."""
        assert check_answer("fischeran", "goku") is False

    def test_case_insensitive(self) -> None:
        """Test that answer matching is case insensitive."""
        assert check_answer("fischeran", "FISCHERAN") is True

    def test_strips_whitespace(self) -> None:
        """Test that whitespace is ignored in answers."""
        assert check_answer("fischeran", "  fischeran  ") is True

    def test_wrong_nickname_fails(self) -> None:
        """Test that an incorrect nickname is rejected."""
        assert check_answer("fischeran", "pd") is False

    def test_partial_match_fails(self) -> None:
        """Test that an unrelated partial string is not accepted."""
        assert check_answer("Goku Black", "vege") is False

    def test_empty_user_answer(self) -> None:
        """Test that an empty string is not accepted."""
        assert check_answer("Goku", "") is False

    def test_short_exact_match_bypasses_length_check(self) -> None:
        """Test that short answers like '2B' pass if they exactly match."""
        assert check_answer("2B", "2b") is True

    def test_short_non_match_blocked_by_length_check(self) -> None:
        """Test that short guesses that don't exactly match are blocked."""
        assert check_answer("2B", "2c") is False


class TestNicknames:
    """Check aliases, alternate spellings and unchanged names."""

    @pytest.mark.parametrize(
        ("nickname", "canonical"),
        [
            ("fisch", "fischeran"),
            ("pd", "phoenix down"),
            ("wka", "amulet of the white king"),
            ("white kings amulet", "amulet of the white king"),
            ("ff", "fairfrozen"),
            ("philosophers stone", "philosopher's stone"),
            ("lannis", "lannis' amulet"),
            ("lannis amulet", "lannis' amulet"),
            ("gdull", "greater dullahan"),
            ("greater dull", "greater dullahan"),
            ("gnav", "greater navaran"),
            ("redacted", "evil eye"),
            ("phoenix clown", "phoenix down"),
            ("mscroom key", "scroom key"),
            ("ice drag", "ice dragon"),
            ("fischeran", "fischeran"),
            ("totallyrandom", "totallyrandom"),
            ("FISCH", "fischeran"),
            ("lava serpent", "lava snake"),
            ("tundra dragon", "ice dragon"),
            ("sigil shrieker", "sealed shrieker"),
            ("sigil shriekers", "sealed shrieker"),
            ("mscroom", "metascroom"),
            ("metal scroom", "metascroom"),
        ],
    )
    def test_lookup(self, nickname: str, canonical: str) -> None:
        assert nicknames(nickname) == canonical

    @pytest.mark.parametrize(
        ("answer", "nickname"),
        [
            ("fischeran", "fisch"),
            ("phoenix down", "pd"),
            ("metascroom", "mscroom"),
            ("metascroom", "metal scroom"),
        ],
    )
    def test_answer_accepts_nickname(self, answer: str, nickname: str) -> None:
        assert check_answer(answer, nickname) is True


class TestFetchCategoryMembers:
    """Tests for fetch_category_members."""

    def test_single_page(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that a single page of results is returned correctly."""
        payload: dict = {
            "query": {
                "categorymembers": [
                    {"title": "Goku", "ns": 0},
                    {"title": "Naruto Uzumaki", "ns": 0},
                ],
            },
        }
        monkeypatch.setattr(roblox_util, "api_get", lambda *_a, **_kw: payload)
        result: list[str] = fetch_category_members(
            "https://example.fandom.com",
            "Characters",
        )
        assert result == ["Goku", "Naruto Uzumaki"]

    def test_pagination(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that pagination tokens are followed correctly."""
        calls: list[dict] = []
        pages: list[dict] = [
            {
                "query": {"categorymembers": [{"title": "Goku", "ns": 0}]},
                "continue": {"cmcontinue": "token123"},
            },
            {
                "query": {"categorymembers": [{"title": "Vegeta", "ns": 0}]},
            },
        ]

        def fake_api(wiki_base: str, params: dict) -> dict:  # noqa: ARG001
            calls.append(dict(params))
            return pages[len(calls) - 1]

        monkeypatch.setattr(roblox_util, "api_get", fake_api)
        result: list[str] = fetch_category_members(
            "https://example.fandom.com",
            "Characters",
        )
        assert result == ["Goku", "Vegeta"]
        assert len(calls) == 2  # noqa: PLR2004
        assert calls[1].get("cmcontinue") == "token123"

    def test_empty_category(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that an empty category returns an empty list."""
        monkeypatch.setattr(
            roblox_util,
            "api_get",
            lambda *_a, **_kw: {"query": {"categorymembers": []}},
        )
        result: list[str] = fetch_category_members(
            "https://example.fandom.com",
            "Empty",
        )
        assert result == []


class TestFetchImageUrl:
    """Tests for fetch_image_url."""

    def test_returns_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that a thumbnail URL is returned when present."""
        payload: dict = {
            "query": {
                "pages": {
                    "1": {"thumbnail": {"source": "https://img.example.com/goku.png"}},
                },
            },
        }
        monkeypatch.setattr(roblox_util, "api_get", lambda *_a, **_kw: payload)
        result: str | None = fetch_image_url("https://example.fandom.com", "Goku")
        assert result == "https://img.example.com/goku.png"

    def test_no_thumbnail_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that None is returned when no thumbnail exists."""
        payload: dict = {"query": {"pages": {"1": {"title": "Goku"}}}}
        monkeypatch.setattr(roblox_util, "api_get", lambda *_a, **_kw: payload)
        result: str | None = fetch_image_url("https://example.fandom.com", "Goku")
        assert result is None

    def test_empty_pages_returns_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that None is returned when pages dict is empty."""
        payload: dict = {"query": {"pages": {}}}
        monkeypatch.setattr(roblox_util, "api_get", lambda *_a, **_kw: payload)
        result: str | None = fetch_image_url("https://example.fandom.com", "Goku")
        assert result is None


class TestBuildEntries:
    """Tests for build_entries."""

    def test_entries_have_none_image(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that all entries are created with image_url as None."""
        monkeypatch.setattr(
            roblox_util,
            "fetch_category_members",
            lambda *_a: ["Goku", "Naruto Uzumaki"],
        )
        entries: list[CharacterEntry] = build_entries(
            "https://example.fandom.com",
            "Characters",
        )
        assert len(entries) == 2  # noqa: PLR2004
        assert all(e["image_url"] is None for e in entries)
        assert entries[0]["name"] == "Goku"
        assert entries[1]["name"] == "Naruto Uzumaki"

    def test_empty_category(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that an empty category returns an empty list."""
        monkeypatch.setattr(roblox_util, "fetch_category_members", lambda *_a: [])
        entries: list[CharacterEntry] = build_entries(
            "https://example.fandom.com",
            "Characters",
        )
        assert entries == []

    def test_filters_category_index_pages(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that category index pages are excluded from entries."""
        monkeypatch.setattr(
            roblox_util,
            "fetch_category_members",
            lambda *_a: ["Fischeran", "Races", "Artifacts", "Creatures", "Characters"],
        )
        entries: list[CharacterEntry] = build_entries(
            "https://example.fandom.com",
            "Races",
        )
        names: list[str] = [e["name"] for e in entries]
        assert "Fischeran" in names
        assert "Races" not in names
        assert "Artifacts" not in names
        assert "Creatures" not in names
        assert "Characters" not in names


class TestResolveImageBlocking:
    """Tests for resolve_image_blocking."""

    def test_fetches_when_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that an image is fetched and cached when not already set."""
        entry: CharacterEntry = make_entry("Goku")
        monkeypatch.setattr(
            roblox_util,
            "fetch_image_url",
            lambda *_a: "https://img.example.com/goku.png",
        )
        result: str | None = resolve_image_blocking("https://example.fandom.com", entry)
        assert result == "https://img.example.com/goku.png"
        assert entry["image_url"] == "https://img.example.com/goku.png"

    def test_skips_fetch_when_already_set(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that fetch_image_url is not called if image_url is already cached."""
        entry: CharacterEntry = make_entry(
            "Goku",
            image_url="https://cached.example.com/goku.png",
        )
        called: bool = False

        def should_not_be_called(*_a: object) -> None:
            nonlocal called
            called = True

        monkeypatch.setattr(roblox_util, "fetch_image_url", should_not_be_called)
        result: str | None = resolve_image_blocking("https://example.fandom.com", entry)
        assert result == "https://cached.example.com/goku.png"
        assert not called

    def test_handles_no_image(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that None is handled gracefully when the wiki has no image."""
        entry: CharacterEntry = make_entry("Unnamed")
        monkeypatch.setattr(roblox_util, "fetch_image_url", lambda *_a: None)
        result: str | None = resolve_image_blocking("https://example.fandom.com", entry)
        assert result is None
        assert entry["image_url"] is None

    def test_marks_confirmed_no_image_on_miss(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that a page with no thumbnail is flagged as confirmed_no_image."""
        entry: CharacterEntry = make_entry("Unnamed")
        monkeypatch.setattr(roblox_util, "fetch_image_url", lambda *_a: None)
        resolve_image_blocking("https://example.fandom.com", entry)
        assert entry["confirmed_no_image"] is True

    def test_skips_fetch_when_confirmed_no_image(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that a confirmed-imageless entry is never re-fetched."""
        entry: CharacterEntry = make_entry("Unnamed", confirmed_no_image=True)
        called: bool = False

        def should_not_be_called(*_a: object) -> None:
            nonlocal called
            called = True

        monkeypatch.setattr(roblox_util, "fetch_image_url", should_not_be_called)
        result: str | None = resolve_image_blocking("https://example.fandom.com", entry)
        assert result is None
        assert not called


class TestPopulateCacheBlocking:
    """Tests for populate_cache_blocking."""

    def test_aba_populates_character_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that the aba cache is populated with a character key."""
        monkeypatch.setattr(
            roblox_util,
            "build_entries",
            lambda *_a: [make_entry("Goku"), make_entry("Naruto Uzumaki")],
        )
        populate_cache_blocking("aba")
        cached: GameCache | None = get_cache("aba")
        assert cached is not None
        assert "character" in cached["data"]
        assert len(cached["data"]["character"]) == 2  # noqa: PLR2004

    def test_rogue_populates_all_categories(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that the rogue cache is populated with all three category keys."""
        monkeypatch.setattr(
            roblox_util,
            "build_entries",
            lambda *_a: [make_entry("Fischeran")],
        )
        populate_cache_blocking("rogue")
        cached: GameCache | None = get_cache("rogue")
        assert cached is not None
        for key in ("race", "artifact", "creature"):
            assert key in cached["data"]

    def test_cache_timestamp_is_recent(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that the cache timestamp is set to approximately now."""
        monkeypatch.setattr(roblox_util, "build_entries", lambda *_a: [])
        before: datetime = datetime.now(tz=UTC)
        populate_cache_blocking("aba")
        after: datetime = datetime.now(tz=UTC)
        cached: GameCache | None = get_cache("aba")
        assert cached is not None
        assert before <= cached["cached_at"] <= after


class TestConcurrentRefresh:
    """Hold the first wiki response until competing requests are waiting."""

    @pytest.fixture
    async def wiki(self, monkeypatch: pytest.MonkeyPatch):
        loop = asyncio.get_running_loop()
        loop_thread = threading.get_ident()
        started = asyncio.Event()
        release = threading.Event()

        def fetch(base: str, category: str) -> list[str]:
            assert threading.get_ident() != loop_thread
            if category == "Characters":
                loop.call_soon_threadsafe(started.set)
                assert release.wait(timeout=5), "ABA refresh was never released"
            return ["New"]

        members = Mock(side_effect=fetch)
        monkeypatch.setattr(roblox_util, "fetch_category_members", members)
        try:
            yield started, release, members
        finally:
            release.set()

    @pytest.mark.parametrize("size", [8, 100])
    @pytest.mark.parametrize("expired", [False, True], ids=["missing", "expired"])
    async def test_one_population_per_game(self, wiki, size: int, expired: bool) -> None:
        started, release, members = wiki
        if expired:
            stale = datetime.now(tz=UTC) - CACHE_TTL - timedelta(seconds=1)
            set_cache("aba", GameCache(data={"character": []}, cached_at=stale))

        async def read_cache() -> None:
            await ensure_cache("aba")
            cached = get_cache("aba")
            assert cached is not None
            assert cached["data"]["character"] == [make_entry("New")]

        async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
            for _ in range(size):
                tasks.create_task(read_cache())
            await started.wait()
            release.set()

        await read_cache()
        assert members.call_count == 1

    async def test_other_game_can_refresh_while_aba_is_waiting(self, wiki) -> None:
        started, release, _ = wiki
        async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
            tasks.create_task(ensure_cache("aba"))
            await started.wait()
            await ensure_cache("rogue")
            assert get_cache("aba") is None
            cached = get_cache("rogue")
            assert cached is not None
            assert set(cached["data"]) == {"race", "artifact", "creature"}
            release.set()

    async def test_cancelled_caller_leaves_refresh_available(self, wiki) -> None:
        started, release, members = wiki
        async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
            first = tasks.create_task(ensure_cache("aba"))
            await started.wait()
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            loop = asyncio.get_running_loop()
            loop.call_soon(release.set)
            await ensure_cache("aba")
        assert members.call_count == 1
        assert get_cache("aba") is not None

    async def test_failed_refresh_is_shared_then_retried(self, wiki) -> None:
        started, release, members = wiki
        fetch = members.side_effect

        def fail(base: str, category: str) -> None:
            fetch(base, category)
            raise requests.Timeout("Wiki unavailable")

        members.side_effect = fail
        async with asyncio.timeout(5):
            callers = asyncio.gather(
                *(ensure_cache("aba") for _ in range(8)), return_exceptions=True,
            )
            await started.wait()
            release.set()
            errors = await callers
        assert all(isinstance(error, requests.Timeout) for error in errors)
        assert members.call_count == 1
        assert get_cache("aba") is None

        members.side_effect = fetch
        await ensure_cache("aba")
        assert members.call_count == 2
        assert get_cache("aba") is not None


class TestQuestion:
    """Tests for question."""

    @pytest.mark.parametrize(
        ("age", "refresh"),
        [
            pytest.param(None, True, id="missing"),
            pytest.param(timedelta(hours=1), False, id="fresh"),
            pytest.param(CACHE_TTL, False, id="at-expiry"),
            pytest.param(CACHE_TTL + timedelta(seconds=1), True, id="expired"),
        ],
    )
    async def test_question_refreshes_only_when_needed(
        self, age: timedelta | None, refresh: bool,
    ) -> None:
        """Serve fresh data, refresh missing or stale data and reuse the result."""
        now = datetime(2026, 2, 2, tzinfo=UTC)
        cached = make_entry("Goku", "https://img.example.com/goku.png")
        if age is not None:
            set_cache("aba", GameCache(data={"character": [cached]}, cached_at=now - age))

        new_image = "https://img.example.com/new.png"
        with (
            patch.object(roblox_util, "datetime") as clock,
            patch.object(roblox_util, "fetch_category_members", return_value=["New"]) as fetch,
            patch.object(roblox_util, "fetch_image_url", return_value=new_image) as image,
        ):
            clock.now.return_value = now
            expected = (new_image, "New") if refresh else (cached["image_url"], "Goku")
            for _ in range(2):
                url, prompt, answer = await question("aba")
                assert (url, answer) == expected
                assert prompt == "What character is this?"
            assert fetch.call_count == image.call_count == int(refresh)

    @pytest.mark.parametrize(
        ("category", "name", "prompt"),
        [
            ("race", "Fischeran", "What race is this?"),
            ("artifact", "Phoenix Down", "What artifact is this?"),
            ("creature", "Lava Snake", "What creature is this?"),
        ],
    )
    async def test_rogue_question_text_matches_category(
        self, category: str, name: str, prompt: str, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Select a known category and verify its prompt, image and answer together."""
        inject_cache(
            "rogue",
            {
                "race": [make_entry("Fischeran", "https://img.example.com/race.png")],
                "artifact": [make_entry("Phoenix Down", "https://img.example.com/artifact.png")],
                "creature": [make_entry("Lava Snake", "https://img.example.com/creature.png")],
            },
        )

        def choose(options: list) -> str | CharacterEntry:
            return category if category in options else options[0]

        monkeypatch.setattr(roblox_util.random, "choice", choose)
        assert await question("rogue") == (
            f"https://img.example.com/{category}.png", prompt, name,
        )

    async def test_invalid_game_raises(self) -> None:
        """Test that an invalid game name raises ValueError."""
        with pytest.raises(ValueError, match="Unknown game"):
            await question("minecraft")

    async def test_retries_until_image_found(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that imageless entries are re-rolled until one with an image is found."""
        bad: CharacterEntry = make_entry("Bad")
        good: CharacterEntry = make_entry("Good", "https://img.example.com/good.png")
        inject_cache("aba", {"character": [bad, good]})

        picks: list[CharacterEntry] = [bad, bad, good]

        def fake_choice(_seq: list) -> CharacterEntry:
            return picks.pop(0)

        async def fake_resolve(_wiki: str, entry: CharacterEntry) -> str | None:
            return entry["image_url"]

        monkeypatch.setattr(roblox_util.random, "choice", fake_choice)
        monkeypatch.setattr(roblox_util, "resolve_image", fake_resolve)

        image_url: str | None
        _trivia_question: str
        answer: str
        image_url, _trivia_question, answer = await question("aba")
        assert answer == "Good"
        assert image_url == "https://img.example.com/good.png"

    async def test_confirmed_no_image_entries_excluded_from_pool(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that already-confirmed-imageless entries are never picked."""
        bad: CharacterEntry = make_entry("Bad", confirmed_no_image=True)
        good: CharacterEntry = make_entry(
            "Good",
            "https://img.example.com/good.png",
        )
        inject_cache("aba", {"character": [bad, good]})

        pools_seen: list[list[str]] = []

        def fake_choice(seq: list) -> CharacterEntry:
            pools_seen.append([e["name"] for e in seq])
            return seq[0]

        async def fake_resolve(_wiki: str, entry: CharacterEntry) -> str | None:
            return entry["image_url"]

        monkeypatch.setattr(roblox_util.random, "choice", fake_choice)
        monkeypatch.setattr(roblox_util, "resolve_image", fake_resolve)

        _, _, answer = await question("aba")

        assert answer == "Good"
        assert pools_seen and all("Bad" not in pool for pool in pools_seen)

    async def test_pool_excludes_freshly_confirmed_entry_on_reroll(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that an entry confirmed imageless mid-call is excluded on reroll."""
        bad: CharacterEntry = make_entry("Bad")
        good: CharacterEntry = make_entry(
            "Good",
            "https://img.example.com/good.png",
        )
        inject_cache("aba", {"character": [bad, good]})

        pools_seen: list[list[str]] = []
        picks: list[CharacterEntry] = [bad, good]

        def fake_choice(seq: list) -> CharacterEntry:
            pools_seen.append([e["name"] for e in seq])
            return picks.pop(0)

        async def fake_resolve(_wiki: str, entry: CharacterEntry) -> str | None:
            if entry["image_url"] is None:
                entry["confirmed_no_image"] = True
            return entry["image_url"]

        monkeypatch.setattr(roblox_util.random, "choice", fake_choice)
        monkeypatch.setattr(roblox_util, "resolve_image", fake_resolve)

        await question("aba")

        assert pools_seen[0] == ["Bad", "Good"]
        assert pools_seen[1] == ["Good"]

    async def test_retries_are_bounded(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that re-rolls stop after MAX_IMAGE_ATTEMPTS when no images exist."""
        bad: CharacterEntry = make_entry("Bad")
        inject_cache("aba", {"character": [bad]})

        resolve_calls: int = 0

        async def fake_resolve(_wiki: str, _entry: CharacterEntry) -> None:
            nonlocal resolve_calls
            resolve_calls += 1
            return None

        monkeypatch.setattr(roblox_util, "resolve_image", fake_resolve)

        image_url: str | None
        _trivia_question: str
        _answer: str
        image_url, _trivia_question, _answer = await question("aba")
        assert image_url is None
        assert resolve_calls == roblox_util.MAX_IMAGE_ATTEMPTS

    async def test_none_image_url_is_allowed(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that question() succeeds even when no image is available."""
        inject_cache("aba", {"character": [make_entry("Goku")]})

        async def fake_resolve(_wiki: str, _entry: CharacterEntry) -> None:
            return None

        monkeypatch.setattr(roblox_util, "resolve_image", fake_resolve)

        image_url: str | None
        _trivia_question: str
        answer: str
        image_url, _trivia_question, answer = await question("aba")
        assert image_url is None
        assert answer == "Goku"
