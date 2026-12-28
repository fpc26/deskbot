"""Setup URL and QR helpers for logs, install output, and a future LCD."""

from __future__ import annotations

import io
import os
import socket
from typing import Any

SETUP_PORT = os.environ.get("SETUP_PORT", "8747")


def lan_ip() -> str:
    override = os.environ.get("SETUP_HOST", "").strip()
    if override:
        return override
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("1.1.1.1", 80))
        ip = probe.getsockname()[0]
        probe.close()
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


def setup_url(host: str | None = None, port: str | None = None) -> str:
    hostname = (host or "").strip() or lan_ip()
    if hostname.startswith("http://") or hostname.startswith("https://"):
        return hostname.rstrip("/")
    chosen_port = (port or SETUP_PORT).strip() or "8747"
    if ":" in hostname and not hostname.startswith("["):
        return f"http://{hostname}"
    return f"http://{hostname}:{chosen_port}"


def request_setup_url(headers: dict[str, Any] | None = None) -> str:
    headers = headers or {}
    forwarded_host = str(headers.get("x-forwarded-host") or "").split(",")[0].strip()
    host = forwarded_host or str(headers.get("host") or "").strip()
    if host and not _is_internal_host(host):
        proto = str(headers.get("x-forwarded-proto") or "http").split(",")[0].strip() or "http"
        if host.endswith(":8080"):
            host = host[: -len(":8080")] + f":{SETUP_PORT}"
        if ":" not in host:
            host = f"{host}:{SETUP_PORT}"
        return f"{proto}://{host}"
    return setup_url()


def qr_svg(url: str) -> str:
    import segno

    buffer = io.BytesIO()
    segno.make(url, error="m").save(buffer, kind="svg", scale=6, border=2, xmldecl=False)
    return buffer.getvalue().decode("utf-8")


def qr_terminal(url: str) -> str:
    import segno

    buffer = io.StringIO()
    segno.make(url, error="m").terminal(out=buffer, compact=True, border=1)
    return buffer.getvalue()


def print_setup_banner(url: str | None = None) -> str:
    target = url or setup_url()
    lines = [
        "",
        "Deskbot setup URL:",
        target,
        "",
        qr_terminal(target),
        "Scan the QR code or open the URL, then paste your xAI API key.",
        "",
    ]
    banner = "\n".join(lines)
    print(banner, flush=True)
    return banner


def _is_internal_host(host: str) -> bool:
    name = host.split(":")[0].strip().lower()
    return name in {"", "0.0.0.0", "127.0.0.1", "localhost", "deskbot-voice_server_1", "server"}
