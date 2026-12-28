"""Stripe-style webhook signatures for Deskbot requests."""

from __future__ import annotations

import hashlib
import hmac
import time

SIGNATURE_HEADER = "X-Deskbot-Signature"
MAX_SKEW_SECONDS = 300


def sign_body(secret: str, body: bytes, timestamp: int | None = None) -> str:
    """Return `t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">`."""
    stamp = int(time.time()) if timestamp is None else int(timestamp)
    signed = f"{stamp}.".encode("utf-8") + body
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={stamp},v1={digest}"


def signature_header(secret: str, body: bytes, timestamp: int | None = None) -> dict[str, str]:
    if not secret:
        return {}
    return {SIGNATURE_HEADER: sign_body(secret, body, timestamp)}


def parse_signature(header: str) -> tuple[int, str] | None:
    stamp = ""
    digest = ""
    for part in (header or "").split(","):
        key, _, value = part.strip().partition("=")
        if key == "t":
            stamp = value.strip()
        elif key == "v1":
            digest = value.strip().lower()
    if not stamp.isdigit() or len(digest) != 64:
        return None
    try:
        bytes.fromhex(digest)
    except ValueError:
        return None
    return int(stamp), digest


def verify_signature(
    secret: str,
    body: bytes,
    header: str,
    now: float | None = None,
    max_skew: int = MAX_SKEW_SECONDS,
) -> bool:
    """Return True when the header matches the body and is inside the skew window."""
    if not secret or not header:
        return False
    parsed = parse_signature(header)
    if parsed is None:
        return False
    stamp, digest = parsed
    current = time.time() if now is None else now
    if abs(current - stamp) > max_skew:
        return False
    expected = sign_body(secret, body, timestamp=stamp).split("v1=", 1)[1]
    return hmac.compare_digest(expected, digest)
