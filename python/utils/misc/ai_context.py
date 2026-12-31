"""Build one-turn context for explicit Discord mentions only."""

import asyncio
import base64
import json
import re

import aiohttp
from discord import Attachment, HTTPException, Message, MessageType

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


async def mention_content(message: Message, prompt: str) -> str | list[dict]:
    """Prioritize current attachments and cap download attempts across both messages."""
    reply = await _reply(message)
    parts = []
    remaining = MAX_IMAGES
    for source, label in ((message, "Request"), (reply, "Quoted reply")):
        if source is None:
            continue
        if source is reply and source.content.strip():
            # Don't forward another user's signed links or URL credentials.
            text = re.sub(r"https?://\S+", "[link]", source.content, flags=re.I)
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
    if not parts:
        return prompt
    request = prompt or "Describe the supplied context."
    parts.append({"type": "text", "text": f"User request: {request}"})
    return parts
