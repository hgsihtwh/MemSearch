"""Текст в кадре (MEM-58): EasyOCR (русский + английский) по ключевым кадрам.

``ocr_frames`` распознаёт кадры из ``ml.keyframes`` и возвращает объект по схеме
``docs/data-format/schemas/ocr.schema.json``. Слова с уверенностью ниже
``MIN_CONFIDENCE`` и строки без букв отбрасываются; кадр, чей текст почти совпадает
с предыдущим (одна и та же надпись держится несколько сцен), не повторяется.

``ocr_chunks`` превращает результат во фрагменты источника ``ocr`` для поиска, а
``index_ocr`` атомарно заменяет OCR-фрагменты ролика в pgvector (подпись и речь не
трогаются). Время фрагмента — момент кадра (``start = end = t``).
"""

import importlib
import re

MODEL = "easyocr 1.7 ru+en"
MIN_CONFIDENCE = 0.4
DUPLICATE_JACCARD = 0.7
MAX_CHUNK_CHARS = 1000
_LETTER = re.compile(r"[a-zа-яё]", re.IGNORECASE)
_TOKEN = re.compile(r"[a-zа-яё0-9]+", re.IGNORECASE)


def load_reader(gpu=True):
    """EasyOCR Reader; веса скачиваются при первом запуске (~100 МБ)."""
    return importlib.import_module("easyocr").Reader(["ru", "en"], gpu=gpu, verbose=False)


def _tokens(text):
    return {t.lower() for t in _TOKEN.findall(text)}


def _similar(a, b):
    a, b = _tokens(a), _tokens(b)
    return bool(a | b) and len(a & b) / len(a | b) >= DUPLICATE_JACCARD


def frame_text(results, min_confidence=MIN_CONFIDENCE):
    """Текст кадра из ответа ``readtext`` (box, text, confidence) в порядке чтения."""
    lines = []
    for box, text, confidence in results:
        text = re.sub(r"\s+", " ", text).strip()
        if confidence < min_confidence or len(text) < 2 or not _LETTER.search(text):
            continue
        top = min(point[1] for point in box)
        left = min(point[0] for point in box)
        height = max(point[1] for point in box) - top
        lines.append((top, left, max(height, 1.0), text))
    lines.sort(key=lambda item: (item[0], item[1]))
    # Слова одной строки (близкие по вертикали) идут слева направо.
    ordered, row = [], []
    for item in lines:
        if row and abs(item[0] - row[0][0]) > 0.6 * row[0][2]:
            ordered.extend(sorted(row, key=lambda r: r[1]))
            row = []
        row.append(item)
    ordered.extend(sorted(row, key=lambda r: r[1]))
    return " ".join(text for *_, text in ordered)


def ocr_frames(reader, clip_id, frames, min_confidence=MIN_CONFIDENCE):
    """``frames`` — [{'t', 'path'}]; результат по схеме ocr (пустые кадры пропускаются)."""
    result, previous = [], None
    for frame in sorted(frames, key=lambda f: f["t"]):
        text = frame_text(reader.readtext(str(frame["path"])), min_confidence)
        if not text or (previous is not None and _similar(text, previous)):
            continue
        result.append({"t": round(float(frame["t"]), 2), "text": text})
        previous = text
    return {"clip_id": clip_id, "model": MODEL, "frames": result}


def ocr_chunks(ocr):
    """Фрагменты источника ``ocr``: по одному на кадр с текстом."""
    return [
        {"source": "ocr", "start": f["t"], "end": f["t"], "text": f["text"][:MAX_CHUNK_CHARS]}
        for f in ocr["frames"]
    ]


async def index_ocr(connection, collection_id, clip_id, ocr, adapter):
    """Заменить OCR-фрагменты ролика ``clips.id = clip_id``; вернуть их число."""
    chunks = ocr_chunks(ocr)
    matrix = []
    if chunks:
        matrix, _ = adapter.embed_passages(
            clip_id,
            [{"chunk_id": f"{clip_id}_{i:03d}", "text": c["text"]} for i, c in enumerate(chunks)],
        )
    async with connection.transaction():
        owner = await connection.fetchval(
            "SELECT id FROM clips WHERE collection_id = $1 AND id = $2 FOR UPDATE",
            collection_id,
            clip_id,
        )
        if owner is None:
            raise ValueError("clip not found in the selected collection")
        await connection.execute(
            "DELETE FROM chunks WHERE clip_id = $1 AND source = 'ocr'", clip_id
        )
        if not chunks:
            return 0
        start = await connection.fetchval(
            "SELECT COALESCE(MAX(ordinal) + 1, 0) FROM chunks WHERE clip_id = $1", clip_id
        )
        await connection.executemany(
            'INSERT INTO chunks (clip_id, ordinal, source, start, "end", text, embedding, tsv) '
            "VALUES ($1, $2, 'ocr', $3, $4, $5, $6::vector, to_tsvector('russian', $5))",
            [
                (
                    clip_id,
                    start + i,
                    c["start"],
                    c["end"],
                    c["text"],
                    "[" + ",".join(str(float(x)) for x in vector) + "]",
                )
                for i, (c, vector) in enumerate(zip(chunks, matrix, strict=True))
            ],
        )
    return len(chunks)
