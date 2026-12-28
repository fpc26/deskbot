"""Text-to-speech using the MIT-licensed rhasspy Piper binary.

CLI flags match KosmoHub kosmo_tts.py (`--model`, `--output_file`).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

PIPER_BIN = Path(os.environ.get("PIPER_BIN", "/opt/piper/piper"))
PIPER_VOICE = Path(
    os.environ.get("PIPER_VOICE", "/opt/models/en_US-kristin-medium.onnx")
)
CACHED_PHRASES = (
    "On it.",
    "I didn't catch that.",
    "I could not reach your bot.",
    "Your bot is still working. The answer will be on your phone.",
    "Connect my Grok Bot first.",
)
_CACHE_DIR = Path(os.environ.get("DESKBOT_TTS_CACHE", "/tmp/deskbot_phrase_cache"))


def synthesize(text: str, out_path: Path) -> Path:
    spoken = (text or "").strip() or "Okay."
    cached = _cache_path(spoken)
    if cached is not None and cached.exists() and cached.stat().st_size > 44:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cached, out_path)
        return out_path
    if not PIPER_BIN.exists():
        raise FileNotFoundError(f"Piper binary not found at {PIPER_BIN}")
    if not PIPER_VOICE.exists():
        raise FileNotFoundError(f"Piper voice model not found at {PIPER_VOICE}")
    result = subprocess.run(
        [str(PIPER_BIN), "--model", str(PIPER_VOICE), "--output_file", str(out_path)],
        input=spoken,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"piper failed (code {result.returncode}): {result.stderr}")
    if cached is not None:
        try:
            _CACHE_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(out_path, cached)
        except OSError:
            pass
    return out_path


def warm_phrase_cache() -> None:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for phrase in CACHED_PHRASES:
        target = _cache_path(phrase)
        if target is None or target.exists():
            continue
        try:
            synthesize(phrase, target)
        except Exception as exc:  # noqa: BLE001 - cache is optional at startup
            print(f"phrase cache skipped for {phrase!r}: {exc}", flush=True)


def _cache_path(phrase: str) -> Path | None:
    if phrase not in CACHED_PHRASES:
        return None
    safe = "".join(ch if ch.isalnum() else "_" for ch in phrase.lower()).strip("_")
    return _CACHE_DIR / f"{safe}.wav"
