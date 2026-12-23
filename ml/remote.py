"""Удалённые модели: те же методы, что ждёт ``ml.pipeline.process_clip``, но через ml.service."""

import json
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import numpy as np

from ml.embeddings import EmbeddingAdapter
from ml.scene import DIM as SCENE_DIM
from ml.scene import _normalize


class RemoteModels:
    def __init__(self, base_url, timeout=600):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def post(self, path, data, content_type="application/octet-stream"):
        request = urllib.request.Request(
            self.base_url + path, data=data, headers={"Content-Type": content_type}
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read())

    def texts(self, path, texts):
        body = json.dumps({"texts": list(texts)}).encode()
        return np.asarray(self.post(path, body, "application/json")["vectors"], dtype=np.float32)

    # e5: encoder.encode для EmbeddingAdapter
    def encode(self, texts, batch_size=32, normalize_embeddings=False):
        return self.texts("/embed/text", texts)

    def adapter(self):
        return EmbeddingAdapter(self)

    # сцена: как ml.scene.SceneEncoder
    def embed_texts(self, texts):
        return _normalize(self.texts("/embed/scene", texts))

    def embed_images(self, paths, batch_size=16):
        vectors = [self.post("/embed/image", Path(p).read_bytes())["vector"] for p in paths]
        if not vectors:
            return np.zeros((0, SCENE_DIM), dtype=np.float32)
        return _normalize(vectors)

    # OCR: как easyocr.Reader
    def readtext(self, path):
        return self.post("/ocr", Path(path).read_bytes())["results"]

    # речь: как faster_whisper.WhisperModel
    def transcribe(self, audio, vad_filter=True, beam_size=5, language=None, vad_parameters=None):
        params = {"vad": str(vad_filter).lower(), "beam_size": beam_size}
        if language:
            params["language"] = language
        data = np.asarray(audio, dtype="<f4").tobytes()
        answer = self.post(f"/transcribe?{urlencode(params)}", data)
        segments = [SimpleNamespace(**s) for s in answer["segments"]]
        return segments, SimpleNamespace(language=answer["language"])
