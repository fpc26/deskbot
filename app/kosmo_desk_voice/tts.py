"""Text-to-speech using the MIT-licensed rhasspy Piper binary.

CLI flags match KosmoHub kosmo_tts.py (`--model`, `--output_file`).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

PIPER_BIN = Path(os.environ.get("PIPER_BIN", "/opt/piper/piper"))
PIPER_VOICE = Path(
    os.environ.get("PIPER_VOICE", "/opt/models/en_US-kristin-medium.onnx")
)


def synthesize(text: str, out_path: Path) -> Path:
    if not PIPER_BIN.exists():
        raise FileNotFoundError(f"Piper binary not found at {PIPER_BIN}")
    if not PIPER_VOICE.exists():
        raise FileNotFoundError(f"Piper voice model not found at {PIPER_VOICE}")
    spoken = (text or "").strip() or "Okay."
    result = subprocess.run(
        [str(PIPER_BIN), "--model", str(PIPER_VOICE), "--output_file", str(out_path)],
        input=spoken,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"piper failed (code {result.returncode}): {result.stderr}")
    return out_path
