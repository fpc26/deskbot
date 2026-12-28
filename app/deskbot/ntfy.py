"""ntfy reply relay: secret topic, sanitizing, rate limits, and stream parsing."""

from __future__ import annotations

import json
import re
import secrets
import time
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlparse

from deskbot.config import data_dir, load_secrets, load_settings, save_secrets

DEFAULT_NTFY_SERVER = "https://ntfy.sh"
TOPIC_PREFIX = "deskbot-"
MAX_REPLY_CHARS = 400
MIN_SPEAK_INTERVAL = 2.0
MAX_SPEAKS_PER_MINUTE = 8
STILL_WORKING = "Your bot is still working; the answer will be on your phone."

_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_URL_RE = re.compile(r"https?://\S+")
_MD_RE = re.compile(r"[*_`#]+")


def generate_topic() -> str:
    return TOPIC_PREFIX + secrets.token_urlsafe(32)


def mask_topic(topic: str) -> str:
    value = (topic or "").strip()
    if not value:
        return ""
    if len(value) <= 12:
        return "••••"
    return value[:8] + "••••" + value[-4:]


def ensure_topic(root: Path | None = None) -> str:
    root = root or data_dir()
    current = load_secrets(root).get("ntfy_topic") or ""
    if current:
        return current
    topic = generate_topic()
    save_secrets({"ntfy_topic": topic}, root)
    return topic


def regenerate_topic(root: Path | None = None) -> str:
    root = root or data_dir()
    topic = generate_topic()
    save_secrets({"ntfy_topic": topic}, root)
    return topic


def ntfy_server(settings: dict[str, Any] | None = None) -> str:
    settings = settings or load_settings()
    raw = str(settings.get("ntfy_server") or DEFAULT_NTFY_SERVER).strip().rstrip("/")
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return DEFAULT_NTFY_SERVER
    base = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path.rstrip("/")
    return f"{base}{path}" if path else base


def reply_url(topic: str, settings: dict[str, Any] | None = None) -> str:
    return f"{ntfy_server(settings)}/{topic}"


def subscribe_url(
    topic: str,
    settings: dict[str, Any] | None = None,
    since: float | None = None,
) -> str:
    url = f"{reply_url(topic, settings)}/json"
    if since:
        return f"{url}?since={int(since)}"
    return url


def bot_connect_message(topic: str, settings: dict[str, Any] | None = None) -> str:
    target = reply_url(topic, settings)
    return (
        "Please create a webhook routine named Deskbot. Each incoming JSON "
        '{"text":..., "reply_to":...} is a spoken request from my desk device. '
        "Do it, then POST your answer as plain short spoken text (1-3 sentences, "
        f"no markdown, no links) with curl to the reply_to URL ({target}). "
        "Also reply in this chat as usual if useful. Then send me back the "
        "webhook URL and secret."
    )


def strip_markdown(text: str) -> str:
    cleaned = _IMAGE_RE.sub(" ", text or "")
    cleaned = _LINK_RE.sub(r"\1", cleaned)
    cleaned = _URL_RE.sub(" ", cleaned)
    cleaned = _MD_RE.sub("", cleaned)
    cleaned = cleaned.replace("\n", " ")
    return " ".join(cleaned.split())


def spoken_text(raw: Any, max_chars: int = MAX_REPLY_CHARS) -> str:
    if not isinstance(raw, str):
        return ""
    if any(ord(ch) < 9 for ch in raw):
        return ""
    cleaned = strip_markdown(raw)
    if not cleaned:
        return ""
    if len(cleaned) > max_chars:
        cleaned = cleaned[: max_chars - 1].rstrip() + "…"
    return cleaned


def parse_event(line: str) -> dict[str, Any] | None:
    text = (line or "").strip()
    if not text:
        return None
    if text.startswith("data:"):
        text = text[5:].strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def accept_message(event: dict[str, Any] | None, since: float) -> str:
    if not event or event.get("event") != "message":
        return ""
    try:
        stamp = float(event.get("time") or 0)
    except (TypeError, ValueError):
        return ""
    if stamp and stamp < since:
        return ""
    return spoken_text(event.get("message"))


def consume_lines(
    lines: Iterable[str],
    since: float,
    on_text: Callable[[str], None],
) -> int:
    accepted = 0
    for line in lines:
        text = accept_message(parse_event(line), since)
        if not text:
            continue
        on_text(text)
        accepted += 1
    return accepted


class SpeakLimiter:
    def __init__(
        self,
        min_interval: float = MIN_SPEAK_INTERVAL,
        max_per_minute: int = MAX_SPEAKS_PER_MINUTE,
    ) -> None:
        self.min_interval = min_interval
        self.max_per_minute = max_per_minute
        self._times: list[float] = []

    def allow(self, now: float | None = None) -> bool:
        stamp = time.time() if now is None else now
        self._times = [item for item in self._times if stamp - item < 60]
        if self._times and stamp - self._times[-1] < self.min_interval:
            return False
        if len(self._times) >= self.max_per_minute:
            return False
        self._times.append(stamp)
        return True


class ReplyWatch:
    def __init__(self) -> None:
        self.sent_at = 0.0
        self.answered = False
        self.warned = False
        self.last_seen = 0.0

    def mark_sent(self, now: float | None = None) -> None:
        self.sent_at = time.time() if now is None else now
        self.answered = False
        self.warned = False
        self.last_seen = self.sent_at

    def mark_answered(self, stamp: float | None = None) -> None:
        self.answered = True
        if stamp:
            self.last_seen = max(self.last_seen, stamp)

    def due(self, timeout: float, now: float | None = None) -> bool:
        stamp = time.time() if now is None else now
        if not self.sent_at or self.answered or self.warned:
            return False
        if stamp - self.sent_at < timeout:
            return False
        self.warned = True
        return True

    def since(self) -> float:
        if self.last_seen:
            return self.last_seen
        return self.sent_at or time.time()


reply_watch = ReplyWatch()
speak_limiter = SpeakLimiter()
