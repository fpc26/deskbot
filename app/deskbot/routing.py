"""Every spoken request goes to the connected Grok Bot."""

from __future__ import annotations

from typing import Any

BOT_SENT_REPLY = "On it."
BOT_MISSING_REPLY = "Connect my Grok Bot first."
CONNECT_TEST_TEXT = "This is a Deskbot connection test. Reply: Deskbot connected."
CONNECT_TEST_REPLY = "Deskbot connected."


def route_utterance(text: str, settings: dict[str, Any]) -> tuple[str, str]:
    """Return (destination, payload). Destination is bot or missing."""
    spoken = (text or "").strip()
    if str(settings.get("webhook_url") or "").strip():
        return "bot", spoken
    return "missing", BOT_MISSING_REPLY
