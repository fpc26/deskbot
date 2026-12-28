"""Settings and secrets stored under DATA_DIR. Secrets are never logged."""

from __future__ import annotations

import json
import os
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any

DEFAULT_SYSTEM_PROMPT = (
    "You are Deskbot, a desk voice assistant. Reply in one or two short spoken "
    "sentences. Do not use markdown, lists, or emoji."
)

DEFAULT_MODEL = "grok-4.20-non-reasoning"
DEFAULT_BOT_NAME = "my bot"
DEFAULT_WEBHOOK_HEADER = "Authorization"
DEFAULT_HMAC_HEADER = "X-Deskbot-Signature"

DEFAULT_SETTINGS: dict[str, Any] = {
    "brain": "openai",
    "openai_base_url": "https://api.x.ai/v1",
    "openai_model": DEFAULT_MODEL,
    "local_brain_enabled": False,
    "webhook_url": "",
    "webhook_header_name": DEFAULT_WEBHOOK_HEADER,
    "webhook_auth_mode": "header",
    "bot_name": DEFAULT_BOT_NAME,
    "local_phrase": "quick question",
    "ntfy_server": "https://ntfy.sh",
    "reply_timeout_seconds": 120,
    "reply_chime": True,
    "system_prompt": DEFAULT_SYSTEM_PROMPT,
    "wake_enabled": True,
    "wake_phrase": "hey deskbot",
    "capture_device": "",
    "playback_device": "",
    "volume": 80,
}

SECRET_KEYS = ("openai_api_key", "webhook_secret", "ntfy_topic")
SETTINGS_FILE = "settings.json"
SECRETS_FILE = "secrets.json"
AUTH_FILE = "auth.json"
TRANSCRIPT_FILE = "transcript.json"
MAX_TRANSCRIPT = 12


def data_dir() -> Path:
    path = Path(os.environ.get("DATA_DIR", "/data"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return deepcopy(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return deepcopy(default)


def _write_json(path: Path, payload: Any, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name, dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_settings(root: Path | None = None) -> dict[str, Any]:
    root = root or data_dir()
    stored = _read_json(root / SETTINGS_FILE, {})
    settings = deepcopy(DEFAULT_SETTINGS)
    if isinstance(stored, dict):
        for key, value in stored.items():
            if key in DEFAULT_SETTINGS:
                settings[key] = value
    settings["volume"] = _clamp_volume(settings.get("volume", 80))
    settings["wake_phrase"] = str(settings.get("wake_phrase") or "hey deskbot").strip() or "hey deskbot"
    settings["openai_model"] = str(settings.get("openai_model") or "").strip() or DEFAULT_MODEL
    settings["bot_name"] = str(settings.get("bot_name") or DEFAULT_BOT_NAME).strip() or DEFAULT_BOT_NAME
    settings["local_phrase"] = str(settings.get("local_phrase") or "quick question").strip() or "quick question"
    settings["ntfy_server"] = str(settings.get("ntfy_server") or "https://ntfy.sh").strip() or "https://ntfy.sh"
    settings["reply_timeout_seconds"] = _clamp_timeout(settings.get("reply_timeout_seconds", 120))
    settings["reply_chime"] = bool(settings.get("reply_chime", True))
    settings["local_brain_enabled"] = bool(settings.get("local_brain_enabled"))
    if settings.get("brain") not in ("openai", "webhook"):
        settings["brain"] = "openai"
    if settings.get("webhook_auth_mode") not in ("header", "hmac"):
        settings["webhook_auth_mode"] = "header"
    header = str(settings.get("webhook_header_name") or DEFAULT_WEBHOOK_HEADER).strip()
    settings["webhook_header_name"] = header or DEFAULT_WEBHOOK_HEADER
    return settings


def save_settings(settings: dict[str, Any], root: Path | None = None) -> dict[str, Any]:
    root = root or data_dir()
    cleaned = load_settings(root)
    for key in DEFAULT_SETTINGS:
        if key in settings:
            cleaned[key] = settings[key]
    cleaned["volume"] = _clamp_volume(cleaned.get("volume", 80))
    cleaned["wake_enabled"] = bool(cleaned.get("wake_enabled"))
    cleaned["wake_phrase"] = str(cleaned.get("wake_phrase") or "hey deskbot").strip() or "hey deskbot"
    cleaned["openai_base_url"] = str(cleaned.get("openai_base_url") or "").rstrip("/")
    cleaned["openai_model"] = str(cleaned.get("openai_model") or "").strip() or DEFAULT_MODEL
    cleaned["webhook_url"] = str(cleaned.get("webhook_url") or "").strip()
    cleaned["webhook_header_name"] = (
        str(cleaned.get("webhook_header_name") or DEFAULT_WEBHOOK_HEADER).strip()
        or DEFAULT_WEBHOOK_HEADER
    )
    mode = str(cleaned.get("webhook_auth_mode") or "header").strip().lower()
    cleaned["webhook_auth_mode"] = mode if mode in ("header", "hmac") else "header"
    cleaned["bot_name"] = str(cleaned.get("bot_name") or DEFAULT_BOT_NAME).strip() or DEFAULT_BOT_NAME
    cleaned["local_phrase"] = str(cleaned.get("local_phrase") or "quick question").strip() or "quick question"
    cleaned["ntfy_server"] = str(cleaned.get("ntfy_server") or "https://ntfy.sh").strip().rstrip("/") or "https://ntfy.sh"
    cleaned["reply_timeout_seconds"] = _clamp_timeout(cleaned.get("reply_timeout_seconds", 120))
    cleaned["reply_chime"] = bool(cleaned.get("reply_chime"))
    cleaned["local_brain_enabled"] = bool(cleaned.get("local_brain_enabled"))
    cleaned["capture_device"] = str(cleaned.get("capture_device") or "").strip()
    cleaned["playback_device"] = str(cleaned.get("playback_device") or "").strip()
    cleaned["system_prompt"] = str(cleaned.get("system_prompt") or DEFAULT_SYSTEM_PROMPT).strip()
    if cleaned.get("brain") not in ("openai", "webhook"):
        cleaned["brain"] = "openai"
    _write_json(root / SETTINGS_FILE, cleaned, mode=0o644)
    return cleaned


def load_secrets(root: Path | None = None) -> dict[str, str]:
    root = root or data_dir()
    stored = _read_json(root / SECRETS_FILE, {})
    secrets = {key: "" for key in SECRET_KEYS}
    if isinstance(stored, dict):
        for key in SECRET_KEYS:
            value = stored.get(key, "")
            secrets[key] = value if isinstance(value, str) else ""
    return secrets


def save_secrets(updates: dict[str, Any], root: Path | None = None) -> dict[str, str]:
    """Update secrets. Empty string keeps the existing value; None clears it."""
    root = root or data_dir()
    current = load_secrets(root)
    for key in SECRET_KEYS:
        if key not in updates:
            continue
        value = updates[key]
        if value is None:
            current[key] = ""
        elif isinstance(value, str) and value != "":
            current[key] = value
    _write_json(root / SECRETS_FILE, current, mode=0o600)
    return current


def public_settings(root: Path | None = None) -> dict[str, Any]:
    """Settings safe for the UI. Stored secrets are never included, even masked."""
    root = root or data_dir()
    settings = load_settings(root)
    secrets = load_secrets(root)
    settings["openai_api_key_set"] = bool(secrets["openai_api_key"])
    settings["webhook_secret_set"] = bool(secrets["webhook_secret"])
    settings["bot_connected"] = bool(settings.get("webhook_url"))
    topic = secrets.get("ntfy_topic") or ""
    settings["ntfy_topic_set"] = bool(topic)
    settings["ntfy_topic_masked"] = _mask_topic(topic)
    settings["ready"] = bool(
        settings["bot_connected"] or settings["local_brain_enabled"] or settings["openai_api_key_set"]
    )
    return settings


def load_transcript(root: Path | None = None) -> list[dict[str, str]]:
    root = root or data_dir()
    stored = _read_json(root / TRANSCRIPT_FILE, [])
    if not isinstance(stored, list):
        return []
    cleaned: list[dict[str, str]] = []
    for item in stored[-MAX_TRANSCRIPT:]:
        if isinstance(item, dict):
            cleaned.append(
                {
                    "user": str(item.get("user", "")),
                    "assistant": str(item.get("assistant", "")),
                }
            )
    return cleaned


def append_transcript(user: str, assistant: str, root: Path | None = None) -> list[dict[str, str]]:
    root = root or data_dir()
    items = load_transcript(root)
    items.append({"user": user, "assistant": assistant})
    items = items[-MAX_TRANSCRIPT:]
    _write_json(root / TRANSCRIPT_FILE, items, mode=0o644)
    return items


def _clamp_volume(value: Any) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = 80
    return max(0, min(100, number))


def _clamp_timeout(value: Any) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = 120
    return max(15, min(600, number))


def _mask_topic(topic: str) -> str:
    value = (topic or "").strip()
    if not value:
        return ""
    if len(value) <= 12:
        return "••••"
    return value[:8] + "••••" + value[-4:]
