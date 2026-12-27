"""Settings web UI and JSON API."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from kosmo_desk_voice import audio
from kosmo_desk_voice.auth import (
    auth_mode,
    create_session,
    password_is_set,
    session_valid,
    set_password,
    verify_password,
)
from kosmo_desk_voice.config import public_settings, save_secrets, save_settings
from kosmo_desk_voice.pipeline import pipeline

STATIC_DIR = Path(__file__).resolve().parent / "static"
COOKIE = "kosmo_session"

app = FastAPI(title="Kosmo Desk Voice", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class PasswordBody(BaseModel):
    password: str = Field(min_length=8, max_length=200)


class SettingsBody(BaseModel):
    brain: str | None = None
    openai_base_url: str | None = None
    openai_model: str | None = None
    openai_api_key: str | None = None
    webhook_url: str | None = None
    webhook_header_name: str | None = None
    webhook_secret: str | None = None
    system_prompt: str | None = None
    wake_enabled: bool | None = None
    wake_phrase: str | None = None
    capture_device: str | None = None
    playback_device: str | None = None
    volume: int | None = None
    clear_openai_api_key: bool = False
    clear_webhook_secret: bool = False


@app.on_event("startup")
def _startup() -> None:
    from kosmo_desk_voice.config import data_dir

    root = data_dir()
    probe = root / ".write_test"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise RuntimeError(f"DATA_DIR {root} is not writable by uid 1000: {exc}") from exc
    pipeline.start()


@app.on_event("shutdown")
def _shutdown() -> None:
    pipeline.stop()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/session")
def session_state(request: Request) -> dict[str, Any]:
    mode = auth_mode()
    if mode == "umbrel":
        return {"auth_mode": mode, "needs_setup": False, "authenticated": True}
    needs_setup = not password_is_set()
    authed = (not needs_setup) and session_valid(request.cookies.get(COOKIE))
    return {"auth_mode": mode, "needs_setup": needs_setup, "authenticated": authed}


@app.post("/api/setup")
def setup(body: PasswordBody, response: Response) -> dict[str, bool]:
    if auth_mode() != "standalone":
        raise HTTPException(400, "Setup is only used in standalone mode")
    if password_is_set():
        raise HTTPException(400, "Password already set")
    try:
        set_password(body.password)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    token = create_session()
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax")
    return {"ok": True}


@app.post("/api/login")
def login(body: PasswordBody, response: Response) -> dict[str, bool]:
    if auth_mode() != "standalone":
        return {"ok": True}
    if not password_is_set():
        raise HTTPException(400, "Set a password first")
    if not verify_password(body.password):
        raise HTTPException(401, "Wrong password")
    token = create_session()
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax")
    return {"ok": True}


@app.get("/api/status")
def status(request: Request) -> dict[str, Any]:
    _require_auth(request)
    return pipeline.snapshot()


@app.get("/api/settings")
def get_settings(request: Request) -> dict[str, Any]:
    _require_auth(request)
    return public_settings()


@app.post("/api/settings")
def post_settings(body: SettingsBody, request: Request) -> dict[str, Any]:
    _require_auth(request)
    payload = body.model_dump(exclude_none=True)
    secrets_update: dict[str, Any] = {}
    if body.clear_openai_api_key:
        secrets_update["openai_api_key"] = None
    elif body.openai_api_key:
        secrets_update["openai_api_key"] = body.openai_api_key
    if body.clear_webhook_secret:
        secrets_update["webhook_secret"] = None
    elif body.webhook_secret:
        secrets_update["webhook_secret"] = body.webhook_secret
    settings_update = {
        key: value
        for key, value in payload.items()
        if key
        not in {
            "openai_api_key",
            "webhook_secret",
            "clear_openai_api_key",
            "clear_webhook_secret",
        }
    }
    if settings_update:
        save_settings(settings_update)
    if secrets_update:
        save_secrets(secrets_update)
    return public_settings()


@app.get("/api/devices")
def devices(request: Request) -> dict[str, Any]:
    _require_auth(request)
    return {
        "capture": audio.list_devices("capture"),
        "playback": audio.list_devices("playback"),
        "auto_capture": audio.pick_usb_device("capture"),
        "auto_playback": audio.pick_usb_device("playback"),
    }


@app.post("/api/talk")
def talk(request: Request) -> dict[str, str]:
    _require_auth(request)
    try:
        return pipeline.run_turn("ptt")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, str(exc)) from exc


@app.post("/api/test-mic")
def test_mic(request: Request) -> dict[str, Any]:
    _require_auth(request)
    try:
        return pipeline.test_mic()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, str(exc)) from exc


@app.post("/api/test-speaker")
def test_speaker(request: Request) -> dict[str, Any]:
    _require_auth(request)
    try:
        return pipeline.test_speaker()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, str(exc)) from exc


def _require_auth(request: Request) -> None:
    if auth_mode() == "umbrel":
        return
    if not password_is_set():
        raise HTTPException(401, "Set a password first")
    if not session_valid(request.cookies.get(COOKIE)):
        raise HTTPException(401, "Login required")


@app.exception_handler(HTTPException)
def _http_error(_request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


def main() -> None:
    import uvicorn

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run("kosmo_desk_voice.server:app", host=host, port=port, log_level="info")
