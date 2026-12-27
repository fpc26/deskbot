"""Standalone settings-page auth. Umbrel mode relies on the app proxy."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path
from typing import Any

from deskbot.config import AUTH_FILE, _read_json, _write_json, data_dir

PBKDF2_ROUNDS = 200_000
SESSION_BYTES = 32


def auth_mode() -> str:
    mode = os.environ.get("AUTH_MODE", "standalone").strip().lower()
    return mode if mode in ("standalone", "umbrel") else "standalone"


def password_is_set(root: Path | None = None) -> bool:
    record = _load_auth(root)
    return bool(record.get("password_hash") and record.get("salt"))


def set_password(password: str, root: Path | None = None) -> None:
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    salt = secrets.token_hex(16)
    digest = _hash_password(password, salt)
    _write_json(
        (root or data_dir()) / AUTH_FILE,
        {"salt": salt, "password_hash": digest, "sessions": []},
        mode=0o600,
    )


def verify_password(password: str, root: Path | None = None) -> bool:
    record = _load_auth(root)
    salt = record.get("salt") or ""
    expected = record.get("password_hash") or ""
    if not salt or not expected:
        return False
    actual = _hash_password(password, salt)
    return hmac.compare_digest(actual, expected)


def create_session(root: Path | None = None) -> str:
    root = root or data_dir()
    record = _load_auth(root)
    token = secrets.token_urlsafe(SESSION_BYTES)
    sessions = list(record.get("sessions") or [])
    sessions.append(_hash_token(token))
    record["sessions"] = sessions[-8:]
    _write_json(root / AUTH_FILE, record, mode=0o600)
    return token


def session_valid(token: str | None, root: Path | None = None) -> bool:
    if not token:
        return False
    record = _load_auth(root)
    hashed = _hash_token(token)
    for item in record.get("sessions") or []:
        if isinstance(item, str) and hmac.compare_digest(item, hashed):
            return True
    return False


def clear_sessions(root: Path | None = None) -> None:
    root = root or data_dir()
    record = _load_auth(root)
    record["sessions"] = []
    if record.get("password_hash"):
        _write_json(root / AUTH_FILE, record, mode=0o600)


def clear_password(root: Path | None = None) -> None:
    path = (root or data_dir()) / AUTH_FILE
    if path.exists():
        path.unlink()


def _load_auth(root: Path | None = None) -> dict[str, Any]:
    stored = _read_json((root or data_dir()) / AUTH_FILE, {})
    return stored if isinstance(stored, dict) else {}


def _hash_password(password: str, salt: str) -> str:
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ROUNDS
    )
    return digest.hex()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
