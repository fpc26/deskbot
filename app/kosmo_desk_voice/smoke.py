"""CI smoke: WAV -> Vosk STT -> mocked brain -> Piper TTS -> WAV."""

from __future__ import annotations

import argparse
import wave
from pathlib import Path

from kosmo_desk_voice.pipeline import run_wav_turn
from kosmo_desk_voice.tts import synthesize
from kosmo_desk_voice.wavutil import ensure_mono_16k, wav_duration_seconds


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-wav", default="")
    parser.add_argument("--out-wav", default="/tmp/kosmo_smoke_out.wav")
    args = parser.parse_args()

    work = Path("/tmp/kosmo_smoke")
    work.mkdir(parents=True, exist_ok=True)
    if args.in_wav:
        source = Path(args.in_wav)
    else:
        spoken = work / "prompt_raw.wav"
        synthesize("hello kosmo, are you there", spoken)
        source = ensure_mono_16k(spoken, work / "prompt.wav")

    def fake_brain(text: str) -> str:
        heard = text.strip() or "silence"
        return f"I heard {heard}."

    result = run_wav_turn(source, brain_fn=fake_brain, out_path=Path(args.out_wav))
    out = Path(result["wav"])
    if not out.exists():
        raise SystemExit("smoke failed: no output wav")
    with wave.open(str(out), "rb") as handle:
        frames = handle.getnframes()
        rate = handle.getframerate()
    if frames < 1000 or rate < 8000:
        raise SystemExit(f"smoke failed: weak wav frames={frames} rate={rate}")
    duration = wav_duration_seconds(out)
    print(
        f"smoke ok user={result['user']!r} assistant={result['assistant']!r} "
        f"duration={duration:.2f}s frames={frames}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
