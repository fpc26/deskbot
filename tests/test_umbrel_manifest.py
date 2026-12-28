from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_store_and_app_ids() -> None:
    store = _read(ROOT / "umbrel-app-store.yml")
    assert 'id: "deskbot"' in store
    manifest = _read(ROOT / "deskbot-voice" / "umbrel-app.yml")
    assert "id: deskbot-voice" in manifest
    assert "name: Deskbot" in manifest
    assert 'version: "0.3.1"' in manifest
    assert "submitter: fpc26" in manifest
    assert "developer: fpc26" in manifest
    assert "submission: https://github.com/fpc26" in manifest
    assert "Francesco" not in manifest
    name_block = manifest.lower().split("description:")[0]
    assert "grok" not in name_block
    assert "kosmo" not in manifest.lower()
    assert "grok bot" in manifest.lower()
    assert "xai" not in manifest.lower()
    assert "paste an xai" not in manifest.lower()
    assert (ROOT / "deskbot-voice").is_dir()


def test_compose_uses_app_proxy_and_app_data_dir() -> None:
    compose = _read(ROOT / "deskbot-voice" / "docker-compose.yml")
    assert "APP_HOST: deskbot-voice_server_1" in compose
    assert "APP_PORT: 8080" in compose
    assert "${APP_DATA_DIR}/data" in compose
    assert "build:" not in compose
    assert "ghcr.io/fpc26/deskbot:0.3.1" in compose
    assert "/dev/snd" in compose


def test_setup_page_hides_qr_until_more() -> None:
    html = _read(ROOT / "app" / "deskbot" / "static" / "index.html")
    assert "Connect my Grok Bot" in html
    assert "Copy key" in html
    assert "Paste the key only into the secure card, never into the chat." in html
    assert "Push to talk" in html
    assert "Recent exchanges" in html
    assert "Show setup QR" in html
    assert "Use a local model" not in html
    assert "openai_api_key" not in html
    assert "system_prompt" not in html
    assert html.index('id="app"') < html.index('id="more-card"')
    assert html.index("Show setup QR") > html.index('id="more"')
    assert 'class="card qr-card"' not in html.split('id="more"')[0]


def test_standalone_compose_has_no_umbrel_vars() -> None:
    compose = _read(ROOT / "docker-compose.yml")
    assert "APP_DATA_DIR" not in compose
    assert "app_proxy" not in compose
    assert "AUTH_MODE: standalone" in compose
    assert "ghcr.io/fpc26/deskbot:0.3.1" in compose
