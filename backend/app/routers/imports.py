"""Перенос «Избранного» расширением браузера с продолжением с места остановки."""

import uuid
from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from app.deps import CurrentCollection, Session
from app.errors import not_found
from app.models import Collection, ImportSession
from app.routers.clips import INT, add_links, dispatch, invalid

router = APIRouter(tags=["Перенос и бот"])


class ImportBody(BaseModel):
    platform: Literal["tiktok", "vk"]
    scope: Literal["last200", "year", "all"]
    total: Annotated[int, Field(ge=0, le=INT)] | None = None


class BatchBody(BaseModel):
    urls: list[Annotated[str, Field(max_length=4096)]] = Field(max_length=100)
    cursor: Annotated[str, Field(max_length=10_000)] | None = None
    finished: bool = False

    @model_validator(mode="after")
    def not_empty(self) -> Self:
        if not self.urls and not self.finished:
            raise ValueError("пустая пачка допустима только при завершении")
        return self


def _view(item: ImportSession) -> dict[str, Any]:
    return {
        "id": item.id,
        "platform": item.platform,
        "scope": item.scope,
        "total": item.total,
        "sent": item.sent,
        "cursor": item.cursor,
        "status": "done" if item.finished else "active",
    }


@router.post("/imports")
async def start_import(
    body: ImportBody, collection: CurrentCollection, session: Session
) -> dict[str, Any]:
    # Блокировка коллекции: два одновременных запуска не создадут две сессии.
    await session.execute(
        select(Collection.id).where(Collection.id == collection.id).with_for_update()
    )
    item = await session.scalar(
        select(ImportSession)
        .where(
            ImportSession.collection_id == collection.id,
            ImportSession.platform == body.platform,
            ~ImportSession.finished,
        )
        .order_by(ImportSession.updated_at.desc())
        .limit(1)
    )
    if item is None:
        item = ImportSession(
            collection_id=collection.id, platform=body.platform, scope=body.scope, sent=0
        )
        session.add(item)
    if body.total is not None:
        item.total = body.total
    await session.commit()
    return _view(item)


@router.post("/imports/{import_id}/batches")
async def send_batch(
    import_id: uuid.UUID, body: BatchBody, collection: CurrentCollection, session: Session
) -> dict[str, Any]:
    item = await session.scalar(
        select(ImportSession)
        .where(ImportSession.id == import_id, ImportSession.collection_id == collection.id)
        .with_for_update()
    )
    if item is None:
        raise not_found("Перенос не найден")
    if item.finished:
        if body.urls:
            raise invalid("Перенос уже завершён")
        return {**_view(item), "added": 0, "skipped": 0}
    added: list[int] = []
    if body.urls:
        _, added = await add_links(session, collection.id, body.urls, "full")
        item.sent += len(body.urls)
    if body.cursor is not None:
        item.cursor = body.cursor
    item.finished = body.finished
    await session.commit()
    result = {**_view(item), "added": len(added), "skipped": len(body.urls) - len(added)}
    await dispatch(session, added, "full")
    return result
