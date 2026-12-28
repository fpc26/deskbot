"""Settings web UI and JSON API."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from deskbot import audio
from deskbot.auth import (
    auth_mode,
    clear_password,
    create_session,
    password_is_set,
    session_valid,
    set_password,
    verify_password,
)
from deskbot.config import public_settings, save_secrets, save_settings
from deskbot.ntfy import bot_connect_message, ensure_topic, regenerate_topic
from deskbot.paste import PasteError, parse_bot_paste
from deskbot.pipeline import READY_PHRASE, pipeline
from deskbot.setupinfo import print_setup_banner, qr_svg, request_setup_url, setup_url

STATIC_DIR = Path(__file__).resolve().parent / "static"
COOKIE = "deskbot_session"

app = FastAPI(title="Deskbot", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class PasswordBody(BaseModel):
    password: str = Field(min_length=8, max_length=200)


class KeyBody(BaseModel):
    openai_api_key: str = Field(min_length=8, max_length=400)


class BotPasteBody(BaseModel):
    paste: str = Field(min_length=8, max_length=8000)


class LocalBrainBody(BaseModel):
    openai_base_url: str = Field(min_length=8, max_length=300)
    openai_model: str = Field(min_length=1, max_length=120)
    openai_api_key: str | None = None


class SettingsBody(BaseModel):
    brain: str | None = None
    openai_base_url: str | None = None
    openai_model: str | None = None
    openai_api_key: str | None = None
    webhook_url: str | None = None
    webhook_header_name: str | None = None
    webhook_secret: str | None = None
    webhook_auth_mode: str | None = None
    bot_name: str | None = None
    local_phrase: str | None = None
    local_brain_enabled: bool | None = None
    ntfy_server: str | None = None
    reply_timeout_seconds: int | None = None
    reply_chime: bool | None = None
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
    from deskbot.config import data_dir

    root = data_dir()
    probe = root / ".write_test"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise RuntimeError(f"DATA_DIR {root} is not writable by uid 1000: {exc}") from exc
    print_setup_banner(setup_url())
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


@app.get("/setup-qr.svg")
def setup_qr(request: Request) -> Response:
    url = request_setup_url({key.lower(): value for key, value in request.headers.items()})
    return Response(content=qr_svg(url), media_type="image/svg+xml")


@app.get("/api/setup-info")
def setup_info(request: Request) -> dict[str, str]:
    url = request_setup_url({key.lower(): value for key, value in request.headers.items()})
    return {"setup_url": url}


@app.get("/api/session")
def session_state(request: Request) -> dict[str, Any]:
    mode = auth_mode()
    settings = public_settings()
    if mode == "umbrel":
        return {
            "auth_mode": mode,
            "needs_setup": False,
            "needs_password": False,
            "authenticated": True,
            "key_set": settings["openai_api_key_set"],
            "bot_connected": settings["bot_connected"],
            "ready": settings["ready"],
        }
    needs_password = password_is_set()
    authed = (not needs_password) or session_valid(request.cookies.get(COOKIE))
    return {
        "auth_mode": mode,
        "needs_setup": False,
        "needs_password": needs_password and not authed,
        "authenticated": authed,
        "key_set": bool(settings["openai_api_key_set"]) if authed else False,
        "bot_connected": bool(settings["bot_connected"]) if authed else False,
        "ready": bool(settings["ready"]) if authed else False,
        "password_set": needs_password,
    }


@app.post("/api/setup")
@app.post("/api/password")
def setup(body: PasswordBody, request: Request, response: Response) -> dict[str, bool]:
    if auth_mode() != "standalone":
        raise HTTPException(400, "A settings password is only used in standalone mode")
    if password_is_set():
        _require_auth(request)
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
        return {"ok": True}
    if not verify_password(body.password):
        raise HTTPException(401, "Wrong password")
    token = create_session()
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax")
    return {"ok": True}


@app.post("/api/password/clear")
def password_clear(request: Request) -> dict[str, bool]:
    _require_auth(request)
    if auth_mode() != "standalone":
        raise HTTPException(400, "A settings password is only used in standalone mode")
    clear_password()
    return {"ok": True}


@app.get("/api/status")
def status(request: Request) -> dict[str, Any]:
    _require_auth(request)
    return pipeline.snapshot()


@app.get("/api/settings")
def get_settings(request: Request) -> dict[str, Any]:
    _require_auth(request)
    return public_settings()


@app.post("/api/setup-key")
def setup_key(body: KeyBody, request: Request) -> dict[str, Any]:
    _require_auth(request)
    key = body.openai_api_key.strip()
    if not key:
        raise HTTPException(400, "Paste your xAI API key")
    save_secrets({"openai_api_key": key})
    save_settings({"brain": "openai", "openai_base_url": "https://api.x.ai/v1"})
    spoken = False
    try:
        pipeline.speak_text(READY_PHRASE)
        spoken = True
    except Exception:
        spoken = False
    payload = public_settings()
    payload["spoken"] = spoken
    return payload


@app.get("/api/bot-message")
def bot_message(request: Request) -> dict[str, str]:
    _require_auth(request)
    from deskbot.config import load_settings

    topic = ensure_topic()
    return {"bot_connect_message": bot_connect_message(topic, load_settings())}


@app.post("/api/ntfy/regenerate")
def ntfy_regenerate(request: Request) -> dict[str, Any]:
    _require_auth(request)
    regenerate_topic()
    return public_settings()


@app.post("/api/setup-local")
def setup_local(body: LocalBrainBody, request: Request) -> dict[str, Any]:
    _require_auth(request)
    save_settings(
        {
            "brain": "openai",
            "local_brain_enabled": True,
            "openai_base_url": body.openai_base_url,
            "openai_model": body.openai_model,
        }
    )
    if body.openai_api_key:
        save_secrets({"openai_api_key": body.openai_api_key})
    spoken = False
    try:
        pipeline.speak_text(READY_PHRASE)
        spoken = True
    except Exception:
        spoken = False
    payload = public_settings()
    payload["spoken"] = spoken
    return payload


@app.post("/api/connect-bot")
def connect_bot(body: BotPasteBody, request: Request) -> dict[str, Any]:
    _require_auth(request)
    try:
        parsed = parse_bot_paste(body.paste)
    except PasteError as exc:
        raise HTTPException(400, str(exc)) from exc
    ensure_topic()
    save_settings(
        {
            "webhook_url": parsed["webhook_url"],
            "webhook_header_name": parsed["webhook_header_name"],
            "webhook_auth_mode": parsed["webhook_auth_mode"],
        }
    )
    if parsed.get("webhook_secret"):
        save_secrets({"webhook_secret": parsed["webhook_secret"]})
    spoken = False
    try:
        pipeline.speak_text(READY_PHRASE)
        spoken = True
    except Exception:
        spoken = False
    payload = public_settings()
    payload["spoken"] = spoken
    return payload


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
        return
    if not session_valid(request.cookies.get(COOKIE)):
        raise HTTPException(401, "Login required")


@app.exception_handler(HTTPException)
def _http_error(_request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


def main() -> None:
    import uvicorn

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run("deskbot.server:app", host=host, port=port, log_level="info")
