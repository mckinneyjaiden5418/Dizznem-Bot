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
    "www.ign.com": ("articles/", "wikis/"),
    "www.gamespot.com": ("articles/", "reviews/"),
    "www.eurogamer.net": "articles/",
    "www.polygon.com": ("gaming/", "guides/", "news/"),
    "www.pcgamer.com": ("games/", "hardware/"),
    "www.nintendolife.com": ("news/", "guides/", "reviews/"),
    "www.minecraft.net": "en-us/article/",
    "www.fortnite.com": "news/",
    "www.leagueoflegends.com": "en-us/news/",
    "www.ea.com": ("games/", "news/"),
    "www.playstation.com": "en-us/games/",
    "www.nintendo.com": "us/store/products/",
    "store.epicgames.com": "en-US/p/",
    "www.gog.com": "en/game/",
    "www.xbox.com": "en-US/games/",
    "www.metacritic.com": ("game/", "movie/", "tv/"),
    "www.rottentomatoes.com": ("m/", "tv/"),
    "www.bbc.com": ("news/articles/", "sport/articles/"),
    "www.theverge.com": ("news/", "tech/", "games/"),
    "www.wired.com": "story/",
    "www.theguardian.com": ("world/", "technology/", "games/", "sport/"),
    "www.reuters.com": ("world/", "technology/", "sports/"),
    "www.espn.com": ("nba/story/", "nfl/story/", "soccer/story/"),
    "support.discord.com": "hc/en-us/articles/",
    "create.roblox.com": "docs/",
    "docs.unity3d.com": ("Manual/", "ScriptReference/"),
    "dev.epicgames.com": "documentation/",
    "developer.valvesoftware.com": "wiki/",
    "minecraft.wiki": "w/",
    "oldschool.runescape.wiki": "w/",
    "runescape.wiki": "w/",
    "wiki.warframe.com": "w/",
    "bulbapedia.bulbagarden.net": "wiki/",
    "wiki.teamfortress.com": "wiki/",
    "wiki.guildwars2.com": "wiki/",
    "www.poewiki.net": "wiki/",
    **{
        f"{game}.wiki.gg": "wiki/"
        for game in (
            "terraria calamitymod ark satisfactory dontstarve hades hollowknight "
            "riskofrain2 deadcells valheim palworld noita rainworld balatro"
        ).split()
    },
    **{
        f"{game}.fandom.com": "wiki/"
        for game in (
            "roblox blox-fruits adoptme jailbreak-roblox doors-game fortnite "
            "leagueoflegends valorant overwatch apexlegends callofduty gta fallout "
            "elderscrolls darksouls eldenring genshin-impact honkai-star-rail "
            "zelda pokemon minecraft warframe clashofclans clashroyale brawlstars "
            "starwars marvel harrypotter onepiece naruto dragonball"
        ).split()
    },
}

# Match the entire authority and route. Build canonical links from IDs only,
# discarding display slugs and share metadata before the request or model sees it.
VIDEO = r"([A-Za-z0-9_-]{11})"
NUMBER = r"([1-9][0-9]{0,19})"
SLUG = r"(?:/[\w-]+)?/?"
ID_ROUTES = (
    (
        rf"(?:www\.|m\.|music\.)?youtube\.com/watch\?v={VIDEO}",
        "www.youtube.com/watch?v={}",
    ),
    (
        rf"(?:(?:www\.|m\.)?youtube\.com/(?:shorts|live|embed)|youtu\.be)/{VIDEO}/?",
        "www.youtube.com/watch?v={}",
    ),
    (
        rf"(?:(?:www\.|old\.|new\.|m\.)?reddit\.com/(?:r/\w+/)?comments/|redd\.it/)([a-z0-9]{{3,12}}){SLUG}",
        "www.reddit.com/comments/{}/",
    ),
    (
        r"(?:www\.|old\.)?reddit\.com/r/(\w+)/comments/([a-z0-9]{3,12})/[\w-]+/([a-z0-9]{3,12})/?",
        "www.reddit.com/r/{}/comments/{}/_/{}/",
    ),
    (
        rf"(?:www\.|m\.)?roblox\.com/(games|catalog|bundles|communities)/{NUMBER}{SLUG}",
        "www.roblox.com/{}/{}",
    ),
    (
        rf"(?:www\.)?roblox\.com/users/{NUMBER}/profile/?",
        "www.roblox.com/users/{}/profile",
    ),
    (
        rf"store\.steampowered\.com/(app|bundle|sub)/{NUMBER}{SLUG}",
        "store.steampowered.com/{}/{}/",
    ),
    (
        rf"steamcommunity\.com/(sharedfiles|workshop)/filedetails/\?id={NUMBER}",
        "steamcommunity.com/{}/filedetails/?id={}",
    ),
    (
        rf"(?:www\.)?(?:x|twitter)\.com/(\w{{1,15}})/status/{NUMBER}/?",
        "x.com/{}/status/{}",
    ),
    (r"(?:www\.)?instagram\.com/(p|reel)/([\w-]{5,20})/?", "www.instagram.com/{}/{}/"),
    (
        rf"steamcommunity\.com/app/{NUMBER}/discussions/([0-9]+)/{NUMBER}/?",
        "steamcommunity.com/app/{}/discussions/{}/{}/",
    ),
    (rf"www\.tiktok\.com/@([\w.-]+)/video/{NUMBER}/?", "www.tiktok.com/@{}/video/{}"),
    (rf"www\.twitch\.tv/videos/{NUMBER}/?", "www.twitch.tv/videos/{}"),
    (
        r"open\.spotify\.com/(track|album|artist|episode|show)/([a-zA-Z0-9]{22})",
        "open.spotify.com/{}/{}",
    ),
    (r"www\.imdb\.com/title/tt([0-9]{7,10})/?", "www.imdb.com/title/tt{}/"),
    (rf"stackoverflow\.com/questions/{NUMBER}{SLUG}", "stackoverflow.com/questions/{}"),
    (
        rf"github\.com/([\w-]+)/([\w-][\w.-]*)/(issues|pull|discussions)/{NUMBER}/?",
        "github.com/{}/{}/{}/{}",
    ),
)
SHARE = re.compile(
    r"(?:si|s|t|feature|utm_[a-z_]+|ref|context|fbclid|igsh|snr)=[\w-]+", re.ASCII
)


def article_url(url: str) -> str | None:
    """Return the only URL that may be sent to Fetch, or reject the link."""
    if len(url) > 512 or not url.startswith("https://") or not url.isascii():
        return None
    target = url[8:]
    host, _, path = target.partition("/")
    prefixes = ARTICLE_PATHS.get(host)
    if (
        prefixes
        and path.startswith(prefixes)
        and re.fullmatch(r"[\w()-][\w().-]*(?:/[\w()-][\w().-]*)*/?", path, re.ASCII)
    ):
        return url

    # These wikis publish single-segment article names at the site root.
    if host in {
        "stardewvalleywiki.com",
        "wiki.factorio.com",
        "www.mariowiki.com",
        "www.ssbwiki.com",
        "www.halopedia.org",
        "www.destinypedia.com",
    } and re.fullmatch(r"[A-Z][\w()-]*", path, re.ASCII):
        return url

    route, _, query = target.partition("?")
    params = query.split("&") if query else []
    if params and params[0].startswith(("v=", "id=")):
        route += "?" + params.pop(0)
    if any(not SHARE.fullmatch(param) for param in params):
        return None
    for pattern, canonical in ID_ROUTES:
        if match := re.fullmatch(pattern, route, re.ASCII):
            result = "https://" + canonical.format(*match.groups())
            return result if len(result) <= 512 else None
    return None


def fetch_article(url: str, api_key: str) -> str | None:
    """Call the native Web Fetch endpoint once, bounding decoded bytes and context."""
    if article_url(url) != url:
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
