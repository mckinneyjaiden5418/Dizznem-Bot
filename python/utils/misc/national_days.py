"""Look up fixed national days and calculate U.S. holidays for the given year."""

import json
from calendar import FRIDAY, MONDAY, SATURDAY, SUNDAY, THURSDAY
from datetime import date
from pathlib import Path

from dateutil.easter import easter

NATIONAL_DAYS: dict[str, list[str]] = json.loads(
    Path(__file__).with_suffix(".json").read_text(encoding="utf-8")
)

FIXED_HOLIDAYS = {
    "01-01": "New Year's Day",
    "02-02": "Groundhog Day",
    "02-14": "Valentine's Day",
    "03-17": "St. Patrick's Day",
    "04-01": "April Fools' Day",
    "04-22": "Earth Day",
    "05-05": "Cinco de Mayo",
    "06-14": "Flag Day",
    "06-19": "Juneteenth",
    "07-04": "Independence Day",
    "10-31": "Halloween",
    "11-11": "Veterans Day",
    "12-24": "Christmas Eve",
    "12-25": "Christmas Day",
    "12-31": "New Year's Eve",
}

# Each rule matches one weekday in a seven-day window starting on the given day.
# For example, the last Monday of May always falls between May 25 and 31.
WEEKDAY_HOLIDAYS = (
    (1, MONDAY, 15, "Martin Luther King Jr. Day"),
    (2, MONDAY, 15, "Presidents' Day"),
    (5, SUNDAY, 8, "Mother's Day"),
    (5, SATURDAY, 8, "National Miniature Golf Day"),
    (5, SATURDAY, 22, "National Italian Beef Day"),
    (5, MONDAY, 25, "Memorial Day"),
    (6, FRIDAY, 1, "National Doughnut Day"),
    (6, SUNDAY, 15, "Father's Day"),
    (7, SUNDAY, 15, "National Ice Cream Day"),
    (9, MONDAY, 1, "Labor Day"),
    (10, MONDAY, 8, "Indigenous Peoples' Day"),
    (10, MONDAY, 8, "Columbus Day"),
    (11, THURSDAY, 22, "Thanksgiving Day"),
    (11, FRIDAY, 23, "Black Friday"),
    (12, FRIDAY, 15, "National Ugly Christmas Sweater Day"),
)


def observances(day: date) -> list[str]:
    """Return holidays first, followed by the day's curated national days."""
    key = day.strftime("%m-%d")
    holidays = []
    if key in FIXED_HOLIDAYS:
        holidays.append(FIXED_HOLIDAYS[key])
    if day == easter(day.year):
        holidays.append("Easter Sunday")
    holidays.extend(
        name
        for month, weekday, start, name in WEEKDAY_HOLIDAYS
        if day.month == month
        and day.weekday() == weekday
        and start <= day.day < start + 7
    )
    return holidays + NATIONAL_DAYS[key]
