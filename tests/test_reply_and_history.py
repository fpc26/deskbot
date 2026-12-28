from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from deskbot.audio import record_until_silence
from deskbot.config import append_transcript, load_transcript, save_secrets
from deskbot.ntfy import reply_watch
from deskbot.pipeline import VoicePipeline, pipeline
from deskbot.reply_transport import ReplyEvent, webhook_reply_fields
from deskbot.sign import sign_body
from deskbot.wavutil import read_wav

SECRET = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"


def _client(tmp_path: Path, monkeypatch) -> TestClient:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TEST_MODE", "1")
    monkeypatch.setenv("AUTH_MODE", "standalone")
    save_secrets({"webhook_secret": SECRET}, tmp_path)
    reply_watch._pending.clear()
    reply_watch.answered = True
    from deskbot.server import app

    return TestClient(app)


def test_reply_rejects_bad_signature_and_oversize(tmp_path: Path, monkeypatch) -> None:
    with _client(tmp_path, monkeypatch) as client:
        body = b'{"text":"hello from the bot"}'
        missing = client.post("/api/reply", content=body, headers={"Content-Type": "application/json"})
        assert missing.status_code == 401
        bad = client.post(
            "/api/reply",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Deskbot-Signature": sign_body("ff" * 32, body),
            },
        )
        assert bad.status_code == 401
        huge = b'{"text":"' + (b"a" * 9000) + b'"}'
        oversize = client.post(
            "/api/reply",
            content=huge,
            headers={
                "Content-Type": "application/json",
                "X-Deskbot-Signature": sign_body(SECRET, huge),
            },
        )
        assert oversize.status_code == 413


def test_umbrel_mode_reply_needs_hmac_not_a_browser_cookie(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TEST_MODE", "1")
    monkeypatch.setenv("AUTH_MODE", "umbrel")
    save_secrets({"webhook_secret": SECRET}, tmp_path)
    monkeypatch.setattr(pipeline, "speak_incoming", lambda *args, **kwargs: None)
    from deskbot.server import app

    body = b'{"text":"Signed reply."}'
    with TestClient(app) as client:
        denied = client.post("/api/reply", content=body, headers={"Content-Type": "application/json"})
        assert denied.status_code == 401
        accepted = client.post(
            "/api/reply",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Deskbot-Signature": sign_body(SECRET, body),
            },
        )
        assert accepted.status_code == 200
        assert accepted.json()["assistant"] == "Signed reply."


def test_signed_reply_is_delivered_and_attributed(tmp_path: Path, monkeypatch) -> None:
    spoken: list[tuple[str, str]] = []

    def fake_speak(phrase: str, chime: bool = True, user_text: str = "") -> None:
        spoken.append((user_text, phrase))
        append_transcript(user_text, phrase, tmp_path)

    monkeypatch.setattr(pipeline, "speak_incoming", fake_speak)
    body = json.dumps({"text": "It is noon.", "prompt_id": "prompt-1"}, separators=(",", ":")).encode()
    with _client(tmp_path, monkeypatch) as client:
        reply_watch.mark_sent(prompt_id="prompt-1", user="what time is it")
        response = client.post(
            "/api/reply",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Deskbot-Signature": sign_body(SECRET, body),
            },
        )
    assert response.status_code == 200
    payload = response.json()
    assert payload["user"] == "what time is it"
    assert payload["assistant"] == "It is noon."
    assert spoken == [("what time is it", "It is noon.")]
    items = load_transcript(tmp_path)
    assert items[-1]["user"] == "what time is it"
    assert items[-1]["assistant"] == "It is noon."


def test_back_to_back_replies_keep_both_prompts(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TEST_MODE", "1")
    reply_watch._pending.clear()
    reply_watch.mark_sent(prompt_id="one", user="first question")
    reply_watch.mark_sent(prompt_id="two", user="second question")
    seen: list[str] = []

    def fake_speak(phrase: str, chime: bool = True, user_text: str = "") -> None:
        seen.append(user_text)

    monkeypatch.setattr(pipeline, "speak_incoming", fake_speak)
    pipeline.deliver_reply(ReplyEvent(text="second answer", prompt_id="two"))
    pipeline.deliver_reply(ReplyEvent(text="first answer", prompt_id="one"))
    assert seen == ["second question", "first question"]


def test_clear_history_stays_empty_on_reload(tmp_path: Path, monkeypatch) -> None:
    append_transcript("hello", "hi there", tmp_path)
    with _client(tmp_path, monkeypatch) as client:
        cleared = client.post("/api/clear-history")
        assert cleared.status_code == 200
        assert cleared.json()["transcript"] == []
        status = client.get("/api/status")
        assert status.json()["transcript"] == []
    assert load_transcript(tmp_path) == []


def test_wake_pause_does_not_deadlock_on_wake_thread() -> None:
    voice = VoicePipeline()
    voice._wake_thread = threading.current_thread()
    voice._wake_idle.clear()
    started = time.time()
    voice._pause_wake_capture()
    assert time.time() - started < 0.4
    assert voice._wake_pause.is_set()


def test_wake_handoff_keeps_preroll(monkeypatch, tmp_path: Path) -> None:
    preroll = b"\x20\x00" * 1600
    opened = {"count": 0}

    class FakeStream:
        error = ""

        def read(self, _nbytes: int, timeout: float | None = None) -> bytes:
            return b""

        def poll(self) -> int | None:
            return 0

        def close(self) -> None:
            return None

    def fail_open(_device: str):
        opened["count"] += 1
        raise AssertionError("handoff must not reopen the microphone")

    monkeypatch.setattr("deskbot.audio.open_capture_stream", fail_open)
    path = record_until_silence(
        "plughw:1,0",
        max_seconds=0.3,
        out_path=tmp_path / "handoff.wav",
        stream=FakeStream(),
        preroll=preroll,
        noise_rms=10,
    )
    pcm, rate, channels = read_wav(path)
    assert rate == 16000 and channels == 1
    assert pcm.startswith(preroll)
    assert opened["count"] == 0


def test_direct_webhook_fields_do_not_invent_a_host() -> None:
    fields = webhook_reply_fields(
        {"reply_transport": "direct", "reply_base_url": ""},
        {"webhook_secret": SECRET},
    )
    assert fields["reply_path"] == "/api/reply"
    assert "reply_to" not in fields
    assert "ts.net" not in json.dumps(fields)
    custom = webhook_reply_fields(
        {"reply_transport": "direct", "reply_base_url": "http://deskbot.local:8747"},
        {"webhook_secret": SECRET},
    )
    assert custom["reply_to"] == "http://deskbot.local:8747/api/reply"
