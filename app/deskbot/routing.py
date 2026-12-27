"""Route spoken requests to the xAI model or to the owner's bot webhook."""

from __future__ import annotations

import re
from typing import Any

from deskbot.config import DEFAULT_BOT_NAME

BOT_SENT_REPLY = "Sent to your bot. It'll reply on your phone."
BOT_MISSING_REPLY = "Your bot is not connected yet."
BOT_EMPTY_REPLY = "What should I tell your bot?"


def match_bot_command(text: str, settings: dict[str, Any] | None = None) -> str | None:
    """Return the bot request text if the utterance is addressed to the bot.

    Returns None when the utterance should go to the xAI model.
    Returns "" when the prefix matched but no request followed.
    """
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
    # Longest prefix first so "tell my bot" wins over a shorter custom name.
    prefixes = sorted(set(prefixes), key=len, reverse=True)
    for prefix in prefixes:
        if spoken == prefix:
            return ""
        if spoken.startswith(prefix + " "):
            return spoken[len(prefix) :].strip(" ,.")
        # Allow "tell my bot, turn on the lights"
        if spoken.startswith(prefix + ","):
            return spoken[len(prefix) + 1 :].strip(" ,.")
    return None


def _normalize(text: str) -> str:
    cleaned = (text or "").strip().lower()
    cleaned = cleaned.replace("'", "")
    cleaned = re.sub(r"[^\w\s,]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned
