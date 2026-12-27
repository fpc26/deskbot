from __future__ import annotations

import hashlib
import hmac
import json

import httpx
import pytest

from deskbot.brain import handle_utterance
from deskbot.paste import PasteError, parse_bot_paste
from deskbot.routing import BOT_MISSING_REPLY, BOT_SENT_REPLY, match_bot_command


def test_parse_url_alone() -> None:
    parsed = parse_bot_paste("https://hooks.example/deskbot")
    assert parsed["webhook_url"] == "https://hooks.example/deskbot"
    assert parsed["webhook_secret"] == ""
    assert parsed["webhook_auth_mode"] == "header"


def test_parse_url_plus_secret() -> None:
    parsed = parse_bot_paste("https://hooks.example/deskbot\nsecret: super-secret-value")
    assert parsed["webhook_url"] == "https://hooks.example/deskbot"
    assert parsed["webhook_secret"] == "super-secret-value"


def test_parse_authorization_bearer_block() -> None:
    paste = """
    POST to: https://api2.cursor.sh/automations/webhook/abc
    Authorization: Bearer crsr_test_key_123
    """
    parsed = parse_bot_paste(paste)
    assert parsed["webhook_url"] == "https://api2.cursor.sh/automations/webhook/abc"
    assert parsed["webhook_secret"] == "crsr_test_key_123"
    assert parsed["webhook_header_name"] == "Authorization"


def test_parse_custom_secret_header_line() -> None:
    parsed = parse_bot_paste(
        "Here you go:\nhttps://hooks.example/in\nX-Deskbot-Secret: shared-token-99"
    )
    assert parsed["webhook_url"] == "https://hooks.example/in"
    assert parsed["webhook_header_name"] == "X-Deskbot-Secret"
    assert parsed["webhook_secret"] == "shared-token-99"


def test_parse_json_and_custom_header() -> None:
    parsed = parse_bot_paste(
        json.dumps(
            {
                "url": "https://hooks.example/in",
                "header": "X-Deskbot-Secret: shared-token-99",
            }
        )
    )
    assert parsed["webhook_url"] == "https://hooks.example/in"
    assert parsed["webhook_header_name"] == "X-Deskbot-Secret"
    assert parsed["webhook_secret"] == "shared-token-99"


def test_parse_hmac_mode() -> None:
    parsed = parse_bot_paste(
        "Use HMAC SHA-256. URL https://hooks.example/hmac secret: hmac-secret-1"
    )
    assert parsed["webhook_url"] == "https://hooks.example/hmac"
    assert parsed["webhook_secret"] == "hmac-secret-1"
    assert parsed["webhook_auth_mode"] == "hmac"


def test_parse_rejects_missing_url() -> None:
    with pytest.raises(PasteError):
        parse_bot_paste("here is only a secret: abcdefghijk")


def test_routing_prefixes() -> None:
    settings = {"bot_name": "my bot"}
    assert match_bot_command("Tell my bot turn on the lights", settings) == "turn on the lights"
    assert match_bot_command("ask my bot what's the weather", settings) == "whats the weather"
    assert match_bot_command("tell my bot", settings) == ""
    assert match_bot_command("what time is it", settings) is None
    named = {"bot_name": "Jarvis"}
    assert match_bot_command("tell Jarvis add milk", named) == "add milk"
    assert match_bot_command("ask Jarvis add milk", named) == "add milk"


def test_handle_utterance_routes_bot_and_speaks_confirmation() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content.decode())
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    reply = handle_utterance(
        "tell my bot water the plants",
        {
            "brain": "openai",
            "bot_name": "my bot",
            "webhook_url": "https://hooks.example/deskbot",
            "webhook_header_name": "Authorization",
            "webhook_auth_mode": "header",
            "openai_base_url": "https://api.x.ai/v1",
            "openai_model": "grok-4.20-non-reasoning",
            "system_prompt": "brief",
        },
        {"webhook_secret": "bot-key", "openai_api_key": "xai-key"},
        client,
    )
    assert reply == BOT_SENT_REPLY
    assert seen["url"] == "https://hooks.example/deskbot"
    assert seen["auth"] == "Bearer bot-key"
    assert seen["body"] == {"text": "water the plants"}


def test_handle_utterance_sends_other_speech_to_xai() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content.decode())
        return httpx.Response(200, json={"choices": [{"message": {"content": "It is noon."}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    reply = handle_utterance(
        "what time is it",
        {
            "brain": "openai",
            "bot_name": "my bot",
            "webhook_url": "https://hooks.example/deskbot",
            "openai_base_url": "https://api.x.ai/v1",
            "openai_model": "grok-4.20-non-reasoning",
            "system_prompt": "brief",
        },
        {"openai_api_key": "xai-key"},
        client,
    )
    assert reply == "It is noon."
    assert seen["url"] == "https://api.x.ai/v1/chat/completions"
    assert seen["body"]["messages"][1]["content"] == "what time is it"


def test_handle_utterance_bot_not_connected() -> None:
    reply = handle_utterance(
        "ask my bot hello",
        {"brain": "openai", "bot_name": "my bot", "webhook_url": ""},
        {},
    )
    assert reply == BOT_MISSING_REPLY


def test_hmac_webhook_signs_body() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["sig"] = request.headers.get("x-deskbot-signature")
        seen["body"] = request.content
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    handle_utterance(
        "tell my bot ping",
        {
            "brain": "openai",
            "bot_name": "my bot",
            "webhook_url": "https://hooks.example/hmac",
            "webhook_auth_mode": "hmac",
        },
        {"webhook_secret": "hmac-secret"},
        client,
    )
    expected = hmac.new(b"hmac-secret", seen["body"], hashlib.sha256).hexdigest()
    assert seen["sig"] == f"sha256={expected}"
    assert json.loads(seen["body"].decode()) == {"text": "ping"}
