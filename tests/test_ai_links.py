"""Ensure only explicitly approved publishers and routes can reach Web Fetch."""

import pytest
from hypothesis import given
from hypothesis import strategies as st
from utils.misc.ai_links import ARTICLE_PATHS, public_article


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
    assert public_article(f"https://{host}/{prefix}Article")
    assert not public_article(f"https://{host}{suffix}/{prefix}Article")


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
    assert not public_article(f"https://en.wikipedia.org/wiki/{path}")
