"""MEM-30: перераспознавание роликов, у которых в MEM-76 скачалась не та дорожка.

Ноутбук MEM-76 качал звук форматом ``bestaudio/best``. У TikTok это может быть отдельная
дорожка ``audio`` — полная версия фоновой песни, а не звук ролика. Признак: длительность
транскрипта больше чем на ``TOLERANCE`` секунд расходится с длительностью самого ролика.
``research/download/download.py`` такую дорожку не берёт, поэтому распознаётся его WAV.

    python -m research.transcription.retranscribe --input ПАПКА_download.py [--model ПУТЬ]

Алгоритм тот же, что в ``ml/transcribe.py`` (VAD 0,3; пустой результат — повтор без VAD,
``language='ru'``). Результат — ``rerun/{clip_id}.json``; ``make_transcripts.py`` берёт его
вместо исходного транскрипта. Файлы MEM-76 не меняются.
"""

import argparse
import json
import sys
import wave
from pathlib import Path

from ml.transcribe import _decode_audio, _segments

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "embeddings_check/results/transcripts"
RERUN = HERE / "rerun"
TOLERANCE = 2.0


def wrong_audio(input_dir):
    """(транскрипт по чужой дорожке; нет звука, проверить нельзя) — номера роликов."""
    result, unchecked = [], []
    for path in sorted(SOURCE.glob("*.json"), key=lambda p: int(p.stem)):
        audio = Path(input_dir) / "audio" / f"{int(path.stem)}.wav"
        if not audio.exists():
            unchecked.append(int(path.stem))
            continue
        with wave.open(str(audio)) as wav:
            actual = wav.getnframes() / wav.getframerate()
        duration = json.loads(path.read_text(encoding="utf-8"))["duration"]
        if abs(actual - duration) > TOLERANCE:
            result.append(int(path.stem))
    return result, unchecked


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--model", default="large-v3")
    parser.add_argument("--compute-type", default="float16")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args(argv)
    clips, unchecked = wrong_audio(args.input)
    print(f"НЕ ПРОВЕРЕНЫ, звука нет: {unchecked}", flush=True)
    print(f"не та дорожка: {len(clips)} — {clips}", flush=True)
    from faster_whisper import WhisperModel

    model = WhisperModel(args.model, device="cuda", compute_type=args.compute_type)
    RERUN.mkdir(exist_ok=True)
    for clip in clips:
        audio = _decode_audio(args.input / "audio" / f"{clip}.wav", args.ffmpeg)
        segments, _ = _segments(model, audio, True, "ru")
        vad = bool(segments)
        if not segments:
            segments, _ = _segments(model, audio, False, "ru")
        item = {
            "clip_id": clip,
            "model": "faster-whisper large-v3",
            "language": "ru",
            "duration": round(len(audio) / 16000, 2),
            "segments": [
                {"start": round(s["start"], 2), "end": round(s["end"], 2), "text": s["text"]}
                for s in segments
            ],
        }
        (RERUN / f"{clip}.json").write_text(
            json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        text = " ".join(s["text"] for s in segments)
        print(f"{clip} vad={vad} сегментов={len(segments)} | {text[:160]}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
