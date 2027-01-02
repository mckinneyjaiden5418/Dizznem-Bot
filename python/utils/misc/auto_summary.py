"""Daily, text-only recaps for a single configured Discord channel pair."""

import asyncio
import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import discord
from log import logger
from utils.misc.ai import get_ai_summary

EASTERN = ZoneInfo("America/New_York")
DAY = timedelta(days=1)
MAX_MESSAGES = 300
MAX_CHARS = 30_000
MAX_ATTEMPTS = 3
DB_PATH = Path("data/auto_summary.db")


@dataclass(frozen=True)
class Config:
    source: int
    destination: int
    minimum: int


def read_config(api_key: str) -> Config | None:
    """Fail closed without interfering with manual commands."""
    source = os.getenv("AUTO_SUMMARY_SOURCE_ID", "").strip()
    destination = os.getenv("AUTO_SUMMARY_DESTINATION_ID", "").strip()
    if not source and not destination:
        return None
    minimum = os.getenv("AUTO_SUMMARY_MIN_MESSAGES", "10").strip()
    try:
        config = Config(int(source), int(destination), int(minimum))
        if (
            api_key.strip()
            and all(
                value.isascii() and value.isdecimal()
                for value in (source, destination, minimum)
            )
            and 0 < config.source < 2**63
            and 0 < config.destination < 2**63
            and config.source != config.destination
            and 1 <= config.minimum <= MAX_MESSAGES
        ):
            return config
    except ValueError:
        pass
    logger.error(
        "Automatic summaries disabled: check channel IDs, threshold and AI_API_KEY"
    )
    return None


def channels(bot, config: Config) -> tuple[discord.TextChannel, discord.TextChannel]:
    """Require the same or stricter visibility, including uncached member overrides."""
    source = bot.get_channel(config.source)
    dest = bot.get_channel(config.destination)
    if (
        not isinstance(source, discord.TextChannel)
        or not isinstance(dest, discord.TextChannel)
        or source.guild != dest.guild
        or dest.is_news()
        or (source.is_nsfw() and not dest.is_nsfw())
    ):
        raise PermissionError

    for channel in (source, dest):
        perms = channel.permissions_for(channel.guild.me)
        if not (perms.view_channel and perms.read_message_history):
            raise PermissionError
        if channel is dest and not perms.send_messages:
            raise PermissionError

    # Guild role permissions are shared. At every overwrite layer, reject
    # any change from deny to inherit/allow, or from inherit to allow.
    def access(channel):
        return {
            (target.id, right): value
            for target, override in channel.overwrites.items()
            for right in ("view_channel", "read_message_history")
            if (value := getattr(override, right)) is not None
        }

    original, audience = access(source), access(dest)
    # A live recap exposes history even to viewers who cannot scroll back.
    # Without a complete member cache, require history for all source viewers.
    everyone = source.guild.default_role
    if not original.get(
        (everyone.id, "read_message_history"), everyone.permissions.read_message_history
    ) or any(
        not allowed
        for (_, right), allowed in original.items()
        if right == "read_message_history"
    ):
        raise PermissionError
    if any(
        (allowed and not original.get(key)) for key, allowed in audience.items()
    ) or any(
        (not allowed and audience.get(key) is not False)
        for key, allowed in original.items()
    ):
        raise PermissionError
    return source, dest


async def transcript(
    source: discord.TextChannel, day: date, minimum: int
) -> tuple[str, bool]:
    """Take the newest qualifying lines, then put them in chronological order."""
    start = datetime.combine(day, time.min, EASTERN)
    # Discord's after and before are exclusive. Include the first millisecond.
    after = discord.Object(id=discord.utils.time_snowflake(start) - 1)
    lines = []
    remaining = MAX_CHARS
    count = 0
    partial = False
    async for msg in source.history(
        after=after, before=start + DAY, oldest_first=False, limit=None
    ):
        if (
            msg.author.bot
            or msg.webhook_id
            or msg.is_system()
            or not msg.content.strip()
        ):
            continue
        count += 1
        line = f"{msg.author.display_name}: {msg.content.strip()}"
        size = len(line) + bool(lines)
        if partial or count > MAX_MESSAGES or size > remaining:
            partial = True
            if count >= minimum:
                break
            continue
        lines.append(line)
        remaining -= size
    return ("\n".join(reversed(lines)) if count >= minimum else ""), partial


async def deliver(
    bot, config: Config, day: date, draft: str | None, db: sqlite3.Connection
) -> None:
    """Save before sending and reconcile uncertain deliveries on restart."""
    source, dest = channels(bot, config)
    header = f"**Daily recap · {day} ET**"
    if draft is None:
        block, partial = await transcript(source, day, config.minimum)
        if not block:
            return
        channels(bot, config)
        summary = await asyncio.to_thread(
            get_ai_summary, block, bot.ai_api_key, daily=True
        )
        notice = " (partial conversation)" if partial else ""
        draft = f"{header}{notice}\n{discord.utils.escape_mentions(summary)}"
        if len(draft) > 2000:
            draft = draft[:1997] + "..."
        with db:
            db.execute(
                "UPDATE progress SET draft=? WHERE source=? AND destination=?",
                (draft, config.source, config.destination),
            )
    else:
        midnight = datetime.combine(day + DAY, time.min, EASTERN)
        async for msg in dest.history(
            after=midnight - timedelta(seconds=1), limit=None
        ):
            if msg.author.id == bot.user.id and msg.content == draft:
                return

    _, dest = channels(bot, config)
    await dest.send(
        draft,
        allowed_mentions=discord.AllowedMentions.none(),
        suppress_embeds=True,
        nonce=f"{config.source:x}-{day:%Y%m%d}",
    )


async def run_once(bot, config: Config, today: date) -> None:
    """Process at most one completed Eastern day per tick, oldest first."""
    pair = (config.source, config.destination)
    DB_PATH.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(DB_PATH, timeout=0)) as db:
        with db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS progress (
                    source INTEGER, destination INTEGER, day TEXT NOT NULL,
                    failures INTEGER DEFAULT 0, draft TEXT,
                    PRIMARY KEY(source, destination))"""
            )
            db.execute(
                "INSERT OR IGNORE INTO progress(source,destination,day) VALUES(?,?,?)",
                (*pair, (today - DAY).isoformat()),
            )
        saved, failures, draft = db.execute(
            "SELECT day, failures, draft FROM progress WHERE source=? AND destination=?",
            pair,
        ).fetchone()
        day = date.fromisoformat(saved)
        if day >= today:
            return
        try:
            await deliver(bot, config, day, draft, db)
        except sqlite3.Error:
            raise
        except Exception as exc:
            failures += 1
            logger.warning(
                "Daily recap %s attempt %d failed (%s)",
                day,
                failures,
                type(exc).__name__,
            )
            if failures < MAX_ATTEMPTS:
                with db:
                    db.execute(
                        "UPDATE progress SET failures=? WHERE source=? AND destination=?",
                        (failures, *pair),
                    )
                return
            logger.error("Daily recap %s exhausted retries, advancing", day)

        with db:
            db.execute(
                "UPDATE progress SET day=?, failures=0, draft=NULL WHERE source=? AND destination=?",
                ((day + DAY).isoformat(), *pair),
            )
