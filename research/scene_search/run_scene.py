"""MEM-87: векторы ключевых кадров CLIP и подбор их веса в общей выдаче.

    export MEMSEARCH_DSN=postgresql://USER:PASSWORD@127.0.0.1:5433/memsearch
    python -m research.scene_search.run_scene --collection UUID \
        --frames C:/path/memsearch_dl/frames [--skip-index] [--image-model DIR --text-model DIR]

1. Кадры ``{frames}/{номер паспорта}/frames.json`` кодируются CLIP и пишутся в ``frames``.
2. Для каждого запроса MEM-17 (``research/queries/control_queries.csv``) и визуальных
   запросов (``visual_queries.csv`` рядом) берутся фрагменты текста (как в ``ml.search``) и
   кадры; оценка кадра — ``offset + сходство``, перебор ``offset``.
3. Отчёт — ``report.json`` рядом: Recall@1/10 и MRR по обоим наборам для каждого варианта.
"""

import argparse
import asyncio
import csv
import json
import os
import sys
import uuid
from pathlib import Path

from ml.index_cli import load_adapter, read_passport, resolve_mapping
from ml.lexical import load_queries
from ml.scene import IMAGE_MODEL, SCENE_CANDIDATES, TEXT_MODEL, index_frames, load_scene_encoder
from ml.search import _SQL, CANDIDATES, SOURCE_WEIGHTS, rank_clips

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
OFFSETS = [None, 0.40, 0.45, 0.50, 0.52, 0.53, 0.54, 0.55, 0.58, 0.60, 0.65]


def load_visual(path=HERE / "visual_queries.csv"):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return [
            {
                "id": int(r["№"]),
                "query": r["Запрос"],
                "answers": [int(x) for x in r["Правильные ролики"].split(",")],
            }
            for r in csv.DictReader(source)
        ]


def metrics(results):
    answerable = [r for r in results if r["answers"]]
    ranks = []
    for r in answerable:
        hit = next((i for i, c in enumerate(r["ranking"]) if c in r["answers"]), None)
        ranks.append(hit)
    n = len(ranks)
    return {
        "queries": n,
        "recall_at_1": round(sum(h == 0 for h in ranks) / n, 3),
        "recall_at_10": round(sum(h is not None and h < 10 for h in ranks) / n, 3),
        "mrr": round(sum(1 / (h + 1) for h in ranks if h is not None and h < 10) / n, 3),
    }


async def index_all(connection, collection_id, mapping, frames_dir, encoder):
    total = clips = 0
    for manifest in sorted(
        Path(frames_dir).glob("*/frames.json"), key=lambda p: int(p.parent.name)
    ):
        number = int(manifest.parent.name)
        if number not in mapping:
            continue
        data = json.loads(manifest.read_text(encoding="utf-8"))
        paths = [manifest.parent / f["file"] for f in data["frames"]]
        vectors = encoder.embed_images(paths)
        frames = [{"t": f["t"], "vector": v} for f, v in zip(data["frames"], vectors, strict=True)]
        total += await index_frames(connection, collection_id, mapping[number], frames)
        clips += 1
    return {"clips": clips, "frames": total}


async def run(args, dsn):
    import asyncpg

    connection = await asyncpg.connect(dsn)
    try:
        passport = read_passport(ROOT / "research/collection/passport.csv")
        mapping, _ = await resolve_mapping(connection, args.collection, passport)
        to_passport = {v: k for k, v in mapping.items()}
        encoder = load_scene_encoder(args.image_model, args.text_model)
        report = {}
        if not args.skip_index:
            report["indexed"] = await index_all(
                connection, args.collection, mapping, args.frames, encoder
            )
        adapter = load_adapter()
        sets = {"mem17": load_queries(ROOT, set(passport)), "visual": load_visual()}
        variants = {str(o): {name: [] for name in sets} for o in OFFSETS}
        for name, queries in sets.items():
            for q in queries:
                vector = adapter.embed_queries([q["query"]])[0]
                literal = "[" + ",".join(str(float(x)) for x in vector) + "]"
                text_rows = [
                    dict(r)
                    for r in await connection.fetch(
                        _SQL, args.collection, literal, CANDIDATES, sorted(SOURCE_WEIGHTS)
                    )
                ]
                scene_vector = encoder.embed_texts([q["query"]])[0]
                frame_rows = await connection.fetch(
                    "SELECT clips.id AS clip_id, clips.url, clips.title, frames.t, "
                    "1 - (frames.embedding <=> $2::vector) AS similarity "
                    "FROM frames JOIN clips ON clips.id = frames.clip_id "
                    "WHERE clips.collection_id = $1 ORDER BY frames.embedding <=> $2::vector "
                    "LIMIT $3",
                    args.collection,
                    "[" + ",".join(str(float(x)) for x in scene_vector) + "]",
                    SCENE_CANDIDATES,
                )
                for offset in OFFSETS:
                    rows = list(text_rows)
                    if offset is not None:
                        rows += [
                            {
                                "clip_id": r["clip_id"],
                                "url": r["url"],
                                "title": r["title"],
                                "source": "scene",
                                "start": r["t"],
                                "end": r["t"],
                                "text": None,
                                "score": offset + float(r["similarity"]),
                            }
                            for r in frame_rows
                        ]
                    ranking = [to_passport[c["clip_id"]] for c in rank_clips(rows, 10)]
                    variants[str(offset)][name].append({**q, "ranking": ranking})
                scene_only = []
                for r in frame_rows:
                    c = to_passport[r["clip_id"]]
                    if c not in scene_only:
                        scene_only.append(c)
                variants.setdefault("scene_only", {n: [] for n in sets})[name].append(
                    {**q, "ranking": scene_only[:10]}
                )
        report["variants"] = {
            k: {name: metrics(v[name]) for name in sets} for k, v in variants.items()
        }
        return report
    finally:
        await connection.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collection", type=uuid.UUID, required=True)
    parser.add_argument("--frames", type=Path, required=True)
    parser.add_argument("--skip-index", action="store_true")
    parser.add_argument("--image-model", default=IMAGE_MODEL, help="name or local directory")
    parser.add_argument("--text-model", default=TEXT_MODEL, help="name or local directory")
    args = parser.parse_args(argv)
    dsn = os.environ.get("MEMSEARCH_DSN")
    if not dsn:
        print("MEMSEARCH_DSN must be set explicitly", file=sys.stderr)
        return 2
    report = asyncio.run(run(args, dsn))
    (HERE / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for key, value in report["variants"].items():
        print(f"{key:>10}  mem17 {value['mem17']}  visual {value['visual']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
