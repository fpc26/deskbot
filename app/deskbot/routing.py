"""Route spoken requests to the Grok Bot webhook or an optional local brain."""

from __future__ import annotations

import re
from typing import Any

from deskbot.config import DEFAULT_BOT_NAME

BOT_SENT_REPLY = "On it."
BOT_MISSING_REPLY = "Connect my Grok Bot first, or set a local model under More."
BOT_EMPTY_REPLY = "What should I tell your bot?"
LOCAL_EMPTY_REPLY = "What is the quick question?"
DEFAULT_LOCAL_PHRASE = "quick question"


def match_bot_command(text: str, settings: dict[str, Any] | None = None) -> str | None:
    """Return the bot request text if the utterance is addressed to the bot."""
    spoken = _normalize(text)
    if not spoken:
        return None
    bot_name = _normalize((settings or {}).get("bot_name") or DEFAULT_BOT_NAME) or DEFAULT_BOT_NAME
    prefixes = [
        "tell my bot",
        "ask my bot",
        f"tell {bot_name}",
        f"ask {bot_name}",
    ]
    prefixes = sorted(set(prefixes), key=len, reverse=True)
    for prefix in prefixes:
        matched = _match_prefix(spoken, prefix)
        if matched is not None:
            return matched
    return None


def match_local_command(text: str, settings: dict[str, Any] | None = None) -> str | None:
    phrase = str((settings or {}).get("local_phrase") or DEFAULT_LOCAL_PHRASE)
    return _match_prefix(_normalize(text), _normalize(phrase) or DEFAULT_LOCAL_PHRASE)


def fallback_ready(settings: dict[str, Any], secrets: dict[str, str] | None = None) -> bool:
    secrets = secrets or {}
    if settings.get("local_brain_enabled"):
        return bool(str(settings.get("openai_base_url") or "").strip() and str(settings.get("openai_model") or "").strip())
    return bool(secrets.get("openai_api_key"))


def route_utterance(
    text: str,
    settings: dict[str, Any],
    secrets: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Return (destination, payload). Destination is bot, brain, or missing."""
    spoken = (text or "").strip()
    bot_connected = bool(str(settings.get("webhook_url") or "").strip())
    local = match_local_command(spoken, settings)
    bot_text = match_bot_command(spoken, settings)

    if bot_connected:
        if local is not None and fallback_ready(settings, secrets):
            return ("brain", local) if local else ("missing", LOCAL_EMPTY_REPLY)
        if bot_text is not None:
            return ("bot", bot_text) if bot_text else ("missing", BOT_EMPTY_REPLY)
        return ("bot", spoken)
    if bot_text is not None:
        return ("missing", BOT_MISSING_REPLY)
    if fallback_ready(settings, secrets):
        return ("brain", spoken)
    return ("missing", BOT_MISSING_REPLY)


def _match_prefix(spoken: str, prefix: str) -> str | None:
    if not spoken or not prefix:
        return None
    if spoken == prefix:
        return ""
    if spoken.startswith(prefix + " "):
        return spoken[len(prefix) :].strip(" ,.")
    if spoken.startswith(prefix + ","):
        return spoken[len(prefix) + 1 :].strip(" ,.")
    return None


def _normalize(text: str) -> str:
    cleaned = (text or "").strip().lower()
    cleaned = cleaned.replace("'", "")
    cleaned = re.sub(r"[^\w\s,]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned
