from __future__ import annotations

import json

import httpx
import pytest

from deskbot.brain import BrainError, ask_brain


def _settings(**overrides):
    base = {
        "brain": "openai",
        "openai_base_url": "https://api.x.ai/v1",
        "openai_model": "desk-model",
        "system_prompt": "Be brief.",
        "webhook_url": "http://brain.local/hook",
        "webhook_header_name": "X-Deskbot-Secret",
    }
    base.update(overrides)
    return base


def test_openai_compatible_posts_chat_and_reads_reply() -> None:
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


def test_openai_compatible_allows_missing_key_for_local_ollama() -> None:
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


def test_webhook_posts_text_and_optional_secret() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["secret"] = request.headers.get("x-deskbot-secret")
        seen["body"] = json.loads(request.content.decode())
        return httpx.Response(200, json={"text": "Webhook says hi"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    reply = ask_brain(
        "lights",
        _settings(brain="webhook", webhook_header_name="X-Deskbot-Secret"),
        {"webhook_secret": "shared"},
        client,
    )
    assert reply == "Webhook says hi"
    assert seen["body"] == {"text": "lights"}
    assert seen["secret"] == "shared"


def test_webhook_accepts_plain_text() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="plain spoken reply")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    reply = ask_brain("ping", _settings(brain="webhook"), {}, client)
    assert reply == "plain spoken reply"


def test_brain_http_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="nope")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(BrainError):
        ask_brain("hi", _settings(), {"openai_api_key": "abc"}, client)
