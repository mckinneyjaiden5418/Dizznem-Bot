# Dizznem Bot

Dizznem Bot is a discord.py community bot with an economy, stocks, games, voice playback
and AI chat. See [README.md](README.md) for features and [CONTRIBUTING.md](CONTRIBUTING.md)
for contributor guidance.

Prefer the simplest complete solution. Reuse existing patterns and helpers before
introducing new abstractions or dependencies. Never sacrifice correctness, security,
reliability, or meaningful test coverage for brevity.

## Where changes belong

- `python/main.py` validates configuration, initializes SQLite and handles shutdown.
  `DizznemBot` in `python/bot/bot.py` loads cogs, syncs slash commands, starts autosave
  and handles events and errors.
- Keep Discord commands in `python/bot/cogs/` under `money/` or `misc/`. Put reusable logic
  and views in `python/utils/`. Match nearby type hints and docstrings.
- Copy `python/bot/cogs/_template.py` for new cogs. Discovery skips filenames starting
  with `_`. Keep async `setup(bot)` and use `@commands.hybrid_command` for both `$` and
  slash commands.

## Data, async work and security

- Use `User.create_if_not_exists(user_id, username)` and change balances through
  `user.money`. Direct SQL balance updates bypass dirty tracking in `python/user.py`
  and can be overwritten by autosave. Bind SQL parameters. Display money with `format_number()`.
- Validate inputs before changing state. Preserve admin, interaction ownership and cooldown checks.
- Offload blocking calls (requests, yfinance, yt-dlp) with `await asyncio.to_thread(...)`.
  From worker callbacks, use `asyncio.run_coroutine_threadsafe(coro, bot.loop)`.
  Follow `python/utils/money/roblox.py` for TTL caches and test helpers.
- Never use production data or credentials for development or tests. Keep databases and
  `.env` out of Git. Never hardcode or log secrets. Report vulnerabilities privately
  per [SECURITY.md](SECURITY.md).

## Setup and checks

Use the dev container or an activated Python 3.12+ virtual environment. CI uses 3.12.
From the repository root, install dependencies once and run the
[CI checks](.github/workflows/tests.yml) before opening a PR. The local pytest
command also reports up to ten of the slowest test phases.

```sh
python -m pip install -r requirements.txt
ruff check .
pytest -v --durations=10
```

Ruff checks import order (`ruff.toml`). Pytest runs async tests automatically (`pytest.ini`).
In `tests/`, mock external calls and isolate database paths and `user.USER_CACHE` with
`tmp_path` and `monkeypatch` as in `tests/test_user.py`.

For manual Discord checks, copy the root `.env.example` to `python/.env` and configure
a test bot and server. Run `python python/main.py` from the root so SQLite paths resolve
under `data/`. YouTube playback needs FFmpeg and libopus.

## Change workflow

1. Branch from `main` with a descriptive name such as `fix/gamble-cooldown`. Keep each PR focused.
2. Use [$test-quality](.agents/skills/test-quality/SKILL.md) for behavior changes,
   bug fixes, performance work and test cleanup or review. Report test and
   evaluation timings with the results.
3. Use [$pr-maintenance](.agents/skills/pr-maintenance/SKILL.md) for PR preparation,
   CI checks and conflict resolution. Update `.env.example` for new variables and
   `CHANGELOG.md` when applicable. Follow the [PR template](.github/pull_request_template.md).
4. For nontrivial changes and before opening any PR, ask the independent
   [reviewer](.codex/agents/reviewer.toml) to inspect the final diff against the
   target branch. Address findings, rerun affected checks and request another
   review after substantive fixes. If the reviewer is unavailable, report the gap
   and pause PR creation.
5. Push, open a PR or merge only when explicitly authorized.
