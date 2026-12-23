"""MEM-58: текст в кадре по ключевым кадрам коллекции (результат research/keyframes).

    python research/ocr/run_ocr.py --frames D:/memsearch_frames [--cpu]

Пишет ocr/{clip_id}.json (схема ocr) и timing.csv (время OCR на ролик) рядом со скриптом.
"""

import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ml.ocr import load_reader, ocr_frames  # noqa: E402

OUT = Path(__file__).resolve().parent


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=Path, required=True)
    parser.add_argument("--cpu", action="store_true")
    args = parser.parse_args()
    reader = load_reader(gpu=not args.cpu)
    out = OUT / "ocr"
    out.mkdir(exist_ok=True)
    rows = []
    manifests = sorted(args.frames.glob("*/frames.json"), key=lambda p: int(p.parent.name))
    for manifest in manifests:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        frames = [{"t": f["t"], "path": manifest.parent / f["file"]} for f in data["frames"]]
        started = time.perf_counter()
        result = ocr_frames(reader, data["clip_id"], frames)
        seconds = round(time.perf_counter() - started, 2)
        (out / f"{data['clip_id']}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        chars = sum(len(f["text"]) for f in result["frames"])
        rows.append([data["clip_id"], len(frames), len(result["frames"]), chars, seconds])
        print(data["clip_id"], len(result["frames"]), chars, seconds, flush=True)
    with (OUT / "timing.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["№", "кадров", "кадров с текстом", "символов", "секунд OCR"])
        writer.writerows(rows)
    with_text = sum(1 for r in rows if r[2])
    print(f"роликов {len(rows)}, с текстом в кадре {with_text}")


if __name__ == "__main__":
    main()
