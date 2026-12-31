"""Tests for DeepSeek request helpers."""

import logging
from unittest.mock import Mock

import pytest
import requests
import utils.misc.ai as ai_util


@pytest.fixture
def post(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Keep requests local while exercising HTTP status handling."""
    response = requests.Response()
    response.status_code = 200
    post = Mock(return_value=response)
    monkeypatch.setattr(ai_util.requests, "post", post)
    return post


@pytest.fixture(params=["response", "summary"])
def subject(request: pytest.FixtureRequest) -> str:
    """Identify the public helper under test."""
    return request.param


@pytest.fixture
def ask(subject):
    """Exercise both public helpers with distinct inputs."""
    if subject == "response":
        return lambda: ai_util.get_ai_response(
            "private prompt",
            "test-key",
            [{"role": "assistant", "content": "Previous"}],
        )
    return lambda: ai_util.get_ai_summary("private messages", "test-key")


def test_completion(post, ask, subject, caplog: pytest.LogCaptureFixture) -> None:
    """Preserve context and return only final text, with optional usage diagnostics."""
    caplog.set_level(logging.DEBUG, logger=ai_util.logger.name)
    post.return_value.json = Mock(
        return_value={
            "choices": [
                {
                    "message": {
                        "content": "  private reply  ",
                        "reasoning_content": "private",
                    }
                }
            ],
            "usage": {"total_tokens": 123, "other": "private"},
        }
    )
    assert ask() == "private reply"
    post.assert_called_once()
    assert post.call_args.args == ("https://api.deepseek.com/chat/completions",)
    args = post.call_args.kwargs
    assert args["timeout"] == 15
    assert args["headers"]["Authorization"] == "Bearer test-key"
    body = args["json"]
    assert body["model"] == "deepseek-flash"
    assert body["thinking"] == {"type": "disabled"}
    if subject == "response":
        assert body["messages"] == [
            {"role": "system", "content": ai_util.SYSTEM_NOTE},
            {"role": "assistant", "content": "Previous"},
            {"role": "user", "content": "private prompt"},
        ]
    else:
        assert "tools" not in body
        assert body["messages"] == [
            {"role": "system", "content": ai_util.SUMMARY_SYSTEM_NOTE},
            {
                "role": "user",
                "content": "Please summarize the following Discord messages:\n\nprivate messages",
            },
        ]
    assert "123" in caplog.text
    assert "private" not in caplog.text
    assert "test-key" not in caplog.text


@pytest.mark.parametrize("usage", [None, {"total_tokens": "private"}])
def test_optional_usage(post, ask, usage, caplog) -> None:
    """Unusable accounting metadata must not spoil a valid reply."""
    caplog.set_level(logging.DEBUG, logger=ai_util.logger.name)
    post.return_value.json = Mock(
        return_value={
            "choices": [{"message": {"content": "OK"}}],
            "usage": usage,
        }
    )
    assert ask() == "OK"
    assert "private" not in caplog.text


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"choices": []},
        {"choices": {}},
        {"choices": [None]},
        {"choices": [{"message": None}]},
        *({"choices": [{"message": {"content": value}}]} for value in (None, [], "  ")),
    ],
)
def test_malformed_response(post, ask, data) -> None:
    """Missing, empty or mistyped fields cannot escape into Discord."""
    post.return_value.json = Mock(return_value=data)
    assert "couldn't generate" in ask()


@pytest.mark.parametrize("status", [200, 401, 429, 503])
def test_invalid_json_or_http_error(post, ask, status, caplog) -> None:
    """Never expose an upstream error body, even on a successful HTTP status."""
    post.return_value.status_code = status
    post.return_value._content = b"private server error"
    result = ask()
    assert "private" not in result + caplog.text
    assert "test-key" not in caplog.text + result
    assert "couldn't generate" in result or "Something went wrong" in result
    if status != 200:
        assert str(status) in caplog.text


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (requests.Timeout, "timed out"),
        (requests.ConnectionError, "Something went wrong"),
    ],
)
def test_request_failure(post, ask, error, expected, caplog) -> None:
    """Network failures stay user-safe and never log exception contents."""
    post.side_effect = error("private test-key")
    result = ask()
    assert expected in result
    assert "test-key" not in caplog.text + result
