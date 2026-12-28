from __future__ import annotations

from pathlib import Path

import struct

from deskbot.audio import (
    capture_control_names,
    card_index,
    list_devices,
    parse_capture_controls,
    pick_usb_device,
    speech_threshold,
)


from deskbot.auth import password_is_set, session_valid, set_password, verify_password, create_session
from deskbot.wake import phrase_detected, strip_phrase, wake_grammar
from deskbot.wavutil import (
    apply_volume,
    normalize_peak,
    peak_int16,
    resample_mono,
    rms_int16,
    write_wav,
    read_wav,
)


def test_wake_phrase_normalizes_and_strips() -> None:
    assert phrase_detected("Hey, Deskbot!", "hey deskbot")
    assert not phrase_detected("hello there", "hey deskbot")
    assert strip_phrase("hey deskbot what time is it", "hey deskbot") == "what time is it"


def test_wake_accepts_vosk_deskbot_variants() -> None:
    for heard in (
        "hey desk bot",
        "a desk bot",
        "hey desk but",
        "hey desk got",
        "Hey, desk bot!",
    ):
        assert phrase_detected(heard, "hey deskbot"), heard
    assert not phrase_detected("hello there", "hey deskbot")
    assert not phrase_detected("desk", "hey deskbot")
    assert not phrase_detected("desk bot", "hey deskbot")
    assert not phrase_detected("desk got", "hey deskbot")
    assert not phrase_detected("desk but", "hey deskbot")
    assert strip_phrase("hey desk bot what time is it", "hey deskbot") == "what time is it"
    assert strip_phrase("a desk bot lights on", "hey deskbot") == "lights on"
    grammar = wake_grammar("hey deskbot")
    assert "hey desk bot" in grammar
    assert "a desk bot" in grammar
    assert "hey desk but" in grammar
    assert "desk bot" in grammar
    assert "desk got" in grammar
    assert "[unk]" in grammar
    assert "deskbot" not in grammar


def test_custom_wake_phrase_stays_specific() -> None:
    assert phrase_detected("hey computer", "hey computer")
    assert not phrase_detected("desk bot", "hey computer")


def test_password_hash_and_session(tmp_path: Path) -> None:
    assert not password_is_set(tmp_path)
    set_password("desk-secret", tmp_path)
    assert password_is_set(tmp_path)
    assert verify_password("desk-secret", tmp_path)
    assert not verify_password("wrong-password", tmp_path)
    token = create_session(tmp_path)
    assert session_valid(token, tmp_path)
    raw = (tmp_path / "auth.json").read_text(encoding="utf-8")
    assert "desk-secret" not in raw


def test_wav_volume_and_resample(tmp_path: Path) -> None:
    pcm = (b"\x00\x10" * 1600)
    path = write_wav(tmp_path / "a.wav", pcm, 16000)
    loaded, rate, channels = read_wav(path)
    assert rate == 16000 and channels == 1
    assert rms_int16(loaded) > 0
    quieter = apply_volume(loaded, 50)
    assert rms_int16(quieter) < rms_int16(loaded)
    up = resample_mono(loaded, 16000, 22050)
    assert len(up) > len(loaded)


def _pcm_with_peak(peak: int, count: int = 160) -> bytes:
    samples = [0] * count
    samples[0] = peak
    samples[1] = -peak
    return struct.pack(f"<{count}h", *samples)


def test_normalize_peak_caps_gain_and_leaves_silence() -> None:
    quiet = _pcm_with_peak(200)
    boosted, gain = normalize_peak(quiet)
    assert gain == 20.0
    assert peak_int16(boosted) == 4000
    mid = _pcm_with_peak(2000)
    boosted_mid, mid_gain = normalize_peak(mid)
    assert mid_gain == 8.0
    assert peak_int16(boosted_mid) == 16000
    loud = _pcm_with_peak(20000)
    same, loud_gain = normalize_peak(loud)
    assert loud_gain == 1.0
    assert same == loud
    silent = b"\x00\x00" * 32
    unchanged, silent_gain = normalize_peak(silent)
    assert silent_gain == 1.0
    assert unchanged == silent


def test_adaptive_speech_threshold() -> None:
    assert speech_threshold(0) == 80
    assert speech_threshold(10) == 80
    assert speech_threshold(40) == 120
    assert speech_threshold(200) == 600


def test_quiet_capture_still_returns_full_buffer(monkeypatch, tmp_path: Path) -> None:
    from deskbot import audio

    chunk = b"\x10\x00" * int(audio.SAMPLE_RATE * audio.CHUNK_MS / 1000)
    chunks = [chunk] * 8

    class FakeStream:
        error = ""

        def read(self, _nbytes: int, timeout: float | None = None) -> bytes:
            return chunks.pop(0) if chunks else b""

        def poll(self) -> int | None:
            return None if chunks else 0

        def close(self) -> None:
            return None

    monkeypatch.setattr(audio, "open_capture_stream", lambda _device: FakeStream())
    monkeypatch.setattr(audio, "MAX_SECONDS", 0.7)
    path = audio.record_until_silence("plughw:1,0", max_seconds=0.7, out_path=tmp_path / "quiet.wav")
    pcm, rate, channels = read_wav(path)
    assert rate == 16000 and channels == 1
    assert len(pcm) == 8 * len(chunk)
    assert peak_int16(pcm) == 16


def test_parse_capture_mixer_controls() -> None:
    sample = """
Simple mixer control 'Speaker',0
  Capabilities: pvolume pswitch
  Playback channels: Front Left - Front Right
Simple mixer control 'Mic',0
  Capabilities: cvolume cvolume-joined cswitch cswitch-joined
  Capture channels: Mono
  Limits: Capture 0 - 30
  Mono: Capture 0 [0%] [0.00dB] [off]
Simple mixer control 'Capture',0
  Capabilities: cvolume cswitch
  Capture channels: Front Left - Front Right
Simple mixer control 'Headset',0
  Capabilities: cswitch cswitch-joined
"""
    assert parse_capture_controls(sample) == ["Mic", "Capture", "Headset"]
    scontrols = """
Simple mixer control 'PCM',0
Simple mixer control 'Headset',0
"""
    assert capture_control_names(scontrols, sample) == ["Headset", "Mic", "Capture"]
    assert card_index("plughw:1,0") == "1"
    assert card_index("hw:2,0") == "2"


def test_parse_alsa_listing(monkeypatch) -> None:
    capture = """
**** List of CAPTURE Hardware Devices ****
card 0: Headphones [bcm2835 Headphones], device 0: bcm2835 Headphones [bcm2835 Headphones]
card 2: Device [USB Audio Device], device 0: USB Audio [USB Audio]
card 1: USB [Jabra SPEAK 510 USB], device 0: USB Audio [USB Audio]
"""
    playback = """
**** List of PLAYBACK Hardware Devices ****
card 0: Headphones [bcm2835 Headphones], device 0: bcm2835 Headphones [bcm2835 Headphones]
card 1: USB [Jabra SPEAK 510 USB], device 0: USB Audio [USB Audio]
"""
    calls: list[str] = []

    class Result:
        def __init__(self, stdout: str) -> None:
            self.stdout = stdout
            self.stderr = ""
            self.returncode = 0

    def fake_run(cmd, timeout=10.0):
        calls.append(cmd[0])
        if cmd[0] == "arecord":
            return Result(capture)
        if cmd[0] == "aplay":
            return Result(playback)
        return Result("")

    from deskbot.audio import clear_device_cache

    clear_device_cache()
    monkeypatch.setattr("deskbot.audio._run", fake_run)
    devices = list_devices("capture", refresh=True)
    assert calls == ["arecord"]
    assert devices[1]["id"] == "plughw:2,0"
    assert devices[2]["id"] == "plughw:1,0"
    assert devices[2]["usb"] == "1"
    assert pick_usb_device("capture") == "plughw:1,0"
    calls.clear()
    assert pick_usb_device("playback") == "plughw:1,0"
    assert calls == ["aplay"]


def test_play_wav_kills_a_hung_player(monkeypatch, tmp_path: Path) -> None:
    from deskbot import audio

    path = write_wav(tmp_path / "tone.wav", b"\x00\x00" * 160, 16000)
    killed = {"count": 0}

    class Proc:
        returncode = None

        def poll(self):
            return self.returncode

        def kill(self):
            killed["count"] += 1
            self.returncode = -9

        def wait(self, timeout=2):
            return self.returncode

        def communicate(self, timeout=1):
            return "", ""

    monkeypatch.setattr(audio.subprocess, "Popen", lambda *args, **kwargs: Proc())
    monkeypatch.setattr(audio, "release_capture_device", lambda: None)
    try:
        audio.play_wav(path, "default", timeout=0.2)
        raise AssertionError("hung playback should stop")
    except RuntimeError as exc:
        assert "Playback stopped" in str(exc)
    assert killed["count"] >= 1
