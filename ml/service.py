"""ML-сервис: единственный владелец моделей, их вызывают backend и worker по HTTP.

Запуск (окружение с torch, sentence-transformers, easyocr и faster-whisper):

    python -m uvicorn ml.service:app --host 127.0.0.1 --port 8100

Модели загружаются при первом обращении. Настройки окружения:
``MEMSEARCH_E5_MODEL``, ``MEMSEARCH_CLIP_IMAGE_MODEL``, ``MEMSEARCH_CLIP_TEXT_MODEL`` — имя
модели или каталог; ``MEMSEARCH_ASR_MODEL`` (large-v3), ``MEMSEARCH_ASR_COMPUTE``.
Сервис не хранит ни аудио, ни кадры. Наружу его порт не публикуется.
"""

import importlib
import io
import os
import threading
from functools import lru_cache

import numpy as np
from fastapi import FastAPI, Request
from pydantic import BaseModel, Field

from ml.embeddings import MODEL as E5_MODEL
from ml.scene import IMAGE_MODEL, TEXT_MODEL

app = FastAPI(title="MemSearch ML", version="1.0.0")
# Модели не рассчитаны на одновременные вызовы. Поиск не ждёт распознавание речи:
# у коротких и длинных задач отдельные блокировки.
_embed_lock = threading.Lock()
_media_lock = threading.Lock()


def _cuda():
    return importlib.import_module("torch").cuda.is_available()


def _sentence_transformer(variable, default):
    module = importlib.import_module("sentence_transformers")
    return module.SentenceTransformer(os.environ.get(variable) or default)


@lru_cache(maxsize=1)
def e5():
    return _sentence_transformer("MEMSEARCH_E5_MODEL", E5_MODEL)


@lru_cache(maxsize=1)
def clip_text():
    return _sentence_transformer("MEMSEARCH_CLIP_TEXT_MODEL", TEXT_MODEL)


@lru_cache(maxsize=1)
def clip_image():
    return _sentence_transformer("MEMSEARCH_CLIP_IMAGE_MODEL", IMAGE_MODEL)


@lru_cache(maxsize=1)
def ocr_reader():
    from ml.ocr import load_reader

    return load_reader(gpu=_cuda())


@lru_cache(maxsize=1)
def asr():
    cuda = _cuda()
    return importlib.import_module("faster_whisper").WhisperModel(
        os.environ.get("MEMSEARCH_ASR_MODEL") or "large-v3",
        device="cuda" if cuda else "cpu",
        compute_type=os.environ.get("MEMSEARCH_ASR_COMPUTE")
        or ("int8_float16" if cuda else "int8"),
    )


class Texts(BaseModel):
    texts: list[str] = Field(max_length=2000)


def _vectors(model, texts):
    with _embed_lock:
        return np.asarray(model.encode(texts, batch_size=32), dtype=np.float32).tolist()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/warmup")
def warmup():
    """Загрузить модели поиска заранее, чтобы первый запрос не ждал."""
    _vectors(e5(), ["query: проверка"])
    _vectors(clip_text(), ["проверка"])
    return {"status": "ok"}


@app.post("/embed/text")
def embed_text(body: Texts):
    """Векторы e5; префикс query/passage добавляет ``ml.embeddings.EmbeddingAdapter``."""
    return {"vectors": _vectors(e5(), body.texts)}


@app.post("/embed/scene")
def embed_scene(body: Texts):
    return {"vectors": _vectors(clip_text(), body.texts)}


def _image(data):
    from PIL import Image

    return Image.open(io.BytesIO(data)).convert("RGB")


def _embed_image(data):
    image = _image(data)
    with _media_lock:
        return np.asarray(clip_image().encode([image]), dtype=np.float32)[0].tolist()


def _read_text(data):
    array = np.asarray(_image(data))[:, :, ::-1]  # EasyOCR ждёт BGR, как у OpenCV
    with _media_lock:
        found = ocr_reader().readtext(array)
    return [
        [[[float(x), float(y)] for x, y in box], text, float(confidence)]
        for box, text, confidence in found
    ]


def _transcribe(data, vad, language, beam_size):
    options = {"vad_parameters": {"threshold": 0.3}} if vad else {}
    audio = np.frombuffer(data, dtype="<f4").copy()
    with _media_lock:
        segments, info = asr().transcribe(
            audio, vad_filter=vad, language=language, beam_size=beam_size, **options
        )
        result = [{"start": s.start, "end": s.end, "text": s.text} for s in segments]
    return {"segments": result, "language": info.language}


@app.post("/embed/image")
async def embed_image(request: Request):
    from starlette.concurrency import run_in_threadpool

    return {"vector": await run_in_threadpool(_embed_image, await request.body())}


@app.post("/ocr")
async def ocr(request: Request):
    from starlette.concurrency import run_in_threadpool

    return {"results": await run_in_threadpool(_read_text, await request.body())}


@app.post("/transcribe")
async def transcribe(
    request: Request, vad: bool = True, language: str | None = None, beam_size: int = 5
):
    """Тело — PCM float32, 16 кГц, моно (как отдаёт ``ml.transcribe._decode_audio``)."""
    from starlette.concurrency import run_in_threadpool

    data = await request.body()
    return await run_in_threadpool(_transcribe, data, vad, language, beam_size)
