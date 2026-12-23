"""Поиск: векторы фрагментов и кадров, один ролик — одна карточка с причиной «почему найден»."""

import base64
import hashlib
import json
import re
import uuid
from datetime import datetime
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field, StringConstraints
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.deps import CurrentCollection, Session
from app.errors import ApiError, not_found
from app.filters import clip_filters
from app.ml_client import query_vectors
from app.models import Chunk, Clip, Frame, SearchFeedback, TranscriptSegment
from app.present import clip_summaries
from ml.scene import SCENE_CANDIDATES, scene_score
from ml.search import CANDIDATES, SOURCE_WEIGHTS, rank_clips

router = APIRouter(tags=["Поиск"])

CURSOR_TTL = 15 * 60
QUOTE = 100
CLIP_QUOTE = 300
MAX_MATCHES = 10
WORD = re.compile(r"[0-9A-Za-zА-Яа-яЁё]+")
STOP_POS = {"PREP", "CONJ", "PRCL", "NPRO", "INTJ"}

Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Status = Literal[
    "queued", "downloading", "transcribing", "indexing", "enriching", "ready", "failed"
]


class SearchRequest(BaseModel):
    q: Query
    topic_id: int | None = None
    limit: int = Field(20, ge=1, le=50)
    platforms: list[Literal["tiktok", "vk"]] | None = Field(None, min_length=1, max_length=2)
    added_from: datetime | None = None
    added_to: datetime | None = None
    tag_ids: list[Annotated[int, Field(ge=1)]] | None = Field(None, min_length=1, max_length=50)
    tag_mode: Literal["any", "all"] = "any"
    playlist_id: uuid.UUID | None = None
    status: Status | None = None
    sort: Literal["relevance", "newest", "oldest", "updated"] = "relevance"
    cursor: str | None = None


class FeedbackRequest(BaseModel):
    query_id: uuid.UUID
    q: Query
    clip_id: int
    position: int = Field(ge=1)
    relevant: bool


@lru_cache(maxsize=1)
def _morph() -> Any:
    import pymorphy3

    return pymorphy3.MorphAnalyzer()


@lru_cache(maxsize=20000)
def _lemma(word: str) -> tuple[str, bool]:
    """(нормальная форма, значимое ли слово)."""
    parsed = _morph().parse(word.lower().replace("ё", "е"))[0]
    return parsed.normal_form.replace("ё", "е"), parsed.tag.POS not in STOP_POS and len(word) > 1


def word_spans(text: str, query: str) -> list[tuple[int, int]]:
    """Диапазоны слов текста, совпавших со значимыми словами запроса в любой форме."""
    wanted = {lemma for lemma, useful in map(_lemma, WORD.findall(query)) if useful}
    return [m.span() for m in WORD.finditer(text) if _lemma(m.group())[0] in wanted]


def make_quote(text: str | None, query: str, size: int) -> tuple[str, list[list[int]]]:
    """Цитата не длиннее ``size`` вокруг самого плотного места совпадений и подсветка в ней."""
    clean = re.sub(r"\s+", " ", text or "").strip()
    spans = word_spans(clean, query)
    if len(clean) <= size:
        return clean, [list(s) for s in spans]
    room = size - 2  # место для многоточий по краям
    start = 0
    if spans:
        first = max(spans, key=lambda s: sum(s[0] <= x[0] and x[1] <= s[0] + room for x in spans))
        last = max(
            x[1] for x in spans if x[0] >= first[0] and x[1] <= max(first[0] + room, first[1])
        )
        start = max(0, min(first[0] - (room - (last - first[0])) // 2, len(clean) - room))
        if start and (space := clean.find(" ", start, first[0])) >= 0:
            start = space + 1
    end = min(len(clean), start + room)
    if end < len(clean) and (space := clean.rfind(" ", start + room // 2, end)) >= 0:
        end = space
    prefix = "…" if start else ""
    quote = prefix + clean[start:end].rstrip() + ("…" if end < len(clean) else "")
    shift = len(prefix) - start
    return quote, [[a + shift, b + shift] for a, b in spans if a >= start and b <= end]


def _sources() -> list[str]:
    return sorted(s for s in SOURCE_WEIGHTS if s != "ocr" or get_settings().use_ocr)


async def _candidates(session: AsyncSession, where: list[Any], text: Any, scene: Any) -> list[dict]:
    # Индекс HNSW сначала берёт соседей, потом фильтрует: iterative_scan добирает строки.
    await session.execute(
        select(
            func.set_config("hnsw.ef_search", str(CANDIDATES), True),
            func.set_config("hnsw.iterative_scan", "strict_order", True),
        )
    )
    distance = Chunk.embedding.cosine_distance(text)
    chunks = await session.execute(
        select(Chunk.clip_id, Chunk.source, Chunk.start, Chunk.end, Chunk.text, distance)
        .join(Clip, Clip.id == Chunk.clip_id)
        .where(*where, Chunk.embedding.is_not(None), Chunk.source.in_(_sources()))
        .order_by(distance)
        .limit(CANDIDATES)
    )
    common = {"url": None, "title": None}
    rows: list[dict] = [
        {
            "clip_id": clip_id,
            "source": source,
            "start": start,
            "end": end,
            "text": body,
            "distance": value,
            **common,
        }
        for clip_id, source, start, end, body, value in chunks
    ]
    distance = Frame.embedding.cosine_distance(scene)
    frames = await session.execute(
        select(Frame.clip_id, Frame.t, distance)
        .join(Clip, Clip.id == Frame.clip_id)
        .where(*where, Frame.embedding.is_not(None))
        .order_by(distance)
        .limit(SCENE_CANDIDATES)
    )
    rows += [
        {
            "clip_id": clip_id,
            "source": "scene",
            "start": t,
            "end": t,
            "text": None,
            "score": scene_score(1.0 - float(value)),
            **common,
        }
        for clip_id, t, value in frames
    ]
    return rows


def _match(fragment: dict, query: str) -> dict[str, Any]:
    quote, highlights = make_quote(fragment["text"], query, QUOTE)
    start, end = fragment["start"], fragment["end"]
    if fragment["source"] == "scene":
        quote = "Похожий кадр"
    return {
        "source": fragment["source"],
        "quote": quote,
        "highlights": highlights,
        "start": start,
        "end": end if end is not None else start,
    }


def _fingerprint(body: SearchRequest) -> str:
    data = body.model_dump(mode="json", exclude={"cursor", "limit"})
    data["platforms"] = sorted(set(data["platforms"] or []))
    data["tag_ids"] = sorted(set(data["tag_ids"] or []))
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _encode_cursor(query_id: str, offset: int) -> str:
    return base64.urlsafe_b64encode(f"{query_id}:{offset}".encode()).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[str, int]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        query_id, offset = raw.split(":")
        number = int(offset)
        if number < 1:
            raise ValueError("offset")
        return str(uuid.UUID(query_id)), number
    except ValueError as exc:
        raise ApiError(422, "validation_error", "Неверный курсор") from exc


def _redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=True)


async def _load_pool(query_id: str, collection_id: uuid.UUID, fingerprint: str) -> list[dict]:
    try:
        async with _redis() as redis:
            stored = await redis.get(f"search:{query_id}")
    except RedisError as exc:
        raise ApiError(503, "search_unavailable", "Поиск временно недоступен") from exc
    pool = json.loads(stored) if stored else None
    if pool is None or pool["collection"] != str(collection_id):
        raise ApiError(410, "cursor_expired", "Результаты устарели, повторите поиск")
    if pool["fingerprint"] != fingerprint:
        raise ApiError(
            422, "validation_error", "Запрос или фильтры изменились, начните поиск заново"
        )
    return pool["items"]


async def _save_pool(
    query_id: str, collection_id: uuid.UUID, fingerprint: str, items: list[dict]
) -> bool:
    value = {"collection": str(collection_id), "fingerprint": fingerprint, "items": items}
    try:
        async with _redis() as redis:
            await redis.set(f"search:{query_id}", json.dumps(value), ex=CURSOR_TTL)
    except RedisError:
        return False  # первая страница важнее листания
    return True


async def _sorted(session: AsyncSession, items: list[dict], sort: str) -> list[dict]:
    if sort == "relevance" or not items:
        return items
    column = Clip.updated_at if sort == "updated" else Clip.added_at
    order = column.asc() if sort == "oldest" else column.desc()
    ids = await session.scalars(
        select(Clip.id).where(Clip.id.in_([i["clip_id"] for i in items])).order_by(order, Clip.id)
    )
    by_id = {i["clip_id"]: i for i in items}
    return [by_id[i] for i in ids]


@router.post("/search")
async def search(
    body: SearchRequest, collection: CurrentCollection, session: Session
) -> dict[str, Any]:
    fingerprint = _fingerprint(body)
    if body.cursor:
        query_id, offset = _decode_cursor(body.cursor)
        items = await _load_pool(query_id, collection.id, fingerprint)
        saved = True
    else:
        where = await clip_filters(
            session,
            collection.id,
            topic_id=body.topic_id,
            playlist_id=body.playlist_id,
            platforms=body.platforms,
            added_from=body.added_from,
            added_to=body.added_to,
            tag_ids=body.tag_ids,
            tag_mode=body.tag_mode,
            status=body.status,
        )
        query_id, offset = str(uuid.uuid4()), 0
        text, scene = await query_vectors(body.q)
        rows = await _candidates(session, where, text, scene)
        ranked = rank_clips(rows, len(rows))
        items = [
            {
                "clip_id": r["clip_id"],
                "score": round(r["score"], 4),
                "match": _match(r["fragment"], body.q),
            }
            for r in ranked
        ]
        items = await _sorted(session, items, body.sort)
        saved = len(items) <= body.limit or await _save_pool(
            query_id, collection.id, fingerprint, items
        )
    page = items[offset : offset + body.limit]
    clips = list(
        await session.scalars(
            select(Clip).where(
                Clip.collection_id == collection.id, Clip.id.in_([i["clip_id"] for i in page])
            )
        )
    )
    cards = {c["id"]: c for c in await clip_summaries(session, clips)}
    following = offset + body.limit
    return {
        "query_id": query_id,
        "total": len(items),
        "items": [
            {
                "clip": cards[i["clip_id"]],
                "score": i["score"],
                "position": position,
                "match": i["match"],
            }
            for position, i in enumerate(page, offset + 1)
            if i["clip_id"] in cards  # ролик могли удалить между страницами
        ],
        "suggestions": [],
        "next_cursor": _encode_cursor(query_id, following)
        if saved and following < len(items)
        else None,
    }


@router.post("/search/image")
async def search_image(collection: CurrentCollection) -> None:
    raise ApiError(501, "not_implemented", "Поиск по картинке появится после версии 1.0")


@router.post("/search/feedback", status_code=204)
async def feedback(
    body: FeedbackRequest, collection: CurrentCollection, session: Session
) -> Response:
    owned = select(Clip.id).where(Clip.id == body.clip_id, Clip.collection_id == collection.id)
    if await session.scalar(owned) is None:
        raise not_found("Ролик не найден")
    session.add(
        SearchFeedback(
            collection_id=collection.id,
            query_id=body.query_id,
            query=body.q,
            clip_id=body.clip_id,
            position=body.position,
            relevant=body.relevant,
        )
    )
    await session.commit()
    return Response(status_code=204)


def _overlaps(one: dict, other: dict) -> bool:
    if one["source"] != other["source"] or one["start"] is None or other["start"] is None:
        return False
    return one["start"] < other["end"] and other["start"] < one["end"]


async def clip_matches(
    session: AsyncSession, clip: Clip, q: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Лучшие совпадения внутри ролика и подсветка слов запроса в расшифровке и тексте кадра."""
    highlights: list[dict[str, Any]] = []
    speech = await session.scalars(
        select(TranscriptSegment.text)
        .where(TranscriptSegment.clip_id == clip.id)
        .order_by(TranscriptSegment.start, TranscriptSegment.id)
    )
    ocr: Any = []
    if get_settings().use_ocr:
        ocr = await session.scalars(
            select(Chunk.text)
            .where(Chunk.clip_id == clip.id, Chunk.source == "ocr")
            .order_by(Chunk.start, Chunk.ordinal)
        )
    for source, texts in (("speech", speech), ("ocr", ocr)):
        for index, text in enumerate(texts):
            highlights += [
                {"source": source, "segment_index": index, "start_char": a, "end_char": b}
                for a, b in word_spans(text or "", q)
            ]
    try:
        text_vector, scene_vector = await query_vectors(q)
    except ApiError:
        return [], highlights  # карточка открывается и без ML-сервиса
    rows = await _candidates(session, [Clip.id == clip.id], text_vector, scene_vector)
    for row in rows:
        if "score" not in row:
            row["score"] = (1.0 - float(row["distance"])) * SOURCE_WEIGHTS[row["source"]]
    chosen: list[dict] = []
    for row in sorted(rows, key=lambda r: -r["score"]):
        if not any(_overlaps(row, other) for other in chosen):
            chosen.append(row)
        if len(chosen) == MAX_MATCHES:
            break
    return [
        {
            "source": r["source"],
            "start": r["start"],
            "end": r["end"] if r["end"] is not None else r["start"],
            "quote": "Похожий кадр"
            if r["source"] == "scene"
            else make_quote(r["text"], q, CLIP_QUOTE)[0],
            "confidence": None,
        }
        for r in chosen
    ], highlights
