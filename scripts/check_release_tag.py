#!/usr/bin/env python3
"""Fail CI when a release would reuse an image tag that GHCR already has."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "fpc26/deskbot"
VERSION_RE = re.compile(r'^version:\s*"([^"]+)"', re.MULTILINE)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def repo_version() -> str:
    match = VERSION_RE.search(read(ROOT / "deskbot-voice" / "umbrel-app.yml"))
    if not match:
        raise SystemExit("umbrel-app.yml has no version")
    return match.group(1)


def pinned_digest(version: str) -> str:
    pattern = re.compile(
        rf"ghcr\.io/{re.escape(IMAGE)}:{re.escape(version)}@sha256:([0-9a-f]{{64}})"
    )
    found: set[str] = set()
    for relative in (
        "deskbot-voice/docker-compose.yml",
        "docker-compose.yml",
        "install.sh",
    ):
        text = read(ROOT / relative)
        matches = pattern.findall(text)
        if relative != "install.sh" and not matches:
            return ""
        found.update(matches)
    if len(found) != 1:
        return ""
    return next(iter(found))


def ghcr_digest(version: str) -> str | None:
    token_url = f"https://ghcr.io/token?scope=repository:{IMAGE}:pull"
    with urllib.request.urlopen(token_url, timeout=30) as response:
        token = json.load(response)["token"]
    request = urllib.request.Request(
        f"https://ghcr.io/v2/{IMAGE}/manifests/{version}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": ", ".join(
                [
                    "application/vnd.oci.image.index.v1+json",
                    "application/vnd.docker.distribution.manifest.list.v2+json",
                    "application/vnd.oci.image.manifest.v1+json",
                    "application/vnd.docker.distribution.manifest.v2+json",
                ]
            ),
        },
        method="HEAD",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            digest = response.headers.get("Docker-Content-Digest", "")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    if digest.startswith("sha256:"):
        return digest.split(":", 1)[1]
    raise SystemExit(f"GHCR returned no digest for {IMAGE}:{version}")


def version_mentions(version: str) -> None:
    checks = {
        "app/deskbot/__init__.py": f'__version__ = "{version}"',
        "Dockerfile": f'org.opencontainers.image.version="{version}"',
        ".github/workflows/ci.yml": f"ghcr.io/{IMAGE}:{version}",
        "docker-compose.ci.yml": f"ghcr.io/{IMAGE}:{version}",
        "deskbot-voice/docker-compose.yml": f"ghcr.io/{IMAGE}:{version}",
        "docker-compose.yml": f"ghcr.io/{IMAGE}:{version}",
        "install.sh": f"ghcr.io/{IMAGE}:{version}",
    }
    missing = [path for path, needle in checks.items() if needle not in read(ROOT / path)]
    if missing:
        raise SystemExit("version mismatch in: " + ", ".join(missing))


def main() -> int:
    version = repo_version()
    version_mentions(version)
    digest = ghcr_digest(version)
    if digest is None:
        print(f"ghcr.io/{IMAGE}:{version} is unpublished; this release may publish it")
        return 0
    pinned = pinned_digest(version)
    if pinned and pinned == digest:
        print(
            f"ghcr.io/{IMAGE}:{version} already exists and compose pins sha256:{digest}; "
            "do not republish this tag"
        )
        if os.environ.get("GITHUB_OUTPUT"):
            Path(os.environ["GITHUB_OUTPUT"]).write_text("exists=true\n", encoding="utf-8")
        return 0
    print(
        f"ghcr.io/{IMAGE}:{version} already exists. Bump the version. "
        "Never republish an existing tag.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
