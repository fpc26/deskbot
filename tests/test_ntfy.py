from __future__ import annotations

from pathlib import Path

from deskbot.config import public_settings, save_secrets
from deskbot.ntfy import (
    ReplyWatch,
    SpeakLimiter,
    accept_message,
    bot_connect_message,
    consume_lines,
    ensure_topic,
    generate_topic,
    mask_topic,
    spoken_text,
    strip_markdown,
)


def test_topic_is_long_and_masked(tmp_path: Path) -> None:
    topic = generate_topic()
    assert topic.startswith("deskbot-")
    assert len(topic) >= 40
    masked = mask_topic(topic)
    assert topic not in masked
    assert masked.startswith("deskbot-")
    save_secrets({"ntfy_topic": topic}, tmp_path)
    public = public_settings(tmp_path)
    assert topic not in str(public)
    assert public["ntfy_topic_masked"] == masked


def test_ensure_topic_persists(tmp_path: Path) -> None:
    first = ensure_topic(tmp_path)
    second = ensure_topic(tmp_path)
    assert first == second


def test_bot_message_includes_reply_url() -> None:
    message = bot_connect_message("deskbot-abc", {"ntfy_server": "https://ntfy.example"})
    assert "Deskbot" in message
    assert "reply_to" in message
    assert "https://ntfy.example/deskbot-abc" in message
    assert "curl" in message


def test_strip_markdown_and_reject_non_text() -> None:
    assert strip_markdown("**Hello** [there](https://example.com)") == "Hello there"
    assert spoken_text("plain answer") == "plain answer"
    assert spoken_text(12) == ""
    assert spoken_text("x" * 500).endswith("…")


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


def test_timeout_fires_once() -> None:
    watch = ReplyWatch()
    watch.mark_sent(now=1000)
    assert watch.due(120, now=1119) is False
    assert watch.due(120, now=1120) is True
    assert watch.due(120, now=1200) is False
    watch.mark_sent(now=2000)
    watch.mark_answered(2010)
    assert watch.due(120, now=2200) is False
    assert watch.since() == 2010


def test_speak_limiter_blocks_bursts() -> None:
    limiter = SpeakLimiter(min_interval=2, max_per_minute=3)
    assert limiter.allow(now=10) is True
    assert limiter.allow(now=11) is False
    assert limiter.allow(now=12) is True
    assert limiter.allow(now=14) is True
    assert limiter.allow(now=16) is False
