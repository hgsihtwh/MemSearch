"""ML-этапы обработки нового ролика для воркера очереди (MEM-49, воркер — MEM-42).

Воркер скачивает аудио (MEM-42) и вызывает ``process_clip``; модели загружаются один
раз при старте воркера и передаются сюда:

    result = await process_clip(
        connection, collection_id, clip_id, "/tmp/123.wav",
        asr_model=whisper, adapter=EmbeddingAdapter(e5), llm=LLMClient.from_env(),
    )

Этапы и статусы ролика: ``transcribing`` (faster-whisper, очистка галлюцинаций и
таймкодов за концом аудио — те же правила, что у коллекции; текст в кадре — EasyOCR по
ключевым кадрам ``ml.keyframes``, если переданы ``frames`` и ``ocr_reader``; векторы
кадров CLIP для поиска по сцене — если передан ``scene``, MEM-87) →
``indexing`` (фрагменты речи, подписи и текста в кадре в pgvector — ролик сразу
находится поиском) → ``enriching`` (краткое
описание, 3–5 тегов, ближайшая тема) → ``ready``. Любая ошибка ML-этапа переводит
ролик в ``failed`` с текстом ошибки в ``clips.error`` и пробрасывается воркеру (для
повторов). Сбой только языковой модели не роняет ролик: описание остаётся пустым и
дозаполняется фоновой задачей, остальное сохраняется.
"""

import math
import re

from ml.enrichment_db import clip_vectors, save_summary, save_tags
from ml.index_collection import index_collection
from ml.ocr import index_ocr, ocr_frames
from ml.summarize import summarize
from ml.transcribe import _decode_audio, _segments

HALLUCINATIONS = [
    re.compile(r"субтитры (сделал|делал|создавал|подогнал|подготовил)\w* \w+", re.IGNORECASE),
    re.compile(r"продолжение следует", re.IGNORECASE),
    re.compile(r"(динамичная |спокойная |весёлая |веселая )?музыка", re.IGNORECASE),
]
TOPIC_THRESHOLD = 0.80  # как OUTLIER_THRESHOLD в ml.topics: ниже — ролик без темы


def is_hallucination(text):
    phrase = re.sub(r"\s+", " ", re.sub(r"[^\w ]+", " ", text)).strip()
    return any(pattern.fullmatch(phrase) for pattern in HALLUCINATIONS)


def clean_segments(segments, duration):
    """Убрать галлюцинации, сегменты после конца аудио и нарушения порядка; округлить."""
    kept, previous_start, previous_end = [], 0.0, 0.0
    for segment in segments:
        start, end = round(segment["start"], 2), round(min(segment["end"], duration), 2)
        text = segment["text"].strip()
        if (
            not text
            or is_hallucination(text)
            or start >= end
            or start < previous_start
            or end < previous_end
        ):
            continue
        kept.append({"start": start, "end": end, "text": text})
        previous_start, previous_end = start, end
    return kept


def transcribe_audio(model, audio_path, clip_id, *, model_name, ffmpeg="ffmpeg", language="auto"):
    """Транскрипт по схеме transcript.schema.json: VAD, при пустом результате — без VAD."""
    audio = _decode_audio(audio_path, ffmpeg)
    duration = round(len(audio) / 16000, 2)
    segments, info = _segments(model, audio, True, language)
    if not segments:
        segments, info = _segments(model, audio, False, language)
    detected = getattr(info, "language", None) or ("ru" if language == "auto" else language)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("empty audio")
    return {
        "clip_id": clip_id,
        "model": f"faster-whisper {model_name}",
        "language": detected,
        "duration": duration,
        "segments": clean_segments(segments, duration),
    }


async def _status(connection, collection_id, clip_id, status, error=None):
    await connection.execute(
        "UPDATE clips SET status = $3, error = $4, updated_at = now() "
        "WHERE collection_id = $1 AND id = $2",
        collection_id,
        clip_id,
        status,
        error,
    )


async def save_segments(connection, clip_id, segments):
    """Заменить распознанные сегменты речи ролика; субтитры платформы не трогаются."""
    async with connection.transaction():
        await connection.execute(
            "DELETE FROM transcript_segments WHERE clip_id = $1 AND source = 'asr'", clip_id
        )
        await connection.executemany(
            'INSERT INTO transcript_segments (clip_id, start, "end", text, source) '
            "VALUES ($1, $2, $3, $4, 'asr')",
            [(clip_id, s["start"], s["end"], s["text"]) for s in segments],
        )


async def assign_topic(connection, collection_id, clip_id, vector):
    """Ближайшая существующая тема по центру её роликов (полный пересчёт — периодически)."""
    import numpy as np

    rows = await connection.fetch(
        "SELECT clips.topic_id, AVG(chunks.embedding)::text AS center FROM chunks "
        "JOIN clips ON clips.id = chunks.clip_id WHERE clips.collection_id = $1 "
        "AND clips.topic_id IS NOT NULL AND clips.id <> $2 "
        "AND chunks.source IN ('caption', 'speech') AND NOT EXISTS (SELECT 1 FROM "
        "topic_exclusions e WHERE e.topic_id = clips.topic_id AND e.clip_id = $2) "
        "GROUP BY clips.topic_id",
        collection_id,
        clip_id,
    )
    best, best_score = None, TOPIC_THRESHOLD
    for row in rows:
        center = np.asarray([float(x) for x in row["center"].strip("[]").split(",")])
        score = float(vector @ (center / np.linalg.norm(center)))
        if score >= best_score:
            best, best_score = row["topic_id"], score
    await connection.execute(
        "UPDATE clips SET topic_id = $3 WHERE collection_id = $1 AND id = $2",
        collection_id,
        clip_id,
        best,
    )
    return best


async def choose_existing_topic(connection, collection_id, clip_id, llm, summary, caption):
    """Тема из уже существующих, выбранная моделью; сбой — ``RuntimeError``."""
    from ml.topics import choose_topic

    rows = await connection.fetch(
        "SELECT id, name FROM topics WHERE collection_id = $1 AND NOT EXISTS (SELECT 1 FROM "
        "topic_exclusions e WHERE e.topic_id = topics.id AND e.clip_id = $2) ORDER BY id",
        collection_id,
        clip_id,
    )
    topics = {r["name"]: r["id"] for r in rows}
    name = choose_topic(llm, summary, caption, list(topics)) if topics else None
    topic_id = topics.get(name)
    await connection.execute(
        "UPDATE clips SET topic_id = $3 WHERE collection_id = $1 AND id = $2",
        collection_id,
        clip_id,
        topic_id,
    )
    return topic_id


async def _collection_texts(connection, collection_id):
    rows = await connection.fetch(
        "SELECT clips.id, concat_ws(' ', clips.title, clips.caption, "
        "string_agg(s.text, ' ' ORDER BY s.start), (SELECT string_agg(o.text, ' ') FROM chunks o "
        "WHERE o.clip_id = clips.id AND o.source = 'ocr')) AS text FROM clips "
        "LEFT JOIN transcript_segments s ON s.clip_id = clips.id "
        "WHERE clips.collection_id = $1 GROUP BY clips.id",
        collection_id,
    )
    return {r["id"]: r["text"] or "" for r in rows}


async def process_clip(
    connection,
    collection_id,
    clip_id,
    audio_path,
    *,
    asr_model,
    adapter,
    llm=None,
    model_name="large-v3",
    ffmpeg="ffmpeg",
    frames=None,
    ocr_reader=None,
    scene=None,
):
    """Все ML-этапы одного ролика; возвращает сводку. Ошибка → status ``failed``."""
    stage = "transcribing"
    try:
        await _status(connection, collection_id, clip_id, stage)
        if audio_path is None:  # аудио нет (фото-пост, ошибка скачивания речи) — только подпись
            transcript = None
        else:
            transcript = transcribe_audio(
                asr_model, audio_path, clip_id, model_name=model_name, ffmpeg=ffmpeg
            )
            await save_segments(connection, clip_id, transcript["segments"])
        ocr = None
        if frames and ocr_reader is not None:
            ocr = ocr_frames(ocr_reader, clip_id, frames)
        stage = "indexing"
        await _status(connection, collection_id, clip_id, stage)
        # Без подписи и речи ролик всё равно находится по тексту в кадре или по сцене.
        visual = bool(ocr and ocr["frames"]) or bool(frames and scene is not None)
        indexed = await index_collection(
            connection,
            collection_id,
            {clip_id: transcript},
            {clip_id: clip_id},
            adapter,
            allow_empty=visual,
        )
        ocr_chunks = await index_ocr(connection, collection_id, clip_id, ocr, adapter) if ocr else 0
        ocr_text = " ".join(f["text"] for f in ocr["frames"]) if ocr else None
        scene_frames = 0
        if frames and scene is not None:  # MEM-87: векторы кадров для поиска по сцене
            from ml.scene import index_frames

            ordered = sorted(frames, key=lambda f: f["t"])
            vectors = scene.embed_images([f["path"] for f in ordered])
            scene_frames = await index_frames(
                connection,
                collection_id,
                clip_id,
                [{"t": f["t"], "vector": v} for f, v in zip(ordered, vectors, strict=True)],
            )
        stage = "enriching"
        await _status(connection, collection_id, clip_id, stage)
        summary, summary_error, caption = None, None, None
        if llm is not None:
            row = await connection.fetchrow(
                "SELECT title, caption FROM clips WHERE collection_id = $1 AND id = $2",
                collection_id,
                clip_id,
            )
            caption = " ".join(p for p in (row["title"], row["caption"]) if p)
            speech = " ".join(s["text"] for s in transcript["segments"]) if transcript else ""
            try:
                summary = summarize(llm, caption, speech, ocr_text)
                await save_summary(connection, collection_id, clip_id, summary)
            except RuntimeError as exc:  # сбой агрегатора — описание дозаполнит фоновая задача
                summary_error = str(exc)
        vectors = await clip_vectors(connection, collection_id)
        tags = []
        if clip_id in vectors:
            from ml.topics import extract_tags

            texts = await _collection_texts(connection, collection_id)
            texts = {c: t for c, t in texts.items() if c in vectors}
            found = extract_tags(
                texts,
                vectors,
                adapter.embed_queries,
                targets=[clip_id],
            )
            tags = found[clip_id]
            if llm is not None:  # MEM-48: осмысленные теги, по возможности уже знакомые коллекции
                from ml.topics import refine_tags

                vocabulary = [
                    r["name"]
                    for r in await connection.fetch(
                        "SELECT tags.name FROM tags JOIN clip_tags ON clip_tags.tag_id = tags.id "
                        "WHERE tags.collection_id = $1 GROUP BY tags.name "
                        "ORDER BY count(*) DESC, tags.name LIMIT 80",
                        collection_id,
                    )
                ]
                tags = refine_tags(llm, summary, tags, vocabulary) or tags
            await save_tags(connection, collection_id, {clip_id: tags})
            try:
                if llm is None:
                    raise RuntimeError("LLM is not configured")
                topic = await choose_existing_topic(
                    connection, collection_id, clip_id, llm, summary, caption
                )
            except RuntimeError:  # без модели — ближайшая тема по векторам
                topic = await assign_topic(connection, collection_id, clip_id, vectors[clip_id])
        else:  # ни речи, ни подписи, ни текста: старые автотеги и тема больше не верны
            topic = None
            await save_tags(connection, collection_id, {clip_id: []})
            await connection.execute(
                "UPDATE clips SET topic_id = NULL WHERE collection_id = $1 AND id = $2",
                collection_id,
                clip_id,
            )
        await _status(connection, collection_id, clip_id, "ready")
        return {
            "clip_id": clip_id,
            "segments": len(transcript["segments"]) if transcript else 0,
            "chunks": indexed["chunks"],
            "ocr_chunks": ocr_chunks,
            "scene_frames": scene_frames,
            "summary": summary,
            "summary_error": summary_error,
            "tags": tags,
            "topic_id": topic,
        }
    except Exception as exc:
        await _status(connection, collection_id, clip_id, "failed", f"{stage}: {exc}"[:1000])
        raise
