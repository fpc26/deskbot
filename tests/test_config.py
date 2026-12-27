from __future__ import annotations

from pathlib import Path

from kosmo_desk_voice.config import (
    append_transcript,
    load_secrets,
    load_settings,
    mask_secret,
    public_settings,
    save_secrets,
    save_settings,
)


def test_defaults_and_roundtrip(tmp_path: Path) -> None:
    settings = load_settings(tmp_path)
    assert settings["brain"] == "openai"
    assert settings["openai_base_url"] == "https://api.x.ai/v1"
    assert settings["wake_phrase"] == "hey kosmo"
    save_settings({"wake_phrase": "hello desk", "volume": 140, "brain": "webhook"}, tmp_path)
    loaded = load_settings(tmp_path)
    assert loaded["wake_phrase"] == "hello desk"
    assert loaded["volume"] == 100
    assert loaded["brain"] == "webhook"


def test_secrets_are_masked_and_blank_keeps_value(tmp_path: Path) -> None:
    save_secrets({"openai_api_key": "sk-secret-value-1234"}, tmp_path)
    save_secrets({"openai_api_key": ""}, tmp_path)
    assert load_secrets(tmp_path)["openai_api_key"] == "sk-secret-value-1234"
    public = public_settings(tmp_path)
    assert "sk-secret-value-1234" not in str(public)
    assert public["openai_api_key_masked"] == mask_secret("sk-secret-value-1234")
    save_secrets({"openai_api_key": None}, tmp_path)
    assert load_secrets(tmp_path)["openai_api_key"] == ""


def test_transcript_keeps_last_exchanges(tmp_path: Path) -> None:
    for index in range(15):
        append_transcript(f"u{index}", f"a{index}", tmp_path)
    from kosmo_desk_voice.config import load_transcript

    items = load_transcript(tmp_path)
    assert len(items) == 12
    assert items[0]["user"] == "u3"
    assert items[-1]["assistant"] == "a14"
