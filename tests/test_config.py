from __future__ import annotations

from pathlib import Path

from deskbot.config import (
    DEFAULT_MODEL,
    append_transcript,
    load_secrets,
    load_settings,
    public_settings,
    save_secrets,
    save_settings,
)


def test_defaults_and_roundtrip(tmp_path: Path) -> None:
    settings = load_settings(tmp_path)
    assert settings["brain"] == "openai"
    assert settings["openai_base_url"] == "https://api.x.ai/v1"
    assert settings["openai_model"] == DEFAULT_MODEL
    assert settings["wake_phrase"] == "hey deskbot"
    assert settings["bot_name"] == "my bot"
    assert settings["reply_timeout_seconds"] == 120
    assert settings["ntfy_server"] == "https://ntfy.sh"
    assert settings["local_phrase"] == "quick question"
    save_settings(
        {"wake_phrase": "hello desk", "volume": 140, "brain": "webhook", "reply_timeout_seconds": 5},
        tmp_path,
    )
    loaded = load_settings(tmp_path)
    assert loaded["wake_phrase"] == "hello desk"
    assert loaded["volume"] == 100
    assert loaded["brain"] == "webhook"
    assert loaded["reply_timeout_seconds"] == 15


def test_empty_model_falls_back_to_preset(tmp_path: Path) -> None:
    save_settings({"openai_model": ""}, tmp_path)
    assert load_settings(tmp_path)["openai_model"] == DEFAULT_MODEL


def test_secrets_are_never_returned_and_blank_keeps_value(tmp_path: Path) -> None:
    save_secrets({"openai_api_key": "sk-secret-value-1234"}, tmp_path)
    save_secrets({"openai_api_key": ""}, tmp_path)
    assert load_secrets(tmp_path)["openai_api_key"] == "sk-secret-value-1234"
    public = public_settings(tmp_path)
    dumped = str(public)
    assert "sk-secret-value-1234" not in dumped
    assert "1234" not in dumped
    assert "openai_api_key_masked" not in public
    assert public["openai_api_key_set"] is True
    save_secrets({"openai_api_key": None}, tmp_path)
    assert load_secrets(tmp_path)["openai_api_key"] == ""


def test_transcript_keeps_last_exchanges(tmp_path: Path) -> None:
    for index in range(15):
        append_transcript(f"u{index}", f"a{index}", tmp_path)
    from deskbot.config import load_transcript

    items = load_transcript(tmp_path)
    assert len(items) == 12
    assert items[0]["user"] == "u3"
    assert items[-1]["assistant"] == "a14"
