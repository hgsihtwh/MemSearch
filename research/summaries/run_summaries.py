"""MEM-47: краткие описания роликов демонстрационной коллекции (языковая модель через агрегатор).

Нужны переменные MEMSEARCH_LLM_* (см. ml/llm.py). Модели передаются подпись, речь и текст
в кадре (research/ocr/ocr, MEM-58). Описание дописывается в
research/topics/enrichment/{id}.json (поле summary, схема enrichment). Уже готовые
описания не пересчитываются без --overwrite, так что прерванный запуск можно
продолжить. В конце печатается стоимость и пишется review.csv — 20 случайных
описаний с подписью и началом транскрипта для ручной проверки на выдуманные факты;
ответы проверяющего сохраняются, пока описание не изменилось.

    python research/summaries/run_summaries.py [--limit N] [--overwrite] [--clips 4 15 24]
"""

import argparse
import csv
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ml.llm import LLMClient  # noqa: E402
from ml.summarize import summarize  # noqa: E402

OUT = Path(__file__).resolve().parent
ENRICHMENT = ROOT / "research/topics/enrichment"
TRANSCRIPTS = ROOT / "research/transcription/transcripts"
OCR = ROOT / "research/ocr/ocr"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--clips", type=int, nargs="+", help="пересчитать только эти ролики")
    args = parser.parse_args()
    llm = LLMClient.from_env()
    if llm is None:
        parser.exit(
            2, "Задайте MEMSEARCH_LLM_BASE_URL, MEMSEARCH_LLM_API_KEY, MEMSEARCH_LLM_MODEL\n"
        )
    captions = {}
    with (ROOT / "research/collection/passport.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            captions[int(row["№"])] = row["Название / подпись"] or ""
    done, empty, failed = [], [], []
    for path in sorted(ENRICHMENT.glob("*.json"), key=lambda p: int(p.stem))[: args.limit]:
        item = json.loads(path.read_text(encoding="utf-8"))
        clip = item["clip_id"]
        selected = clip in args.clips if args.clips else args.overwrite
        if item.get("summary") and not selected:
            done.append(clip)
            continue
        transcript = TRANSCRIPTS / f"{clip}.json"
        speech = ""
        if transcript.exists():
            segments = json.loads(transcript.read_text(encoding="utf-8"))["segments"]
            speech = " ".join(s["text"] for s in segments)
        ocr_path = OCR / f"{clip}.json"
        ocr_text = None
        if ocr_path.exists():
            frames = json.loads(ocr_path.read_text(encoding="utf-8"))["frames"]
            ocr_text = " | ".join(f["text"] for f in frames if f["text"]) or None
        try:
            item["summary"] = summarize(llm, captions.get(clip), speech, ocr_text)
        except RuntimeError as exc:
            failed.append((clip, str(exc)))
            continue
        if item["summary"] is None:
            empty.append(clip)
        else:
            done.append(clip)
        path.write_text(json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(clip, item["summary"])
    sample = random.Random(47).sample(done, min(20, len(done)))
    answers, column = {}, "выдуманные факты (да/нет)"
    if (OUT / "review.csv").exists():
        with (OUT / "review.csv").open(encoding="utf-8-sig", newline="") as f:
            answers = {(int(r["№"]), r["описание"]): r[column] for r in csv.DictReader(f)}
    with (OUT / "review.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["№", "описание", "подпись", "начало речи", column])
        for clip in sorted(sample):
            item = json.loads((ENRICHMENT / f"{clip}.json").read_text(encoding="utf-8"))
            transcript = TRANSCRIPTS / f"{clip}.json"
            speech = ""
            if transcript.exists():
                segments = json.loads(transcript.read_text(encoding="utf-8"))["segments"]
                speech = " ".join(s["text"] for s in segments)[:300]
            answer = answers.get((clip, item["summary"]), "")
            writer.writerow([clip, item["summary"], captions.get(clip, "")[:300], speech, answer])
    usage = llm.usage
    report = {
        "model": llm.model,
        "described": len(done),
        "nothing_to_describe": empty,
        "failed": failed,
        "requests": usage.requests,
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "cost_rub": round(llm.cost_rub(), 2),
        "cost_per_clip_rub": round(llm.cost_rub() / max(usage.requests, 1), 3),
        "cost_2000_clips_rub": round(llm.cost_rub() / max(usage.requests, 1) * 2000, 0),
    }
    (OUT / "cost.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
