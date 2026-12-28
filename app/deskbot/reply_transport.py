"""Modular reply transports. Add a transport here; pipeline.py only delivers text."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from typing import Any, Callable, Protocol
from urllib.parse import urlparse

import httpx

from deskbot.config import load_secrets, load_settings
from deskbot.ntfy import (
    DEFAULT_NTFY_SERVER,
    accept_message,
    parse_event,
    reply_url,
    reply_watch,
    spoken_text,
    subscribe_url,
)
from deskbot.sign import SIGNATURE_HEADER, verify_signature

TRANSPORT_DIRECT = "direct"
TRANSPORT_NTFY = "ntfy"
REPLY_PATH = "/api/reply"
MAX_REPLY_BODY = 8192

ReplyHandler = Callable[["ReplyEvent"], None]


@dataclass(frozen=True)
class ReplyEvent:
    text: str
    prompt_id: str = ""
    source: str = ""


class ReplyTransport(Protocol):
    id: str
    label: str

    def configured(self, settings: dict[str, Any], secrets: dict[str, str]) -> bool: ...

    def webhook_fields(self, settings: dict[str, Any], secrets: dict[str, str]) -> dict[str, str]: ...

    def listen(self, stop: threading.Event, handler: ReplyHandler) -> None: ...


def normalize_transport(value: Any) -> str:
    chosen = str(value or "").strip().lower()
    if chosen == TRANSPORT_DIRECT:
        return TRANSPORT_DIRECT
    return TRANSPORT_NTFY


def clean_reply_base_url(value: Any) -> str:
    raw = str(value or "").strip().rstrip("/")
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    if parsed.username or parsed.password:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"


class DirectHttpTransport:
    """Signed POST /api/reply. The HTTP server receives it; this adapter only describes the route."""

    id = TRANSPORT_DIRECT
    label = "Direct HTTP"

    def configured(self, settings: dict[str, Any], secrets: dict[str, str]) -> bool:
        return bool(secrets.get("webhook_secret"))

    def webhook_fields(self, settings: dict[str, Any], secrets: dict[str, str]) -> dict[str, str]:
        fields = {"reply_path": REPLY_PATH, "reply_transport": TRANSPORT_DIRECT}
        base = clean_reply_base_url(settings.get("reply_base_url"))
        if base:
            fields["reply_to"] = f"{base}{REPLY_PATH}"
        return fields

    def listen(self, stop: threading.Event, handler: ReplyHandler) -> None:
        stop.wait(2)


class NtfyTransport:
    id = TRANSPORT_NTFY
    label = "ntfy relay"

    def configured(self, settings: dict[str, Any], secrets: dict[str, str]) -> bool:
        return bool(secrets.get("ntfy_topic"))

    def webhook_fields(self, settings: dict[str, Any], secrets: dict[str, str]) -> dict[str, str]:
        topic = ""
        # Topic lives in secrets; callers pass secrets separately when posting.
        return {"reply_transport": TRANSPORT_NTFY, "reply_to": reply_url(topic, settings) if topic else ""}

    def webhook_fields_with_topic(
        self,
        settings: dict[str, Any],
        topic: str,
    ) -> dict[str, str]:
        return {
            "reply_transport": TRANSPORT_NTFY,
            "reply_to": reply_url(topic, settings),
        }

    def listen(self, stop: threading.Event, handler: ReplyHandler) -> None:
        delay = 1.0
        while not stop.is_set():
            settings = load_settings()
            secrets = load_secrets()
            topic = secrets.get("ntfy_topic") or ""
            if normalize_transport(settings.get("reply_transport")) != TRANSPORT_NTFY or not topic:
                stop.wait(2)
                return
            url = subscribe_url(topic, settings, since=reply_watch.since())
            try:
                timeout = httpx.Timeout(connect=10.0, read=90.0, write=10.0, pool=10.0)
                with httpx.Client(timeout=timeout) as client:
                    with client.stream("GET", url) as response:
                        response.raise_for_status()
                        delay = 1.0
                        for line in response.iter_lines():
                            if stop.is_set():
                                return
                            if normalize_transport(load_settings().get("reply_transport")) != TRANSPORT_NTFY:
                                return
                            if not reply_watch.pending():
                                continue
                            event = parse_event(line)
                            text = accept_message(event, reply_watch.since())
                            if not text:
                                continue
                            prompt_id = ""
                            if isinstance(event, dict):
                                prompt_id = str(event.get("prompt_id") or event.get("request_id") or "")
                            handler(ReplyEvent(text=text, prompt_id=prompt_id, source=TRANSPORT_NTFY))
            except Exception:
                pass
            if stop.is_set():
                return
            stop.wait(delay)
            delay = min(delay * 2, 30.0)


_TRANSPORTS: dict[str, ReplyTransport] = {
    TRANSPORT_DIRECT: DirectHttpTransport(),
    TRANSPORT_NTFY: NtfyTransport(),
}


def register_transport(transport: ReplyTransport) -> None:
    """Register another reply transport without changing the voice pipeline."""
    _TRANSPORTS[transport.id] = transport


def get_transport(settings: dict[str, Any] | None = None) -> ReplyTransport:
    settings = settings or load_settings()
    chosen = normalize_transport(settings.get("reply_transport"))
    return _TRANSPORTS.get(chosen) or _TRANSPORTS[TRANSPORT_NTFY]


def transport_choices() -> list[dict[str, str]]:
    return [{"id": item.id, "label": item.label} for item in _TRANSPORTS.values()]


def webhook_reply_fields(
    settings: dict[str, Any],
    secrets: dict[str, str],
) -> dict[str, str]:
    transport = get_transport(settings)
    if isinstance(transport, NtfyTransport):
        topic = secrets.get("ntfy_topic") or ""
        if not topic:
            raise RuntimeError("ntfy reply topic is missing")
        return transport.webhook_fields_with_topic(settings, topic)
    return transport.webhook_fields(settings, secrets)


def parse_direct_reply(body: bytes) -> ReplyEvent:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Reply body must be JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("Reply body must be a JSON object")
    text = spoken_text(payload.get("text") if isinstance(payload.get("text"), str) else payload.get("message"))
    if not text:
        raise ValueError("Reply text is empty")
    prompt_id = str(payload.get("prompt_id") or payload.get("request_id") or "").strip()
    return ReplyEvent(text=text, prompt_id=prompt_id, source=TRANSPORT_DIRECT)


def authenticate_direct_reply(secret: str, body: bytes, header: str) -> bool:
    return verify_signature(secret, body, header)


def ntfy_server_or_default(settings: dict[str, Any]) -> str:
    raw = str(settings.get("ntfy_server") or "").strip()
    return raw or DEFAULT_NTFY_SERVER


# Re-export for the HTTP endpoint.
__all__ = [
    "MAX_REPLY_BODY",
    "REPLY_PATH",
    "SIGNATURE_HEADER",
    "TRANSPORT_DIRECT",
    "TRANSPORT_NTFY",
    "ReplyEvent",
    "authenticate_direct_reply",
    "clean_reply_base_url",
    "get_transport",
    "normalize_transport",
    "parse_direct_reply",
    "register_transport",
    "transport_choices",
    "webhook_reply_fields",
]
