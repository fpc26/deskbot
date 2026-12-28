from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_copy_fallback_uses_exec_command_off_secure_context() -> None:
    node = shutil.which("node")
    assert node, "node is required for the copy fallback test"
    script = ROOT / "tests" / "test_copy_fallback.js"
    result = subprocess.run([node, str(script)], check=False, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "copy fallback tests passed" in result.stdout


def test_connect_fields_are_readonly_textareas() -> None:
    html = (ROOT / "app" / "deskbot" / "static" / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "app" / "deskbot" / "static" / "app.js").read_text(encoding="utf-8")
    copy_js = (ROOT / "app" / "deskbot" / "static" / "copy.js").read_text(encoding="utf-8")
    assert '<textarea id="bot-message" rows="12" readonly>' in html
    assert '<textarea id="signing-key"' in html
    assert 'id="signing-key" type="password"' not in html
    assert "window.isSecureContext" not in js
    assert "isSecureContext" in copy_js
    assert "execCommand" in copy_js
    assert "setSelectionRange" in copy_js
    assert "Long-press to copy" in js
    assert "Copied" in js
