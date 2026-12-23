"""Автоматические темы, ручные подборки, их общий список и теги."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.deps import CurrentCollection, Session
from app.errors import not_found
from app.filters import check_period, check_tags
from app.models import (
    Clip,
    ClipTag,
    Playlist,
    PlaylistClip,
    PlaylistTag,
    Tag,
    Topic,
    TopicExclusion,
    TopicTag,
)
from app.present import playlist_items, topic_items
from app.routers.accounts import Name
from app.routers.clips import (
    INT,
    Limit,
    csv_ints,
    decode_cursor,
    encode_cursor,
    fingerprint,
    invalid,
    own_clip,
)

router = APIRouter()
TagIds = Annotated[list[Annotated[int, Field(ge=1, le=INT)]], Field(max_length=50)]


class NewPlaylist(BaseModel):
    name: Name
    tag_ids: TagIds = []


class GroupPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name | None = None
    tag_ids: TagIds | None = None

    @model_validator(mode="after")
    def not_empty(self) -> Self:
        given = self.model_fields_set
        if not given or any(getattr(self, field) is None for field in given):
            raise ValueError("нужно название или теги")
        return self


@dataclass
class GroupQuery:
    q: Annotated[str | None, Query(max_length=300)] = None
    sort: Literal["most_clips", "newest", "oldest", "name"] = "most_clips"
    created_from: AwareDatetime | None = None
    created_to: AwareDatetime | None = None
    tag_ids: str | None = None
    tag_mode: Literal["any", "all"] = "any"
    cursor: str | None = None
    limit: Limit = 30


Filters = Annotated[GroupQuery, Depends()]


async def _page(
    session: AsyncSession, collection_id: uuid.UUID, query: GroupQuery, kinds: Sequence[str]
) -> dict[str, Any]:
    """Страница объединённого списка. Групп десятки, поэтому порядок считается в памяти."""
    check_period(query.created_from, query.created_to)
    tags = await check_tags(session, collection_id, csv_ints(query.tag_ids, 50))
    entries: list[tuple[list[Any], Any]] = []
    for kind in kinds:
        auto = kind == "auto"
        model = Topic if auto else Playlist
        member = Clip.topic_id if auto else PlaylistClip.playlist_id
        link_id = TopicTag.topic_id if auto else PlaylistTag.playlist_id
        link_tag = TopicTag.tag_id if auto else PlaylistTag.tag_id
        size = select(func.count()).where(member == model.id).scalar_subquery()
        found = select(model, size).where(model.collection_id == collection_id)
        if query.q and query.q.strip():
            found = found.where(model.name.icontains(query.q.strip(), autoescape=True))
        if query.created_from:
            found = found.where(model.created_at >= query.created_from)
        if query.created_to:
            found = found.where(model.created_at < query.created_to)
        if tags:
            tagged = select(link_id).where(link_tag.in_(tags))
            if query.tag_mode == "all":
                tagged = tagged.group_by(link_id).having(func.count() == len(tags))
            found = found.where(model.id.in_(tagged))
        for group, clips in await session.execute(found):
            moment = group.created_at.timestamp()
            first = {"most_clips": -clips, "newest": -moment, "oldest": moment, "name": 0}
            key = [first[query.sort], group.name.casefold(), kind, str(group.id)]
            entries.append((key, group))
    entries.sort(key=lambda entry: entry[0])
    total = len(entries)
    mark = fingerprint(
        kinds, query.q, query.sort, query.created_from, query.created_to, tags, query.tag_mode
    )
    if query.cursor:
        after = decode_cursor(query.cursor, mark)
        try:
            entries = [entry for entry in entries if entry[0] > after]
        except TypeError as exc:
            raise invalid("Курсор повреждён") from exc
    page = entries[: query.limit]
    topics = [g for _, g in page if isinstance(g, Topic)]
    playlists = [g for _, g in page if isinstance(g, Playlist)]
    shown = {(x["kind"], x["id"]): x for x in await topic_items(session, topics)}
    shown |= {(x["kind"], x["id"]): x for x in await playlist_items(session, playlists)}
    more = len(entries) > query.limit
    return {
        "items": [shown[(key[2], group.id)] for key, group in page],
        "next_cursor": encode_cursor(mark, *page[-1][0]) if more else None,
        "total": total,
        "min_clips": get_settings().topics_min_clips,
    }


@router.get("/groups", tags=["Подборки"])
async def list_groups(
    collection: CurrentCollection,
    session: Session,
    query: Filters,
    kind: Literal["auto", "manual"] | None = None,
) -> dict[str, Any]:
    return await _page(session, collection.id, query, [kind] if kind else ["auto", "manual"])


# --- темы ---


@router.get("/topics", tags=["Теги и темы"])
async def list_topics(
    collection: CurrentCollection, session: Session, query: Filters
) -> dict[str, Any]:
    page = await _page(session, collection.id, query, ["auto"])
    return {key: page[key] for key in ("items", "min_clips", "next_cursor")}


async def _topic(session: AsyncSession, collection_id: uuid.UUID, topic_id: int) -> Topic:
    topic = None
    if 1 <= topic_id <= INT:
        topic = await session.scalar(
            select(Topic).where(Topic.id == topic_id, Topic.collection_id == collection_id)
        )
    if topic is None:
        raise not_found("Тема не найдена")
    return topic


@router.patch("/topics/{topic_id}", tags=["Теги и темы"])
async def change_topic(
    topic_id: int, body: GroupPatch, collection: CurrentCollection, session: Session
) -> dict[str, Any]:
    topic = await _topic(session, collection.id, topic_id)
    if body.name is not None:
        topic.name, topic.name_source = body.name, "user"
    if body.tag_ids is not None:
        tags = await check_tags(session, collection.id, body.tag_ids)
        await session.execute(delete(TopicTag).where(TopicTag.topic_id == topic.id))
        session.add_all(
            TopicTag(topic_id=topic.id, tag_id=t, collection_id=collection.id) for t in tags
        )
    await session.commit()
    return (await topic_items(session, [topic]))[0]


@router.delete("/topics/{topic_id}/clips/{clip_id}", status_code=204, tags=["Подборки"])
async def exclude_clip(
    topic_id: int, clip_id: int, collection: CurrentCollection, session: Session
) -> None:
    clip = await own_clip(session, collection.id, clip_id, lock=True)
    topic = await _topic(session, collection.id, topic_id)
    if clip.topic_id != topic.id:
        if await session.get(TopicExclusion, (topic.id, clip.id)) is None:
            raise not_found("Ролика нет в этой теме")
        return
    await session.execute(
        insert(TopicExclusion)
        .values(topic_id=topic.id, clip_id=clip.id, collection_id=collection.id)
        .on_conflict_do_nothing()
    )
    clip.topic_id = None
    await session.commit()


# --- ручные подборки ---


@router.get("/playlists", tags=["Подборки"])
async def list_playlists(
    collection: CurrentCollection, session: Session, query: Filters
) -> dict[str, Any]:
    page = await _page(session, collection.id, query, ["manual"])
    return {key: page[key] for key in ("items", "next_cursor")}


async def _playlist(
    session: AsyncSession, collection_id: uuid.UUID, playlist_id: uuid.UUID
) -> Playlist:
    playlist = await session.scalar(
        select(Playlist).where(Playlist.id == playlist_id, Playlist.collection_id == collection_id)
    )
    if playlist is None:
        raise not_found("Подборка не найдена")
    return playlist


async def _set_tags(session: AsyncSession, playlist: Playlist, tag_ids: Sequence[int]) -> None:
    tags = await check_tags(session, playlist.collection_id, tag_ids)
    await session.execute(delete(PlaylistTag).where(PlaylistTag.playlist_id == playlist.id))
    session.add_all(
        PlaylistTag(playlist_id=playlist.id, tag_id=t, collection_id=playlist.collection_id)
        for t in tags
    )


@router.post("/playlists", status_code=201, tags=["Подборки"])
async def create_playlist(
    body: NewPlaylist, collection: CurrentCollection, session: Session
) -> dict[str, Any]:
    playlist = Playlist(collection_id=collection.id, name=body.name)
    session.add(playlist)
    await session.flush()
    await _set_tags(session, playlist, body.tag_ids)
    await session.commit()
    return (await playlist_items(session, [playlist]))[0]


@router.get("/playlists/{playlist_id}", tags=["Подборки"])
async def read_playlist(
    playlist_id: uuid.UUID, collection: CurrentCollection, session: Session
) -> dict[str, Any]:
    playlist = await _playlist(session, collection.id, playlist_id)
    return (await playlist_items(session, [playlist]))[0]


async def _touch(session: AsyncSession, playlist: Playlist) -> None:
    await session.execute(
        update(Playlist).where(Playlist.id == playlist.id).values(updated_at=func.now())
    )
    await session.commit()


@router.patch("/playlists/{playlist_id}", tags=["Подборки"])
async def change_playlist(
    playlist_id: uuid.UUID, body: GroupPatch, collection: CurrentCollection, session: Session
) -> dict[str, Any]:
    playlist = await _playlist(session, collection.id, playlist_id)
    if body.name is not None:
        playlist.name = body.name
        await session.flush()
    if body.tag_ids is not None:
        await _set_tags(session, playlist, body.tag_ids)
    await _touch(session, playlist)
    await session.refresh(playlist)
    return (await playlist_items(session, [playlist]))[0]


@router.delete("/playlists/{playlist_id}", status_code=204, tags=["Подборки"])
async def delete_playlist(
    playlist_id: uuid.UUID, collection: CurrentCollection, session: Session
) -> None:
    playlist = await _playlist(session, collection.id, playlist_id)
    await session.execute(delete(Playlist).where(Playlist.id == playlist.id))
    await session.commit()


@router.put("/playlists/{playlist_id}/clips/{clip_id}", status_code=204, tags=["Подборки"])
async def add_to_playlist(
    playlist_id: uuid.UUID, clip_id: int, collection: CurrentCollection, session: Session
) -> None:
    playlist = await _playlist(session, collection.id, playlist_id)
    clip = await own_clip(session, collection.id, clip_id)
    await session.execute(
        insert(PlaylistClip)
        .values(playlist_id=playlist.id, clip_id=clip.id, collection_id=collection.id)
        .on_conflict_do_nothing()
    )
    await _touch(session, playlist)


@router.delete("/playlists/{playlist_id}/clips/{clip_id}", status_code=204, tags=["Подборки"])
async def remove_from_playlist(
    playlist_id: uuid.UUID, clip_id: int, collection: CurrentCollection, session: Session
) -> None:
    playlist = await _playlist(session, collection.id, playlist_id)
    clip = await own_clip(session, collection.id, clip_id)
    await session.execute(
        delete(PlaylistClip).where(
            PlaylistClip.playlist_id == playlist.id, PlaylistClip.clip_id == clip.id
        )
    )
    await _touch(session, playlist)


# --- теги ---


@router.get("/tags", tags=["Теги и темы"])
async def list_tags(
    collection: CurrentCollection,
    session: Session,
    q: Annotated[str | None, Query(max_length=24)] = None,
) -> list[dict[str, Any]]:
    number = func.count(ClipTag.clip_id)
    query = (
        select(Tag.id, Tag.name, number)
        .outerjoin(ClipTag, ClipTag.tag_id == Tag.id)
        .where(Tag.collection_id == collection.id)
        .group_by(Tag.id)
        .order_by(number.desc(), Tag.name)
    )
    if q and q.strip():
        query = query.where(Tag.name.icontains(q.strip(), autoescape=True))
    rows = await session.execute(query)
    return [{"id": i, "name": name, "clips": clips} for i, name, clips in rows]
