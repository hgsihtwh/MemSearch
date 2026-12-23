"""Вход через Telegram, привязка бота и приём ссылок от него."""

import uuid
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.deps import CurrentCollection, Session, require_bot, token_hash
from app.errors import ApiError, not_found, unauthorized
from app.models import Collection, TelegramLink, TelegramLogin, User, UserIdentity
from app.ratelimit import client_ip, limit
from app.routers.accounts import Name, issue_session
from app.routers.clips import add_links, dispatch

router = APIRouter()
LIFETIME = timedelta(minutes=10)
TelegramId = Annotated[int, Field(ge=1, le=2**63 - 1)]
BotOnly = Depends(require_bot)


class ConfirmBody(BaseModel):
    telegram_user_id: TelegramId
    username: str | None
    display_name: Name


class LinkBody(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    telegram_user_id: TelegramId
    username: str | None


class BotClipsBody(BaseModel):
    telegram_user_id: TelegramId
    urls: list[str] = Field(min_length=1, max_length=10)


def _bot_url(start: str) -> str:
    username = get_settings().telegram_bot_username.lstrip("@")
    if not username:
        raise ApiError(503, "telegram_unavailable", "Telegram-бот не настроен")
    return f"https://t.me/{username}?start={start}"


async def _lock_identity(session: AsyncSession, telegram_user_id: int) -> UserIdentity | None:
    """Идентичность под блокировкой: два события одного человека не создадут два аккаунта."""
    await session.execute(select(func.pg_advisory_xact_lock(telegram_user_id)))
    return await session.scalar(
        select(UserIdentity).where(
            UserIdentity.provider == "telegram", UserIdentity.provider_user_id == telegram_user_id
        )
    )


@router.post("/auth/telegram", status_code=201, tags=["Аккаунт"])
async def start_login(request: Request, response: Response, session: Session) -> dict[str, Any]:
    await limit("telegram-login", client_ip(request), 20, 600)
    poll_token = token_urlsafe(32)
    login = TelegramLogin(
        id=uuid.uuid4(),
        poll_token_hash=token_hash(poll_token),
        expires_at=datetime.now(UTC) + LIFETIME,
    )
    url = _bot_url(f"login_{login.id.hex}")
    session.add(login)
    await session.commit()
    response.headers["Cache-Control"] = "no-store"
    return {
        "id": login.id,
        "url": url,
        "poll_token": poll_token,
        "expires_at": login.expires_at,
        "poll_after": 2,
    }


@router.get("/auth/telegram/{challenge_id}", tags=["Аккаунт"])
async def poll_login(
    challenge_id: uuid.UUID,
    response: Response,
    session: Session,
    x_telegram_login_token: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    login = await session.get(TelegramLogin, challenge_id, with_for_update=True)
    if login is None:
        raise not_found("Попытка входа не найдена")
    if x_telegram_login_token is None or login.poll_token_hash != token_hash(
        x_telegram_login_token
    ):
        raise unauthorized("Неверный токен попытки входа")
    if login.status in ("pending", "approved") and login.expires_at <= datetime.now(UTC):
        login.status = "expired"
        await session.commit()
    if login.status != "approved":
        return {"status": login.status}
    user = await session.get(User, login.user_id)
    if user is None:
        raise unauthorized()
    login.status = "consumed"
    issued = issue_session(session, user)
    await session.commit()
    return {"status": "approved", "session": issued}


@router.post(
    "/auth/telegram/{challenge_id}/confirm",
    status_code=204,
    dependencies=[BotOnly],
    tags=["Аккаунт"],
)
async def confirm_login(challenge_id: uuid.UUID, body: ConfirmBody, session: Session) -> None:
    login = await session.get(TelegramLogin, challenge_id, with_for_update=True)
    if login is None or login.status != "pending" or login.expires_at <= datetime.now(UTC):
        raise ApiError(400, "invalid_token", "Попытка входа истекла. Начните вход заново")
    identity = await _lock_identity(session, body.telegram_user_id)
    if identity is None:
        user = User(display_name=body.display_name)
        session.add(user)
        await session.flush()
        identity = UserIdentity(user_id=user.id, provider_user_id=body.telegram_user_id)
        session.add_all([identity, Collection(user_id=user.id)])
    identity.username = body.username
    login.user_id, login.status = identity.user_id, "approved"
    await session.commit()


@router.post("/telegram/link-code", status_code=201, tags=["Перенос и бот"])
async def link_code(collection: CurrentCollection, session: Session) -> dict[str, Any]:
    await limit("telegram-link", str(collection.id), 10, 600)
    code = token_urlsafe(24)
    url = _bot_url(f"link_{code}")
    await session.execute(
        delete(TelegramLink).where(
            TelegramLink.collection_id == collection.id, TelegramLink.telegram_user_id.is_(None)
        )
    )
    expires = datetime.now(UTC) + LIFETIME
    session.add(
        TelegramLink(
            collection_id=collection.id, code_hash=token_hash(code), code_expires_at=expires
        )
    )
    await session.commit()
    return {"code": code, "url": url, "expires_at": expires}


@router.post("/telegram/link", dependencies=[BotOnly], tags=["Перенос и бот"])
async def confirm_link(body: LinkBody, session: Session) -> dict[str, Any]:
    await limit("telegram-confirm", str(body.telegram_user_id), 10, 600)
    link = await session.scalar(
        select(TelegramLink)
        .where(
            TelegramLink.code_hash == token_hash(body.code),
            TelegramLink.telegram_user_id.is_(None),
            TelegramLink.code_expires_at > datetime.now(UTC),
        )
        .with_for_update()
    )
    collection = await session.get(Collection, link.collection_id) if link else None
    if link is None or collection is None or collection.user_id is None:
        raise not_found("Код не найден или истёк")
    conflict = ApiError(409, "telegram_in_use", "Этот Telegram уже связан с другим аккаунтом")
    identity = await _lock_identity(session, body.telegram_user_id)
    if identity is None:
        mine = await session.scalar(
            select(UserIdentity.id).where(UserIdentity.user_id == collection.user_id)
        )
        if mine is not None:
            raise ApiError(409, "telegram_in_use", "К аккаунту уже привязан другой Telegram")
        identity = UserIdentity(user_id=collection.user_id, provider_user_id=body.telegram_user_id)
        session.add(identity)
    elif identity.user_id != collection.user_id:
        raise conflict
    foreign = await session.scalar(
        select(TelegramLink.id).where(
            TelegramLink.telegram_user_id == body.telegram_user_id,
            TelegramLink.collection_id != collection.id,
        )
    )
    if foreign is not None:
        raise conflict
    await session.execute(
        delete(TelegramLink).where(
            TelegramLink.collection_id == collection.id, TelegramLink.id != link.id
        )
    )
    identity.username = link.username = body.username
    link.telegram_user_id, link.linked_at = body.telegram_user_id, datetime.now(UTC)
    link.code_hash = link.code_expires_at = None
    await session.commit()
    return {"connected": True, "username": link.username, "linked_at": link.linked_at}


@router.delete("/telegram/link", status_code=204, tags=["Перенос и бот"])
async def unlink(collection: CurrentCollection, session: Session) -> None:
    await session.execute(delete(TelegramLink).where(TelegramLink.collection_id == collection.id))
    await session.commit()


@router.post("/bot/clips", status_code=202, dependencies=[BotOnly], tags=["Перенос и бот"])
async def bot_clips(body: BotClipsBody, session: Session) -> dict[str, Any]:
    collection_id = await session.scalar(
        select(TelegramLink.collection_id).where(
            TelegramLink.telegram_user_id == body.telegram_user_id
        )
    )
    if collection_id is None:
        raise not_found("Telegram не подключён к коллекции")
    items, added = await add_links(session, collection_id, body.urls, "fast")
    await session.commit()
    await dispatch(session, added, "fast")
    return {"items": items}
