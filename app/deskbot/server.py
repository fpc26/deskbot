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
from deskbot import __version__
from deskbot.auth import (
    auth_mode,
    clear_password,
    create_session,
    password_is_set,
    session_valid,
    set_password,
    verify_password,
)
from deskbot.brain import BrainError, send_connect_test
from deskbot.config import (
    clear_transcript,
    load_secrets,
    load_settings,
    public_settings,
    save_settings,
)
from deskbot.ntfy import bot_connect_message, ensure_connect_secrets
from deskbot.reply_transport import (
    MAX_REPLY_BODY,
    authenticate_direct_reply,
    parse_direct_reply,
)
from deskbot.paste import PasteError, parse_bot_paste
from deskbot.pipeline import pipeline
from deskbot.setupinfo import print_setup_banner, qr_svg, request_setup_url, setup_url

STATIC_DIR = Path(__file__).resolve().parent / "static"
COOKIE = "deskbot_session"

app = FastAPI(title="Deskbot", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_NO_STORE = {"Cache-Control": "no-store"}


@app.middleware("http")
async def _no_store_ui(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static/") or path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def _index_html() -> str:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    stamp = __version__
    html = html.replace('href="/static/style.css"', f'href="/static/style.css?v={stamp}"')
    html = html.replace('src="/static/copy.js"', f'src="/static/copy.js?v={stamp}"')
    html = html.replace('src="/static/app.js"', f'src="/static/app.js?v={stamp}"')
    return html


class PasswordBody(BaseModel):
    password: str = Field(min_length=8, max_length=200)


class BotPasteBody(BaseModel):
    paste: str = Field(min_length=8, max_length=8000)


class SettingsBody(BaseModel):
    ntfy_server: str | None = None
    reply_transport: str | None = None
    reply_base_url: str | None = None
    reply_timeout_seconds: int | None = None
    wake_phrase: str | None = None
    capture_device: str | None = None
    playback_device: str | None = None
    volume: int | None = None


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
def index() -> Response:
    return Response(content=_index_html(), media_type="text/html", headers=_NO_STORE)


@app.get("/favicon.ico")
def favicon() -> FileResponse:
    return FileResponse(STATIC_DIR / "favicon.ico")


@app.get("/apple-touch-icon.png")
def apple_touch_icon() -> FileResponse:
    return FileResponse(STATIC_DIR / "apple-touch-icon.png")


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


@app.post("/api/connect-start")
def connect_start(request: Request) -> dict[str, str]:
    _require_auth(request)
    secrets = ensure_connect_secrets()
    return {
        "bot_connect_message": bot_connect_message(load_settings()),
        "signing_key": secrets["webhook_secret"],
    }


@app.post("/api/connect-bot")
def connect_bot(body: BotPasteBody, request: Request) -> dict[str, Any]:
    _require_auth(request)
    try:
        parsed = parse_bot_paste(body.paste)
    except PasteError as exc:
        raise HTTPException(400, str(exc)) from exc
    secrets = ensure_connect_secrets()
    settings = load_settings()
    settings["webhook_url"] = parsed["webhook_url"]
    pipeline.connect_test = {
        "state": "waiting",
        "detail": "Waiting for your bot to reply.",
        "warning": parsed.get("warning") or "",
    }
    try:
        send_connect_test(settings, secrets)
    except BrainError as exc:
        pipeline.connect_test = {
            "state": "error",
            "detail": str(exc),
            "warning": parsed.get("warning") or "",
        }
        raise HTTPException(400, f"Could not reach that webhook: {exc}") from exc
    save_settings({"webhook_url": parsed["webhook_url"]})
    payload = public_settings()
    payload["warning"] = parsed.get("warning") or ""
    payload["connect_test"] = dict(pipeline.connect_test)
    return payload


@app.post("/api/disconnect-bot")
def disconnect_bot(request: Request) -> dict[str, Any]:
    _require_auth(request)
    save_settings({"webhook_url": ""})
    pipeline.connect_test = {"state": "idle", "detail": "", "warning": ""}
    return public_settings()


@app.post("/api/settings")
def post_settings(body: SettingsBody, request: Request) -> dict[str, Any]:
    _require_auth(request)
    save_settings(body.model_dump(exclude_none=True))
    return public_settings()


@app.get("/api/devices")
def devices(request: Request) -> dict[str, Any]:
    _require_auth(request)
    return {
        "capture": audio.list_devices("capture"),
        "playback": audio.list_devices("playback"),
        "auto_capture": audio.pick_usb_device("capture"),
        "auto_playback": audio.pick_usb_device("playback"),
        "auto_capture_name": audio.device_label(audio.pick_usb_device("capture"), "capture"),
        "auto_playback_name": audio.device_label(audio.pick_usb_device("playback"), "playback"),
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


@app.post("/api/stop-audio")
def stop_audio(request: Request) -> dict[str, bool]:
    _require_auth(request)
    return pipeline.stop_audio()


@app.post("/api/clear-history")
def clear_history(request: Request) -> dict[str, Any]:
    _require_auth(request)
    return {"ok": True, "transcript": clear_transcript()}


@app.post("/api/reply")
async def api_reply(request: Request) -> dict[str, Any]:
    length = request.headers.get("content-length") or ""
    if length.isdigit() and int(length) > MAX_REPLY_BODY:
        raise HTTPException(413, "Reply is too large")
    body = await request.body()
    if len(body) > MAX_REPLY_BODY:
        raise HTTPException(413, "Reply is too large")
    secret = load_secrets().get("webhook_secret") or ""
    header = request.headers.get("x-deskbot-signature") or ""
    if not authenticate_direct_reply(secret, body, header):
        raise HTTPException(401, "Invalid reply signature")
    try:
        event = parse_direct_reply(body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    try:
        return pipeline.deliver_reply(event)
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
