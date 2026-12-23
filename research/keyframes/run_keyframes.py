"""MEM-58: ключевые кадры роликов демонстрационной коллекции (видео не сохраняется).

    python research/keyframes/run_keyframes.py --out D:/memsearch_frames [--workers 3]

Кадры — ``{out}/{clip_id}/{n}.jpg`` и ``{out}/{clip_id}/frames.json`` (t каждого кадра);
уже обработанные ролики пропускаются, так что прерванный запуск можно продолжить.
Отчёт — ``report.csv`` рядом со скриптом. Ссылки — из паспорта коллекции.
"""

import argparse
import csv
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ml.keyframes import keyframes_from_url  # noqa: E402

OUT = Path(__file__).resolve().parent


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--yt-dlp", dest="yt_dlp", default="yt-dlp")
    parser.add_argument("--proxy", default=None)
    args = parser.parse_args()
    clips = {}
    with (ROOT / "research/collection/passport.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            clips[int(row["№"])] = row["Ссылка"]

    def work(clip, url):
        folder = args.out / str(clip)
        manifest = folder / "frames.json"
        if manifest.exists():
            data = json.loads(manifest.read_text(encoding="utf-8"))
            return clip, "skipped", len(data["frames"]), data.get("seconds", ""), ""
        started = time.perf_counter()
        try:
            result = keyframes_from_url(
                url, folder, ffmpeg=args.ffmpeg, yt_dlp=args.yt_dlp, proxy=args.proxy
            )
        except Exception as exc:  # noqa: BLE001 — один ролик не останавливает остальные
            return clip, "error", 0, "", str(exc)[:300]
        seconds = round(time.perf_counter() - started, 1)
        frames = [{"t": f["t"], "file": f["path"].name} for f in result["frames"]]
        manifest.write_text(
            json.dumps(
                {
                    "clip_id": clip,
                    "duration": result["duration"],
                    "scenes": result["scenes"],
                    "seconds": seconds,
                    "frames": frames,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return clip, "ok", len(frames), seconds, ""

    rows = []
    with ThreadPoolExecutor(args.workers) as pool:
        futures = [pool.submit(work, clip, url) for clip, url in sorted(clips.items())]
        for future in as_completed(futures):
            row = future.result()
            rows.append(row)
            print(*row, flush=True)
    rows.sort()
    with (OUT / "report.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["№", "статус", "кадров", "секунд", "ошибка"])
        writer.writerows(rows)
    errors = [r for r in rows if r[1] == "error"]
    print(f"готово: {len(rows) - len(errors)}, ошибок: {len(errors)}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
