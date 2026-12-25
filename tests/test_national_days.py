"""Calendar coverage and Discord output for the nationalday command."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
from bot.cogs.misc.misc import Misc
from utils.misc.national_days import NATIONAL_DAYS, observances


def test_calendar_covers_every_date() -> None:
    """Every date, including leap day, has national days without holiday fallbacks."""
    leap_year = [date(2028, 1, 1) + timedelta(days=i) for i in range(366)]
    assert set(NATIONAL_DAYS) == {day.strftime("%m-%d") for day in leap_year}
    for day in leap_year:
        names = NATIONAL_DAYS[day.strftime("%m-%d")]
        assert names and all(name.startswith("National ") for name in names), day
        result = observances(day)
        assert result[-len(names) :] == names
        assert len(result) == len(set(result)), day
        assert sum(len(name) + 3 for name in result) <= 4096


@pytest.mark.parametrize(
    ("holiday", "first", "second"),
    [
        ("Thanksgiving Day", date(2024, 11, 28), date(2025, 11, 27)),
        ("Black Friday", date(2024, 11, 29), date(2025, 11, 28)),
        ("Memorial Day", date(2025, 5, 26), date(2026, 5, 25)),
        ("National Miniature Golf Day", date(2026, 5, 9), date(2027, 5, 8)),
        ("National Italian Beef Day", date(2026, 5, 23), date(2027, 5, 22)),
        ("Easter Sunday", date(2026, 4, 5), date(2027, 3, 28)),
        ("National Doughnut Day", date(2026, 6, 5), date(2027, 6, 4)),
    ],
)
def test_movable_days_follow_the_year(holiday: str, first: date, second: date) -> None:
    """A moving holiday must disappear from its previous calendar date."""
    assert holiday in observances(first)
    assert holiday in observances(second)
    assert holiday not in observances(first.replace(year=second.year))


def test_overlapping_holidays() -> None:
    """Easter can coincide with April Fools' Day."""
    assert {"April Fools' Day", "Easter Sunday"} <= set(observances(date(2029, 4, 1)))


@pytest.mark.parametrize(
    ("instant", "expected_date", "holiday", "national_day"),
    [
        (
            datetime(2026, 12, 25, 4, 59, tzinfo=UTC),
            "December 24",
            "Christmas Eve",
            "National Eggnog Day",
        ),
        (
            datetime(2026, 12, 25, 5, tzinfo=UTC),
            "December 25",
            "Christmas Day",
            "National Pumpkin Pie Day",
        ),
        (
            datetime(2026, 7, 4, 4, tzinfo=UTC),
            "July 4",
            "Independence Day",
            "National Caesar Salad Day",
        ),
    ],
)
async def test_command_uses_eastern_date(
    instant: datetime, expected_date: str, holiday: str, national_day: str
) -> None:
    """The date changes at Eastern midnight in both standard and daylight time."""
    ctx = Mock(send=AsyncMock())
    with patch("bot.cogs.misc.misc.datetime") as clock:
        clock.now.side_effect = instant.astimezone
        await Misc.nationalday.callback(Mock(), ctx)

    ctx.send.assert_awaited_once()
    embed = ctx.send.await_args.kwargs["embed"]
    assert expected_date in embed.title
    assert embed.description.splitlines()[0] == f"• {holiday}"
    assert national_day in embed.description
