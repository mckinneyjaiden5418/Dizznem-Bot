# Dizznem Bot

![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![Version](https://img.shields.io/badge/version-2.3.1-blue)

> Last updated: v2.3.1

A Discord bot for the Dizznem community built with discord.py. Features an economy system, stock market, YouTube playback, trivia, leaderboards, and more.

---

## Features

- **Economy** — Balance, daily/weekly rewards, gambling, transfers, net worth
- **Stock Market** — Buy and sell stocks tied to real-world tickers via Yahoo Finance
- **Store** — Spend your money on fun server actions and prestige
- **Trivia** — General trivia, ABA trivia, and Rogue Lineage trivia for money
- **YouTube** — Play YouTube audio in voice channels with a queue system
- **Leaderboards** — Rankings by balance, net worth, prestige, and level
- **Profile & Levels** — Track messages, level up, and view your server rank
- **Inspiration** — Daily inspirational quotes sent automatically at 8 PM EST
- **National days** — `$nationalday` and `/nationalday` show today's observances and major U.S. holidays in Eastern Time.
  The [local calendar](python/utils/misc/national_days.json) includes a curated selection from
  [Every Day Is a Holiday](https://github.com/james-see/everydayisaholiday/blob/205b8dcf0a8004b6cc450ae27d135e155613850c/docs/holidays.json)
  ([CC0](https://creativecommons.org/publicdomain/zero/1.0/)) and covers all 366 dates.
  Holidays appear on their actual dates, even when offices observe them on a different day.
- **AI Chat** — Talk to Dizznem Bot AI powered by DeepSeek
- **And more** — Additional commands and features available in the bot

---

## Setup

### Requirements

- Python 3.12+
- FFmpeg *(optional — required only for YouTube audio playback)*
- libopus *(optional — required only for YouTube audio playback)*

### Recommended: Dev Container

This project includes a devcontainer for a consistent development environment. If you're using VS Code with Docker installed:

1. Clone the repo and open it in VS Code
2. When prompted, click **Reopen in Container** (or open the Command Palette and run `Dev Containers: Reopen in Container`)
3. The container will build automatically and install all Python dependencies via `postCreateCommand`
4. Copy `.env.example` to `.env` inside the `python/` directory and fill in your values

> FFmpeg and libopus are **not** installed by the devcontainer. If you need the YouTube cog, install them manually — see the system dependencies step below.

### Manual Setup

#### 1. Clone the repo

```bash
git clone https://github.com/mckinneyjaiden5418/Dizznem-Discord-Bot.git
cd Dizznem-Discord-Bot
```

#### 2. Install system dependencies *(YouTube cog only)*

```bash
sudo apt-get update && sudo apt-get install ffmpeg libopus0 libopus-dev -y
```

If FFmpeg is unavailable via apt, use the static build:

```bash
wget https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-armhf-static.tar.xz
tar xf ffmpeg-release-armhf-static.tar.xz
sudo mv ffmpeg-*-armhf-static/ffmpeg /usr/local/bin/ffmpeg
rm -rf ffmpeg-*
```

> Use `arm64` instead of `armhf` for 64-bit Raspberry Pi OS, or `amd64` for x86.

#### 3. Install Python dependencies

```bash
pip install -r python/requirements.txt --break-system-packages
```

#### 4. Configure environment variables

Create a `.env` file inside the `python/` directory:

```bash
cd python
nano .env
```

Fill in the following:

```dotenv
DISCORD_BOT_TOKEN=        # Your Discord bot token
DISCORD_BOT_TAG=          # The trigger word for AI chat (e.g. dizznem)
TEST_CHANNEL_ID=          # Channel ID the bot sends a hello message to on startup
INSPIRATION_CHANNEL_ID=   # Channel ID for daily inspiration messages
QOTD_CHANNEL_ID=          # Channel ID for question of the day
ADMIN_ID=                 # Your Discord user ID for admin commands
AI_API_KEY=               # DeepSeek API key for AI chat feature
```

#### 5. Run the bot

```bash
python3 main.py
```

---

## Commands

### User Commands

| Command | Description |
|---|---|
| `$help` | List all commands |
| `$balance` | View your balance |
| `$networth` | View your net worth including stocks |
| `$daily` | Claim your daily reward |
| `$weekly` | Claim your weekly reward |
| `$gamble <amount>` | Gamble your money |
| `$give <user> <amount>` | Transfer money to another user |
| `$store` | Open the store |
| `$trivia` | Answer a trivia question for money |
| `$aba` | Anime Battle Arena trivia |
| `$roguelineage` | Rogue Lineage trivia |
| `$stockmarket` | View all stocks and their prices |
| `$buystock <stock>` | Buy shares of a stock |
| `$sellstock <stock>` | Sell shares of a stock |
| `$stocks` | View your stock portfolio |
| `$play <query>` | Play a YouTube video in VC |
| `$skip` | Skip the current song |
| `$pause` | Pause playback |
| `$resume` | Resume playback |
| `$stop` | Stop playback and disconnect |
| `$queue` | View the song queue |
| `$nowplaying` | Show the current song |
| `$leaderboard` | View server leaderboards |
| `$level` | View your level stats |
| `$profile` | View your full profile |
| `$sus` | See how sus someone is |
| `$inspiration` | Get an inspirational quote |
| `$count` | Increment the server count |
| `$tictactoe <user>` | Challenge someone to Tic-Tac-Toe |
| `$krillion` | Start or resume private daily trivia and see the server's top 10 |
| `$steal <user>` | Attempt to steal money from another user |

### Admin Commands

| `$setmoney <user> <amount>` | Set a user's balance to amount |
| `$addmoney <user> <amount>` | Add amount to user's balance |
| `$retirestock <stock>` | Force-liquidate a stock |
| `$resetcooldown <cooldown>` | Reset a given cooldown |
| `$resetkrillion` | Start a new Krillion challenge on all servers |

---

## Environment Notes

- `DISCORD_BOT_TAG` is the word that triggers the AI chat (e.g. if set to `dizznem`, saying `dizznem what's up` in chat will get a response)
- Stock prices update automatically when the US market opens each day via Yahoo Finance
- The AI feature uses the [DeepSeek API](https://platform.deepseek.com)
- Explicitly @mention the bot to send images or include the message you're replying to. DeepSeek receives up to 2,000 characters from one same-channel reply and up to two JPEG, PNG, GIF or WebP attachments (4 MiB each, current message first). Images use low detail. You can omit the question for a description.
- Trigger words alone and summaries stay text-only. Links are never fetched. The channel history retains the prompt and answer, without the original images or quoted message.

### Automatic summaries

Leave both channel IDs blank to disable daily recaps. To enable them for Dizznem's server,
set `AI_API_KEY` and these values in `python/.env`, then restart the bot.

```dotenv
AUTO_SUMMARY_SOURCE_ID=1230354687463784470
AUTO_SUMMARY_DESTINATION_ID=1586308134689837186
AUTO_SUMMARY_MIN_MESSAGES=10
```

Use two different text channels in the same server. Give the bot View Channel and
Read Message History in both, plus Send Messages in the destination. Start with
matching visibility and history overrides. Recaps require source history access for the default
role and no source history denies. Keep protected channels out of recaps. The bot rejects broader overrides,
announcement destinations and recaps from age-restricted channels into unrestricted ones.

Every 15 minutes the bot checks for a completed America/New_York calendar day,
starting with yesterday on first use. Days below the minimum (1–300) cost nothing.
Only nonblank human message text and display names go to DeepSeek, excluding
webhooks, embeds and attachments. The newest 300 messages or 30,000 characters
fit in one request. Recaps flag partial coverage and use at most 400 output tokens.

Keep `data/auto_summary.db` across restarts. It tracks the next day per channel
pair and temporarily stores the generated post for delivery retries. After downtime
the bot catches up one day per check. After three failed attempts for a day it
logs the failure and moves on. Run one scheduler per pair.

---

## License

This project is licensed under the [MIT License](LICENSE.md).

---

## Made by Karma SB
