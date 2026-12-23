"""Коллекция и ролики: добавление, список, карточка, статусы и теги."""

import asyncio
import base64
import hashlib
import json
import logging
import uuid
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints
from sqlalchemy import and_, delete, func, or_, select, tuple_, union, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import DEMO_EMAIL, get_settings
from app.deps import CurrentCollection, CurrentUser, Session
from app.errors import ApiError, not_found
from app.filters import clip_filters
from app.links import Link, resolve_url
from app.models import (
    CLIP_STATUSES,
    Chunk,
    Clip,
    ClipTag,
    Collection,
    Frame,
    ImportSession,
    Playlist,
    PlaylistTag,
    ProcessingJob,
    SearchFeedback,
    Tag,
    TelegramLink,
    Topic,
    TopicTag,
    TranscriptSegment,
)
from app.present import clip_summaries, status_items

logger = logging.getLogger(__name__)
router = APIRouter()
BIGINT = 2**63 - 1
INT = 2**31 - 1
Status = Literal[
    "queued", "downloading", "transcribing", "indexing", "enriching", "ready", "failed"
]
assert set(CLIP_STATUSES) == set(Status.__args__)
Limit = Annotated[int, Query(ge=1, le=100)]


class ConfirmDelete(BaseModel):
    confirm: Literal[True]


class Onboarding(BaseModel):
    onboarding_done: Literal[True]


class UrlsBody(BaseModel):
    urls: list[Annotated[str, Field(max_length=4096)]] = Field(min_length=1, max_length=10)


class AddBody(UrlsBody):
    source: Literal["paste", "share"] = "paste"


class TagBody(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=24)]


def invalid(message: str = "Проверьте данные запроса") -> ApiError:
    return ApiError(422, "validation_error", message)


def csv_ints(value: str | None, maximum: int, top: int = INT) -> list[int]:
    """Список ID через запятую (style=form, explode=false)."""
    if value is None:
        return []
    parts = value.split(",")
    if not all(p.isascii() and p.isdigit() and 1 <= int(p[:20]) <= top for p in parts):
        raise invalid()
    numbers = [int(p) for p in parts]
    if len(numbers) > maximum or len(set(numbers)) != len(numbers):
        raise invalid()
    return numbers


def fingerprint(*values: Any) -> str:
    text = json.dumps(values, default=str, ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def encode_cursor(mark: str, *position: Any) -> str:
    text = json.dumps([mark, *position], default=str, ensure_ascii=False)
    return base64.urlsafe_b64encode(text.encode()).decode()


def decode_cursor(cursor: str, mark: str) -> list[Any]:
    try:
        values = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        if not isinstance(values, list) or values[0] != mark:
            raise ValueError
    except (ValueError, IndexError) as exc:
        raise invalid("Курсор не подходит к этому запросу") from exc
    return values[1:]


# --- добавление ---


async def _resolve(url: str) -> Link | ApiError:
    try:
        return await resolve_url(url)
    except ApiError as exc:
        return exc


def _error(url: str, exc: ApiError) -> dict[str, Any]:
    return {
        "url": url,
        "result": "error",
        "error": {"code": exc.code, "message": exc.message},
    }


async def _existing(
    session: AsyncSession, collection_id: uuid.UUID, links: Sequence[Link]
) -> dict[tuple[str, str], int]:
    keys = [(link.platform, link.external_id) for link in links]
    if not keys:
        return {}
    rows = await session.execute(
        select(Clip.platform, Clip.external_id, Clip.id).where(
            Clip.collection_id == collection_id, tuple_(Clip.platform, Clip.external_id).in_(keys)
        )
    )
    return {(platform, external): clip_id for platform, external, clip_id in rows}


async def add_links(
    session: AsyncSession, collection_id: uuid.UUID, urls: Sequence[str], queue: str
) -> tuple[list[dict[str, Any]], list[int]]:
    """Добавить ролики без commit: (результат по каждой ссылке, ID новых роликов)."""
    links = await asyncio.gather(*(_resolve(url) for url in urls))
    good = {(x.platform, x.external_id): x for x in links if isinstance(x, Link)}
    fresh: dict[tuple[str, str], int] = {}
    # Одинаковый порядок вставки не даёт параллельным запросам заблокировать друг друга.
    for key, link in sorted(good.items()):
        clip_id = await session.scalar(
            insert(Clip)
            .values(
                collection_id=collection_id,
                platform=link.platform,
                external_id=link.external_id,
                url=link.url,
                status="queued",
            )
            .on_conflict_do_nothing(index_elements=["collection_id", "platform", "external_id"])
            .returning(Clip.id)
        )
        if clip_id is not None:
            fresh[key] = clip_id
            session.add(ProcessingJob(clip_id=clip_id, stage="fast", queue=queue))
    known = await _existing(session, collection_id, list(good.values()))
    items, shown = [], set()
    for url, link in zip(urls, links, strict=True):
        if isinstance(link, ApiError):
            items.append(_error(url, link))
            continue
        key = (link.platform, link.external_id)
        if key not in known:  # ролик удалили параллельно
            items.append(_error(url, not_found("Ролик удалён, повторите добавление")))
            continue
        result = "added" if key in fresh and key not in shown else "duplicate"
        shown.add(key)
        items.append({"url": url, "result": result, "clip_id": known[key]})
    return items, sorted(fresh.values())


async def dispatch(session: AsyncSession, clip_ids: Sequence[int], queue: str) -> None:
    """Поставить ролики в очередь после commit; при сбое брокера ролик можно повторить."""
    from app.tasks import enqueue_clip

    for index, clip_id in enumerate(clip_ids):
        try:
            await asyncio.to_thread(enqueue_clip, clip_id, queue)
        except Exception as exc:  # noqa: BLE001 — любой сбой брокера
            logger.error("Queue is unavailable (%s)", type(exc).__name__)
            rest, message = list(clip_ids[index:]), "Очередь обработки недоступна, повторите"
            await session.execute(
                update(Clip).where(Clip.id.in_(rest)).values(status="failed", error=message)
            )
            await session.execute(
                update(ProcessingJob)
                .where(ProcessingJob.clip_id.in_(rest), ProcessingJob.status == "queued")
                .values(status="failed", error=message)
            )
            await session.commit()
            return


# --- коллекция ---


async def _collection(session: AsyncSession, collection: Collection) -> dict[str, Any]:
    mine = Clip.collection_id == collection.id
    counts: dict[str, int] = {
        status: number
        for status, number in await session.execute(
            select(Clip.status, func.count()).where(mine).group_by(Clip.status)
        )
    }
    total = sum(counts.values())
    ready, failed = counts.get("ready", 0), counts.get("failed", 0)
    indexed = union(
        select(Chunk.clip_id).join(Clip).where(mine, Chunk.embedding.is_not(None)),
        select(Frame.clip_id).join(Clip).where(mine, Frame.embedding.is_not(None)),
    ).subquery()

    async def count(model: type[Topic] | type[Playlist]) -> int:
        query = select(func.count()).select_from(model)
        return await session.scalar(query.where(model.collection_id == collection.id)) or 0

    link = await session.scalar(
        select(TelegramLink).where(
            TelegramLink.collection_id == collection.id, TelegramLink.telegram_user_id.is_not(None)
        )
    )
    last_import = await session.scalar(
        select(func.max(ImportSession.updated_at)).where(
            ImportSession.collection_id == collection.id, ImportSession.finished
        )
    )
    return {
        "id": collection.id,
        "created_at": collection.created_at,
        "onboarding_done": collection.onboarding_done_at is not None,
        "stats": {
            "clips": total,
            "ready": ready,
            "processing": total - ready - failed,
            "failed": failed,
            "topics": await count(Topic),
            "searchable": await session.scalar(select(func.count()).select_from(indexed)) or 0,
            "playlists": await count(Playlist),
            "processed": ready + counts.get("enriching", 0),
        },
        "connections": {
            "telegram": {
                "connected": link is not None,
                "username": link.username if link else None,
                "linked_at": link.linked_at if link else None,
            },
            "extension": {"last_import_at": last_import},
        },
    }


@router.get("/collection", tags=["Коллекция"])
async def read_collection(collection: CurrentCollection, session: Session) -> dict[str, Any]:
    return await _collection(session, collection)


@router.patch("/collection", tags=["Коллекция"])
async def finish_onboarding(
    _body: Onboarding, collection: CurrentCollection, session: Session
) -> dict[str, Any]:
    if collection.onboarding_done_at is None:
        await session.execute(
            update(Collection)
            .where(Collection.id == collection.id)
            .values(onboarding_done_at=func.now())
        )
        await session.commit()
        await session.refresh(collection)
    return await _collection(session, collection)


def _thumbnail_path(key: str) -> Path | None:
    root = Path(get_settings().storage_dir).resolve()
    try:
        path = (root / key).resolve()
    except (OSError, ValueError):
        return None
    return path if path != root and path.is_relative_to(root) else None


def _remove_thumbnails(keys: Sequence[str]) -> None:
    for key in keys:
        path = _thumbnail_path(key)
        try:
            if path is not None:
                path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Thumbnail was not removed (%s)", type(exc).__name__)


@router.delete("/collection", status_code=204, tags=["Коллекция"])
async def clear_collection(
    _body: ConfirmDelete, collection: CurrentCollection, user: CurrentUser, session: Session
) -> None:
    if get_settings().demo_mode and user.email == DEMO_EMAIL:
        raise ApiError(403, "demo_read_only", "Демо-коллекцию нельзя очистить")
    removed = await session.scalars(
        delete(Clip).where(Clip.collection_id == collection.id).returning(Clip.thumbnail_key)
    )
    keys = [key for key in removed if key]
    for model in (Topic, Playlist, Tag, ImportSession, TelegramLink, SearchFeedback):
        await session.execute(delete(model).where(model.collection_id == collection.id))
    await session.commit()
    await asyncio.to_thread(_remove_thumbnails, keys)


@router.get("/thumbnails/{key:path}", tags=["Ролики"], include_in_schema=False)
async def thumbnail(key: str) -> FileResponse:
    path = _thumbnail_path(key)
    if path is None or path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
        raise not_found("Превью не найдено")
    if not path.is_file():
        raise not_found("Превью не найдено")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})


# --- ролики ---


@router.post("/clips", status_code=202, tags=["Ролики"])
async def add_clips(
    body: AddBody, collection: CurrentCollection, session: Session
) -> dict[str, Any]:
    items, added = await add_links(session, collection.id, body.urls, "fast")
    await session.commit()
    await dispatch(session, added, "fast")
    return {"items": items}


@router.post("/clips/validate", tags=["Ролики"])
async def validate_clips(
    body: UrlsBody, collection: CurrentCollection, session: Session
) -> dict[str, Any]:
    links = await asyncio.gather(*(_resolve(url) for url in body.urls))
    known = await _existing(session, collection.id, [x for x in links if isinstance(x, Link)])
    items = []
    for url, link in zip(body.urls, links, strict=True):
        if isinstance(link, ApiError):
            items.append(_error(url, link))
        elif clip_id := known.get((link.platform, link.external_id)):
            items.append({"url": url, "result": "duplicate", "clip_id": clip_id})
        else:
            items.append({"url": url, "result": "valid"})
    return {"items": items}


@router.get("/clips", tags=["Ролики"])
async def list_clips(
    collection: CurrentCollection,
    session: Session,
    sort: Literal["newest", "oldest", "updated"] = "newest",
    topic_id: Annotated[int | None, Query(ge=1, le=INT)] = None,
    title: Annotated[str | None, Query(max_length=300)] = None,
    platforms: str | None = None,
    added_from: AwareDatetime | None = None,
    added_to: AwareDatetime | None = None,
    tag_ids: str | None = None,
    tag_mode: Literal["any", "all"] = "any",
    playlist_id: uuid.UUID | None = None,
    status: Status | None = None,
    cursor: str | None = None,
    limit: Limit = 30,
) -> dict[str, Any]:
    names = platforms.split(",") if platforms is not None else []
    if any(name not in ("tiktok", "vk") for name in names) or len(set(names)) != len(names):
        raise invalid()
    tags = csv_ints(tag_ids, 50)
    where = await clip_filters(
        session,
        collection.id,
        topic_id=topic_id,
        playlist_id=playlist_id,
        platforms=names,
        added_from=added_from,
        added_to=added_to,
        tag_ids=tags,
        tag_mode=tag_mode,
        status=status,
    )
    if title and title.strip():
        where.append(Clip.title.icontains(title.strip(), autoescape=True))
    total = await session.scalar(select(func.count()).select_from(Clip).where(*where)) or 0
    mark = fingerprint(
        sort, topic_id, title, sorted(names), added_from, added_to, sorted(tags), tag_mode,
        playlist_id, status,
    )  # fmt: skip
    column = Clip.updated_at if sort == "updated" else Clip.added_at
    if cursor:
        try:
            moment, last_id = decode_cursor(cursor, mark)
            position = datetime.fromisoformat(moment)
            last_id = int(last_id)
        except (TypeError, ValueError) as exc:
            raise invalid("Курсор повреждён") from exc
        if sort == "oldest":
            where.append(or_(column > position, and_(column == position, Clip.id > last_id)))
        else:
            where.append(or_(column < position, and_(column == position, Clip.id < last_id)))
    order = (column, Clip.id) if sort == "oldest" else (column.desc(), Clip.id.desc())
    query = select(Clip).where(*where).order_by(*order).limit(limit + 1)
    found = list(await session.scalars(query))
    page, following = found[:limit], None
    if len(found) > limit:
        last = page[-1]
        moment = last.updated_at if sort == "updated" else last.added_at
        following = encode_cursor(mark, moment.isoformat(), last.id)
    return {
        "items": await clip_summaries(session, page),
        "next_cursor": following,
        "total": total,
    }


@router.get("/clips/statuses", tags=["Ролики"])
async def clip_statuses(
    ids: str, collection: CurrentCollection, session: Session
) -> list[dict[str, Any]]:
    wanted = csv_ints(ids, 200, BIGINT)
    query = select(Clip).where(Clip.collection_id == collection.id, Clip.id.in_(wanted))
    return await status_items(session, list(await session.scalars(query.order_by(Clip.id))))


async def own_clip(
    session: AsyncSession, collection_id: uuid.UUID, clip_id: int, lock: bool = False
) -> Clip:
    query = select(Clip).where(Clip.collection_id == collection_id, Clip.id == clip_id)
    clip = None
    if 1 <= clip_id <= BIGINT:
        clip = await session.scalar(query.with_for_update() if lock else query)
    if clip is None:
        raise not_found("Ролик не найден")
    return clip


def _playback(clip: Clip) -> dict[str, Any]:
    embed = None
    if clip.original_status != "unavailable":
        if clip.platform == "tiktok":
            embed = f"https://www.tiktok.com/player/v1/{clip.external_id}"
        else:
            owner, video = clip.external_id.split("_", 1)
            embed = f"https://vk.com/video_ext.php?oid={owner}&id={video}"
    return {
        "status": clip.original_status,
        "embed_url": embed,
        "checked_at": clip.original_checked_at,
        "reason": clip.original_reason,
    }


@router.get("/clips/{clip_id}", tags=["Ролики"])
async def read_clip(
    clip_id: int,
    collection: CurrentCollection,
    session: Session,
    q: Annotated[str | None, Query(min_length=1, max_length=300)] = None,
) -> dict[str, Any]:
    clip = await own_clip(session, collection.id, clip_id)
    segments = await session.scalars(
        select(TranscriptSegment)
        .where(TranscriptSegment.clip_id == clip.id)
        .order_by(TranscriptSegment.start, TranscriptSegment.id)
    )
    transcript = [{"start": s.start, "end": s.end, "text": s.text} for s in segments]
    texts: Any = []
    if get_settings().use_ocr:
        texts = await session.execute(
            select(Chunk.start, Chunk.text)
            .where(Chunk.clip_id == clip.id, Chunk.source == "ocr")
            .order_by(Chunk.start, Chunk.ordinal)
        )
    frame_texts = [{"t": start or 0, "text": text} for start, text in texts]
    matches: list[Any] = []
    highlights: list[Any] = []
    if q and q.strip():
        from app.routers.search import clip_matches

        matches, highlights = await clip_matches(session, clip, q.strip())
    summary = (await clip_summaries(session, [clip]))[0]
    return {
        **summary,
        "caption": clip.caption,
        "published_at": clip.published_at,
        "error": clip.error,
        "transcript": transcript,
        "frame_texts": frame_texts,
        "highlights": highlights,
        "playback": _playback(clip),
        "matches": matches,
        "matches_total": len(matches),
    }


async def drop_unused_tags(session: AsyncSession, collection_id: uuid.UUID) -> None:
    await session.execute(
        delete(Tag).where(
            Tag.collection_id == collection_id,
            ~select(ClipTag.tag_id).where(ClipTag.tag_id == Tag.id).exists(),
            ~select(TopicTag.tag_id).where(TopicTag.tag_id == Tag.id).exists(),
            ~select(PlaylistTag.tag_id).where(PlaylistTag.tag_id == Tag.id).exists(),
        )
    )


@router.delete("/clips/{clip_id}", status_code=204, tags=["Ролики"])
async def delete_clip(clip_id: int, collection: CurrentCollection, session: Session) -> None:
    clip = await own_clip(session, collection.id, clip_id, lock=True)
    key = clip.thumbnail_key
    await session.execute(delete(Clip).where(Clip.id == clip.id))
    await drop_unused_tags(session, collection.id)
    await session.commit()
    if key:
        await asyncio.to_thread(_remove_thumbnails, [key])


@router.post("/clips/{clip_id}/retry", status_code=202, tags=["Ролики"])
async def retry_clip(
    clip_id: int, collection: CurrentCollection, session: Session
) -> dict[str, Any]:
    clip = await own_clip(session, collection.id, clip_id, lock=True)
    if clip.status != "failed":
        raise ApiError(409, "not_failed", "Повторить можно только ролик с ошибкой")
    clip.status, clip.error, clip.processing_percent = "queued", None, None
    session.add(ProcessingJob(clip_id=clip.id, stage="fast", queue="fast"))
    await session.commit()
    await dispatch(session, [clip.id], "fast")
    await session.refresh(clip)
    return (await status_items(session, [clip]))[0]


@router.post("/clips/{clip_id}/tags", status_code=201, tags=["Теги и темы"])
async def add_tag(
    clip_id: int, body: TagBody, collection: CurrentCollection, session: Session
) -> dict[str, Any]:
    clip = await own_clip(session, collection.id, clip_id)
    name = " ".join(body.name.lstrip("#").lower().split())
    if not name:
        raise invalid("Введите название тега")
    # DO UPDATE возвращает id и для уже существующего тега.
    tag_id = await session.scalar(
        insert(Tag)
        .values(collection_id=collection.id, name=name)
        .on_conflict_do_update(index_elements=["collection_id", "name"], set_={"name": name})
        .returning(Tag.id)
    )
    await session.execute(
        insert(ClipTag)
        .values(clip_id=clip.id, tag_id=tag_id, source="user")
        .on_conflict_do_update(index_elements=["clip_id", "tag_id"], set_={"source": "user"})
    )
    await session.commit()
    return {"id": tag_id, "name": name, "source": "user"}


@router.delete("/clips/{clip_id}/tags/{tag_id}", status_code=204, tags=["Теги и темы"])
async def remove_tag(
    clip_id: int, tag_id: int, collection: CurrentCollection, session: Session
) -> None:
    clip = await own_clip(session, collection.id, clip_id)
    removed = None
    if 1 <= tag_id <= INT:
        removed = await session.scalar(
            delete(ClipTag)
            .where(ClipTag.clip_id == clip.id, ClipTag.tag_id == tag_id)
            .returning(ClipTag.tag_id)
        )
    if removed is None:
        raise not_found("Тег не найден")
    await drop_unused_tags(session, collection.id)
    await session.commit()
