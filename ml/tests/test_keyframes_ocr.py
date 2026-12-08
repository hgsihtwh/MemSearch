import asyncio

import numpy as np
import pytest

from ml.keyframes import choose_times
from ml.ocr import frame_text, index_ocr, ocr_chunks, ocr_frames


def test_choose_times_fills_and_thins():
    assert choose_times(30.0, []) == [0.5, 7.5, 15.0]
    assert choose_times(60.0, [0.2, 0.6, 10.0, 10.4, 20.0]) == [0.2, 10.0, 20.0]
    many = choose_times(100.0, [float(t) for t in range(5, 100, 5)])
    assert len(many) == 5 and many[0] == 0.5 and many[-1] == 95.0
    assert choose_times(1.0, []) == [0.5]
    with pytest.raises(ValueError):
        choose_times(0, [])


def box(x, y, w=40, h=20):
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


def test_frame_text_reading_order_and_filters():
    results = [
        (box(120, 12), "мир", 0.9),
        (box(10, 10), "Привет", 0.95),
        (box(10, 60), "вторая строка", 0.8),
        (box(10, 100), "шум", 0.2),
        (box(10, 140), "123", 0.99),
    ]
    assert frame_text(results) == "Привет мир вторая строка"


class FakeReader:
    def __init__(self, texts):
        self.texts = texts

    def readtext(self, path):
        text = self.texts[path]
        return [(box(0, 0), text, 0.9)] if text else []


def test_ocr_frames_skips_empty_and_repeated_frames():
    reader = FakeReader({"0": "Рецепт сырников", "1": "рецепт сырников!", "2": "", "3": "Подписка"})
    frames = [{"t": float(i), "path": str(i)} for i in range(4)]
    result = ocr_frames(reader, 7, frames)
    assert result["clip_id"] == 7
    assert result["frames"] == [
        {"t": 0.0, "text": "Рецепт сырников"},
        {"t": 3.0, "text": "Подписка"},
    ]
    assert ocr_chunks(result)[1] == {"source": "ocr", "start": 3.0, "end": 3.0, "text": "Подписка"}


class FakeAdapter:
    def embed_passages(self, clip_id, chunks):
        assert [c["chunk_id"] for c in chunks] == [f"{clip_id}_000"]
        return np.ones((1, 2), dtype=np.float32), {}


class FakeConnection:
    def __init__(self):
        self.sql = []

    def transaction(self):
        connection = self

        class Tx:
            async def __aenter__(self):
                return connection

            async def __aexit__(self, *exc):
                return False

        return Tx()

    async def fetchval(self, sql, *args):
        self.sql.append(sql)
        return 5 if "FOR UPDATE" in sql else 3

    async def execute(self, sql, *args):
        self.sql.append(sql)

    async def executemany(self, sql, rows):
        self.rows = rows


def test_index_ocr_replaces_only_ocr_chunks():
    connection = FakeConnection()
    ocr = {"clip_id": 5, "model": "m", "frames": [{"t": 1.0, "text": "Текст"}]}
    assert asyncio.run(index_ocr(connection, "c", 5, ocr, FakeAdapter())) == 1
    assert any("source = 'ocr'" in s and s.startswith("DELETE") for s in connection.sql)
    assert connection.rows == [(5, 3, 1.0, 1.0, "Текст", "[1.0,1.0]")]
