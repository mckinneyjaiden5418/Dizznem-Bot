"""Ensure only explicitly approved publishers and routes can reach Web Fetch."""

import pytest
from hypothesis import given
from hypothesis import strategies as st
from utils.misc.ai_links import ARTICLE_PATHS, article_url


@given(
    st.sampled_from(list(ARTICLE_PATHS)),
    st.sampled_from(
        [
            "@localhost",
            ":443",
            ".example.org",
            ".",
            "%00",
            "\\@localhost",
            ":80",
        ]
    ),
)
def test_exact_authority(host, suffix):
    prefixes = ARTICLE_PATHS[host]
    prefix = prefixes if isinstance(prefixes, str) else prefixes[0]
    assert article_url(f"https://{host}/{prefix}Article")
    assert not article_url(f"https://{host}{suffix}/{prefix}Article")


@pytest.mark.parametrize(
    "path",
    [
        "Special:Redirect/foo",
        "foo/../redirect",
        "%2e%2e/foo",
        "a//b",
        "a?x=y",
        "a#token",
        "a" * 513,
        "foo\\bar",
        "a%3fb",
        "a\nb",
    ],
)
def test_reject_ambiguous_paths(path):
    assert not article_url(f"https://en.wikipedia.org/wiki/{path}")


@pytest.mark.parametrize(
    ("link", "canonical"),
    [
        ("youtu.be/AbC-123_456?si=private&t=42", "www.youtube.com/watch?v=AbC-123_456"),
        (
            "m.youtube.com/watch?v=AbC-123_456&feature=shared",
            "www.youtube.com/watch?v=AbC-123_456",
        ),
        ("youtube.com/shorts/AbC-123_456", "www.youtube.com/watch?v=AbC-123_456"),
        (
            "old.reddit.com/r/gaming/comments/1ajxggj/title/?utm_source=share",
            "www.reddit.com/comments/1ajxggj/",
        ),
        ("redd.it/1ajxggj", "www.reddit.com/comments/1ajxggj/"),
        (
            "www.reddit.com/r/gaming/comments/abc123/title/def456/?context=3",
            "www.reddit.com/r/gaming/comments/abc123/_/def456/",
        ),
        (
            "www.roblox.com/games/4924922222/Brookhaven-RP",
            "www.roblox.com/games/4924922222",
        ),
        ("roblox.com/users/123/profile", "www.roblox.com/users/123/profile"),
        (
            "store.steampowered.com/app/105600/Terraria/?snr=123_4",
            "store.steampowered.com/app/105600/",
        ),
        (
            "steamcommunity.com/sharedfiles/filedetails/?id=1234",
            "steamcommunity.com/sharedfiles/filedetails/?id=1234",
        ),
        (
            "steamcommunity.com/app/123/discussions/0/1234/",
            "steamcommunity.com/app/123/discussions/0/1234/",
        ),
        ("twitter.com/name/status/1234?s=20&t=private", "x.com/name/status/1234"),
        ("instagram.com/reel/abcd123?igsh=private", "www.instagram.com/reel/abcd123/"),
        ("www.tiktok.com/@player/video/1234", "www.tiktok.com/@player/video/1234"),
        ("www.twitch.tv/videos/123", "www.twitch.tv/videos/123"),
        (
            "open.spotify.com/track/0123456789012345678901?si=private",
            "open.spotify.com/track/0123456789012345678901",
        ),
        ("www.imdb.com/title/tt0123456/", "www.imdb.com/title/tt0123456/"),
        ("stackoverflow.com/questions/1234/title", "stackoverflow.com/questions/1234"),
        ("github.com/team/project/issues/155", "github.com/team/project/issues/155"),
    ],
)
def test_share_links_resolve_to_stable_public_pages(link, canonical):
    result = article_url("https://" + link)
    assert result == "https://" + canonical
    assert article_url(result) == result


@pytest.mark.parametrize(
    "link",
    [
        "minecraft.wiki/w/Creeper",
        "oldschool.runescape.wiki/w/Metal_dragons",
        "terraria.wiki.gg/wiki/Guide",
        "blox-fruits.fandom.com/wiki/Blox_Fruits",
        "stardewvalleywiki.com/Crops",
        "www.ign.com/wikis/Minecraft/Crafting",
        "www.bbc.com/news/articles/abc123",
    ],
)
def test_article_routes(link):
    url = "https://" + link
    assert article_url(url) == url


@pytest.mark.parametrize(
    "link",
    [
        "youtube.com/redirect?q=https://localhost",
        "youtu.be/AbC-123_456?si=x&url=localhost",
        "www.youtube.com/watch?v=AbC-123_456&v=AbC-123_456",
        "youtu.be/AbC-123_456/extra",
        "reddit.com/r/gaming/s/opaque",
        "reddit.com/r/gaming/comments/abcde?token=secret",
        "www.roblox.com/share?code=secret",
        "www.roblox.com/games/1234?privateServerLinkCode=secret",
        "steamcommunity.com/linkfilter/?url=https://localhost",
        "steamcommunity.com/sharedfiles/filedetails/?id=1&redirect=localhost",
        "store.steampowered.com/app/123/../../account",
        "store.steampowered.com/app/123/%2e%2e",
        "unlisted.fandom.com/wiki/Guide",
        "unlisted.wiki.gg/wiki/Guide",
        "minecraft.wiki/w/Special:Redirect",
        "github.com/user/project/issues/12#secret",
        "www.youtube.com@localhost/watch?v=AbC-123_456",
        "youtu.be.evil.com/AbC-123_456",
    ],
)
def test_reject_redirects_private_shares_and_host_spoofing(link):
    assert article_url("https://" + link) is None
