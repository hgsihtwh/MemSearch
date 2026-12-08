import asyncio

import pytest

from ml import pipeline
from ml.pipeline import clean_segments, is_hallucination, process_clip


def test_clean_segments_drops_hallucinations_tail_and_disorder():
    segments = [
        {"start": 0.004, "end": 2.0, "text": " Привет "},
        {"start": 2.0, "end": 3.0, "text": "Субтитры сделал DimaTorzok"},
        {"start": 1.0, "end": 1.5, "text": "назад во времени"},
        {"start": 4.0, "end": 12.0, "text": "хвост"},
        {"start": 10.5, "end": 11.0, "text": "после конца"},
        {"start": 5.0, "end": 6.0, "text": "   "},
    ]
    assert clean_segments(segments, duration=10.0) == [
        {"start": 0.0, "end": 2.0, "text": "Привет"},
        {"start": 4.0, "end": 10.0, "text": "хвост"},
    ]
    assert is_hallucination("Продолжение следует...")
    assert not is_hallucination("музыка была громкой")


class FakeConnection:
    def __init__(self):
        self.statuses = []

    async def execute(self, sql, *args):
        if sql.startswith("UPDATE clips SET status"):
            self.statuses.append((args[2], args[3]))
        return "UPDATE 1"

    async def executemany(self, sql, rows):
        pass

    def transaction(self):
        return _AsyncNull()


class _AsyncNull:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def test_ml_error_marks_clip_failed(monkeypatch):
    connection = FakeConnection()

    async def broken_index(*args, **kwargs):
        raise ValueError("pgvector unavailable")

    monkeypatch.setattr(pipeline, "index_collection", broken_index)
    with pytest.raises(ValueError):
        asyncio.run(process_clip(connection, "c", 5, None, asr_model=None, adapter=None))
    assert connection.statuses == [
        ("transcribing", None),
        ("indexing", None),
        ("failed", "indexing: pgvector unavailable"),
    ]


def test_asr_error_marks_clip_failed(monkeypatch):
    connection = FakeConnection()

    def broken_asr(*args, **kwargs):
        raise RuntimeError("ffmpeg failed")

    monkeypatch.setattr(pipeline, "transcribe_audio", broken_asr)
    with pytest.raises(RuntimeError):
        asyncio.run(process_clip(connection, "c", 5, "a.wav", asr_model=object(), adapter=None))
    assert connection.statuses[-1] == ("failed", "transcribing: ffmpeg failed")
