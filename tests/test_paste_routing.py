from __future__ import annotations

import json

import httpx
import pytest

from deskbot.brain import handle_utterance, post_bot_request
from deskbot.paste import URL_WARNING, PasteError, parse_bot_paste
from deskbot.routing import BOT_MISSING_REPLY, BOT_SENT_REPLY, route_utterance
from deskbot.sign import sign_body

GROK_URL = "https://api2.cursor.sh/automations/webhook/123e4567-e89b-12d3-a456-426614174000"
SECRET = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
TOPIC = "deskbot-testtopicvalue1234567890abcd"


def test_parse_grok_webhook_url() -> None:
    parsed = parse_bot_paste(GROK_URL)
    assert parsed["webhook_url"] == GROK_URL
    assert parsed["warning"] == ""


def test_parse_extracts_first_https_url_from_chat() -> None:
    parsed = parse_bot_paste(
        "Done. The webhook is https://hooks.example/deskbot and you can ignore the rest."
    )
    assert parsed["webhook_url"] == "https://hooks.example/deskbot"
    assert parsed["warning"] == URL_WARNING


def test_parse_rejects_http_and_missing_url() -> None:
    with pytest.raises(PasteError):
        parse_bot_paste("http://hooks.example/deskbot")
    with pytest.raises(PasteError):
        parse_bot_paste("no url here")


def test_signature_known_vector() -> None:
    body = b'{"text":"hello","reply_to":"https://ntfy.sh/deskbot-test"}'
    header = sign_body(SECRET, body, timestamp=1710000000)
    assert header == (
        "t=1710000000,v1=65824a3a1c2949b5ddf1eda0d0437c5310f107c461688cc8cc12bc5fbf3166ab"
    )


def test_route_sends_every_utterance_to_bot() -> None:
    dest, payload = route_utterance("what time is it", {"webhook_url": GROK_URL})
    assert dest == "bot"
    assert payload == "what time is it"
    dest, payload = route_utterance("what time is it", {"webhook_url": ""})
    assert dest == "missing"
    assert payload == BOT_MISSING_REPLY


def test_handle_utterance_posts_signed_compact_json() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["sig"] = request.headers.get("x-deskbot-signature")
        seen["body"] = request.content
        seen["type"] = request.headers.get("content-type")
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    reply = handle_utterance(
        "water the plants",
        {"webhook_url": GROK_URL, "ntfy_server": "https://ntfy.sh"},
        {"webhook_secret": SECRET, "ntfy_topic": TOPIC},
        client,
    )
    assert reply == BOT_SENT_REPLY
    assert seen["url"] == GROK_URL
    assert seen["type"] == "application/json"
    payload = json.loads(seen["body"].decode())
    assert payload["text"] == "water the plants"
    assert payload["reply_to"] == "https://ntfy.sh/" + TOPIC
    assert payload["reply_transport"] == "ntfy"
    assert payload["prompt_id"]
    stamp = seen["sig"].split(",")[0]
    assert stamp.startswith("t=")
    expected = sign_body(SECRET, seen["body"], timestamp=int(stamp[2:]))
    assert seen["sig"] == expected
    assert json.loads(seen["body"].decode())["reply_to"].endswith(TOPIC)


def test_handle_utterance_bot_not_connected() -> None:
    reply = handle_utterance("hello", {"webhook_url": ""}, {})
    assert reply == BOT_MISSING_REPLY


def test_post_bot_request_requires_secret_and_topic() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    post_bot_request(
        "ping",
        {"webhook_url": GROK_URL, "ntfy_server": "https://ntfy.sh"},
        {"webhook_secret": SECRET, "ntfy_topic": TOPIC},
        client,
    )
