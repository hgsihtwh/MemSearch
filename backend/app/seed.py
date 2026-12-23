"""Демо-аккаунт с коллекцией из 91 ролика (данные ``research/`` и каталог загрузчика).

    python -m app.seed --media C:/path/memsearch_dl --password-file demo.txt

Модели вызываются через ML-сервис. Повторный запуск ничего не меняет, если ролики уже есть.
Пароль создаётся случайно и пишется только в указанный файл.
"""

import argparse
import asyncio
import json
import secrets
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from argon2 import PasswordHasher

from app.config import DEMO_EMAIL, get_settings
from app.media import save_thumbnail, short_title
from app.tasks import _connect

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
EMAIL = DEMO_EMAIL


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


async def _account(db, password_file: Path) -> uuid.UUID:
    found = await db.fetchval(
        "SELECT c.id FROM collections c JOIN users u ON u.id = c.user_id WHERE u.email = $1", EMAIL
    )
    if found:
        return found
    password = secrets.token_urlsafe(12)
    user, collection = uuid.uuid4(), uuid.uuid4()
    async with db.transaction():
        await db.execute(
            "INSERT INTO users (id, email, password_hash, display_name) VALUES ($1, $2, $3, $4)",
            user,
            EMAIL,
            PasswordHasher().hash(password),
            "Демо",
        )
        await db.execute(
            "INSERT INTO collections (id, user_id, onboarding_done_at) VALUES ($1, $2, now())",
            collection,
            user,
        )
    password_file.write_text(f"{EMAIL}\n{password}\n", encoding="utf-8")
    return collection


async def run(media: Path, password_file: Path) -> dict:
    from ml.enrichment_db import save_summary, save_tags, save_topics
    from ml.index_cli import read_passport
    from ml.index_collection import index_collection
    from ml.ocr import index_ocr
    from ml.pipeline import save_segments
    from ml.remote import RemoteModels
    from ml.scene import index_frames
    from research.topics.load_db import (
        ENRICHMENT_DIR,
        OCR_DIR,
        PASSPORT,
        TOPICS,
        TRANSCRIPTS,
        load_numbered,
        topics_for_db,
    )

    settings = get_settings()
    models = RemoteModels(settings.ml_url)
    adapter = models.adapter()
    import csv

    with PASSPORT.open(encoding="utf-8-sig", newline="") as source:
        rows = {int(r["№"]): r for r in csv.DictReader(source)}
    db = await _connect()
    try:
        collection = await _account(db, password_file)
        if await db.fetchval("SELECT count(*) FROM clips WHERE collection_id = $1", collection):
            return {"skipped": "в демо-коллекции уже есть ролики"}
        mapping = {}
        for number, item in read_passport(PASSPORT).items():
            meta = _json(media / "meta" / f"{number}.json")
            row = rows[number]
            caption = (
                meta.get("description") or meta.get("title") or row["Название / подпись"]
            ).strip()
            title = meta.get("title") if item["platform"] == "vk" else None
            picture = media / "thumbnails" / f"{number}.jpg"
            if not picture.exists():
                picture = media / "frames" / str(number) / "0.jpg"
            key = (
                save_thumbnail(picture.read_bytes(), settings.storage_dir)
                if picture.exists()
                else None
            )
            published = meta.get("published_at")
            stamp = datetime.fromisoformat(published) if published else None
            mapping[number] = await db.fetchval(
                "INSERT INTO clips (collection_id, platform, external_id, url, author, title, "
                "caption, duration, published_at, thumbnail_key, status, original_status, "
                "original_checked_at) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, 'ready', "
                "$11, now()) RETURNING id",
                collection,
                item["platform"],
                item["external_id"],
                item["url"],
                meta.get("author") or row["Автор"] or None,
                short_title(title or caption),
                caption or None,
                meta.get("duration"),
                stamp if stamp is None or stamp.tzinfo else stamp.replace(tzinfo=UTC),
                key,
                "available" if meta else "unknown",
            )
        transcripts = load_numbered(TRANSCRIPTS)
        for number, item in transcripts.items():
            await save_segments(db, mapping[number], item["segments"])
        indexed = await index_collection(
            db,
            collection,
            {n: transcripts.get(n) for n in mapping},
            mapping,
            adapter,
            allow_empty=True,
        )
        ocr = 0
        for number, item in load_numbered(OCR_DIR).items():
            ocr += await index_ocr(db, collection, mapping[number], item, adapter)
        frames = 0
        for number, clip_id in mapping.items():
            folder = media / "frames" / str(number)
            listed = _json(folder / "frames.json").get("frames", [])
            if listed:
                vectors = models.embed_images([folder / f["file"] for f in listed])
                pairs = zip(listed, vectors, strict=True)
                frames += await index_frames(
                    db, collection, clip_id, [{"t": f["t"], "vector": v} for f, v in pairs]
                )
        enrichment = load_numbered(ENRICHMENT_DIR)
        topics = json.loads(TOPICS.read_text(encoding="utf-8"))
        await save_topics(db, collection, topics_for_db(topics, mapping))
        await save_tags(
            db,
            collection,
            {mapping[n]: [t["name"] for t in e.get("tags", [])] for n, e in enrichment.items()},
        )
        for number, item in enrichment.items():
            if item.get("summary"):
                await save_summary(db, collection, mapping[number], item["summary"])
        return {
            "clips": len(mapping),
            "chunks": indexed["chunks"],
            "ocr": ocr,
            "frames": frames,
            "topics": len(topics),
        }
    finally:
        await db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media", type=Path, required=True)
    parser.add_argument("--password-file", type=Path, required=True)
    options = parser.parse_args()
    print(json.dumps(asyncio.run(run(options.media, options.password_file)), ensure_ascii=False))
