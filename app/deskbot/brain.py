"""Brain clients: OpenAI-compatible chat, or a generic JSON webhook."""

from __future__ import annotations

import json
from typing import Any

import httpx

DEFAULT_TIMEOUT = 45.0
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
        reply = _ask_webhook(prompt, settings, secrets, client)
    else:
        reply = _ask_openai(prompt, settings, secrets, client)
    return _trim_reply(reply)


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
) -> str:
    url = str(settings.get("webhook_url") or "").strip()
    if not url:
        raise BrainError("Webhook URL is empty")
    headers = {"Content-Type": "application/json"}
    secret = secrets.get("webhook_secret") or ""
    header_name = str(settings.get("webhook_header_name") or "X-Deskbot-Secret")
    if secret:
        headers[header_name] = secret
    response = _post_raw(url, {"text": text}, headers, client)
    body = response.text.strip()
    if not body:
        raise BrainError("Webhook returned an empty reply")
    content_type = response.headers.get("content-type", "")
    if "json" in content_type or body.startswith("{") or body.startswith("["):
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            return body
        extracted = _extract_text(parsed)
        if extracted:
            return extracted
        raise BrainError("Webhook JSON did not contain speakable text")
    return body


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
    response = _post_raw(url, payload, headers, client)
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        raise BrainError("Brain returned non-JSON") from exc
    if not isinstance(data, dict):
        raise BrainError("Brain returned a non-object JSON payload")
    return data


def _post_raw(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    client: httpx.Client | None,
) -> httpx.Response:
    own_client = client is None
    http = client or httpx.Client(timeout=DEFAULT_TIMEOUT)
    try:
        response = http.post(url, json=payload, headers=headers)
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
