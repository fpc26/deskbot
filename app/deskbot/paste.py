"""Forgiving parser for the webhook URL a Grok Bot sends back."""

from __future__ import annotations

import re
from urllib.parse import urlparse

_HTTPS_RE = re.compile(r"https://[^\s<>'\"\\]+", re.IGNORECASE)
_GROK_WEBHOOK_RE = re.compile(
    r"^https://api2\.cursor\.sh/automations/webhook/"
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
URL_WARNING = (
    "This URL does not look like a Grok Bot webhook. Deskbot will still try it."
)


class PasteError(ValueError):
    pass


def parse_bot_paste(raw: str) -> dict[str, str]:
    """Extract the first https URL from a paste. Warn if it is not a Grok Bot webhook."""
    text = (raw or "").strip()
    if not text:
        raise PasteError("Paste the webhook URL your bot sent back.")
    match = _HTTPS_RE.search(text)
    if not match:
        raise PasteError("Could not find an https URL in that paste.")
    url = match.group(0).rstrip(").,]>\"'")
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise PasteError("Could not find an https URL in that paste.")
    warning = "" if _GROK_WEBHOOK_RE.match(url) else URL_WARNING
    return {"webhook_url": url, "warning": warning}


def looks_like_grok_webhook(url: str) -> bool:
    return bool(_GROK_WEBHOOK_RE.match((url or "").strip()))
