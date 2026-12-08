import asyncio

import numpy as np
import pytest

from ml.scene import DIM, SCENE_OFFSET, SceneEncoder, index_frames, scene_score
from ml.search import rank_clips


def test_scene_score_maps_clip_similarity_to_text_scale():
    assert scene_score(0.3) == pytest.approx(SCENE_OFFSET + 0.3)


def test_rank_clips_uses_precomputed_scene_score():
    rows = [
        {"clip_id": 1, "url": "u1", "title": "a", "source": "speech", "start": 0.0,
         "end": 10.0, "text": "речь", "distance": 0.2},
        {"clip_id": 2, "url": "u2", "title": "b", "source": "scene", "start": 3.0,
         "end": 3.0, "text": None, "score": 0.9},
    ]  # fmt: skip
    result = rank_clips(rows, 10)
    assert [r["clip_id"] for r in result] == [2, 1]
    assert result[0]["fragment"] == {"source": "scene", "start": 3.0, "end": 3.0, "text": None}


def test_encoder_normalizes_text_vectors():
    class Model:
        def encode(self, texts):
            return np.array([[3.0, 4.0]] * len(texts))

    vectors = SceneEncoder(Model(), Model()).embed_texts(["кошка"])
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0)


def test_index_frames_rejects_wrong_dimension():
    with pytest.raises(ValueError):
        asyncio.run(index_frames(None, "c", 1, [{"t": 0.5, "vector": [0.0] * (DIM - 1)}]))
