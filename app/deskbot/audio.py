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

from deskbot.wavutil import (
    apply_volume,
    read_wav,
    resample_mono,
    rms_int16,
    stereo_to_mono,
    wav_duration_seconds,
    write_wav,
)

SAMPLE_RATE = 16000
CHANNELS = 1
CHUNK_MS = 100
SILENCE_HANG_SECONDS = float(os.environ.get("SILENCE_HANG_SECONDS", "1.2"))
MAX_SECONDS = float(os.environ.get("RECORD_MAX_SECONDS", "12"))
NOISE_WINDOW_MS = 300
MIN_SPEECH_THRESHOLD = 80.0
CAPTURE_PERCENT = 90

_CARD_RE = re.compile(
    r"^card\s+(\d+):\s+(\S+)\s+\[([^\]]+)\],\s+device\s+(\d+):\s+(.+)$"
)
_CONTROL_RE = re.compile(r"^Simple mixer control '([^']+)'")
_USB_HINTS = ("usb", "jabra", "speak")
_NATIVE_FORMATS = ((48000, 2), (48000, 1), (44100, 2), (44100, 1))


def _run(cmd: list[str], timeout: float = 10.0) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(cmd, 1, "", str(exc))


def list_devices(kind: str) -> list[dict[str, str]]:
    """kind is 'capture' or 'playback'. Capture uses arecord -l only."""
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
                "card_id": card_id,
                "name": label,
                "usb": _looks_usb(f"{card_id} {card_name} {device_name}"),
            }
        )
    return devices


def _device_rank(device: dict[str, str]) -> tuple[int, str]:
    text = f"{device.get('card_id', '')} {device.get('name', '')}".lower()
    if "jabra" in text:
        rank = 0
    elif "speak" in text:
        rank = 1
    elif device.get("usb") == "1":
        rank = 2
    else:
        rank = 3
    return rank, device.get("id", "")


def pick_usb_device(kind: str) -> str:
    devices = list_devices(kind)
    if not devices:
        return "default"
    chosen = sorted(devices, key=_device_rank)[0]
    return chosen["id"]


def device_label(device_id: str, kind: str) -> str:
    for device in list_devices(kind):
        if device["id"] == device_id:
            return device["name"]
    return device_id or "default"


def resolve_device(configured: str, kind: str) -> str:
    configured = (configured or "").strip()
    if configured:
        return configured
    env_key = "CAPTURE_DEVICE" if kind == "capture" else "PLAYBACK_DEVICE"
    env_value = os.environ.get(env_key, "").strip()
    if env_value:
        return env_value
    return pick_usb_device(kind)


def speech_threshold(noise_rms: float) -> float:
    return max(float(noise_rms) * 3.0, MIN_SPEECH_THRESHOLD)


def card_index(device: str) -> str | None:
    device = (device or "").strip()
    match = re.search(r"(?:plug)?hw:(\d+)", device)
    if match:
        return match.group(1)
    match = re.search(r"CARD=([^,\s]+)", device, re.IGNORECASE)
    if not match:
        return None
    token = match.group(1)
    if token.isdigit():
        return token
    for kind in ("capture", "playback"):
        for item in list_devices(kind):
            if item.get("card_id", "").lower() == token.lower():
                return item["card"]
    return None


def parse_capture_controls(amixer_text: str) -> list[str]:
    """Return mixer controls that expose capture volume or a capture switch."""
    controls: list[str] = []
    current = ""
    caps = ""
    for raw in (amixer_text or "").splitlines():
        line = raw.strip()
        match = _CONTROL_RE.match(line)
        if match:
            if current and _is_capture_control(current, caps):
                controls.append(current)
            current = match.group(1)
            caps = ""
            continue
        if line.lower().startswith("capabilities:"):
            caps = line.split(":", 1)[1].strip().lower()
    if current and _is_capture_control(current, caps):
        controls.append(current)
    return controls


def _is_capture_control(name: str, caps: str) -> bool:
    if "cvolume" in caps or "cswitch" in caps:
        return True
    lowered = name.lower()
    return any(hint in lowered for hint in ("mic", "capture", "headset", "input"))


def prepare_capture(device: str) -> list[str]:
    """Unmute and raise capture controls on the chosen card. Logs each change."""
    resolved = device if card_index(device) is not None else resolve_device(device, "capture")
    card = card_index(resolved)
    if card is None and resolved in ("", "default"):
        card = card_index(pick_usb_device("capture"))
    if card is None:
        print(f"capture mixer: no ALSA card for {device or 'default'}", flush=True)
        return []
    listing = _run(["amixer", "-c", str(card)])
    if listing.returncode != 0:
        err = (listing.stderr or listing.stdout or "amixer failed").strip()
        print(f"capture mixer card {card}: {err}", flush=True)
        return []
    changed: list[str] = []
    for name in parse_capture_controls(listing.stdout or ""):
        result = _set_capture_control(card, name)
        if result:
            changed.append(result)
    if changed:
        print(f"capture mixer card {card}: " + "; ".join(changed), flush=True)
    else:
        print(f"capture mixer card {card}: no capture controls changed", flush=True)
    return changed


def _set_capture_control(card: str, name: str) -> str:
    attempts = (
        ["amixer", "-c", str(card), "sset", name, f"{CAPTURE_PERCENT}%", "cap"],
        ["amixer", "-c", str(card), "sset", name, f"{CAPTURE_PERCENT}%", "unmute"],
        ["amixer", "-c", str(card), "sset", name, "cap"],
        ["amixer", "-c", str(card), "sset", name, "unmute"],
    )
    last_err = ""
    for cmd in attempts:
        result = _run(cmd)
        if result.returncode == 0:
            summary = " ".join((result.stdout or "").split())
            return f"{name} -> {CAPTURE_PERCENT}% unmuted ({summary[:160]})"
        last_err = (result.stderr or result.stdout or "").strip()
    print(f"capture mixer card {card}: could not set {name}: {last_err}", flush=True)
    return ""


def log_chosen_devices(capture: str, playback: str) -> None:
    print("capture devices (arecord -l):", flush=True)
    for device in list_devices("capture"):
        print(f"  {device['id']} {device['name']}", flush=True)
    print("playback devices (aplay -l):", flush=True)
    for device in list_devices("playback"):
        print(f"  {device['id']} {device['name']}", flush=True)
    print(
        f"chosen capture {capture} ({device_label(capture, 'capture')}); "
        f"chosen playback {playback} ({device_label(playback, 'playback')})",
        flush=True,
    )


def record_until_silence(
    device: str,
    max_seconds: float = MAX_SECONDS,
    out_path: Path | None = None,
) -> Path:
    stream = open_capture_stream(device)
    chunk_bytes = int(SAMPLE_RATE * CHUNK_MS / 1000) * 2
    frames: list[bytes] = []
    noise_chunks: list[bytes] = []
    silence_run = 0.0
    heard_speech = False
    threshold: float | None = None
    started = time.time()
    noise_ms = 0
    try:
        while time.time() - started < max_seconds:
            chunk = stream.read(chunk_bytes)
            if not chunk:
                break
            frames.append(chunk)
            if threshold is None:
                noise_chunks.append(chunk)
                noise_ms += CHUNK_MS
                if noise_ms >= NOISE_WINDOW_MS:
                    noise = min(rms_int16(part) for part in noise_chunks)
                    threshold = speech_threshold(noise)
                    print(
                        f"capture noise floor {noise:.1f}, speech threshold {threshold:.1f}",
                        flush=True,
                    )
                    for earlier in noise_chunks:
                        if rms_int16(earlier) >= threshold:
                            heard_speech = True
                            silence_run = 0.0
                continue
            level = rms_int16(chunk)
            if level >= threshold:
                heard_speech = True
                silence_run = 0.0
            else:
                silence_run += CHUNK_MS / 1000.0
            if heard_speech and silence_run >= SILENCE_HANG_SECONDS:
                break
    finally:
        stream.close()
    pcm = b"".join(frames)
    if not pcm:
        detail = stream.error or "no samples"
        raise RuntimeError(f"Microphone captured no audio ({detail})")
    if not heard_speech:
        print("capture: no speech crossed the threshold; sending the whole buffer to Vosk", flush=True)
    target = out_path or Path("/tmp/deskbot_desk_capture.wav")
    return write_wav(target, pcm, SAMPLE_RATE, CHANNELS)


def record_seconds(device: str, seconds: float, out_path: Path) -> Path:
    stream = open_capture_stream(device)
    chunk_bytes = int(SAMPLE_RATE * CHUNK_MS / 1000) * 2
    needed = int(SAMPLE_RATE * max(0.2, seconds)) * 2
    frames: list[bytes] = []
    got = 0
    try:
        while got < needed:
            chunk = stream.read(chunk_bytes)
            if not chunk:
                break
            frames.append(chunk)
            got += len(chunk)
    finally:
        stream.close()
    raw = b"".join(frames)
    if not raw:
        detail = stream.error or "no samples"
        raise RuntimeError(f"Microphone captured no audio ({detail})")
    return write_wav(out_path, raw[:needed] if len(raw) > needed else raw, SAMPLE_RATE, CHANNELS)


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


def open_capture_stream(device: str) -> "CaptureStream":
    prepare_capture(device)
    return CaptureStream(device)


class CaptureStream:
    """16 kHz mono reader. Falls back to a native rate if plughw conversion fails."""

    def __init__(self, device: str) -> None:
        self.device = device
        self.error = ""
        self._proc: subprocess.Popen[bytes] | None = None
        self._rate = SAMPLE_RATE
        self._channels = 1
        self._pending = b""
        self._start_preferred()

    def _start_preferred(self) -> None:
        self._proc = _spawn_arecord(self.device, SAMPLE_RATE, 1)
        probe = self._read_raw(int(SAMPLE_RATE * CHUNK_MS / 1000) * 2)
        if probe:
            self._pending = probe
            return
        self.error = _proc_error(self._proc)
        self.close()
        for rate, channels in _NATIVE_FORMATS:
            self._proc = _spawn_arecord(self.device, rate, channels)
            need = int(rate * CHUNK_MS / 1000) * channels * 2
            probe = self._read_raw(need)
            if probe:
                self._rate = rate
                self._channels = channels
                self._pending = _to_mono_16k(probe, rate, channels)
                print(
                    f"capture {self.device}: 16 kHz mono failed ({self.error or 'empty'}); "
                    f"using {rate} Hz / {channels} ch",
                    flush=True,
                )
                self.error = ""
                return
            self.error = _proc_error(self._proc) or self.error
            self.close()
        raise RuntimeError(self.error or "arecord failed")

    def read(self, nbytes: int) -> bytes:
        out = b""
        if self._pending:
            take = self._pending[:nbytes]
            self._pending = self._pending[nbytes:]
            out += take
        while len(out) < nbytes:
            if self._channels == 1 and self._rate == SAMPLE_RATE:
                chunk = self._read_raw(nbytes - len(out))
                if not chunk:
                    break
                out += chunk
                continue
            native_bytes = int(self._rate * CHUNK_MS / 1000) * self._channels * 2
            chunk = self._read_raw(native_bytes)
            if not chunk:
                break
            converted = _to_mono_16k(chunk, self._rate, self._channels)
            need = nbytes - len(out)
            out += converted[:need]
            if len(converted) > need:
                self._pending += converted[need:]
        return out

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.terminate()

    def kill(self) -> None:
        self.close()

    def poll(self) -> int | None:
        if self._proc is None:
            return 0
        return self._proc.poll()

    def wait(self, timeout: float = 2) -> int | None:
        if self._proc is None:
            return 0
        return self._proc.wait(timeout=timeout)

    def _read_raw(self, nbytes: int) -> bytes:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return b""
        return proc.stdout.read(nbytes) or b""


def _spawn_arecord(device: str, rate: int, channels: int) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        _arecord_cmd(device, rate, channels),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _arecord_cmd(device: str, rate: int = SAMPLE_RATE, channels: int = CHANNELS) -> list[str]:
    cmd = ["arecord", "-q", "-f", "S16_LE", "-r", str(rate), "-c", str(channels), "-t", "raw"]
    if device and device != "default":
        cmd[1:1] = ["-D", device]
    return cmd


def _to_mono_16k(pcm: bytes, rate: int, channels: int) -> bytes:
    if channels == 2:
        pcm = stereo_to_mono(pcm)
    if rate != SAMPLE_RATE:
        pcm = resample_mono(pcm, rate, SAMPLE_RATE)
    return pcm


def _proc_error(proc: subprocess.Popen[bytes] | None) -> str:
    if proc is None:
        return ""
    try:
        _out, err = proc.communicate(timeout=1)
    except Exception:
        err = b""
        if proc.poll() is None:
            proc.kill()
    if isinstance(err, bytes):
        return err.decode("utf-8", "replace").strip()
    return str(err or "").strip()


def _looks_usb(text: str) -> str:
    lowered = text.lower()
    return "1" if any(hint in lowered for hint in _USB_HINTS) else "0"
