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
    assert 'version: "0.3.5"' in manifest
    agents = _read(ROOT / "AGENTS.md")
    contributing = _read(ROOT / "CONTRIBUTING.md")
    assert "Never republish" in agents
    assert "Never republish" in contributing
    workflow = _read(ROOT / ".github" / "workflows" / "ci.yml")
    assert "scripts/check_release_tag.py" in workflow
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
    assert "deskbot-voice/icon.png" in manifest
    assert "icon.svg" not in manifest
    icon = ROOT / "deskbot-voice" / "icon.png"
    assert icon.is_file()
    data = icon.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    assert width == height
    assert width >= 256


def test_compose_uses_app_proxy_and_app_data_dir() -> None:
    compose = _read(ROOT / "deskbot-voice" / "docker-compose.yml")
    assert "APP_HOST: deskbot-voice_server_1" in compose
    assert "APP_PORT: 8080" in compose
    assert 'PROXY_AUTH_WHITELIST: "/api/reply"' in compose
    assert "/api/*" not in compose
    assert "PROXY_AUTH_ADD" not in compose
    assert "${APP_DATA_DIR}/data" in compose
    assert "build:" not in compose
    assert "ghcr.io/fpc26/deskbot:0.3.5" in compose
    assert "/dev/snd" in compose


def test_setup_page_hides_qr_until_more() -> None:
    html = _read(ROOT / "app" / "deskbot" / "static" / "index.html")
    assert 'rel="icon"' in html
    assert "apple-touch-icon" in html
    assert 'src="/static/logo.png"' in html
    assert (ROOT / "app" / "deskbot" / "static" / "favicon.ico").is_file()
    assert (ROOT / "app" / "deskbot" / "static" / "apple-touch-icon.png").is_file()
    assert (ROOT / "app" / "deskbot" / "static" / "logo.png").is_file()
    assert (ROOT / "assets" / "deskbot-icon.jpg").is_file()
    assert "Connect my Grok Bot" in html
    assert "Copy key" in html
    assert "Paste the key only into the secure card, never into the chat." in html
    assert "Push to talk" in html
    assert "Recent exchanges" in html
    assert "Clear history" in html
    assert "Direct HTTP" in html
    assert "ntfy relay" in html
    assert 'id="mic-hint"' in html
    assert 'id="capture-diag"' in html
    assert 'id="device-status"' in html
    assert "Mic level was very low" in _read(ROOT / "app" / "deskbot" / "static" / "app.js")
    assert "no capture yet" in html
    assert 'id="build-footer"' in html
    assert "image_digest" in _read(ROOT / "app" / "deskbot" / "static" / "app.js")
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
    assert "ghcr.io/fpc26/deskbot:0.3.5" in compose


def test_mit_license_and_third_party_notices() -> None:
    license_text = _read(ROOT / "LICENSE")
    assert "MIT License" in license_text
    assert "Copyright (c) 2026 fpc26" in license_text
    notices = _read(ROOT / "THIRD_PARTY_NOTICES.md")
    assert "Apache License 2.0" in notices
    assert "vosk-model-small-en-us-0.15" in notices
    assert "2023.11.14-2" in notices
    assert "en_US-kristin-medium" in notices
    assert "does **not** name a license" in notices
    dockerfile = _read(ROOT / "Dockerfile")
    assert 'org.opencontainers.image.licenses="MIT"' in dockerfile
    assert "COPY LICENSE THIRD_PARTY_NOTICES.md /app/" in dockerfile
    dockerignore = _read(ROOT / ".dockerignore")
    assert "!THIRD_PARTY_NOTICES.md" in dockerignore
    readme = _read(ROOT / "README.md")
    assert "## License" in readme
    assert "assets/deskbot-header.png" in readme
    assert "does not currently include an open-source license" not in readme
    assert (ROOT / "assets" / "deskbot-header.png").is_file()
