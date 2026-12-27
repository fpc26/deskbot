"""ALSA device discovery and capture/playback via /dev/snd.

Adapted from KosmoHub's Pi notes: on a headless Pi, plughw:CARD,DEV is the
reliable path (Jabra SPEAK 510 was ALSA card 1). Playback timeout is sized to
the clip, matching kosmo_tts.play. Device strings are never bare card numbers
passed to PortAudio.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

from kosmo_desk_voice.wavutil import apply_volume, read_wav, rms_int16, wav_duration_seconds, write_wav

SAMPLE_RATE = 16000
CHANNELS = 1
CHUNK_MS = 100
SILENCE_THRESHOLD = float(os.environ.get("SILENCE_THRESHOLD", "300"))
SILENCE_HANG_SECONDS = float(os.environ.get("SILENCE_HANG_SECONDS", "1.2"))
MAX_SECONDS = float(os.environ.get("RECORD_MAX_SECONDS", "12"))

_CARD_RE = re.compile(
    r"^card\s+(\d+):\s+(\S+)\s+\[([^\]]+)\],\s+device\s+(\d+):\s+(.+)$"
)
_USB_HINTS = ("usb", "jabra", "speak")


def _run(cmd: list[str], timeout: float = 10.0) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(cmd, 1, "", str(exc))


def list_devices(kind: str) -> list[dict[str, str]]:
    """kind is 'capture' or 'playback'."""
    binary = "arecord" if kind == "capture" else "aplay"
    result = _run([binary, "-l"])
    devices: list[dict[str, str]] = []
    for line in (result.stdout or "").splitlines():
        match = _CARD_RE.match(line.strip())
        if not match:
            continue
        card, card_id, card_name, device, device_name = match.groups()
        alsa = f"plughw:{card},{device}"
        label = f"{card_name} ({card_id}) — {device_name.strip()}"
        devices.append(
            {
                "id": alsa,
                "card": card,
                "name": label,
                "usb": _looks_usb(f"{card_id} {card_name} {device_name}"),
            }
        )
    return devices


def pick_usb_device(kind: str) -> str:
    devices = list_devices(kind)
    for device in devices:
        if device["usb"] == "1":
            return device["id"]
    return devices[0]["id"] if devices else "default"


def resolve_device(configured: str, kind: str) -> str:
    configured = (configured or "").strip()
    if configured:
        return configured
    env_key = "CAPTURE_DEVICE" if kind == "capture" else "PLAYBACK_DEVICE"
    env_value = os.environ.get(env_key, "").strip()
    if env_value:
        return env_value
    return pick_usb_device(kind)


def record_until_silence(
    device: str,
    max_seconds: float = MAX_SECONDS,
    out_path: Path | None = None,
) -> Path:
    chunk_bytes = int(SAMPLE_RATE * CHUNK_MS / 1000) * 2
    cmd = _arecord_cmd(device)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    frames: list[bytes] = []
    silence_run = 0.0
    heard_speech = False
    started = time.time()
    try:
        assert proc.stdout is not None
        while time.time() - started < max_seconds:
            chunk = proc.stdout.read(chunk_bytes)
            if not chunk:
                break
            frames.append(chunk)
            level = rms_int16(chunk)
            if level >= SILENCE_THRESHOLD:
                heard_speech = True
                silence_run = 0.0
            else:
                silence_run += CHUNK_MS / 1000.0
            if heard_speech and silence_run >= SILENCE_HANG_SECONDS:
                break
    finally:
        proc.kill()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.terminate()
    pcm = b"".join(frames)
    target = out_path or Path("/tmp/kosmo_desk_capture.wav")
    return write_wav(target, pcm, SAMPLE_RATE, CHANNELS)


def record_seconds(device: str, seconds: float, out_path: Path) -> Path:
    cmd = _arecord_cmd(device) + ["-d", str(max(1, int(round(seconds))))]
    result = subprocess.run(cmd, capture_output=True, timeout=seconds + 8)
    if result.returncode != 0:
        err = (result.stderr or b"").decode("utf-8", "replace").strip()
        raise RuntimeError(err or "arecord failed")
    raw = result.stdout or b""
    return write_wav(out_path, raw, SAMPLE_RATE, CHANNELS)


def play_wav(path: Path, device: str, volume: int = 100) -> None:
    play_path = path
    if volume < 100:
        pcm, rate, _channels = read_wav(path)
        scaled = apply_volume(pcm, volume)
        play_path = path.with_name(path.stem + "_vol.wav")
        write_wav(play_path, scaled, rate, 1)
    try:
        timeout = max(30.0, wav_duration_seconds(play_path) + 15.0)
    except Exception:
        timeout = 60.0
    cmd = ["aplay", "-q"]
    if device and device != "default":
        cmd += ["-D", device]
    cmd.append(str(play_path))
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or "aplay failed").strip())


def open_capture_stream(device: str) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        _arecord_cmd(device),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _arecord_cmd(device: str) -> list[str]:
    cmd = ["arecord", "-q", "-f", "S16_LE", "-r", str(SAMPLE_RATE), "-c", "1", "-t", "raw"]
    if device and device != "default":
        cmd[1:1] = ["-D", device]
    return cmd


def _looks_usb(text: str) -> str:
    lowered = text.lower()
    return "1" if any(hint in lowered for hint in _USB_HINTS) else "0"
