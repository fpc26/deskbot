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
MAX_REPLY_CHARS = 600
MIN_SPEAK_INTERVAL = 2.0
MAX_SPEAKS_PER_MINUTE = 8
LATE_REPLY_SECONDS = 600
STILL_WORKING = "Your bot is still working. The answer will be on your phone."

_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_URL_RE = re.compile(r"https?://\S+")
_MD_RE = re.compile(r"[*_`#]+")
_EMOJI_RE = re.compile(
    "["
    "\U0001f300-\U0001faff"
    "\U00002700-\U000027bf"
    "\U0001f1e6-\U0001f1ff"
    "]+",
    flags=re.UNICODE,
)


def generate_topic() -> str:
    return TOPIC_PREFIX + secrets.token_urlsafe(32)


def generate_signing_secret() -> str:
    return secrets.token_hex(32)


def mask_secret(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if len(text) <= 8:
        return "••••"
    return text[:4] + "••••" + text[-4:]


def mask_topic(topic: str) -> str:
    return mask_secret(topic) if not (topic or "").startswith("deskbot-") else (
        "deskbot-••••" + topic[-4:] if len(topic) > 12 else "••••"
    )


def ensure_connect_secrets(root: Path | None = None) -> dict[str, str]:
    """Create the signing secret and reply topic if they are missing."""
    root = root or data_dir()
    current = load_secrets(root)
    updates: dict[str, str] = {}
    secret = current.get("webhook_secret") or ""
    if len(secret) < 64:
        updates["webhook_secret"] = generate_signing_secret()
    if not current.get("ntfy_topic"):
        updates["ntfy_topic"] = generate_topic()
    if updates:
        save_secrets(updates, root)
    return load_secrets(root)


def ensure_topic(root: Path | None = None) -> str:
    return ensure_connect_secrets(root).get("ntfy_topic") or ""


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


def bot_connect_message(settings: dict | None = None) -> str:
    from deskbot.reply_transport import REPLY_PATH, clean_reply_base_url, normalize_transport

    settings = settings or {}
    transport = normalize_transport(settings.get("reply_transport"))
    shared = (
        "Please set up my Deskbot. First ask me for its signing key with a secure "
        "secret card (masked input) and save it as the environment secret "
        "DESKBOT_SIGNING_SECRET. Do not ask me to paste it in chat and never print it. "
        "Then create a routine named Deskbot with a webhook trigger. Register that key "
        "as its sender secret (write $DESKBOT_SIGNING_SECRET to a private file on your "
        "computer without displaying it and pass the file to set_sender_secret) with "
        "signature header X-Deskbot-Signature, Stripe-style "
        't=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">. '
    )
    if transport == "direct":
        base = clean_reply_base_url(settings.get("reply_base_url"))
        target = f"{base}{REPLY_PATH}" if base else f"the Deskbot URL you use, plus {REPLY_PATH}"
        reply = (
            "Each request is JSON with text, prompt_id, reply_path, and reply_transport. "
            "Treat text as a spoken request from me and do it. Then POST a JSON reply to "
            f"{target}. Sign that POST with the same X-Deskbot-Signature header and the "
            "raw JSON body. Body: "
            '{"text":"1 to 3 short spoken sentences, no markdown, links or emoji",'
            '"prompt_id":"the prompt_id from the request"}. '
            "Content-Type application/json. When done, send me only the webhook URL."
        )
    else:
        reply = (
            'Each request is JSON {"text": what I said, "reply_to": a URL, "prompt_id": an id}; '
            "treat text as a spoken request from me, do it, then POST the answer as plain text, "
            "1 to 3 short spoken sentences, no markdown, links or emoji, to reply_to with curl "
            "(Content-Type text/plain). When done, send me only the webhook URL."
        )
    return shared + reply


def strip_markdown(text: str) -> str:
    cleaned = _IMAGE_RE.sub(" ", text or "")
    cleaned = _LINK_RE.sub(r"\1", cleaned)
    cleaned = _URL_RE.sub(" ", cleaned)
    cleaned = _MD_RE.sub("", cleaned)
    cleaned = _EMOJI_RE.sub(" ", cleaned)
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


class PendingPrompt:
    def __init__(self, prompt_id: str, user: str, sent_at: float) -> None:
        self.prompt_id = prompt_id
        self.user = user
        self.sent_at = sent_at
        self.warned = False
        self.answered = False


class ReplyWatch:
    """Queue of prompts waiting for an async reply."""

    def __init__(self) -> None:
        self.sent_at = 0.0
        self.answered = False
        self.warned = False
        self.last_seen = 0.0
        self._pending: list[PendingPrompt] = []

    def mark_sent(
        self,
        now: float | None = None,
        prompt_id: str = "",
        user: str = "",
    ) -> str:
        stamp = time.time() if now is None else now
        token = (prompt_id or "").strip() or f"p{int(stamp * 1000)}"
        self._pending.append(PendingPrompt(token, user, stamp))
        self.sent_at = stamp
        self.answered = False
        self.warned = False
        self.last_seen = stamp
        return token

    def take(self, prompt_id: str = "") -> PendingPrompt | None:
        wanted = (prompt_id or "").strip()
        chosen: PendingPrompt | None = None
        if wanted:
            for item in self._pending:
                if not item.answered and item.prompt_id == wanted:
                    chosen = item
                    break
        if chosen is None:
            for item in self._pending:
                if not item.answered:
                    chosen = item
                    break
        if chosen is None:
            self.answered = not self.pending()
            return None
        chosen.answered = True
        self.answered = not any(not item.answered for item in self._pending)
        self._pending = [item for item in self._pending if not item.answered]
        return chosen

    def mark_answered(self, stamp: float | None = None) -> None:
        self.take()
        if stamp:
            self.last_seen = max(self.last_seen, stamp)

    def pending(self, now: float | None = None) -> bool:
        stamp = time.time() if now is None else now
        self._pending = [
            item
            for item in self._pending
            if not item.answered and stamp - item.sent_at <= LATE_REPLY_SECONDS
        ]
        return bool(self._pending)

    def due(self, timeout: float, now: float | None = None) -> bool:
        stamp = time.time() if now is None else now
        if not self.pending(stamp):
            return False
        for item in self._pending:
            if item.answered or item.warned:
                continue
            if stamp - item.sent_at < timeout:
                continue
            item.warned = True
            self.warned = True
            return True
        return False

    def since(self) -> float:
        if self.last_seen:
            return self.last_seen
        return self.sent_at or time.time()


reply_watch = ReplyWatch()
speak_limiter = SpeakLimiter()
