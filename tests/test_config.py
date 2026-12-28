from __future__ import annotations

from pathlib import Path

from deskbot.config import (
    append_transcript,
    load_secrets,
    load_settings,
    public_settings,
    save_secrets,
    save_settings,
)


def test_defaults_and_roundtrip(tmp_path: Path) -> None:
    settings = load_settings(tmp_path)
    assert settings["wake_phrase"] == "hey deskbot"
    assert settings["wake_enabled"] is True
    assert settings["reply_timeout_seconds"] == 120
    assert settings["ntfy_server"] == "https://ntfy.sh"
    assert settings["reply_transport"] == "ntfy"
    assert settings["reply_base_url"] == ""
    save_settings(
        {"wake_phrase": "hello desk", "volume": 140, "reply_timeout_seconds": 5},
        tmp_path,
    )
    loaded = load_settings(tmp_path)
    assert loaded["wake_phrase"] == "hello desk"
    assert loaded["volume"] == 100
    assert loaded["reply_timeout_seconds"] == 15


def test_secrets_are_never_returned_and_blank_keeps_value(tmp_path: Path) -> None:
    save_secrets({"webhook_secret": "ab" * 32, "ntfy_topic": "deskbot-secret-topic-value"}, tmp_path)
    save_secrets({"webhook_secret": ""}, tmp_path)
    assert load_secrets(tmp_path)["webhook_secret"] == "ab" * 32
    public = public_settings(tmp_path)
    dumped = str(public)
    assert "ab" * 32 not in dumped
    assert "deskbot-secret-topic-value" not in dumped
    assert "openai_api_key" not in public
    assert "openai_model" not in public
    save_secrets({"webhook_secret": None}, tmp_path)
    assert load_secrets(tmp_path)["webhook_secret"] == ""


def test_transcript_keeps_last_exchanges(tmp_path: Path) -> None:
    for index in range(15):
        append_transcript(f"u{index}", f"a{index}", tmp_path)
    from deskbot.config import load_transcript

    items = load_transcript(tmp_path)
    assert len(items) == 12
    assert items[0]["user"] == "u3"
    assert items[-1]["assistant"] == "a14"
