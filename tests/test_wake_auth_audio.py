from __future__ import annotations

from pathlib import Path

from deskbot.audio import list_devices
from deskbot.auth import password_is_set, session_valid, set_password, verify_password, create_session
from deskbot.wake import phrase_detected, strip_phrase
from deskbot.wavutil import apply_volume, resample_mono, rms_int16, write_wav, read_wav


def test_wake_phrase_normalizes_and_strips() -> None:
    assert phrase_detected("Hey, Deskbot!", "hey deskbot")
    assert not phrase_detected("hello there", "hey deskbot")
    assert strip_phrase("hey deskbot what time is it", "hey deskbot") == "what time is it"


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


def test_parse_alsa_listing(monkeypatch) -> None:
    sample = """
**** List of CAPTURE Hardware Devices ****
card 0: Headphones [bcm2835 Headphones], device 0: bcm2835 Headphones [bcm2835 Headphones]
card 1: USB [Jabra SPEAK 510 USB], device 0: USB Audio [USB Audio]
"""

    class Result:
        stdout = sample
        stderr = ""
        returncode = 0

    monkeypatch.setattr("deskbot.audio._run", lambda cmd, timeout=10.0: Result())
    devices = list_devices("capture")
    assert devices[1]["id"] == "plughw:1,0"
    assert devices[1]["usb"] == "1"
