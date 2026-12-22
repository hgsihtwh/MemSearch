"""Семантический поиск по коллекции (MEM-38) с параметрами из MEM-41.

Запрос → вектор e5 (префикс ``query:``) → ближайшие фрагменты в pgvector →
агрегация по ролику: ролик получает оценку своего лучшего фрагмента (речь, подпись,
текст в кадре), сходство фрагмента подписи умножается на ``CAPTION_WEIGHT`` →
топ роликов с лучшим фрагментом и таймкодом.

Почему так — ``research/search_tuning/README.md``: окно 10/5 и вес подписи 1,02
дали Recall@10 0,981 и MRR 0,921 против 0,972 / 0,911 у 15/7 без веса; гибрид с
BM25 (RRF) и оценка по двум лучшим фрагментам результат не улучшили.

Функция не загружает модель и не открывает соединение: ей передают asyncpg-
соединение и ``EmbeddingAdapter``, чтобы backend держал их в памяти процесса.
"""

import time

CAPTION_WEIGHT = 1.02
# MEM-58: текст в кадре с весом 1,0 — Recall@10 0,981 → 0,991 на MEM-17 и 0,667 → 1,0 на
# запросах по тексту только на экране (research/ocr/README.md); вес 1,02 ухудшает MRR.
OCR_WEIGHT = 1.0
SOURCE_WEIGHTS = {"caption": CAPTION_WEIGHT, "speech": 1.0, "ocr": OCR_WEIGHT}
CANDIDATES = 200
MAX_LIMIT = 100

_SQL = (
    "SELECT clips.id AS clip_id, clips.url, clips.title, chunks.source, chunks.start, "
    'chunks."end", chunks.text, chunks.embedding <=> $2::vector AS distance '
    "FROM chunks JOIN clips ON clips.id = chunks.clip_id "
    "WHERE clips.collection_id = $1 AND chunks.embedding IS NOT NULL "
    "AND chunks.source = ANY($4::text[]) "
    "ORDER BY chunks.embedding <=> $2::vector LIMIT $3"
)


async def nearest_chunks(connection, sql, candidates, *args):
    """Ближайшие фрагменты по HNSW-индексу без потери строк на фильтрах.

    По умолчанию индекс отдаёт около 40 соседей по всей таблице, и только потом
    применяются фильтры коллекции и источника: маленькая коллекция среди чужих
    роликов получила бы неполную выдачу. ``iterative_scan`` (pgvector 0.8) добирает строки.
    """
    async with connection.transaction():
        await connection.execute(
            "SELECT set_config('hnsw.ef_search', $1, true), "
            "set_config('hnsw.iterative_scan', 'strict_order', true)",
            str(min(max(candidates, 40), 1000)),
        )
        return await connection.fetch(sql, *args)


def rank_clips(rows, limit, weights=SOURCE_WEIGHTS):
    """Collapse nearest chunks into clips scored by their best weighted fragment."""
    best = {}
    for row in rows:
        if row.get("score") is not None:
            score = float(row["score"])  # кадр сцены: оценка уже в шкале текста (ml.scene)
        else:
            score = (1.0 - float(row["distance"])) * weights.get(row["source"], 1.0)
        clip_id = row["clip_id"]
        if clip_id not in best or score > best[clip_id]["score"]:
            best[clip_id] = {
                "clip_id": clip_id,
                "url": row["url"],
                "title": row["title"],
                "score": score,
                "fragment": {
                    "source": row["source"],
                    "start": row["start"],
                    "end": row["end"],
                    "text": row["text"],
                },
            }
    return sorted(best.values(), key=lambda item: (-item["score"], item["clip_id"]))[:limit]


async def search(
    connection, collection_id, query, adapter, limit=10, candidates=CANDIDATES, scene=None
):
    """Return up to ``limit`` clips for ``query`` with the best fragment and timecode.

    ``fragment.start``/``end`` are seconds for speech and ``None`` for the caption.
    ``timing_ms`` separates query encoding from the database round trip.
    ``scene`` — ``ml.scene.SceneEncoder``: if given, key frames compete too (MEM-87).
    """
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be nonempty text")
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be an integer from 1 to {MAX_LIMIT}")
    if type(candidates) is not int or candidates < limit:
        raise ValueError("candidates must be an integer not less than limit")
    started = time.perf_counter()
    vector = adapter.embed_queries([query.strip()])[0]
    encoded = time.perf_counter()
    literal = "[" + ",".join(str(float(x)) for x in vector) + "]"
    rows = [
        dict(r)
        for r in await nearest_chunks(
            connection,
            _SQL,
            candidates,
            collection_id,
            literal,
            candidates,
            sorted(SOURCE_WEIGHTS),
        )
    ]
    if scene is not None:
        from ml.scene import scene_rows

        scene_vector = scene.embed_texts([query.strip()])[0]
        rows += await scene_rows(connection, collection_id, scene_vector)
    finished = time.perf_counter()
    return {
        "results": rank_clips(rows, limit),
        "timing_ms": {
            "query_encode": (encoded - started) * 1000,
            "database": (finished - encoded) * 1000,
            "end_to_end": (finished - started) * 1000,
        },
    }
