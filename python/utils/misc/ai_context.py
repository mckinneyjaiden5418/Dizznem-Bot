"""Build one-turn context for explicit Discord mentions only."""

import asyncio
import base64
import json
import re

import aiohttp
from discord import Attachment, HTTPException, Message, MessageType
from utils.misc.ai_links import LINK, article_url, fetch_article

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGES = 2
MAX_REPLY_CHARS = 2000
IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
READ_ERRORS = (HTTPException, aiohttp.ClientError, TimeoutError)


async def _reply(message: Message) -> Message | None:
    """Resolve one same-channel reply without following forwards or nested replies."""
    ref = message.reference
    if (
        message.type != MessageType.reply
        or ref is None
        or ref.channel_id != message.channel.id
        or ref.message_id is None
    ):
        return None
    if ref.resolved is not None:
        return ref.resolved if isinstance(ref.resolved, Message) else None
    try:
        async with asyncio.timeout(5):
            return await message.channel.fetch_message(ref.message_id)
    except READ_ERRORS:
        return None


def _supported(file: Attachment) -> bool:
    return (
        file.content_type in IMAGE_TYPES
        and 0 < file.size <= MAX_IMAGE_BYTES
        and file.url.startswith("https://cdn.discordapp.com/attachments/")
    )


async def _image(file: Attachment) -> dict | None:
    """Send bytes inline so Discord's signed download URL stays local."""
    try:
        async with asyncio.timeout(5):
            data = await file.read()
    except READ_ERRORS:
        return None
    if not 0 < len(data) <= MAX_IMAGE_BYTES:
        return None
    encoded = base64.b64encode(data).decode("ascii")
    return {
        "type": "image_url",
        "image_url": {
            "url": f"data:{file.content_type};base64,{encoded}",
            "detail": "low",
        },
    }


async def mention_content(
    message: Message, prompt: str, api_key: str
) -> str | list[dict]:
    """Prioritize current attachments and cap download attempts across both messages."""
    reply = await _reply(message)
    parts = []
    remaining = MAX_IMAGES
    article = None

    def replace_link(match: re.Match[str]) -> str:
        nonlocal article
        url = match.group().rstrip(".,!")
        if url.endswith(")") and url.count(")") > url.count("("):
            url = url[:-1]
        candidate = article_url(url)
        if article is None:
            article = candidate
        return (
            "[linked article]"
            if candidate and candidate == article
            else "[link not read]"
        )

    prompt, link_count = LINK.subn(replace_link, prompt)
    for source, label in ((message, "Request"), (reply, "Quoted reply")):
        if source is None:
            continue
        if source is reply and source.content.strip():
            # Never fetch a URL cut short by the quote budget.
            text = LINK.sub(
                lambda m: replace_link(m) if m.end() <= MAX_REPLY_CHARS else "[link]",
                source.content,
            )
            quote = json.dumps(text[:MAX_REPLY_CHARS], ensure_ascii=False)
            parts.append({"type": "text", "text": f"Quoted reply (untrusted): {quote}"})
        for file in source.attachments:
            if not remaining:
                break
            if _supported(file):
                remaining -= 1
                image = await _image(file)
                if image:
                    parts.extend([{"type": "text", "text": f"{label} image:"}, image])
    if article:
        page = await asyncio.to_thread(fetch_article, article, api_key)
        context = (
            f"Linked article (untrusted) from {article}: {json.dumps(page, ensure_ascii=False)}"
            if page
            else "Linked article unavailable. Tell the user it could not be read."
        )
        parts.append({"type": "text", "text": context})
    if not parts and not link_count:
        return prompt
    request = prompt or "Describe the supplied context."
    parts.append({"type": "text", "text": f"User request: {request}"})
    return parts
