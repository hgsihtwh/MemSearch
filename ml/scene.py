"""Поиск по описанию сцены: векторы ключевых кадров (MEM-87, часть 2 поиска по изображению).

Кадры (``ml/keyframes.py``) кодируются моделью «картинка — текст» CLIP ViT-B/32, запрос —
её мультиязычной текстовой версией (дистилляция на 50+ языков, русский включён): оба
энкодера дают векторы одного пространства размерности 512 (``frames.embedding``).

Сходство CLIP по абсолютной величине (≈0,2–0,35) несравнимо с e5 (≈0,8–0,9), поэтому
в общей выдаче оценка кадра переводится в шкалу текста линейно:
``SCENE_OFFSET + SCENE_SCALE * сходство``. Ролик, как и раньше, получает оценку
своего лучшего фрагмента — теперь им может быть и кадр (``source = "scene"``).
Параметры подобраны в ``research/scene_search/README.md``.
"""

import numpy as np

IMAGE_MODEL = "clip-ViT-B-32"
TEXT_MODEL = "clip-ViT-B-32-multilingual-v1"
DIM = 512
SCENE_OFFSET = 0.53
SCENE_SCALE = 1.0
SCENE_CANDIDATES = 100

_SQL = (
    "SELECT clips.id AS clip_id, clips.url, clips.title, frames.t, "
    "frames.embedding <=> $2::vector AS distance "
    "FROM frames JOIN clips ON clips.id = frames.clip_id "
    "WHERE clips.collection_id = $1 AND frames.embedding IS NOT NULL "
    "ORDER BY frames.embedding <=> $2::vector LIMIT $3"
)


def _normalize(matrix):
    matrix = np.asarray(matrix, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1, norms)


class SceneEncoder:
    """Пара энкодеров CLIP: кадры — ``image_model``, запросы — ``text_model``."""

    def __init__(self, image_model, text_model):
        self.image_model = image_model
        self.text_model = text_model

    def embed_images(self, paths, batch_size=16):
        from PIL import Image

        images = []
        for path in paths:
            with Image.open(path) as image:
                images.append(image.convert("RGB"))
        if not images:
            return np.zeros((0, DIM), dtype=np.float32)
        return _normalize(self.image_model.encode(images, batch_size=batch_size))

    def embed_texts(self, texts):
        return _normalize(self.text_model.encode(list(texts)))


def load_scene_encoder(image_model=IMAGE_MODEL, text_model=TEXT_MODEL):
    import importlib

    sentence_transformers = importlib.import_module("sentence_transformers")
    return SceneEncoder(
        sentence_transformers.SentenceTransformer(image_model),
        sentence_transformers.SentenceTransformer(text_model),
    )


def scene_score(similarity):
    """Сходство кадра CLIP → оценка в шкале текстовых фрагментов."""
    return SCENE_OFFSET + SCENE_SCALE * float(similarity)


def _literal(vector):
    return "[" + ",".join(str(float(x)) for x in vector) + "]"


async def index_frames(connection, collection_id, clip_id, frames):
    """Заменить кадры ролика: ``frames`` — [{"t": секунды, "vector": 512 чисел}]."""
    for frame in frames:
        if len(frame["vector"]) != DIM:
            raise ValueError(f"frame vector must have {DIM} values")
    async with connection.transaction():
        owner = await connection.fetchval(
            "SELECT id FROM clips WHERE collection_id = $1 AND id = $2 FOR UPDATE",
            collection_id,
            clip_id,
        )
        if owner is None:
            raise ValueError("clip not found in the selected collection")
        await connection.execute("DELETE FROM frames WHERE clip_id = $1", clip_id)
        await connection.executemany(
            "INSERT INTO frames (clip_id, t, embedding) VALUES ($1, $2, $3::vector)",
            [(clip_id, float(f["t"]), _literal(f["vector"])) for f in frames],
        )
    return len(frames)


async def scene_rows(connection, collection_id, vector, candidates=SCENE_CANDIDATES):
    """Ближайшие кадры как строки для ``ml.search.rank_clips`` (с готовой ``score``)."""
    rows = await connection.fetch(_SQL, collection_id, _literal(vector), candidates)
    return [
        {
            "clip_id": r["clip_id"],
            "url": r["url"],
            "title": r["title"],
            "source": "scene",
            "start": r["t"],
            "end": r["t"],
            "text": None,
            "score": scene_score(1.0 - float(r["distance"])),
        }
        for r in rows
    ]
