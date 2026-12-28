"""Speech-to-text using Vosk. Logic follows KosmoHub kosmo_stt.py."""

from __future__ import annotations

import json
import os
import wave
from pathlib import Path

from deskbot.wavutil import ensure_mono_16k, normalize_peak
from deskbot.wake import wake_grammar

_model = None


def model_path() -> Path:
    return Path(os.environ.get("VOSK_MODEL", "/opt/models/vosk-model-small-en-us"))


def get_model():
    global _model
    if _model is None:
        from vosk import Model, SetLogLevel

        SetLogLevel(-1)
        path = model_path()
        if not path.exists():
            raise FileNotFoundError(f"Vosk model not found at {path}")
        _model = Model(str(path))
    return _model


def transcribe(wav_path: Path) -> str:
    from vosk import KaldiRecognizer

    prepared = wav_path
    tmp = None
    try:
        import tempfile

        handle = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        handle.close()
        tmp = Path(handle.name)
        prepared = ensure_mono_16k(wav_path, tmp)
        with wave.open(str(prepared), "rb") as wf:
            if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
                raise ValueError("Expected mono 16-bit PCM WAV")
            rec = KaldiRecognizer(get_model(), wf.getframerate())
            rec.SetWords(False)
            parts: list[str] = []
            pcm = wf.readframes(wf.getnframes())
            pcm, _gain = normalize_peak(pcm)
            offset = 0
            frame_bytes = 4000 * 2
            while offset < len(pcm):
                data = pcm[offset : offset + frame_bytes]
                offset += frame_bytes
                if rec.AcceptWaveform(data):
                    result = json.loads(rec.Result())
                    if result.get("text"):
                        parts.append(result["text"])
            final = json.loads(rec.FinalResult())
            if final.get("text"):
                parts.append(final["text"])
        return " ".join(parts).strip()
    finally:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass


def make_recognizer(sample_rate: int = 16000):
    from vosk import KaldiRecognizer

    rec = KaldiRecognizer(get_model(), sample_rate)
    rec.SetWords(False)
    return rec


def make_wake_recognizer(sample_rate: int = 16000, phrase: str = "hey deskbot"):
    from vosk import KaldiRecognizer

    grammar = wake_grammar(phrase)
    try:
        rec = KaldiRecognizer(get_model(), sample_rate, grammar)
    except Exception as exc:  # noqa: BLE001 - fall back to open recognition
        print(f"wake grammar unavailable ({exc}); using open recognition", flush=True)
        rec = KaldiRecognizer(get_model(), sample_rate)
    rec.SetWords(False)
    return rec
