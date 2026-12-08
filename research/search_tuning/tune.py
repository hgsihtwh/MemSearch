"""MEM-41: подбор параметров поиска по контрольным запросам MEM-17 (в памяти, без БД).

Сравниваются конфигурации, перечисленные в задаче: размер и перекрытие фрагментов,
вес подписи (название + описание), префиксы запросов e5 и гибрид с BM25 (RRF).
Векторы — та же модель multilingual-e5-large, что в индексе; при окне 15/7, ролике
по лучшему фрагменту и префиксе ``query:`` результат должен совпасть с MEM-39.

    python research/search_tuning/tune.py --model ПУТЬ_ИЛИ_ИМЯ [--device cuda]

Пишет results.csv (все конфигурации), per_query.csv (ранг правильного ролика
у базовой и лучшей конфигурации) и best.json рядом со скриптом.
"""

import argparse
import csv
import json
import math
import re
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ml import chunking  # noqa: E402
from ml.lexical import calculate_metrics, load_queries  # noqa: E402

OUT = Path(__file__).resolve().parent
TRANSCRIPTS = ROOT / "research/transcription/transcripts"
CHUNKINGS = [(15, 7), (10, 5), (20, 10), (30, 15)]
RRF_K = 60


def read_collection():
    captions = {}
    with (ROOT / "research/collection/passport.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            captions[int(row["№"])] = row["Название / подпись"] or ""
    transcripts = {}
    for path in TRANSCRIPTS.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        keys = ("clip_id", "model", "language", "duration", "segments")
        transcripts[data["clip_id"]] = {k: data[k] for k in keys}
    return captions, transcripts


def build_chunks(captions, transcripts, window, stride):
    chunking.WINDOW, chunking.STRIDE = window, stride
    rows = []
    for clip in sorted(captions):
        transcript = transcripts.get(clip) or {
            "clip_id": clip,
            "model": "-",
            "language": "-",
            "duration": 0,
            "segments": [],
        }
        for chunk in chunking.chunk_transcript(transcript, captions[clip])["chunks"]:
            rows.append((clip, chunk["source"], chunk["text"]))
    chunking.WINDOW, chunking.STRIDE = 15, 7
    return rows


def encode(model, texts, prefix):
    vectors = model.encode(
        [prefix + t for t in texts],
        batch_size=32,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    return np.asarray(vectors, dtype=np.float32)


# --- BM25 по ролику (подпись + весь транскрипт), стемминг Snowball ---------------------


def make_tokenizer():
    try:
        import snowballstemmer

        stem = snowballstemmer.stemmer("russian").stemWord
        english = snowballstemmer.stemmer("english").stemWord
        name = "snowball"
    except ImportError:  # грубая замена: обрезка до 5 символов
        stem = english = lambda w: w[:5]  # noqa: E731
        name = "prefix5"

    def tokenize(text):
        words = re.findall(r"[а-яёa-z0-9]+", text.lower().replace("ё", "е"))
        return [stem(w) if re.match("[а-я]", w) else english(w) for w in words if len(w) > 1]

    return tokenize, name


class BM25:
    def __init__(self, docs, tokenize, k1=1.2, b=0.75):
        self.tokenize, self.k1, self.b = tokenize, k1, b
        self.ids = list(docs)
        self.tfs = [Counter(tokenize(docs[i])) for i in self.ids]
        self.lens = [sum(tf.values()) for tf in self.tfs]
        self.avg = sum(self.lens) / len(self.lens)
        df = Counter(t for tf in self.tfs for t in tf)
        n = len(self.ids)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def rank(self, query):
        terms = set(self.tokenize(query))
        scores = []
        for i, tf, length in zip(self.ids, self.tfs, self.lens, strict=True):
            s = sum(
                self.idf[t]
                * tf[t]
                * (self.k1 + 1)
                / (tf[t] + self.k1 * (1 - self.b + self.b * length / self.avg))
                for t in terms
                if t in tf
            )
            if s > 0:
                scores.append((s, i))
        return [i for _, i in sorted(scores, key=lambda x: (-x[0], x[1]))]


# --- агрегация фрагментов в ролики ---------------------------------------------------


def clip_scores(sims, chunk_clip, chunk_source, mode, caption_weight):
    best, second = {}, {}
    for sim, clip, source in zip(sims, chunk_clip, chunk_source, strict=True):
        sim = float(sim) * (caption_weight if source == "caption" else 1.0)
        if sim > best.get(clip, -9):
            second[clip] = best.get(clip, -9)
            best[clip] = sim
        elif sim > second.get(clip, -9):
            second[clip] = sim
    if mode == "max":
        return best
    if mode == "max+0.1second":
        return {c: s + 0.1 * max(second.get(c, s), 0) for c, s in best.items()}
    raise ValueError(mode)


def ranking_from(scores):
    return [c for c, _ in sorted(scores.items(), key=lambda x: (-x[1], x[0]))]


def rrf(*rankings, weights=None):
    weights = weights or [1.0] * len(rankings)
    fused = Counter()
    for w, ranking in zip(weights, rankings, strict=True):
        for r, clip in enumerate(ranking, 1):
            fused[clip] += w / (RRF_K + r)
    return ranking_from(fused)


def evaluate(queries, rankings):
    results = [{**q, "ranking": r[:10]} for q, r in zip(queries, rankings, strict=True)]
    m = calculate_metrics(results)
    answerable = [r for r in results if r["answers"]]
    m["recall_at_1"] = sum(
        bool(r["ranking"]) and r["ranking"][0] in r["answers"] for r in answerable
    ) / len(answerable)
    m["missed"] = [r["id"] for r in answerable if not set(r["ranking"]) & set(r["answers"])]
    return m, results


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", default="intfloat/multilingual-e5-large")
    p.add_argument("--device", default=None)
    args = p.parse_args()
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(args.model, device=args.device)
    captions, transcripts = read_collection()
    queries = [q for q in load_queries(ROOT, set(captions))]
    qtexts = [q["query"] for q in queries]
    q_query = encode(model, qtexts, "query: ")
    q_passage = encode(model, qtexts, "passage: ")
    q_none = encode(model, qtexts, "")

    tokenize, stemmer = make_tokenizer()
    docs = {
        c: captions[c]
        + " "
        + " ".join(s["text"] for s in transcripts.get(c, {}).get("segments", []))
        for c in captions
    }
    bm25 = BM25(docs, tokenize)
    lexical = [bm25.rank(q) for q in qtexts]
    lex_m, _ = evaluate(queries, lexical)

    rows, per_query = [], {}
    rows.append(
        {
            "config": "BM25 по ролику (только лексика)",
            "window": "-",
            "stride": "-",
            "prefix": "-",
            "aggregation": "-",
            "caption_weight": "-",
            "hybrid": stemmer,
            "chunks": len(docs),
            **{k: lex_m[k] for k in ("recall_at_1", "recall_at_10", "mrr")},
            "missed": " ".join(map(str, lex_m["missed"])),
        }
    )
    for window, stride in CHUNKINGS:
        chunks = build_chunks(captions, transcripts, window, stride)
        started = time.perf_counter()
        passages = encode(model, [t for _, _, t in chunks], "passage: ")
        encode_s = time.perf_counter() - started
        chunk_clip = [c for c, _, _ in chunks]
        chunk_source = [s for _, s, _ in chunks]
        prefixes = {"query:": q_query}
        if (window, stride) == (15, 7):
            prefixes.update({"passage:": q_passage, "нет": q_none})
        for prefix, qv in prefixes.items():
            sims = qv @ passages.T
            for mode in ("max", "max+0.1second"):
                for cw in (1.0, 0.95, 0.98, 1.01, 1.02, 1.05):
                    if prefix != "query:" and (mode != "max" or cw != 1.0):
                        continue
                    vector = [
                        ranking_from(clip_scores(s, chunk_clip, chunk_source, mode, cw))
                        for s in sims
                    ]
                    for hybrid in ("нет", "RRF 1:1", "RRF 2:1", "RRF 4:1"):
                        if hybrid == "нет":
                            ranks = vector
                        else:
                            w = [float(hybrid[4]), 1.0]
                            ranks = [
                                rrf(v, lx, weights=w) for v, lx in zip(vector, lexical, strict=True)
                            ]
                        m, res = evaluate(queries, ranks)
                        name = f"окно {window}/{stride}, {prefix}, {mode}, подпись×{cw}, гибрид {hybrid}"
                        rows.append(
                            {
                                "config": name,
                                "window": window,
                                "stride": stride,
                                "prefix": prefix,
                                "aggregation": mode,
                                "caption_weight": cw,
                                "hybrid": hybrid,
                                "chunks": len(chunks),
                                **{k: m[k] for k in ("recall_at_1", "recall_at_10", "mrr")},
                                "missed": " ".join(map(str, m["missed"])),
                            }
                        )
                        per_query[name] = res
        print(
            f"окно {window}/{stride}: {len(chunks)} фрагментов, векторы {encode_s:.1f} с",
            file=sys.stderr,
        )

    baseline = "окно 15/7, query:, max, подпись×1.0, гибрид нет"
    ranked = sorted(rows[1:], key=lambda r: (-r["recall_at_10"], -r["mrr"], r["chunks"]))
    best = ranked[0]
    with (OUT / "results.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        for r in [rows[0], *ranked]:
            w.writerow({k: round(v, 4) if isinstance(v, float) else v for k, v in r.items()})

    def rank_of(r):
        return next((i for i, c in enumerate(r["ranking"], 1) if c in r["answers"]), "")

    with (OUT / "per_query.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["№", "запрос", "правильные", "ранг: базовая", "ранг: лучшая"])
        for a, b in zip(per_query[baseline], per_query[best["config"]], strict=True):
            if a["answers"]:
                w.writerow(
                    [a["id"], a["query"], " ".join(map(str, a["answers"])), rank_of(a), rank_of(b)]
                )
    base = next(r for r in rows if r["config"] == baseline)
    summary = {
        "baseline": base,
        "best": best,
        "bm25_stemmer": stemmer,
        "configs_compared": len(rows),
        "queries": len(queries),
    }
    (OUT / "best.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for r in [base, *ranked[:8]]:
        print(
            f"R@10 {r['recall_at_10']:.3f}  MRR {r['mrr']:.3f}  R@1 {r['recall_at_1']:.3f}  "
            f"{r['config']}  промахи: {r['missed']}"
        )


if __name__ == "__main__":
    main()
