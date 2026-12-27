"""Forgiving parser for a Grok Bot webhook paste."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

from deskbot.config import DEFAULT_HMAC_HEADER, DEFAULT_WEBHOOK_HEADER

_URL_RE = re.compile(r"https?://[^\s<>'\"\\]+", re.IGNORECASE)
_AUTH_BEARER_RE = re.compile(
    r"authorization\s*[:=]\s*(?:bearer\s+)?([^\s,;]+)",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"\bbearer\s+([^\s,;]+)", re.IGNORECASE)
_HEADER_LINE_RE = re.compile(
    r"\b([A-Za-z][A-Za-z0-9_-]{1,60})\s*[:=]\s*([^\s,;]+)",
)
_LABELED_SECRET_RE = re.compile(
    r"(?:^|[\s,;])(?:webhook\s+)?(?:secret|key|token|password)\s*[:=]\s*([^\s,;]+)",
    re.IGNORECASE,
)
_HMAC_HINT_RE = re.compile(
    r"\b(hmac|sha256|signature|x-hub-signature|x-deskbot-signature)\b",
    re.IGNORECASE,
)
_HEADER_NAME_RE = re.compile(
    r"(?:header(?:\s+name)?|secret\s+header)\s*[:=]\s*([A-Za-z][A-Za-z0-9_-]{1,60})",
    re.IGNORECASE,
)
_SKIP_HEADER_NAMES = {
    "http",
    "https",
    "url",
    "post",
    "get",
    "webhook",
    "authorization",
    "content-type",
    "content",
    "type",
    "json",
    "text",
    "bearer",
    "header",
    "secret",
    "key",
    "token",
    "password",
    "mode",
    "hmac",
    "sha256",
}


class PasteError(ValueError):
    pass


def parse_bot_paste(raw: str) -> dict[str, str]:
    """Extract webhook URL, secret, header name, and auth mode from a paste.

    Accepts a URL alone, a URL plus secret, an Authorization header line, JSON,
    or a messy block that contains those pieces.
    """
    text = (raw or "").strip()
    if not text:
        raise PasteError("Paste the webhook URL, and the secret if the bot sent one.")

    found: dict[str, str] = {
        "webhook_url": "",
        "webhook_secret": "",
        "webhook_header_name": "",
        "webhook_auth_mode": "header",
    }
    _from_json(text, found)
    _from_text(text, found)

    url = found["webhook_url"].rstrip(").,]>\"'")
    if not url or not _looks_like_url(url):
        raise PasteError("Could not find a webhook URL in that paste.")
    found["webhook_url"] = url

    if _HMAC_HINT_RE.search(text) or found["webhook_auth_mode"] == "hmac":
        found["webhook_auth_mode"] = "hmac"
        if not found["webhook_header_name"]:
            found["webhook_header_name"] = DEFAULT_HMAC_HEADER
    elif not found["webhook_header_name"]:
        found["webhook_header_name"] = (
            DEFAULT_WEBHOOK_HEADER if found["webhook_secret"] else DEFAULT_WEBHOOK_HEADER
        )

    secret = found["webhook_secret"].strip().strip("\"'")
    if secret.lower().startswith("bearer "):
        secret = secret[7:].strip()
        if not found["webhook_header_name"] or found["webhook_header_name"] == DEFAULT_HMAC_HEADER:
            found["webhook_header_name"] = DEFAULT_WEBHOOK_HEADER
    found["webhook_secret"] = secret
    return found


def _from_json(text: str, found: dict[str, str]) -> None:
    candidates = [text]
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            _take_mapping(parsed, found)
            return


def _take_mapping(parsed: dict[str, Any], found: dict[str, str]) -> None:
    for key, value in parsed.items():
        lowered = str(key).strip().lower().replace("-", "_")
        if isinstance(value, dict):
            _take_mapping(value, found)
            continue
        if not isinstance(value, str) or not value.strip():
            continue
        item = value.strip()
        if lowered in {"url", "webhook_url", "webhook", "post_to", "post", "endpoint"}:
            if _looks_like_url(item):
                found["webhook_url"] = item
        elif lowered in {"secret", "key", "token", "webhook_secret", "webhook_key"}:
            found["webhook_secret"] = item
        elif lowered in {"header", "header_name", "webhook_header_name", "secret_header"}:
            if ":" in item:
                name, rest = item.split(":", 1)
                found["webhook_header_name"] = name.strip()
                rest = rest.strip()
                if rest.lower().startswith("bearer "):
                    rest = rest[7:].strip()
                if rest:
                    found["webhook_secret"] = rest
            else:
                found["webhook_header_name"] = item
        elif lowered in {"authorization"}:
            found["webhook_header_name"] = DEFAULT_WEBHOOK_HEADER
            found["webhook_secret"] = item
        elif lowered in {"auth_mode", "mode", "webhook_auth_mode"}:
            if "hmac" in item.lower() or "sign" in item.lower():
                found["webhook_auth_mode"] = "hmac"


def _from_text(text: str, found: dict[str, str]) -> None:
    if not found["webhook_url"]:
        match = _URL_RE.search(text)
        if match:
            found["webhook_url"] = match.group(0)

    header_name = _HEADER_NAME_RE.search(text)
    if header_name and not found["webhook_header_name"]:
        found["webhook_header_name"] = header_name.group(1)

    auth = _AUTH_BEARER_RE.search(text)
    if auth:
        found["webhook_header_name"] = found["webhook_header_name"] or DEFAULT_WEBHOOK_HEADER
        if not found["webhook_secret"]:
            found["webhook_secret"] = auth.group(1)
    elif not found["webhook_secret"]:
        bearer = _BEARER_RE.search(text)
        if bearer:
            found["webhook_header_name"] = found["webhook_header_name"] or DEFAULT_WEBHOOK_HEADER
            found["webhook_secret"] = bearer.group(1)

    if not found["webhook_secret"]:
        labeled = _LABELED_SECRET_RE.search(text)
        if labeled:
            found["webhook_secret"] = labeled.group(1)

    for match in _HEADER_LINE_RE.finditer(text):
        name, value = match.group(1), match.group(2)
        if name.lower() in _SKIP_HEADER_NAMES:
            continue
        if value.lower().startswith("http"):
            continue
        if name.lower().startswith("x-") or "secret" in name.lower() or "signature" in name.lower():
            found["webhook_header_name"] = name
            if not found["webhook_secret"]:
                found["webhook_secret"] = value
            if "signature" in name.lower() or "hmac" in name.lower():
                found["webhook_auth_mode"] = "hmac"
            break

    if not found["webhook_secret"]:
        leftover = _URL_RE.sub(" ", text)
        tokens = [
            token.strip(".,;:\"'()[]")
            for token in leftover.split()
            if _looks_like_secret(token.strip(".,;:\"'()[]"))
        ]
        if len(tokens) == 1:
            found["webhook_secret"] = tokens[0]


def _looks_like_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _looks_like_secret(token: str) -> bool:
    if len(token) < 8 or _looks_like_url(token):
        return False
    if token.lower() in {"authorization", "webhook", "deskbot", "bearer"}:
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9._\-+/=]+", token))
