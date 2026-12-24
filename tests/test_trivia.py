"""Tests for utils/money/trivia.py."""

import pytest
from utils.money.trivia import TRIVIA_LIST, VALID_ANSWERS, get_random_question


class TestValidAnswers:
    """Tests for VALID_ANSWERS."""

    def test_valid_answers_contains_abcd(self) -> None:
        """Test that VALID_ANSWERS contains the expected letters."""
        assert frozenset({"a", "b", "c", "d"}) == VALID_ANSWERS


class TestTriviaList:
    """Tests for TRIVIA_LIST."""

    def test_all_questions_have_required_keys(self) -> None:
        """Test that every trivia entry has the required keys."""
        for entry in TRIVIA_LIST:
            assert "question" in entry
            assert "choices" in entry
            assert "answer" in entry

    def test_all_answers_are_valid(self) -> None:
        """Test that every trivia answer is valid."""
        for entry in TRIVIA_LIST:
            assert entry["answer"] in VALID_ANSWERS

    def test_all_questions_have_four_choices(self) -> None:
        """Test that every trivia question has exactly four choices."""
        for entry in TRIVIA_LIST:
            assert len(entry["choices"]) == 4  # noqa: PLR2004

    def test_all_questions_are_non_empty_strings(self) -> None:
        """Test that every trivia question is a non-empty string."""
        for entry in TRIVIA_LIST:
            assert isinstance(entry["question"], str)
            assert len(entry["question"]) > 0

    def test_covers_all_answer_letters(self) -> None:
        """Test that the trivia list covers all valid answer letters."""
        answers_used: set[str] = {entry["answer"] for entry in TRIVIA_LIST}
        assert answers_used == VALID_ANSWERS


def test_selected_question_keeps_its_choices_and_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise each possible selection without relying on repeated random draws."""
    assert len({entry["question"] for entry in TRIVIA_LIST}) > 1
    for index, entry in enumerate(TRIVIA_LIST):
        expected = entry["question"], list(entry["choices"]), entry["answer"]
        monkeypatch.setattr("utils.money.trivia.random.choice", lambda pool, i=index: pool[i])
        question, choices, answer = get_random_question()
        assert isinstance(question, str)
        assert isinstance(choices, list)
        assert (question, choices, answer) == expected
