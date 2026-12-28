"""One voice turn: listen, transcribe, ask the brain, speak."""

from __future__ import annotations

import json
import math
import os
import struct
import threading
import time
from pathlib import Path
from typing import Any, Callable

from deskbot import __version__, audio, stt, tts
from deskbot.brain import BrainError, ask_brain, handle_utterance
from deskbot.config import (
    append_transcript,
    load_secrets,
    load_settings,
    load_transcript,
)
from deskbot.ntfy import STILL_WORKING, reply_watch, speak_limiter
from deskbot.reply_transport import ReplyEvent, get_transport
from deskbot.routing import CONNECT_TEST_REPLY
from deskbot.wake import phrase_detected, strip_phrase
from deskbot.wavutil import normalize_peak, peak_int16, read_wav, rms_int16, write_wav

TEST_PHRASE = "Testing the speaker. Deskbot is ready."
READY_PHRASE = "Deskbot is ready. Say hey deskbot, then ask me anything."


class VoicePipeline:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake_thread: threading.Thread | None = None
        self._reply_thread: threading.Thread | None = None
        self._timeout_thread: threading.Thread | None = None
        self.status = "idle"
        self.last_error = ""
        self._ptt = threading.Event()
        self.connect_test = {"state": "idle", "detail": "", "warning": ""}
        self.last_capture = {
            "peak": None,
            "rms": None,
            "device": "",
            "device_name": "",
            "heard": "",
            "gain": 1.0,
        }
        self.last_turn_empty = False
        self._wake_pause = threading.Event()
        self._wake_idle = threading.Event()
        self._wake_idle.set()
        self.speaker_playing = False

    def start(self) -> None:
        self._stop.clear()
        self._reply_thread = threading.Thread(target=self._reply_loop, daemon=True)
        self._reply_thread.start()
        self._timeout_thread = threading.Thread(target=self._timeout_loop, daemon=True)
        self._timeout_thread.start()
        if os.environ.get("TEST_MODE", "").strip() in ("1", "true", "yes"):
            self.status = "test"
            return
        settings = load_settings()
        capture = audio.resolve_device(settings["capture_device"], "capture")
        playback = audio.resolve_device(settings["playback_device"], "playback")
        audio.log_chosen_devices(capture, playback)
        audio.prepare_capture(capture, force=True)
        threading.Thread(target=tts.warm_phrase_cache, daemon=True).start()
        self._wake_thread = threading.Thread(target=self._wake_loop, daemon=True)
        self._wake_thread.start()

    def stop(self) -> None:
        self._stop.set()

    def snapshot(self) -> dict[str, Any]:
        settings = load_settings()
        capture = audio.resolve_device(settings["capture_device"], "capture")
        playback = audio.resolve_device(settings["playback_device"], "playback")
        return {
            "status": self.status,
            "last_error": self.last_error,
            "wake_enabled": settings["wake_enabled"],
            "wake_phrase": settings["wake_phrase"],
            "transcript": load_transcript(),
            "connect_test": dict(self.connect_test),
            "capture_device": capture,
            "capture_name": audio.device_label(capture, "capture"),
            "playback_device": playback,
            "playback_name": audio.device_label(playback, "playback"),
            "last_capture": dict(self.last_capture),
            "last_turn_empty": self.last_turn_empty,
            "version": __version__,
            "image_digest": _image_digest(),
            "speaker_playing": self.speaker_playing,
        }

    def run_turn(
        self,
        source: str = "ptt",
        wav_path: Path | None = None,
        stream: audio.CaptureStream | None = None,
        preroll: bytes = b"",
        noise_rms: float | None = None,
    ) -> dict[str, str]:
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("A voice turn is already running")
        try:
            if stream is None:
                self._pause_wake_capture()
            else:
                self._wake_pause.set()
            return self._run_turn_locked(source, wav_path, stream, preroll, noise_rms)
        finally:
            self.status = "idle" if self.status != "test" else "test"
            self._resume_wake_capture()
            self._lock.release()

    def test_mic(self) -> dict[str, Any]:
        settings = load_settings()
        device = audio.resolve_device(settings["capture_device"], "capture")
        playback = audio.resolve_device(settings["playback_device"], "playback")
        path = Path("/tmp/deskbot_desk_mictest.wav")
        with self._lock:
            self.status = "testing-mic"
            try:
                self._pause_wake_capture()
                audio.record_seconds(device, 3.0, path)
                pcm, _rate, _ch = read_wav(path)
                heard = stt.transcribe(path)
                boosted, gain = normalize_peak(pcm)
                write_wav(path, boosted, 16000, 1)
                self._remember_capture(device, pcm, heard, gain)
                self.last_error = ""
                if os.environ.get("TEST_MODE", "").strip() not in ("1", "true", "yes"):
                    try:
                        audio.play_wav(path, playback, settings["volume"], timeout=5.0)
                    except Exception as play_exc:  # noqa: BLE001 - capture result still returns
                        self.last_error = str(play_exc)
            except Exception as exc:  # noqa: BLE001 - surface exact arecord stderr
                self.last_error = str(exc).strip() or "Microphone test failed"
                raise RuntimeError(self.last_error) from exc
            finally:
                self._resume_wake_capture()
                self.status = "test" if os.environ.get("TEST_MODE", "").strip() in ("1", "true", "yes") else "idle"
        return {
            "ok": True,
            "device": device,
            "device_name": audio.device_label(device, "capture"),
            "peak": peak_int16(pcm),
            "rms": round(rms_int16(pcm), 1),
            "heard": heard,
            "gain": round(gain, 2),
        }

    def test_speaker(self) -> dict[str, Any]:
        if self.speaker_playing or audio.playback_active():
            self.stop_audio()
            return {"ok": True, "stopped": True, "phrase": TEST_PHRASE}
        settings = load_settings()
        playback = audio.resolve_device(settings["playback_device"], "playback")
        path = Path("/tmp/deskbot_desk_speakertest.wav")
        with self._lock:
            self.status = "testing-speaker"
            self.speaker_playing = True
            try:
                self._pause_wake_capture()
                tts.synthesize(TEST_PHRASE, path)
                if os.environ.get("TEST_MODE", "").strip() not in ("1", "true", "yes"):
                    audio.play_wav(
                        path,
                        playback,
                        settings["volume"],
                        timeout=audio.TEST_SPEAKER_TIMEOUT,
                    )
                self.last_error = ""
            except Exception as exc:  # noqa: BLE001
                if str(exc) == "Playback stopped":
                    self.last_error = ""
                    return {"ok": True, "stopped": True, "phrase": TEST_PHRASE}
                self.last_error = str(exc).strip() or "Speaker test failed"
                raise RuntimeError(self.last_error) from exc
            finally:
                audio.stop_playback()
                self.speaker_playing = False
                self._resume_wake_capture()
                self.status = "test" if os.environ.get("TEST_MODE", "").strip() in ("1", "true", "yes") else "idle"
        return {"ok": True, "stopped": False, "device": playback, "phrase": TEST_PHRASE}

    def stop_audio(self) -> dict[str, bool]:
        audio.stop_playback()
        self.speaker_playing = False
        return {"ok": True, "stopped": True}

    def deliver_reply(self, event: ReplyEvent) -> dict[str, Any]:
        text = (event.text or "").strip()
        if not text:
            raise RuntimeError("Reply text is empty")
        if self.connect_test.get("state") == "waiting":
            self.connect_test = {
                "state": "ok",
                "detail": text or CONNECT_TEST_REPLY,
                "warning": self.connect_test.get("warning") or "",
            }
        pending = reply_watch.take(event.prompt_id)
        user = pending.user if pending else ""
        if speak_limiter.allow() or os.environ.get("TEST_MODE", "").strip() in ("1", "true", "yes"):
            self.speak_incoming(text, chime=True, user_text=user)
        else:
            append_transcript(user, text)
        return {"ok": True, "user": user, "assistant": text, "prompt_id": pending.prompt_id if pending else ""}

    def speak_incoming(self, phrase: str, chime: bool = True, user_text: str = "") -> None:
        settings = load_settings()
        playback = audio.resolve_device(settings["playback_device"], "playback")
        acquired = self._lock.acquire(timeout=30)
        if not acquired:
            append_transcript(user_text, phrase)
            return
        try:
            self._pause_wake_capture()
            self.status = "speaking"
            if chime:
                chime_path = Path("/tmp/deskbot_desk_chime.wav")
                write_wav(chime_path, _chime_pcm(), 16000, 1)
                if os.environ.get("TEST_MODE", "").strip() not in ("1", "true", "yes"):
                    audio.play_wav(chime_path, playback, settings["volume"])
            path = Path("/tmp/deskbot_desk_incoming.wav")
            tts.synthesize(phrase, path)
            if os.environ.get("TEST_MODE", "").strip() not in ("1", "true", "yes"):
                audio.play_wav(path, playback, settings["volume"])
            append_transcript(user_text, phrase)
        finally:
            self.status = "idle" if self.status != "test" else "test"
            self._resume_wake_capture()
            self._lock.release()

    def speak_text(self, phrase: str) -> dict[str, Any]:
        settings = load_settings()
        playback = audio.resolve_device(settings["playback_device"], "playback")
        path = Path("/tmp/deskbot_desk_confirm.wav")
        with self._lock:
            self._pause_wake_capture()
            try:
                self.status = "speaking"
                tts.synthesize(phrase, path)
                if os.environ.get("TEST_MODE", "").strip() not in ("1", "true", "yes"):
                    audio.play_wav(path, playback, settings["volume"])
            finally:
                self.status = "idle" if self.status != "test" else "test"
                self._resume_wake_capture()
        return {"ok": True, "phrase": phrase}

    def request_ptt(self) -> None:
        self._ptt.set()

    def _run_turn_locked(
        self,
        source: str,
        wav_path: Path | None,
        stream: audio.CaptureStream | None,
        preroll: bytes,
        noise_rms: float | None,
    ) -> dict[str, str]:
        settings = load_settings()
        secrets = load_secrets()
        capture = audio.resolve_device(settings["capture_device"], "capture")
        playback = audio.resolve_device(settings["playback_device"], "playback")
        self.last_error = ""
        try:
            if wav_path is None:
                self.status = "listening"
                wav_path = audio.record_until_silence(
                    capture,
                    stream=stream,
                    preroll=preroll,
                    noise_rms=noise_rms,
                )
            pcm, _rate, _ch = read_wav(wav_path)
            _boosted, gain = normalize_peak(pcm)
            self.status = "transcribing"
            user_text = stt.transcribe(wav_path)
            self._remember_capture(capture, pcm, user_text, gain)
            if source == "wake":
                user_text = strip_phrase(user_text, settings["wake_phrase"]) or user_text
            if source == "wake" and not user_text and not audio.last_record_heard_speech:
                self.last_turn_empty = True
                return {"user": "", "assistant": "", "wav": ""}
            if not user_text:
                reply = "I didn't catch that."
                self.last_turn_empty = True
            else:
                self.last_turn_empty = False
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
            reply = "I could not reach your bot."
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

    def _pause_wake_capture(self) -> None:
        self._wake_pause.set()
        if self._wake_thread is not None and threading.current_thread() is self._wake_thread:
            return
        audio.release_capture_device()
        self._wake_idle.wait(timeout=3)

    def _resume_wake_capture(self) -> None:
        self._wake_pause.clear()

    def _wake_loop(self) -> None:
        while not self._stop.is_set():
            if self._wake_pause.is_set():
                self._wake_idle.set()
                self._stop.wait(0.1)
                continue
            self._wake_idle.clear()
            settings = load_settings()
            if not settings.get("wake_enabled"):
                self._wake_idle.set()
                if self._ptt.wait(timeout=0.4):
                    self._ptt.clear()
                    self._safe_turn("ptt")
                continue
            try:
                handoff = self._listen_for_wake(settings)
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)
                time.sleep(1.5)
                continue
            if handoff is None:
                continue
            source, stream, preroll, noise_rms = handoff
            self._safe_turn(source, stream=stream, preroll=preroll, noise_rms=noise_rms)

    def _listen_for_wake(
        self,
        settings: dict[str, Any],
    ) -> tuple[str, audio.CaptureStream, bytes, float | None] | None:
        capture = audio.resolve_device(settings["capture_device"], "capture")
        rec = stt.make_wake_recognizer(audio.SAMPLE_RATE, settings["wake_phrase"])
        stream = audio.open_capture_stream(capture)
        chunk_bytes = int(audio.SAMPLE_RATE * audio.CHUNK_MS / 1000) * 2
        handed_off = False
        try:
            while not self._stop.is_set():
                if self._wake_pause.is_set():
                    return None
                latest = load_settings()
                if not latest.get("wake_enabled"):
                    return None
                if self._ptt.is_set():
                    self._ptt.clear()
                    handed_off = True
                    return ("ptt", stream, stream.preroll(), stream.noise_rms)
                chunk = stream.read(chunk_bytes, timeout=0.4)
                if not chunk:
                    if self._wake_pause.is_set() or self._stop.is_set():
                        return None
                    if stream.poll() is None:
                        continue
                    raise RuntimeError(stream.error or "Microphone stream ended")
                heard = ""
                if rec.AcceptWaveform(chunk):
                    heard = json.loads(rec.Result()).get("text") or ""
                else:
                    heard = json.loads(rec.PartialResult()).get("partial") or ""
                if phrase_detected(heard, latest["wake_phrase"]):
                    handed_off = True
                    return ("wake", stream, stream.preroll(), stream.noise_rms)
        finally:
            if not handed_off:
                stream.close()
            self._wake_idle.set()
        return None

    def _remember_capture(self, device: str, pcm: bytes, heard: str, gain: float) -> None:
        self.last_capture = {
            "peak": peak_int16(pcm),
            "rms": round(rms_int16(pcm), 1),
            "device": device,
            "device_name": audio.device_label(device, "capture"),
            "heard": heard,
            "gain": round(gain, 2),
        }

    def _safe_turn(
        self,
        source: str,
        stream: audio.CaptureStream | None = None,
        preroll: bytes = b"",
        noise_rms: float | None = None,
    ) -> None:
        try:
            self.run_turn(source, stream=stream, preroll=preroll, noise_rms=noise_rms)
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            self.status = "idle"
            if stream is not None:
                stream.close()

    def _reply_loop(self) -> None:
        while not self._stop.is_set():
            settings = load_settings()
            transport = get_transport(settings)
            try:
                transport.listen(self._stop, self._on_reply)
            except Exception:
                self.last_error = "Reply listener reconnecting"
            if self._stop.is_set():
                return
            self._stop.wait(0.5)

    def _on_reply(self, event: ReplyEvent) -> None:
        try:
            self.deliver_reply(event)
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)

    def _timeout_loop(self) -> None:
        while not self._stop.wait(1):
            settings = load_settings()
            if reply_watch.due(float(settings.get("reply_timeout_seconds") or 120)):
                try:
                    self.speak_incoming(STILL_WORKING, chime=False)
                except Exception as exc:  # noqa: BLE001
                    self.last_error = str(exc)


def _image_digest() -> str:
    raw = (os.environ.get("DESKBOT_IMAGE_DIGEST") or "").strip()
    if raw.startswith("sha256:"):
        raw = raw.split(":", 1)[1]
    return raw[:12]


def _chime_pcm() -> bytes:
    frames = []
    for index in range(1600):
        sample = int(8000 * math.sin(2 * math.pi * 880 * index / 16000))
        frames.append(struct.pack("<h", sample))
    return b"".join(frames)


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
