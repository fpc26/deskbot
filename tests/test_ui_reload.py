from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
import websockets

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _chrome() -> str:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        path = shutil.which(name)
        if path:
            return path
    raise AssertionError("Chrome is required for the UI reload test")


def _wait_http(url: str, timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001
            last = str(exc)
        time.sleep(0.1)
    raise AssertionError(f"{url} did not become ready: {last}")


class Browser:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0

    async def call(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        msg_id = self._id
        await self.ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        while True:
            raw = json.loads(await self.ws.recv())
            if raw.get("id") == msg_id:
                if "error" in raw:
                    raise AssertionError(raw["error"])
                return raw.get("result") or {}

    async def evaluate(self, expression: str):
        result = await self.call(
            "Runtime.evaluate",
            {"expression": expression, "awaitPromise": True, "returnByValue": True},
        )
        if result.get("exceptionDetails"):
            raise AssertionError(result["exceptionDetails"])
        return (result.get("result") or {}).get("value")


async def _with_page(debug_port: int, url: str, action):
    targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json/list"))
    page = next(item for item in targets if item.get("type") == "page")
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=20_000_000) as ws:
        browser = Browser(ws)
        await browser.call("Runtime.enable")
        await browser.call("Page.enable")
        await browser.call("Page.navigate", {"url": url})
        await asyncio.sleep(1.2)
        return await action(browser)


def test_reply_url_and_clear_history_survive_browser_reload(tmp_path: Path) -> None:
    port = _free_port()
    debug_port = _free_port()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "transcript.json").write_text(
        json.dumps([{"user": "hello", "assistant": "hi there"}]),
        encoding="utf-8",
    )
    env = os.environ.copy()
    env.update(
        {
            "DATA_DIR": str(data_dir),
            "TEST_MODE": "1",
            "AUTH_MODE": "umbrel",
            "PORT": str(port),
            "PYTHONPATH": str(ROOT / "app"),
        }
    )
    server = subprocess.Popen(
        [sys.executable, "-m", "deskbot"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    chrome = None
    profile = tmp_path / "chrome"
    try:
        _wait_http(f"http://127.0.0.1:{port}/health")
        chrome = subprocess.Popen(
            [
                _chrome(),
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                f"--remote-debugging-port={debug_port}",
                f"--user-data-dir={profile}",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        _wait_http(f"http://127.0.0.1:{debug_port}/json/version")

        async def scenario(browser: Browser):
            ready = await browser.evaluate("document.getElementById('build-footer').textContent")
            assert "0.3.6" in ready
            script = await browser.evaluate(
                "document.querySelector('script[src*=\"app.js\"]').getAttribute('src')"
            )
            assert script == "/static/app.js?v=0.3.6"
            assert "hi there" in await browser.evaluate("document.getElementById('transcript').innerText")

            await browser.evaluate("document.getElementById('more-toggle').click()")
            await browser.evaluate(
                """
                (() => {
                  const transport = document.getElementById('reply_transport');
                  transport.value = 'direct';
                  transport.dispatchEvent(new Event('change'));
                  document.getElementById('reply_base_url').value = 'http://deskbot.example:8747';
                  document.getElementById('save').click();
                })()
                """
            )
            await asyncio.sleep(1.0)
            saved = await browser.evaluate(
                """
                (() => ({
                  msg: document.getElementById('save-msg').textContent,
                  transport: document.getElementById('reply_transport').value,
                  url: document.getElementById('reply_base_url').value,
                }))()
                """
            )
            assert saved["msg"] == "Saved."
            assert saved["transport"] == "direct"
            assert saved["url"] == "http://deskbot.example:8747"

            await browser.call("Page.reload", {"ignoreCache": False})
            await asyncio.sleep(1.2)
            await browser.evaluate("document.getElementById('more-toggle').click()")
            reloaded = await browser.evaluate(
                """
                (() => ({
                  transport: document.getElementById('reply_transport').value,
                  url: document.getElementById('reply_base_url').value,
                  ntfyHidden: document.getElementById('ntfy-wrap').classList.contains('hidden'),
                }))()
                """
            )
            assert reloaded["transport"] == "direct"
            assert reloaded["url"] == "http://deskbot.example:8747"
            assert reloaded["ntfyHidden"] is True

            await browser.evaluate("document.getElementById('clear-history').click()")
            await asyncio.sleep(0.8)
            cleared = await browser.evaluate("document.getElementById('transcript').innerText")
            assert "No exchanges yet." in cleared
            assert "hi there" not in cleared

            await browser.call("Page.reload", {"ignoreCache": False})
            await asyncio.sleep(1.2)
            after = await browser.evaluate("document.getElementById('transcript').innerText")
            assert "No exchanges yet." in after
            assert "hi there" not in after
            settings = await browser.evaluate("fetch('/api/settings').then(r => r.json())")
            assert settings["reply_base_url"] == "http://deskbot.example:8747"
            assert settings["reply_transport"] == "direct"
            return True

        assert asyncio.run(_with_page(debug_port, f"http://127.0.0.1:{port}/", scenario))
    finally:
        if chrome is not None:
            chrome.terminate()
            chrome.wait(timeout=5)
        server.terminate()
        server.wait(timeout=5)
