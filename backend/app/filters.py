"""Фильтры роликов коллекции, общие для списка и поиска."""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import ApiError, not_found
from app.models import Clip, ClipTag, Playlist, PlaylistClip, Tag, Topic


async def check_tags(
    session: AsyncSession, collection_id: uuid.UUID, tag_ids: Sequence[int]
) -> list[int]:
    """Уникальные ID тегов; хотя бы один чужой — 404."""
    unique = sorted(set(tag_ids))
    if unique:
        found = await session.scalar(
            select(func.count())
            .select_from(Tag)
            .where(Tag.collection_id == collection_id, Tag.id.in_(unique))
        )
        if found != len(unique):
            raise not_found("Тег не найден")
    return unique


def check_period(start: datetime | None, end: datetime | None) -> None:
    if any(d is not None and d.tzinfo is None for d in (start, end)) or (
        start and end and start >= end
    ):
        raise ApiError(422, "validation_error", "Проверьте период")


async def clip_filters(
    session: AsyncSession,
    collection_id: uuid.UUID,
    *,
    topic_id: int | None = None,
    playlist_id: uuid.UUID | None = None,
    platforms: Sequence[str] | None = None,
    added_from: datetime | None = None,
    added_to: datetime | None = None,
    tag_ids: Sequence[int] | None = None,
    tag_mode: str = "any",
    status: str | None = None,
) -> list[ColumnElement[bool]]:
    check_period(added_from, added_to)
    where: list[ColumnElement[bool]] = [Clip.collection_id == collection_id]
    if topic_id is not None:
        owned = select(Topic.id).where(Topic.id == topic_id, Topic.collection_id == collection_id)
        if await session.scalar(owned) is None:
            raise not_found("Тема не найдена")
        where.append(Clip.topic_id == topic_id)
    if playlist_id is not None:
        owned_list = select(Playlist.id).where(
            Playlist.id == playlist_id, Playlist.collection_id == collection_id
        )
        if await session.scalar(owned_list) is None:
            raise not_found("Подборка не найдена")
        members = select(PlaylistClip.clip_id).where(PlaylistClip.playlist_id == playlist_id)
        where.append(Clip.id.in_(members))
    if platforms:
        where.append(Clip.platform.in_(platforms))
    if added_from is not None:
        where.append(Clip.added_at >= added_from)
    if added_to is not None:
        where.append(Clip.added_at < added_to)
    if status is not None:
        where.append(Clip.status == status)
    if tag_ids:
        unique = await check_tags(session, collection_id, tag_ids)
        tagged = select(ClipTag.clip_id).where(ClipTag.tag_id.in_(unique))
        if tag_mode == "all":
            tagged = tagged.group_by(ClipTag.clip_id).having(func.count() == len(unique))
        where.append(Clip.id.in_(tagged))
    return where
