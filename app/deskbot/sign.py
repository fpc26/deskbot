"""Stripe-style webhook signatures for Deskbot requests."""

from __future__ import annotations

import hashlib
import hmac
import time

SIGNATURE_HEADER = "X-Deskbot-Signature"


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
