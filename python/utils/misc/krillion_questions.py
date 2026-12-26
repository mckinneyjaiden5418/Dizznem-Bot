"""Daily prompts. Each JSON row has a prompt and five answer lists, common to rare."""

import json
from datetime import date
from pathlib import Path

# The stored order is the schedule. Keep each topic in its own lane so the
# same prompt is always exactly one full cycle away, even across New Year.
BANK = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
CYCLE_DAYS = 200
EXAMPLES = {
    prompt: {
        answer.casefold(): tier
        for tier, answers in enumerate(groups, 1)
        for answer in answers
    }
    for topic in BANK.values()
    for prompt, *groups in topic
}


def prompts(day: date) -> list[str]:
    """Return one prompt per topic without reshuffling at cycle boundaries."""
    index = day.toordinal() % CYCLE_DAYS
    return [topic[index][0] for topic in BANK.values()]
