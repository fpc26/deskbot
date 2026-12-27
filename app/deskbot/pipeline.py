"""One voice turn: listen, transcribe, ask the brain, speak."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from deskbot import audio, stt, tts
from deskbot.brain import BrainError, ask_brain, handle_utterance
from deskbot.config import (
    append_transcript,
    load_secrets,
    load_settings,
    load_transcript,
)
from deskbot.wake import phrase_detected, strip_phrase

TEST_PHRASE = "Testing the speaker. Deskbot is ready."
READY_PHRASE = "Deskbot is ready. Say hey deskbot, then ask me anything."


class VoicePipeline:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake_thread: threading.Thread | None = None
        self.status = "idle"
        self.last_error = ""
        self._ptt = threading.Event()

    def start(self) -> None:
        if os.environ.get("TEST_MODE", "").strip() in ("1", "true", "yes"):
            self.status = "test"
            return
        self._stop.clear()
        self._wake_thread = threading.Thread(target=self._wake_loop, daemon=True)
        self._wake_thread.start()

    def stop(self) -> None:
        self._stop.set()

    def snapshot(self) -> dict[str, Any]:
        settings = load_settings()
        return {
            "status": self.status,
            "last_error": self.last_error,
            "wake_enabled": settings["wake_enabled"],
            "wake_phrase": settings["wake_phrase"],
            "transcript": load_transcript(),
        }

    def run_turn(self, source: str = "ptt", wav_path: Path | None = None) -> dict[str, str]:
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("A voice turn is already running")
        try:
            return self._run_turn_locked(source, wav_path)
        finally:
            self.status = "idle" if self.status != "test" else "test"
            self._lock.release()

    def test_mic(self) -> dict[str, Any]:
        settings = load_settings()
        device = audio.resolve_device(settings["capture_device"], "capture")
        playback = audio.resolve_device(settings["playback_device"], "playback")
        path = Path("/tmp/deskbot_desk_mictest.wav")
        with self._lock:
            self.status = "testing-mic"
            audio.record_seconds(device, 3.0, path)
            from deskbot.wavutil import peak_int16, read_wav, rms_int16

            pcm, _rate, _ch = read_wav(path)
            audio.play_wav(path, playback, settings["volume"])
            self.status = "idle"
        return {
            "ok": True,
            "device": device,
            "peak": peak_int16(pcm),
            "rms": round(rms_int16(pcm), 1),
        }

    def test_speaker(self) -> dict[str, Any]:
        settings = load_settings()
        playback = audio.resolve_device(settings["playback_device"], "playback")
        path = Path("/tmp/deskbot_desk_speakertest.wav")
        with self._lock:
            self.status = "testing-speaker"
            tts.synthesize(TEST_PHRASE, path)
            audio.play_wav(path, playback, settings["volume"])
            self.status = "idle"
        return {"ok": True, "device": playback, "phrase": TEST_PHRASE}

    def speak_text(self, phrase: str) -> dict[str, Any]:
        settings = load_settings()
        playback = audio.resolve_device(settings["playback_device"], "playback")
        path = Path("/tmp/deskbot_desk_confirm.wav")
        with self._lock:
            self.status = "speaking"
            tts.synthesize(phrase, path)
            if os.environ.get("TEST_MODE", "").strip() not in ("1", "true", "yes"):
                audio.play_wav(path, playback, settings["volume"])
            self.status = "idle" if self.status != "test" else "test"
        return {"ok": True, "phrase": phrase}

    def request_ptt(self) -> None:
        self._ptt.set()

    def _run_turn_locked(self, source: str, wav_path: Path | None) -> dict[str, str]:
        settings = load_settings()
        secrets = load_secrets()
        capture = audio.resolve_device(settings["capture_device"], "capture")
        playback = audio.resolve_device(settings["playback_device"], "playback")
        self.last_error = ""
        try:
            if wav_path is None:
                self.status = "listening"
                wav_path = audio.record_until_silence(capture)
            self.status = "transcribing"
            user_text = stt.transcribe(wav_path)
            if source == "wake":
                user_text = strip_phrase(user_text, settings["wake_phrase"]) or user_text
            if not user_text:
                reply = "I didn't catch that."
            else:
                self.status = "thinking"
                reply = handle_utterance(user_text, settings, secrets)
            self.status = "speaking"
            out = Path("/tmp/deskbot_desk_reply.wav")
            tts.synthesize(reply, out)
            if os.environ.get("TEST_MODE", "").strip() not in ("1", "true", "yes"):
                audio.play_wav(out, playback, settings["volume"])
            append_transcript(user_text, reply)
            return {"user": user_text, "assistant": reply, "wav": str(out)}
        except BrainError as exc:
            self.last_error = str(exc)
            reply = "I could not reach the brain."
            self._speak_error(reply, playback, settings["volume"])
            append_transcript("", reply)
            return {"user": "", "assistant": reply, "wav": ""}
        except Exception as exc:  # noqa: BLE001 - surface to UI/status
            self.last_error = str(exc)
            raise

    def _speak_error(self, reply: str, playback: str, volume: int) -> None:
        try:
            out = Path("/tmp/deskbot_desk_reply.wav")
            tts.synthesize(reply, out)
            if os.environ.get("TEST_MODE", "").strip() not in ("1", "true", "yes"):
                audio.play_wav(out, playback, volume)
        except Exception:
            pass

    def _wake_loop(self) -> None:
        while not self._stop.is_set():
            settings = load_settings()
            if not settings.get("wake_enabled"):
                if self._ptt.wait(timeout=0.4):
                    self._ptt.clear()
                    self._safe_turn("ptt")
                continue
            try:
                self._listen_for_wake(settings)
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)
                time.sleep(1.5)

    def _listen_for_wake(self, settings: dict[str, Any]) -> None:
        capture = audio.resolve_device(settings["capture_device"], "capture")
        rec = stt.make_recognizer(audio.SAMPLE_RATE)
        stream = audio.open_capture_stream(capture)
        chunk_bytes = int(audio.SAMPLE_RATE * audio.CHUNK_MS / 1000) * 2
        try:
            assert stream.stdout is not None
            while not self._stop.is_set():
                latest = load_settings()
                if not latest.get("wake_enabled"):
                    return
                if self._ptt.is_set():
                    self._ptt.clear()
                    stream.kill()
                    self._safe_turn("ptt")
                    return
                chunk = stream.stdout.read(chunk_bytes)
                if not chunk:
                    raise RuntimeError("Microphone stream ended")
                heard = ""
                if rec.AcceptWaveform(chunk):
                    heard = json.loads(rec.Result()).get("text") or ""
                else:
                    heard = json.loads(rec.PartialResult()).get("partial") or ""
                if phrase_detected(heard, latest["wake_phrase"]):
                    stream.kill()
                    self._safe_turn("wake")
                    return
        finally:
            if stream.poll() is None:
                stream.kill()
            try:
                stream.wait(timeout=2)
            except Exception:
                pass

    def _safe_turn(self, source: str) -> None:
        try:
            self.run_turn(source)
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            self.status = "idle"


pipeline = VoicePipeline()


def run_wav_turn(
    wav_path: Path,
    brain_fn: Callable[[str], str] | None = None,
    out_path: Path | None = None,
) -> dict[str, str]:
    """File-based turn used by CI smoke tests. Brain may be mocked."""
    user_text = stt.transcribe(wav_path)
    if brain_fn is None:
        reply = ask_brain(user_text or "hello", load_settings(), load_secrets())
    else:
        reply = brain_fn(user_text)
    target = out_path or Path("/tmp/deskbot_desk_smoke.wav")
    tts.synthesize(reply, target)
    return {"user": user_text, "assistant": reply, "wav": str(target)}
