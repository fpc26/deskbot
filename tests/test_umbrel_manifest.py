from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_store_and_app_ids() -> None:
    store = _read(ROOT / "umbrel-app-store.yml")
    assert 'id: "kosmo"' in store
    manifest = _read(ROOT / "kosmo-desk-voice" / "umbrel-app.yml")
    assert "id: kosmo-desk-voice" in manifest
    assert "name: Kosmo Desk Voice" in manifest
    assert "grok" not in manifest.lower().split("description:")[0]
    assert (ROOT / "kosmo-desk-voice").is_dir()


def test_compose_uses_app_proxy_and_app_data_dir() -> None:
    compose = _read(ROOT / "kosmo-desk-voice" / "docker-compose.yml")
    assert "APP_HOST: kosmo-desk-voice_server_1" in compose
    assert "APP_PORT: 8080" in compose
    assert "${APP_DATA_DIR}/data" in compose
    assert "build:" not in compose
    assert "ghcr.io/fpc26/kosmo-desk-voice:" in compose
    assert "/dev/snd" in compose


def test_standalone_compose_has_no_umbrel_vars() -> None:
    compose = _read(ROOT / "docker-compose.yml")
    assert "APP_DATA_DIR" not in compose
    assert "app_proxy" not in compose
    assert "AUTH_MODE: standalone" in compose
    assert "ghcr.io/fpc26/kosmo-desk-voice:" in compose
