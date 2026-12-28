from __future__ import annotations

from pathlib import Path

from deskbot.config import public_settings, save_secrets
from deskbot.ntfy import (
    LATE_REPLY_SECONDS,
    ReplyWatch,
    SpeakLimiter,
    accept_message,
    bot_connect_message,
    consume_lines,
    ensure_connect_secrets,
    generate_signing_secret,
    generate_topic,
    mask_topic,
    spoken_text,
    strip_markdown,
)


def test_topic_and_secret_are_long(tmp_path: Path) -> None:
    topic = generate_topic()
    secret = generate_signing_secret()
    assert topic.startswith("deskbot-")
    assert len(topic) >= 40
    assert len(secret) == 64
    masked = mask_topic(topic)
    assert topic not in masked
    save_secrets({"ntfy_topic": topic, "webhook_secret": secret}, tmp_path)
    public = public_settings(tmp_path)
    dumped = str(public)
    assert topic not in dumped
    assert secret not in dumped


def test_ensure_connect_secrets_persists(tmp_path: Path) -> None:
    first = ensure_connect_secrets(tmp_path)
    second = ensure_connect_secrets(tmp_path)
    assert first == second
    assert len(first["webhook_secret"]) == 64
    assert first["ntfy_topic"].startswith("deskbot-")


def test_bot_message_is_self_contained_and_omits_secret() -> None:
    secret = "ab" * 32
    message = bot_connect_message()
    assert "routine named Deskbot" in message
    assert "X-Deskbot-Signature" in message
    assert 't=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">' in message
    assert "DESKBOT_SIGNING_SECRET" in message
    assert "secure" in message.lower()
    assert "secret card" in message
    assert secret not in message
    assert "reply_to" in message
    assert "curl" in message
    assert "Content-Type text/plain" in message
    assert "send me only the webhook URL" in message
    direct = bot_connect_message({"reply_transport": "direct", "reply_base_url": ""})
    assert "/api/reply" in direct
    assert "prompt_id" in direct
    assert "application/json" in direct
    assert "ts.net" not in direct
    assert "tailc" not in direct


def test_strip_markdown_and_cap_length() -> None:
    assert strip_markdown("**Hello** [there](https://example.com)") == "Hello there"
    assert spoken_text("plain answer") == "plain answer"
    assert spoken_text(12) == ""
    assert spoken_text("x" * 700).endswith("…")
    assert len(spoken_text("x" * 700)) == 600


def test_listener_ignores_old_and_non_message_events() -> None:
    spoken: list[str] = []
    lines = [
        '{"event":"open","time":50}',
        '{"event":"message","time":90,"message":"too old"}',
        '{"event":"keepalive","time":120}',
        'data: {"event":"message","time":130,"message":"**Done.**"}',
        '{"event":"message","time":131,"message":12}',
    ]
    accepted = consume_lines(lines, since=100, on_text=spoken.append)
    assert accepted == 1
    assert spoken == ["Done."]
    assert accept_message({"event": "message", "time": 80, "message": "nope"}, 100) == ""


def test_timeout_and_late_reply_window() -> None:
    watch = ReplyWatch()
    watch.mark_sent(now=1000)
    assert watch.due(120, now=1119) is False
    assert watch.due(120, now=1120) is True
    assert watch.due(120, now=1200) is False
    assert watch.pending(now=1120) is True
    assert watch.pending(now=1000 + LATE_REPLY_SECONDS) is True
    assert watch.pending(now=1000 + LATE_REPLY_SECONDS + 1) is False
    watch.mark_sent(now=2000)
    watch.mark_answered(2010)
    assert watch.due(120, now=2200) is False
    assert watch.pending(now=2011) is False
    assert watch.since() == 2010


def test_speak_limiter_blocks_bursts() -> None:
    limiter = SpeakLimiter(min_interval=2, max_per_minute=3)
    assert limiter.allow(now=10) is True
    assert limiter.allow(now=11) is False
    assert limiter.allow(now=12) is True
    assert limiter.allow(now=14) is True
    assert limiter.allow(now=16) is False
