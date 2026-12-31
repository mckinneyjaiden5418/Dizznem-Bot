"""Read one vetted public article through DeepSeek, never from the bot host."""

import json
import re

import requests

MAX_PAGE_CHARS = 4000
MAX_RESPONSE_BYTES = 1024 * 1024
LINK = re.compile(r"https?://[^\s<>]+", re.I)

# Only trusted publishers and article routes. Avoid shorteners, redirect endpoints,
# user-hosted sites and arbitrary DNS names. Fetch resolves names on its own network.
ARTICLE_PATHS = {
    "docs.python.org": "3/",
    "peps.python.org": "pep-",
    "developer.mozilla.org": "en-US/docs/",
    "api-docs.deepseek.com": ("guides/", "api/", "quick_start/"),
    "docs.github.com": "en/",
    "learn.microsoft.com": "en-us/",
    "docs.docker.com": ("manuals/", "engine/", "reference/", "build/"),
    "kubernetes.io": "docs/",
    "go.dev": ("doc/", "ref/"),
    "doc.rust-lang.org": ("book/", "std/", "reference/"),
    "nodejs.org": "api/",
    "www.typescriptlang.org": "docs/",
    "react.dev": ("learn/", "reference/"),
    "www.postgresql.org": "docs/",
    "www.rfc-editor.org": "rfc/rfc",
    "www.w3.org": "TR/",
    "arxiv.org": "abs/",
    "www.britannica.com": ("science/", "place/", "biography/", "topic/"),
    "science.nasa.gov": ("universe/", "solar-system/", "earth/"),
    **{
        f"{lang}.wikipedia.org": "wiki/"
        for lang in "en de fr es it pt nl pl ja zh ru sv uk ko".split()
    },
}


def public_article(url: str) -> bool:
    """Accept a narrow ASCII grammar with no authority or path ambiguity."""
    if len(url) > 512 or not url.startswith("https://"):
        return False
    host, _, path = url[8:].partition("/")
    prefixes = ARTICLE_PATHS.get(host)
    return bool(
        prefixes
        and path.startswith(prefixes)
        and re.fullmatch(r"[\w()-][\w().-]*(?:/[\w()-][\w().-]*)*/?", path, re.ASCII)
    )


def fetch_article(url: str, api_key: str) -> str | None:
    """Call the native Web Fetch endpoint once, bounding decoded bytes and context."""
    if not public_article(url):
        return None
    try:
        with requests.post(
            "https://api.deepseek.com/v1/tools/fetch",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"url": url},
            timeout=8,
            allow_redirects=False,
            stream=True,
        ) as response:
            if response.status_code != 200:
                return None
            body = bytearray()
            for chunk in response.iter_content(16384):
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    return None
                body.extend(chunk)
            page = json.loads(body)
    except (requests.RequestException, ValueError, RecursionError):
        return None
    if isinstance(page, dict) and isinstance(page.get("content"), str):
        return page["content"][:MAX_PAGE_CHARS].strip() or None
    return None
