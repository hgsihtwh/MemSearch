"""Загрузка готовых результатов ML в БД: транскрипты, текст в кадре, темы, теги, описания.

Номера паспорта сопоставляются с ``clips.id`` так же, как в ``ml.index_cli``
(платформа + внешний ID). Исходные файлы не меняются.

    export MEMSEARCH_DSN=postgresql://USER:PASSWORD@127.0.0.1:5433/memsearch
    # сегменты речи (MEM-30); поисковые фрагменты перестраивает ml.index_cli
    python -m research.topics.load_db transcripts --collection UUID
    # фрагменты источника ocr (MEM-58); нужна модель e5 (окружение с sentence-transformers)
    python -m research.topics.load_db ocr --collection UUID
    # темы, теги и описания (MEM-47, MEM-48)
    python -m research.topics.load_db enrichment --collection UUID
"""

import argparse
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

from ml.index_cli import load_adapter, read_passport, resolve_mapping

ROOT = Path(__file__).resolve().parents[2]
PASSPORT = ROOT / "research" / "collection" / "passport.csv"
TRANSCRIPTS = ROOT / "research" / "transcription" / "transcripts"
OCR_DIR = ROOT / "research" / "ocr" / "ocr"
TOPICS = ROOT / "research" / "topics" / "topics.json"
ENRICHMENT_DIR = ROOT / "research" / "topics" / "enrichment"


def load_numbered(directory):
    """{номер паспорта: JSON} для файлов вида ``<номер>.json``."""
    result = {}
    for path in sorted(Path(directory).glob("*.json")):
        if not path.stem.isdigit():
            raise ValueError(f"unexpected file: {path.name}")
        item = json.loads(path.read_text(encoding="utf-8"))
        if item.get("clip_id") != int(path.stem):
            raise ValueError(f"clip_id mismatch: {path.name}")
        result[int(path.stem)] = item
    return result


def topics_for_db(topics, mapping):
    """Перевести ``clip_ids`` тем из номеров паспорта в ``clips.id``."""
    missing = sorted({c for t in topics for c in t["clip_ids"]} - mapping.keys())
    if missing:
        raise ValueError(f"topic clips not in the collection: {missing}")
    return [{**t, "clip_ids": sorted(mapping[c] for c in t["clip_ids"])} for t in topics]


async def load_transcripts(connection, mapping):
    from ml.pipeline import save_segments

    transcripts = load_numbered(TRANSCRIPTS)
    unknown = sorted(transcripts.keys() - mapping.keys())
    if unknown:
        raise ValueError(f"transcripts for clips not in the collection: {unknown}")
    async with connection.transaction():
        for number, item in sorted(transcripts.items()):
            await save_segments(connection, mapping[number], item["segments"])
    return {
        "clips": len(transcripts),
        "segments": sum(len(t["segments"]) for t in transcripts.values()),
    }


async def load_ocr(connection, collection_id, mapping):
    from ml.ocr import index_ocr

    ocr = load_numbered(OCR_DIR)
    unknown = sorted(ocr.keys() - mapping.keys())
    if unknown:
        raise ValueError(f"OCR for clips not in the collection: {unknown}")
    adapter = load_adapter()
    chunks = 0
    for number, item in sorted(ocr.items()):
        chunks += await index_ocr(connection, collection_id, mapping[number], item, adapter)
    return {"clips": len(ocr), "ocr_chunks": chunks}


async def load_enrichment(connection, collection_id, mapping):
    from ml.enrichment_db import save_summary, save_tags, save_topics

    enrichment = load_numbered(ENRICHMENT_DIR)
    unknown = sorted(enrichment.keys() - mapping.keys())
    if unknown:
        raise ValueError(f"enrichment for clips not in the collection: {unknown}")
    topics = topics_for_db(json.loads(TOPICS.read_text(encoding="utf-8")), mapping)
    topic_report = await save_topics(connection, collection_id, topics)
    tags = {
        mapping[n]: [t["name"] for t in item.get("tags", []) if t.get("source") == "auto"]
        for n, item in enrichment.items()
    }
    tag_report = await save_tags(connection, collection_id, tags)
    summaries = 0
    for number, item in sorted(enrichment.items()):
        if item.get("summary"):
            await save_summary(connection, collection_id, mapping[number], item["summary"])
            summaries += 1
    return {
        "topics": len(topic_report["ids"]),
        "topics_matched": topic_report["matched"],
        "topics_deleted": topic_report["deleted"],
        "tags": tag_report,
        "summaries": summaries,
    }


async def run(command, collection_id, dsn):
    import asyncpg

    connection = await asyncpg.connect(dsn)
    try:
        mapping, report = await resolve_mapping(connection, collection_id, read_passport(PASSPORT))
        if report["unmatched_passport"]:
            raise ValueError(f"passport clips not in DB: {report['unmatched_passport']}")
        if command == "transcripts":
            return await load_transcripts(connection, mapping)
        if command == "ocr":
            return await load_ocr(connection, collection_id, mapping)
        return await load_enrichment(connection, collection_id, mapping)
    finally:
        await connection.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("transcripts", "ocr", "enrichment"))
    parser.add_argument("--collection", type=uuid.UUID, required=True)
    args = parser.parse_args(argv)
    dsn = os.environ.get("MEMSEARCH_DSN")
    if not dsn:
        print("MEMSEARCH_DSN must be set explicitly", file=sys.stderr)
        return 2
    try:
        report = asyncio.run(run(args.command, args.collection, dsn))
    except (ValueError, OSError, ImportError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
