from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from deskbot.config import append_transcript, load_settings, load_transcript


def _client(tmp_path: Path, monkeypatch, auth_mode: str = "umbrel") -> TestClient:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TEST_MODE", "1")
    monkeypatch.setenv("AUTH_MODE", auth_mode)
    from deskbot.server import app

    return TestClient(app)


def test_reply_url_and_transport_survive_reload_and_restart(tmp_path: Path, monkeypatch) -> None:
    payload = {
        "reply_transport": "direct",
        "reply_base_url": "http://deskbot.example:8747",
        "reply_timeout_seconds": 120,
        "ntfy_server": "https://ntfy.sh",
    }
    with _client(tmp_path, monkeypatch) as client:
        saved = client.post("/api/settings", json=payload)
        assert saved.status_code == 200
        assert saved.json()["reply_transport"] == "direct"
        assert saved.json()["reply_base_url"] == "http://deskbot.example:8747"
        loaded = client.get("/api/settings")
        assert loaded.headers["cache-control"] == "no-store"
        assert loaded.json()["reply_base_url"] == "http://deskbot.example:8747"
        assert loaded.json()["reply_transport"] == "direct"

    stored = load_settings(tmp_path)
    assert stored["reply_base_url"] == "http://deskbot.example:8747"
    assert stored["reply_transport"] == "direct"

    with _client(tmp_path, monkeypatch) as restarted:
        again = restarted.get("/api/settings").json()
        assert again["reply_base_url"] == "http://deskbot.example:8747"
        assert again["reply_transport"] == "direct"


def test_index_busts_cached_ui_assets(tmp_path: Path, monkeypatch) -> None:
    with _client(tmp_path, monkeypatch) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert page.headers["cache-control"] == "no-store"
        assert '/static/app.js?v=0.3.6' in page.text
        assert '/static/style.css?v=0.3.6' in page.text
        assert '/static/copy.js?v=0.3.6' in page.text
        script = client.get("/static/app.js?v=0.3.6")
        assert script.status_code == 200
        assert script.headers["cache-control"] == "no-store"
        assert "reply_base_url" in script.text
        assert "clear-history" in script.text


def test_clear_history_persists_across_restart(tmp_path: Path, monkeypatch) -> None:
    append_transcript("hello", "hi there", tmp_path)
    with _client(tmp_path, monkeypatch) as client:
        cleared = client.post("/api/clear-history", json={})
        assert cleared.status_code == 200
        assert cleared.json()["transcript"] == []
        assert client.get("/api/status").json()["transcript"] == []
    assert load_transcript(tmp_path) == []
    with _client(tmp_path, monkeypatch) as restarted:
        assert restarted.get("/api/status").json()["transcript"] == []
