"""Send spoken requests to the connected Grok Bot webhook."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

from deskbot.ntfy import ensure_connect_secrets, reply_watch
from deskbot.reply_transport import webhook_reply_fields
from deskbot.routing import BOT_SENT_REPLY, CONNECT_TEST_TEXT, route_utterance
from deskbot.sign import signature_header

DEFAULT_TIMEOUT = 45.0
WEBHOOK_TIMEOUT = 15.0
MAX_REPLY_CHARS = 600


class BrainError(RuntimeError):
    pass


def openai_brain_enabled() -> bool:
    return os.environ.get("DESKBOT_OPENAI_BRAIN", "").strip() in ("1", "true", "yes")


def ask_brain(
    text: str,
    settings: dict[str, Any],
    secrets: dict[str, str],
    client: httpx.Client | None = None,
) -> str:
    """Undocumented OpenAI-compatible path, used only when DESKBOT_OPENAI_BRAIN is set."""
    prompt = (text or "").strip()
    if not prompt:
        raise BrainError("Nothing to send to the brain")
    if not openai_brain_enabled():
        raise BrainError("Connect my Grok Bot first.")
    return _trim_reply(_ask_openai(prompt, settings, secrets, client))


def handle_utterance(
    text: str,
    settings: dict[str, Any],
    secrets: dict[str, str],
    client: httpx.Client | None = None,
) -> str:
    """Send every utterance to the bot and return the immediate spoken confirmation."""
    prompt = (text or "").strip()
    if not prompt:
        raise BrainError("Nothing to send to the bot")
    destination, payload = route_utterance(prompt, settings)
    if destination == "missing":
        if openai_brain_enabled():
            return ask_brain(prompt, settings, secrets, client)
        return payload
    post_bot_request(payload, settings, secrets, client, user_text=prompt)
    return BOT_SENT_REPLY


def post_bot_request(
    text: str,
    settings: dict[str, Any],
    secrets: dict[str, str],
    client: httpx.Client | None = None,
    user_text: str = "",
    prompt_id: str = "",
) -> str:
    stored = dict(secrets)
    if not stored.get("webhook_secret"):
        stored.update(ensure_connect_secrets())
    url = str(settings.get("webhook_url") or "").strip()
    if not url:
        raise BrainError("Webhook URL is empty")
    secret = stored.get("webhook_secret") or ""
    if not secret:
        raise BrainError("Deskbot signing secret is missing")
    try:
        reply_fields = webhook_reply_fields(settings, stored)
    except RuntimeError as exc:
        stored.update(ensure_connect_secrets())
        try:
            reply_fields = webhook_reply_fields(settings, stored)
        except RuntimeError:
            raise BrainError(str(exc)) from exc
    token = reply_watch.mark_sent(prompt_id=prompt_id, user=user_text or text)
    payload = {"text": text, "prompt_id": token}
    payload.update(reply_fields)
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    headers.update(signature_header(secret, body))
    try:
        _post_raw(url, body, headers, client, timeout=WEBHOOK_TIMEOUT)
    except Exception:
        reply_watch.take(token)
        raise
    return token


def send_connect_test(
    settings: dict[str, Any],
    secrets: dict[str, str],
    client: httpx.Client | None = None,
) -> None:
    post_bot_request(CONNECT_TEST_TEXT, settings, secrets, client, user_text=CONNECT_TEST_TEXT)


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
        raise BrainError(f"Bot request failed: {exc}") from exc
    finally:
        if own_client:
            http.close()
    if response.status_code >= 400:
        raise BrainError(f"Bot HTTP {response.status_code}")
    return response


def _trim_reply(reply: str) -> str:
    cleaned = " ".join(reply.replace("\n", " ").split())
    if len(cleaned) > MAX_REPLY_CHARS:
        cleaned = cleaned[: MAX_REPLY_CHARS - 1].rstrip() + "…"
    return cleaned
