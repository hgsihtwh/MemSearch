import asyncio

import numpy as np
import pytest

from ml.search import CAPTION_WEIGHT, rank_clips, search


def row(clip_id, distance, source="speech", start=0.0, end=10.0, text="t"):
    return {
        "clip_id": clip_id,
        "url": f"https://example.com/{clip_id}",
        "title": None,
        "source": source,
        "start": None if source == "caption" else start,
        "end": None if source == "caption" else end,
        "text": text,
        "distance": distance,
    }


def test_rank_clips_keeps_best_fragment_per_clip():
    rows = [row(1, 0.20, start=5, end=12, text="лучший"), row(2, 0.25), row(1, 0.30)]
    result = rank_clips(rows, 10)
    assert [r["clip_id"] for r in result] == [1, 2]
    assert result[0]["fragment"] == {"source": "speech", "start": 5, "end": 12, "text": "лучший"}
    assert result[0]["score"] == pytest.approx(0.80)


def test_caption_weight_lifts_caption_matches():
    rows = [row(1, 0.200), row(2, 0.205, source="caption")]
    assert (1 - 0.205) * CAPTION_WEIGHT > 1 - 0.200
    assert [r["clip_id"] for r in rank_clips(rows, 10)] == [2, 1]
    assert rank_clips(rows, 10)[0]["fragment"]["start"] is None


def test_limit_and_deterministic_ties():
    rows = [row(3, 0.1), row(2, 0.1), row(1, 0.5)]
    assert [r["clip_id"] for r in rank_clips(rows, 2)] == [2, 3]


class FakeAdapter:
    def embed_queries(self, queries):
        assert queries == ["тихо, мирно"]
        return np.ones((1, 3), dtype=np.float32)


class FakeConnection:
    def __init__(self, rows):
        self.rows, self.calls, self.settings = rows, [], []

    def transaction(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, sql, *args):
        self.settings.append((sql, args))

    async def fetch(self, sql, *args):
        self.calls.append((sql, args))
        return self.rows


def test_search_queries_pgvector_and_returns_top_clips():
    connection = FakeConnection([row(4, 0.1), row(5, 0.2)])
    found = asyncio.run(search(connection, "c", "  тихо, мирно ", FakeAdapter(), limit=1))
    assert [r["clip_id"] for r in found["results"]] == [4]
    assert "hnsw.ef_search" in connection.settings[0][0]
    assert connection.settings[0][1] == ("200",)
    sql, args = connection.calls[0]
    assert "<=>" in sql and args[0] == "c" and args[1] == "[1.0,1.0,1.0]"
    assert args[2] == 200 and args[3] == ["caption", "ocr", "speech"]
    assert set(found["timing_ms"]) == {"query_encode", "database", "end_to_end"}


@pytest.mark.parametrize(
    "query,limit,candidates", [("", 10, 200), ("q", 0, 200), ("q", 101, 200), ("q", 10, 5)]
)
def test_search_rejects_invalid_arguments(query, limit, candidates):
    with pytest.raises(ValueError):
        asyncio.run(search(FakeConnection([]), "c", query, FakeAdapter(), limit, candidates))
