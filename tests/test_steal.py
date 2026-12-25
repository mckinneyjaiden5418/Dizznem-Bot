"""Tests for utils/money/steal.py."""

import math
from unittest.mock import patch

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from utils.money.steal import (
    FAIL_PENALTY_PERCENT,
    STEAL_PERCENT_RANGE,
    SUCCESS_CHANCE,
    resolve_steal,
)


class TestResolveSteal:
    """Tests for resolve_steal."""

    def test_success_takes_percent_of_target_money(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that a successful steal takes a percentage of the target's money."""
        monkeypatch.setattr("utils.money.steal.random.random", lambda: 0.0)
        monkeypatch.setattr("utils.money.steal.random.uniform", lambda *_a: 0.20)

        success: bool
        amount: float
        success, amount = resolve_steal(stealer_money=1000.0, target_money=10_000.0)

        assert success is True
        assert amount == pytest.approx(2000.0)

    def test_failure_costs_percent_of_stealer_money(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that a failed steal costs the stealer a fixed percentage of their money."""
        monkeypatch.setattr("utils.money.steal.random.random", lambda: 0.99)

        success: bool
        amount: float
        success, amount = resolve_steal(stealer_money=1000.0, target_money=10_000.0)

        assert success is False
        assert amount == pytest.approx(1000.0 * FAIL_PENALTY_PERCENT)

    @given(
        target=st.floats(10_000, 10_000_000),
        rate=st.floats(*STEAL_PERCENT_RANGE),
    )
    @example(target=10_000.04, rate=STEAL_PERCENT_RANGE[0])
    @example(target=10_000.03, rate=STEAL_PERCENT_RANGE[1])
    @example(target=333.333, rate=0.123456)
    def test_success_amount_within_configured_range(self, target: float, rate: float) -> None:
        """A successful steal stays within rounded bounds and pays the chosen rate."""
        with patch("utils.money.steal.random") as rng:
            rng.random.return_value = math.nextafter(SUCCESS_CHANCE, 0)
            rng.uniform.return_value = rate
            success, amount = resolve_steal(stealer_money=1_000, target_money=target)

        assert success is True
        low, high = STEAL_PERCENT_RANGE
        rng.uniform.assert_called_once_with(low, high)
        assert round(target * low, 2) <= amount <= round(target * high, 2)
        assert amount == round(amount, 2)
        # Half a cent plus floating-point error at the largest generated balance.
        assert amount == pytest.approx(target * rate, abs=0.005000001)
