"""Tests for utils/numbers.py."""

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st
from utils.numbers import convert_money_str, format_duration, format_number


class TestFormatNumber:
    """Tests for format_number function."""

    @pytest.mark.parametrize(
        ("number", "display"),
        [
            (1_000, "1,000"),
            (1_000.50, "1,000.50"),
            (0, "0"),
            (-0.0, "0"),
            (-0.0049, "0"),
            (-0.0051, "-0.01"),
            (1_000_000, "1,000,000"),
            (0.99, "0.99"),
            (-500, "-500"),
        ],
    )
    def test_money_display(self, number: float, display: str) -> None:
        assert format_number(number) == display


class TestConvertMoneyStr:
    """Tests for convert_money_str function."""

    @pytest.mark.parametrize(
        ("amount", "expected"),
        [
            ("1000", 1000),
            ("9.99", 9.99),
            ("$500", 500),
            ("1,000,000", 1_000_000),
            ("$1,500.75", 1500.75),
            ("  100  ", 100),
            (500, 500),
            (3.14, 3.14),
        ],
    )
    def test_accepted_amounts(self, amount: str | int | float, expected: float) -> None:
        assert convert_money_str(amount) == expected

    @pytest.mark.parametrize(
        "amount",
        [
            "NaN", " $nAn ", "inf", "-Infinity", "1e999", math.nan, math.inf, -math.inf,
            pytest.param(10**400, id="overflowing-integer"),
        ],
    )
    def test_rejects_non_finite_amounts(self, amount: str | int | float) -> None:
        """Reject non-finite input and numeric overflow."""
        with pytest.raises(ValueError):
            convert_money_str(amount)

    @given(cents=st.integers(-1_000_000_000, 1_000_000_000))
    def test_currency_round_trip(self, cents: int) -> None:
        """Formatting and parsing signed cent amounts preserves their value."""
        amount = cents / 100
        assert convert_money_str(f"${format_number(amount)}") == amount

    @pytest.mark.parametrize("text", ["abc", ""])
    def test_invalid_string_raises(self, text: str) -> None:
        with pytest.raises(ValueError):
            convert_money_str(text)


@pytest.mark.parametrize(
    ("seconds", "display"),
    [
        (0, "0 seconds"),
        (1, "1 second"),
        (45, "45 seconds"),
        (60, "1 minute"),
        (90, "1 minute, 30 seconds"),
        (3_600, "1 hour"),
        (3_661, "1 hour, 1 minute, 1 second"),
        (86_400, "1 day"),
        (604_800, "7 days"),
    ],
)
def test_duration_display(seconds: int, display: str) -> None:
    assert format_duration(seconds) == display
