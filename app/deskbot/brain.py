"""Brain clients: OpenAI-compatible chat, or a generic JSON webhook."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import httpx

from deskbot.config import DEFAULT_HMAC_HEADER, DEFAULT_WEBHOOK_HEADER
from deskbot.ntfy import ensure_topic, reply_url, reply_watch
from deskbot.routing import BOT_SENT_REPLY, route_utterance

DEFAULT_TIMEOUT = 45.0
WEBHOOK_TIMEOUT = 15.0
MAX_REPLY_CHARS = 600


class BrainError(RuntimeError):
    pass


def ask_brain(
    text: str,
    settings: dict[str, Any],
    secrets: dict[str, str],
    client: httpx.Client | None = None,
) -> str:
    prompt = (text or "").strip()
    if not prompt:
        raise BrainError("Nothing to send to the brain")
    brain = settings.get("brain") or "openai"
    if brain == "webhook":
        reply = _ask_webhook(prompt, settings, secrets, client, speak_reply=True)
    else:
        reply = _ask_openai(prompt, settings, secrets, client)
    return _trim_reply(reply)


def handle_utterance(
    text: str,
    settings: dict[str, Any],
    secrets: dict[str, str],
    client: httpx.Client | None = None,
) -> str:
    """Send speech to the bot by default, or to the fallback brain."""
    prompt = (text or "").strip()
    if not prompt:
        raise BrainError("Nothing to send to the brain")
    destination, payload = route_utterance(prompt, settings, secrets)
    if destination == "missing":
        return payload
    if destination == "brain":
        return ask_brain(payload, {**settings, "brain": "openai"}, secrets, client)
    topic = secrets.get("ntfy_topic") or ensure_topic()
    _ask_webhook(
        payload,
        settings,
        secrets,
        client,
        speak_reply=False,
        reply_to=reply_url(topic, settings),
    )
    reply_watch.mark_sent()
    return BOT_SENT_REPLY


def _ask_openai(
    text: str,
    settings: dict[str, Any],
    secrets: dict[str, str],
    client: httpx.Client | None,
) -> str:
    base = str(settings.get("openai_base_url") or "").rstrip("/")
    model = str(settings.get("openai_model") or "").strip()
    if not base:
        raise BrainError("OpenAI-compatible base URL is empty")
    if not model:
        raise BrainError("Model name is empty")
    url = f"{base}/chat/completions"
    headers = {"Content-Type": "application/json"}
    api_key = secrets.get("openai_api_key") or ""
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": settings.get("system_prompt") or ""},
            {"role": "user", "content": text},
        ],
        "temperature": 0.4,
        "max_tokens": 120,
    }
    data = _post_json(url, payload, headers, client)
    try:
        reply = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise BrainError("Chat endpoint returned an unexpected payload") from exc
    if not isinstance(reply, str) or not reply.strip():
        raise BrainError("Chat endpoint returned an empty reply")
    return reply.strip()


def _ask_webhook(
    text: str,
    settings: dict[str, Any],
    secrets: dict[str, str],
    client: httpx.Client | None,
    speak_reply: bool,
    reply_to: str = "",
) -> str:
    url = str(settings.get("webhook_url") or "").strip()
    if not url:
        raise BrainError("Webhook URL is empty")
    payload = {"text": text}
    if reply_to:
        payload["reply_to"] = reply_to
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    _apply_webhook_auth(headers, body, settings, secrets)
    response = _post_raw(url, body, headers, client, timeout=WEBHOOK_TIMEOUT)
    if not speak_reply:
        return BOT_SENT_REPLY
    raw = response.text.strip()
    if not raw:
        raise BrainError("Webhook returned an empty reply")
    content_type = response.headers.get("content-type", "")
    if "json" in content_type or raw.startswith("{") or raw.startswith("["):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return raw
        extracted = _extract_text(parsed)
        if extracted:
            return extracted
        raise BrainError("Webhook JSON did not contain speakable text")
    return raw


def _apply_webhook_auth(
    headers: dict[str, str],
    body: bytes,
    settings: dict[str, Any],
    secrets: dict[str, str],
) -> None:
    secret = secrets.get("webhook_secret") or ""
    if not secret:
        return
    mode = str(settings.get("webhook_auth_mode") or "header").strip().lower()
    if mode == "hmac":
        digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        headers[DEFAULT_HMAC_HEADER] = f"sha256={digest}"
        return
    header_name = str(settings.get("webhook_header_name") or DEFAULT_WEBHOOK_HEADER).strip()
    header_name = header_name or DEFAULT_WEBHOOK_HEADER
    value = secret
    if header_name.lower() == "authorization" and not secret.lower().startswith("bearer "):
        value = f"Bearer {secret}"
    headers[header_name] = value


def _extract_text(parsed: Any) -> str:
    if isinstance(parsed, str):
        return parsed.strip()
    if isinstance(parsed, dict):
        for key in ("text", "reply", "message", "response", "output", "content"):
            value = parsed.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    client: httpx.Client | None,
) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    response = _post_raw(url, body, headers, client)
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        raise BrainError("Brain returned non-JSON") from exc
    if not isinstance(data, dict):
        raise BrainError("Brain returned a non-object JSON payload")
    return data


def _post_raw(
    url: str,
    body: bytes,
    headers: dict[str, str],
    client: httpx.Client | None,
    timeout: float = DEFAULT_TIMEOUT,
) -> httpx.Response:
    own_client = client is None
    http = client or httpx.Client(timeout=timeout)
    try:
        response = http.post(url, content=body, headers=headers)
    except httpx.HTTPError as exc:
        raise BrainError(f"Brain request failed: {exc}") from exc
    finally:
        if own_client:
            http.close()
    if response.status_code >= 400:
        raise BrainError(f"Brain HTTP {response.status_code}")
    return response


def _trim_reply(reply: str) -> str:
    cleaned = " ".join(reply.replace("\n", " ").split())
    if len(cleaned) > MAX_REPLY_CHARS:
        cleaned = cleaned[: MAX_REPLY_CHARS - 1].rstrip() + "…"
    return cleaned
