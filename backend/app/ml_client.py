"""Векторы поискового запроса от ML-сервиса; недоступный сервис — 503, а не пустая выдача."""

import asyncio

import httpx
import numpy as np

from app.config import get_settings
from app.errors import ApiError


async def _vector(client: httpx.AsyncClient, path: str, text: str) -> np.ndarray:
    response = await client.post(path, json={"texts": [text]})
    response.raise_for_status()
    vector = np.asarray(response.json()["vectors"][0], dtype=np.float32)
    return vector / np.linalg.norm(vector)


async def query_vectors(query: str) -> tuple[np.ndarray, np.ndarray]:
    """(вектор e5 для текста, вектор CLIP для кадров) одного запроса."""
    try:
        async with httpx.AsyncClient(
            base_url=get_settings().ml_url, timeout=60, trust_env=False
        ) as client:
            text, scene = await asyncio.gather(
                _vector(client, "/embed/text", f"query: {query}"),
                _vector(client, "/embed/scene", query),
            )
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
        raise ApiError(
            503, "search_unavailable", "Поиск временно недоступен. Попробуйте ещё раз"
        ) from exc
    return text, scene
