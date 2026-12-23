"""Представление роликов, тем и подборок по схемам OpenAPI, без запросов на каждую строку."""

from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.media import card_title
from app.models import (
    Chunk,
    Clip,
    ClipTag,
    Frame,
    Playlist,
    PlaylistClip,
    PlaylistTag,
    Tag,
    Topic,
    TopicTag,
)

PREVIEWS = 4


def thumbnail_url(key: str | None) -> str | None:
    return f"/api/v1/thumbnails/{key}" if key else None


def progress(clip: Clip) -> dict[str, Any]:
    return {"stage": clip.status, "percent": clip.processing_percent}


async def searchable_ids(session: AsyncSession, clip_ids: Sequence[int]) -> set[int]:
    if not clip_ids:
        return set()
    query = union(
        select(Chunk.clip_id).where(Chunk.clip_id.in_(clip_ids), Chunk.embedding.is_not(None)),
        select(Frame.clip_id).where(Frame.clip_id.in_(clip_ids), Frame.embedding.is_not(None)),
    )
    return set((await session.execute(query)).scalars())


async def status_items(session: AsyncSession, clips: Sequence[Clip]) -> list[dict[str, Any]]:
    ready = await searchable_ids(session, [c.id for c in clips])
    return [
        {
            "id": c.id,
            "status": c.status,
            "searchable": c.id in ready,
            "error": c.error,
            "progress": progress(c),
        }
        for c in clips
    ]


async def _previews(session: AsyncSession, group: Any, ids: Sequence[Any], join: Any = None):
    """До четырёх последних превью каждой группы."""
    number = func.row_number().over(partition_by=group, order_by=(Clip.added_at.desc(), Clip.id))
    query = select(group.label("g"), Clip.thumbnail_key.label("key"), number.label("n"))
    query = query.select_from(Clip)
    if join is not None:
        query = query.join(PlaylistClip, join)
    ranked = query.where(group.in_(ids), Clip.thumbnail_key.is_not(None)).subquery()
    rows = await session.execute(
        select(ranked.c.g, ranked.c.key).where(ranked.c.n <= PREVIEWS).order_by(ranked.c.n)
    )
    result: dict[Any, list[str]] = defaultdict(list)
    for g, key in rows:
        result[g].append(f"/api/v1/thumbnails/{key}")
    return result


async def topic_items(session: AsyncSession, topics: Sequence[Topic]) -> list[dict[str, Any]]:
    ids = [t.id for t in topics]
    if not ids:
        return []
    count = select(Clip.topic_id, func.count()).where(Clip.topic_id.in_(ids))
    counts = {i: n for i, n in await session.execute(count.group_by(Clip.topic_id))}
    tags: dict[int, list[int]] = defaultdict(list)
    links = select(TopicTag.topic_id, TopicTag.tag_id).where(TopicTag.topic_id.in_(ids))
    for topic_id, tag_id in await session.execute(links.order_by(TopicTag.tag_id)):
        tags[topic_id].append(tag_id)
    previews = await _previews(session, Clip.topic_id, ids)
    return [
        {
            "id": t.id,
            "name": t.name,
            "name_source": t.name_source,
            "keywords": t.keywords or [],
            "clips": counts.get(t.id, 0),
            "preview_urls": previews.get(t.id, []),
            "kind": "auto",
            "created_at": t.created_at,
            "tag_ids": tags.get(t.id, []),
        }
        for t in topics
    ]


async def playlist_items(
    session: AsyncSession, playlists: Sequence[Playlist]
) -> list[dict[str, Any]]:
    ids = [p.id for p in playlists]
    if not ids:
        return []
    count = select(PlaylistClip.playlist_id, func.count()).where(PlaylistClip.playlist_id.in_(ids))
    counts = {i: n for i, n in await session.execute(count.group_by(PlaylistClip.playlist_id))}
    tags: dict[Any, list[int]] = defaultdict(list)
    links = select(PlaylistTag.playlist_id, PlaylistTag.tag_id).where(
        PlaylistTag.playlist_id.in_(ids)
    )
    for playlist_id, tag_id in await session.execute(links.order_by(PlaylistTag.tag_id)):
        tags[playlist_id].append(tag_id)
    previews = await _previews(
        session, PlaylistClip.playlist_id, ids, PlaylistClip.clip_id == Clip.id
    )
    return [
        {
            "id": p.id,
            "name": p.name,
            "kind": "manual",
            "tag_ids": tags.get(p.id, []),
            "clips": counts.get(p.id, 0),
            "preview_urls": previews.get(p.id, []),
            "created_at": p.created_at,
            "updated_at": p.updated_at,
        }
        for p in playlists
    ]


async def clip_summaries(session: AsyncSession, clips: Sequence[Clip]) -> list[dict[str, Any]]:
    ids = [c.id for c in clips]
    if not ids:
        return []
    ready = await searchable_ids(session, ids)
    tags: dict[int, list[dict[str, Any]]] = defaultdict(list)
    links = (
        select(ClipTag.clip_id, Tag.id, Tag.name, ClipTag.source)
        .join(Tag, Tag.id == ClipTag.tag_id)
        .where(ClipTag.clip_id.in_(ids))
        .order_by(Tag.name)
    )
    for clip_id, tag_id, name, source in await session.execute(links):
        tags[clip_id].append({"id": tag_id, "name": name, "source": source})
    topic_ids = {c.topic_id for c in clips if c.topic_id is not None}
    topics: dict[int, dict[str, Any]] = {}
    if topic_ids:
        found = list(await session.scalars(select(Topic).where(Topic.id.in_(topic_ids))))
        topics = {t["id"]: t for t in await topic_items(session, found)}
    return [
        {
            "id": c.id,
            "platform": c.platform,
            "url": c.url,
            "title": card_title(c.title, c.caption, c.summary),
            "author": c.author,
            "thumbnail_url": thumbnail_url(c.thumbnail_key),
            "duration": c.duration,
            "status": c.status,
            "searchable": c.id in ready,
            "summary": c.summary,
            "added_at": c.added_at,
            "updated_at": c.updated_at,
            "tags": tags.get(c.id, []),
            "topic": topics.get(c.topic_id) if c.topic_id is not None else None,
            "progress": progress(c),
        }
        for c in clips
    ]
