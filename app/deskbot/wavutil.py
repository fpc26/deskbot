"""Minimal WAV helpers. Avoids audioop (removed in Python 3.13)."""

from __future__ import annotations

import struct
import wave
from pathlib import Path

TARGET_PEAK = 16000
MAX_CAPTURE_GAIN = 20.0


def write_wav(path: Path, pcm: bytes, sample_rate: int = 16000, channels: int = 1) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm)
    return path


def read_wav(path: Path) -> tuple[bytes, int, int]:
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        sample_rate = handle.getframerate()
        sampwidth = handle.getsampwidth()
        frames = handle.readframes(handle.getnframes())
    if sampwidth != 2:
        raise ValueError("Expected 16-bit PCM WAV")
    if channels == 2:
        frames = stereo_to_mono(frames)
        channels = 1
    if channels != 1:
        raise ValueError("Expected mono or stereo PCM WAV")
    return frames, sample_rate, channels


def wav_duration_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        rate = handle.getframerate() or 1
        return handle.getnframes() / float(rate)


def rms_int16(pcm: bytes) -> float:
    count = len(pcm) // 2
    if count == 0:
        return 0.0
    samples = struct.unpack(f"<{count}h", pcm[: count * 2])
    total = 0.0
    for sample in samples:
        total += float(sample) * float(sample)
    return (total / count) ** 0.5


def peak_int16(pcm: bytes) -> int:
    count = len(pcm) // 2
    if count == 0:
        return 0
    samples = struct.unpack(f"<{count}h", pcm[: count * 2])
    return max(abs(sample) for sample in samples)


def apply_gain(pcm: bytes, gain: float) -> bytes:
    if not pcm or abs(gain - 1.0) < 0.001:
        return pcm
    count = len(pcm) // 2
    samples = struct.unpack(f"<{count}h", pcm[: count * 2])
    scaled = [max(-32768, min(32767, int(round(sample * gain)))) for sample in samples]
    return struct.pack(f"<{count}h", *scaled)


def normalize_peak(
    pcm: bytes,
    target_peak: int = TARGET_PEAK,
    max_gain: float = MAX_CAPTURE_GAIN,
) -> tuple[bytes, float]:
    """Boost quiet PCM toward target_peak. Gain is capped and never attenuates."""
    peak = peak_int16(pcm)
    if peak <= 0:
        return pcm, 1.0
    gain = min(float(max_gain), float(target_peak) / float(peak))
    if gain < 1.0:
        gain = 1.0
    return apply_gain(pcm, gain), gain


def apply_volume(pcm: bytes, volume: int) -> bytes:
    gain = max(0, min(100, int(volume))) / 100.0
    if gain == 1.0:
        return pcm
    count = len(pcm) // 2
    samples = struct.unpack(f"<{count}h", pcm[: count * 2])
    scaled = [max(-32768, min(32767, int(sample * gain))) for sample in samples]
    return struct.pack(f"<{count}h", *scaled)


def stereo_to_mono(pcm: bytes) -> bytes:
    count = len(pcm) // 4
    if count == 0:
        return b""
    samples = struct.unpack(f"<{count * 2}h", pcm[: count * 4])
    mono = []
    for index in range(0, len(samples), 2):
        mono.append(int((samples[index] + samples[index + 1]) / 2))
    return struct.pack(f"<{count}h", *mono)


def resample_mono(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    if src_rate == dst_rate or not pcm:
        return pcm
    src_count = len(pcm) // 2
    samples = struct.unpack(f"<{src_count}h", pcm[: src_count * 2])
    dst_count = max(1, int(round(src_count * dst_rate / float(src_rate))))
    out = []
    if src_count == 1:
        out = [samples[0]] * dst_count
    else:
        for index in range(dst_count):
            position = index * (src_count - 1) / float(dst_count - 1)
            left = int(position)
            right = min(left + 1, src_count - 1)
            frac = position - left
            value = int(samples[left] * (1.0 - frac) + samples[right] * frac)
            out.append(max(-32768, min(32767, value)))
    return struct.pack(f"<{len(out)}h", *out)


def ensure_mono_16k(path: Path, dest: Path | None = None) -> Path:
    pcm, rate, _channels = read_wav(path)
    if rate != 16000:
        pcm = resample_mono(pcm, rate, 16000)
    target = dest or path
    return write_wav(target, pcm, 16000, 1)
