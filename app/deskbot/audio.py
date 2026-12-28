"""ALSA device discovery and capture/playback via /dev/snd.

Adapted from KosmoHub's Pi notes: on a headless Pi, plughw:CARD,DEV is the
reliable path (Jabra SPEAK 510 was ALSA card 1). Playback timeout is sized to
the clip, matching kosmo_tts.play. Device strings are never bare card numbers
passed to PortAudio.
"""

from __future__ import annotations

import os
import re
import selectors
import subprocess
import threading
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
CAPTURE_PERCENT = 100
PLAYBACK_HARD_TIMEOUT = 60.0
TEST_SPEAKER_TIMEOUT = 5.0
PREROLL_SECONDS = 0.8
DEVICE_CACHE_SECONDS = 20.0

_CARD_RE = re.compile(
    r"^card\s+(\d+):\s+(\S+)\s+\[([^\]]+)\],\s+device\s+(\d+):\s+(.+)$"
)
_CONTROL_RE = re.compile(r"^Simple mixer control '([^']+)'")
_USB_HINTS = ("usb", "jabra", "speak")
# Jabra SPEAK 510 capture is reliable at 16 kHz or 48 kHz mono through plughw.
_NATIVE_FORMATS = ((48000, 1), (16000, 1), (48000, 2), (44100, 1))
_play_lock = threading.Lock()
_play_proc: subprocess.Popen[str] | None = None
_play_stop = threading.Event()
_live_captures: list["CaptureStream"] = []
_capture_lock = threading.Lock()
_device_cache: dict[str, tuple[float, list[dict[str, str]]]] = {}
_prepared_card = ""
last_record_heard_speech = False


def _run(cmd: list[str], timeout: float = 10.0) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(cmd, 1, "", str(exc))


def clear_device_cache() -> None:
    _device_cache.clear()


def list_devices(kind: str, refresh: bool = False) -> list[dict[str, str]]:
    """kind is 'capture' or 'playback'. Capture uses arecord -l only."""
    now = time.time()
    cached = _device_cache.get(kind)
    if not refresh and cached and now - cached[0] < DEVICE_CACHE_SECONDS:
        return [dict(item) for item in cached[1]]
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
    _device_cache[kind] = (now, devices)
    return [dict(item) for item in devices]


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


def parse_scontrol_names(scontrols_text: str) -> list[str]:
    names = []
    for line in (scontrols_text or "").splitlines():
        match = _CONTROL_RE.search(line.strip())
        if match:
            names.append(match.group(1))
    return names


def capture_control_names(scontrols_text: str, amixer_text: str) -> list[str]:
    """Every Mic/Capture/Headset control, plus any control with a capture capability."""
    chosen: list[str] = []
    seen: set[str] = set()
    for name in parse_scontrol_names(scontrols_text) + parse_capture_controls(amixer_text):
        if name in seen:
            continue
        if _name_is_capture(name) or name in parse_capture_controls(amixer_text):
            seen.add(name)
            chosen.append(name)
    return chosen


def _name_is_capture(name: str) -> bool:
    lowered = name.lower()
    return any(hint in lowered for hint in ("mic", "capture", "headset"))


def _is_capture_control(name: str, caps: str) -> bool:
    if "cvolume" in caps or "cswitch" in caps:
        return True
    return _name_is_capture(name)


def prepare_capture(device: str, force: bool = False) -> list[str]:
    """Unmute and raise capture controls on the chosen card. Logs each change."""
    global _prepared_card
    resolved = device if card_index(device) is not None else resolve_device(device, "capture")
    card = card_index(resolved)
    if card and not force and card == _prepared_card:
        return []
    if card is None and resolved in ("", "default"):
        card = card_index(pick_usb_device("capture"))
    if card is None:
        print(f"capture mixer: no ALSA card for {device or 'default'}", flush=True)
        return []
    listing = _run(["amixer", "-c", str(card)])
    scontrols = _run(["amixer", "-c", str(card), "scontrols"])
    contents = _run(["amixer", "-c", str(card), "contents"])
    if listing.returncode != 0 and scontrols.returncode != 0:
        err = (listing.stderr or listing.stdout or scontrols.stderr or "amixer failed").strip()
        print(f"capture mixer card {card}: {err}", flush=True)
        return []
    print(f"capture mixer card {card} scontrols: {(scontrols.stdout or '').strip()}", flush=True)
    changed: list[str] = []
    for name in capture_control_names(scontrols.stdout or "", listing.stdout or ""):
        result = _set_capture_control(card, name)
        if result:
            changed.append(result)
    for raw_name in _raw_capture_names(contents.stdout or ""):
        result = _set_raw_capture(card, raw_name, contents.stdout or "")
        if result:
            changed.append(result)
    if changed:
        print(f"capture mixer card {card}: " + "; ".join(changed), flush=True)
    else:
        print(f"capture mixer card {card}: no capture controls changed", flush=True)
    _prepared_card = str(card)
    return changed


def _raw_capture_names(contents: str) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for line in contents.splitlines():
        match = re.search(r"name='([^']+)'", line)
        if not match:
            continue
        name = match.group(1)
        lowered = name.lower()
        if "capture" not in lowered and "mic" not in lowered:
            continue
        if name in seen:
            continue
        seen.add(name)
        names.append(name)
    return names


def _set_raw_capture(card: str, name: str, contents: str) -> str:
    lowered = name.lower()
    if "switch" in lowered:
        cmd = ["amixer", "-c", str(card), "cset", f"name={name}", "on"]
    elif "volume" in lowered:
        limit = _volume_limit(contents, name)
        cmd = ["amixer", "-c", str(card), "cset", f"name={name}", str(limit)]
    else:
        return ""
    result = _run(cmd)
    if result.returncode != 0:
        return ""
    summary = " ".join((result.stdout or "").split())
    return f"{name} raw on ({summary[:120]})"


def _volume_limit(contents: str, name: str) -> int:
    block = contents.split(f"name='{name}'", 1)[-1]
    match = re.search(r"max=(\d+)", block)
    if match:
        return int(match.group(1))
    values = re.search(r"values=([0-9,-]+)", block)
    if values:
        parts = [int(part) for part in values.group(1).split(",") if part.lstrip("-").isdigit()]
        if parts:
            return max(parts)
    return 7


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
    stream: "CaptureStream | None" = None,
    preroll: bytes = b"",
    noise_rms: float | None = None,
) -> Path:
    global last_record_heard_speech
    own_stream = stream is None
    if stream is None:
        stream = open_capture_stream(device)
    chunk_bytes = int(SAMPLE_RATE * CHUNK_MS / 1000) * 2
    frames: list[bytes] = []
    noise_chunks: list[bytes] = []
    silence_run = 0.0
    heard_speech = False
    threshold: float | None = None
    started = time.time()
    noise_ms = 0
    if preroll:
        frames.append(preroll)
    if noise_rms is not None:
        threshold = speech_threshold(noise_rms)
        print(
            f"capture noise floor {noise_rms:.1f}, speech threshold {threshold:.1f}",
            flush=True,
        )
        if preroll and rms_int16(preroll) >= threshold:
            heard_speech = True
    try:
        while time.time() - started < max_seconds:
            chunk = stream.read(chunk_bytes, timeout=1.0)
            if not chunk:
                if stream.poll() is not None:
                    break
                continue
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
        if own_stream:
            pass
    pcm = b"".join(frames)
    last_record_heard_speech = heard_speech
    if not pcm:
        detail = stream.error or "no samples"
        raise RuntimeError(detail)
    if not heard_speech:
        print("capture: no speech crossed the threshold; sending the whole buffer to Vosk", flush=True)
    target = out_path or Path("/tmp/deskbot_desk_capture.wav")
    return write_wav(target, pcm, SAMPLE_RATE, CHANNELS)


def record_seconds(device: str, seconds: float, out_path: Path) -> Path:
    stop_playback()
    stream = open_capture_stream(device)
    chunk_bytes = int(SAMPLE_RATE * CHUNK_MS / 1000) * 2
    needed = int(SAMPLE_RATE * max(0.2, seconds)) * 2
    frames: list[bytes] = []
    got = 0
    deadline = time.time() + max(1.0, seconds) + 1.5
    try:
        while got < needed and time.time() < deadline:
            chunk = stream.read(chunk_bytes, timeout=1.0)
            if not chunk:
                if stream.poll() is not None:
                    break
                continue
            frames.append(chunk)
            got += len(chunk)
    finally:
        stream.close()
    raw = b"".join(frames)
    if not raw:
        detail = stream.error or "no samples"
        raise RuntimeError(detail if "arecord" in detail or "ALSA" in detail else f"Microphone captured no audio ({detail})")
    return write_wav(out_path, raw[:needed] if len(raw) > needed else raw, SAMPLE_RATE, CHANNELS)


def release_capture_device() -> None:
    """Close every live arecord so playback or a new capture can open the card."""
    with _capture_lock:
        streams = list(_live_captures)
    for stream in streams:
        stream.close()


def playback_active() -> bool:
    with _play_lock:
        proc = _play_proc
    return proc is not None and proc.poll() is None


def stop_playback() -> None:
    """Kill the current aplay. A second press of Test speaker uses this."""
    global _play_proc
    _play_stop.set()
    with _play_lock:
        proc = _play_proc
        _play_proc = None
    _kill_proc(proc)


def play_wav(
    path: Path,
    device: str,
    volume: int = 100,
    timeout: float | None = None,
) -> None:
    """Play a clip once. Never retries. A hard timeout kills aplay."""
    release_capture_device()
    play_path = path
    if volume < 100:
        pcm, rate, _channels = read_wav(path)
        scaled = apply_volume(pcm, volume)
        play_path = path.with_name(path.stem + "_vol.wav")
        write_wav(play_path, scaled, rate, 1)
    if timeout is None:
        try:
            timeout = min(PLAYBACK_HARD_TIMEOUT, max(2.0, wav_duration_seconds(play_path) + 1.5))
        except Exception:
            timeout = TEST_SPEAKER_TIMEOUT
    cmd = ["aplay", "-q"]
    if device and device != "default":
        cmd += ["-D", device]
    cmd.append(str(play_path))
    _play_stop.clear()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    global _play_proc
    with _play_lock:
        _play_proc = proc
    deadline = time.time() + max(0.2, float(timeout))
    try:
        while proc.poll() is None:
            if _play_stop.is_set() or time.time() >= deadline:
                _kill_proc(proc)
                if _play_stop.is_set():
                    raise RuntimeError("Playback stopped")
                raise RuntimeError(f"Playback stopped after {timeout:.0f}s")
            time.sleep(0.05)
        _out, err = proc.communicate(timeout=1)
        if proc.returncode not in (0, None, -15, -9):
            raise RuntimeError((err or "aplay failed").strip() or "aplay failed")
    finally:
        with _play_lock:
            if _play_proc is proc:
                _play_proc = None
        _kill_proc(proc)


def open_capture_stream(device: str) -> "CaptureStream":
    stop_playback()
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
        self._stderr = bytearray()
        self._ring = bytearray()
        self.noise_rms: float | None = None
        with _capture_lock:
            _live_captures.append(self)
        try:
            self._start_preferred()
        except Exception:
            self.close()
            raise

    def _start_preferred(self) -> None:
        self._stderr = bytearray()
        self.error = ""
        self._proc = _spawn_arecord(self.device, SAMPLE_RATE, 1)
        self._drain_stderr()
        probe = self._read_raw(int(SAMPLE_RATE * CHUNK_MS / 1000) * 2, timeout=2.0)
        if probe:
            self._pending = probe
            return
        errors: list[str] = []
        first_error = self._capture_error()
        if first_error:
            errors.append(first_error)
        self.error = first_error
        self._stop_proc()
        for rate, channels in _NATIVE_FORMATS:
            self._stderr = bytearray()
            self.error = ""
            self._proc = _spawn_arecord(self.device, rate, channels)
            self._drain_stderr()
            need = int(rate * CHUNK_MS / 1000) * channels * 2
            probe = self._read_raw(need, timeout=2.0)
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
            next_error = self._capture_error()
            if next_error and next_error not in errors:
                errors.append(next_error)
            self.error = next_error or self.error
            self._stop_proc()
        raise RuntimeError("\n".join(errors) or "arecord failed")

    def read(self, nbytes: int, timeout: float | None = None) -> bytes:
        out = b""
        if self._pending:
            take = self._pending[:nbytes]
            self._pending = self._pending[nbytes:]
            out += take
        while len(out) < nbytes:
            if self._channels == 1 and self._rate == SAMPLE_RATE:
                chunk = self._read_raw(nbytes - len(out), timeout=timeout)
                if not chunk:
                    break
                out += chunk
                continue
            native_bytes = int(self._rate * CHUNK_MS / 1000) * self._channels * 2
            chunk = self._read_raw(native_bytes, timeout=timeout)
            if not chunk:
                break
            converted = _to_mono_16k(chunk, self._rate, self._channels)
            need = nbytes - len(out)
            out += converted[:need]
            if len(converted) > need:
                self._pending += converted[need:]
        if out:
            self._remember(out)
        return out

    def preroll(self) -> bytes:
        return bytes(self._ring)

    def _remember(self, data: bytes) -> None:
        self._ring.extend(data)
        limit = int(SAMPLE_RATE * PREROLL_SECONDS) * 2
        if len(self._ring) > limit:
            del self._ring[: len(self._ring) - limit]
        level = rms_int16(data)
        if self.noise_rms is None or level < self.noise_rms:
            self.noise_rms = level

    def _stop_proc(self) -> None:
        proc = self._proc
        self._proc = None
        _kill_proc(proc)

    def _capture_error(self) -> str:
        _kill_proc(self._proc)
        time.sleep(0.1)
        return self.error or self._stderr.decode("utf-8", "replace").strip()

    def close(self) -> None:
        with _capture_lock:
            if self in _live_captures:
                _live_captures.remove(self)
        self._stop_proc()
        time.sleep(0.15)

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

    def _drain_stderr(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return

        def _reader() -> None:
            try:
                data = proc.stderr.read() if proc.stderr is not None else b""
            except Exception:
                data = b""
            if data:
                self._stderr.extend(data)
                self.error = self._stderr.decode("utf-8", "replace").strip()

        threading.Thread(target=_reader, daemon=True).start()

    def _read_raw(self, nbytes: int, timeout: float | None = None) -> bytes:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return b""
        if timeout is None:
            return proc.stdout.read(nbytes) or b""
        selector = selectors.DefaultSelector()
        try:
            selector.register(proc.stdout, selectors.EVENT_READ)
            ready = selector.select(timeout)
            if not ready:
                return b""
            return proc.stdout.read(nbytes) or b""
        finally:
            selector.close()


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


def _kill_proc(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.kill()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.terminate()


def _looks_usb(text: str) -> str:
    lowered = text.lower()
    return "1" if any(hint in lowered for hint in _USB_HINTS) else "0"
