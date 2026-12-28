from __future__ import annotations

import json

import httpx
import pytest

from deskbot.brain import BrainError, ask_brain


def _settings(**overrides):
    base = {
        "openai_base_url": "https://api.x.ai/v1",
        "openai_model": "desk-model",
        "system_prompt": "Be brief.",
    }
    base.update(overrides)
    return base


def test_openai_path_requires_undocumented_env(monkeypatch) -> None:
    monkeypatch.delenv("DESKBOT_OPENAI_BRAIN", raising=False)
    with pytest.raises(BrainError):
        ask_brain("hi", _settings(), {"openai_api_key": "abc"})


def test_openai_compatible_posts_chat_and_reads_reply(monkeypatch) -> None:
    monkeypatch.setenv("DESKBOT_OPENAI_BRAIN", "1")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Hello from the desk."}}]},
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    reply = ask_brain("hi", _settings(), {"openai_api_key": "abc"}, client)
    assert reply == "Hello from the desk."
    assert seen["url"] == "https://api.x.ai/v1/chat/completions"
    assert seen["auth"] == "Bearer abc"
    assert seen["body"]["model"] == "desk-model"
    assert seen["body"]["messages"][1]["content"] == "hi"


def test_openai_compatible_allows_missing_key_for_local_ollama(monkeypatch) -> None:
    monkeypatch.setenv("DESKBOT_OPENAI_BRAIN", "1")

    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"choices": [{"message": {"content": "Local reply"}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    reply = ask_brain(
        "status",
        _settings(openai_base_url="http://127.0.0.1:11434/v1"),
        {"openai_api_key": ""},
        client,
    )
    assert reply == "Local reply"


def test_brain_http_error(monkeypatch) -> None:
    monkeypatch.setenv("DESKBOT_OPENAI_BRAIN", "1")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="nope")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(BrainError):
        ask_brain("hi", _settings(), {"openai_api_key": "abc"}, client)
