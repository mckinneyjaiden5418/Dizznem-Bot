"""Tests for Tic-Tac-Toe game helpers."""

import pytest
from utils.misc.tictactoe import get_winner, is_draw


@pytest.mark.parametrize(
    ("board", "winner"),
    [
        (["X", "X", "X", None, None, None, None, None, None], "X"),
        ([None, None, None, "O", "O", "O", None, None, None], "O"),
        (["X", None, None, "X", None, None, "X", None, None], "X"),
        (["O", None, None, None, "O", None, None, None, "O"], "O"),
    ],
)
def test_get_winner_returns_completed_line(
    board: list[str | None],
    winner: str,
) -> None:
    """Rows, columns, and diagonals produce a winner."""
    assert get_winner(board) == winner


def test_get_winner_returns_none_without_completed_line() -> None:
    """An unfinished board has no winner."""
    assert get_winner(["X", "O", None, None, None, None, None, None, None]) is None


def test_is_draw_requires_full_board_without_winner() -> None:
    """A full non-winning board is a draw."""
    board: list[str | None] = ["X", "O", "X", "X", "O", "O", "O", "X", "X"]
    assert is_draw(board) is True


def test_is_draw_rejects_winning_board() -> None:
    """A full board with a winner is not a draw."""
    board: list[str | None] = ["X", "X", "X", "O", "O", "X", "O", "X", "O"]
    assert is_draw(board) is False


def test_outcome_is_invariant_under_rotation_and_reflection() -> None:
    """Visit each reachable board once, stopping at the first win or draw."""
    pending: list[tuple[list[str | None], str]] = [([None] * 9, "X")]
    seen: set[tuple[str | None, ...]] = set()
    while pending:
        board, turn = pending.pop()
        key = tuple(board)
        if key in seen:
            continue
        seen.add(key)

        winner = get_winner(board)
        if winner is not None:
            assert winner == ("O" if turn == "X" else "X")
        draw = None not in board and winner is None
        assert is_draw(board) is draw
        rotated = [board[i] for i in (6, 3, 0, 7, 4, 1, 8, 5, 2)]
        reflected = [board[i] for i in (2, 1, 0, 5, 4, 3, 8, 7, 6)]
        for transformed in (rotated, reflected):
            assert get_winner(transformed) == winner
            assert is_draw(transformed) is draw

        if winner is not None or draw:
            continue
        for index, cell in enumerate(board):
            if cell is None:
                move = board.copy()
                move[index] = turn
                pending.append((move, "O" if turn == "X" else "X"))

    # A false win can prune legal continuations even when all symmetries agree.
    assert len(seen) == 5_478
