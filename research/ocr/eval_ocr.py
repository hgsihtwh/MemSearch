"""MEM-58: даёт ли текст в кадре прирост поиска и не ухудшает ли остальное (в памяти).

Конфигурация поиска — рабочая (MEM-41: окно 10/5, подпись ×1,02, лучший фрагмент);
к ней добавляются OCR-фрагменты из ``ocr/`` с весом ``w``. Два набора запросов:

* 107 контрольных запросов MEM-17 — Recall@10 и MRR не должны упасть;
* ``screen_queries.csv`` — запросы по тексту, который есть **только на экране**
  (нет ни в подписи, ни в речи), составлены вручную по результатам OCR.

    python research/ocr/eval_ocr.py --model ПУТЬ_К_E5 --device cuda
"""

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research/search_tuning"))

import tune  # noqa: E402

from ml.lexical import load_queries  # noqa: E402
from ml.ocr import ocr_chunks  # noqa: E402
from ml.search import CAPTION_WEIGHT  # noqa: E402

OUT = Path(__file__).resolve().parent
WEIGHTS = (0.95, 1.0, 1.02)


def screen_queries():
    path = OUT / "screen_queries.csv"
    with path.open(encoding="utf-8-sig") as f:
        return [
            {"id": int(r["№"]), "query": r["Запрос"], "answers": [int(r["Ролик"])]}
            for r in csv.DictReader(f)
        ]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="intfloat/multilingual-e5-large")
    parser.add_argument("--device", default=None)
    args = parser.parse_args()
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(args.model, device=args.device)
    captions, transcripts = tune.read_collection()
    chunks = tune.build_chunks(captions, transcripts, 10, 5)
    for path in sorted((OUT / "ocr").glob("*.json")):
        ocr = json.loads(path.read_text(encoding="utf-8"))
        chunks += [(ocr["clip_id"], c["source"], c["text"]) for c in ocr_chunks(ocr)]
    passages = tune.encode(model, [t for _, _, t in chunks], "passage: ")
    clip_of = [c for c, _, _ in chunks]
    source_of = [s for _, s, _ in chunks]
    control = load_queries(ROOT, set(captions))
    screen = screen_queries()
    rows = []
    for name, queries in (("контрольные MEM-17", control), ("только на экране", screen)):
        vectors = tune.encode(model, [q["query"] for q in queries], "query: ")
        sims = vectors @ passages.T
        for weight in (None, *WEIGHTS):
            weights = {"caption": CAPTION_WEIGHT, "speech": 1.0}
            if weight is not None:
                weights["ocr"] = weight
            rankings = []
            for row in sims:
                best = {}
                for sim, clip, source in zip(row, clip_of, source_of, strict=True):
                    if source not in weights:
                        continue
                    score = float(sim) * weights[source]
                    best[clip] = max(best.get(clip, -9.0), score)
                rankings.append(tune.ranking_from(best))
            metrics, _ = tune.evaluate(queries, rankings)
            rows.append(
                {
                    "набор": name,
                    "OCR": "нет" if weight is None else f"вес {weight}",
                    "запросов": metrics["evaluated"],
                    "Recall@1": round(metrics["recall_at_1"], 3),
                    "Recall@10": round(metrics["recall_at_10"], 3),
                    "MRR": round(metrics["mrr"], 3),
                    "промахи": " ".join(map(str, metrics["missed"])),
                }
            )
    with (OUT / "eval.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    ocr_count = sum(s == "ocr" for s in source_of)
    print(f"OCR-фрагментов: {ocr_count}")
    for row in rows:
        print(row)


if __name__ == "__main__":
    main()
