"""Общие зависимости маршрутов: сессия БД, текущий пользователь и его коллекция."""

import hashlib
import hmac
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.errors import unauthorized
from app.models import AuthSession, Collection, User

Session = Annotated[AsyncSession, Depends(get_session)]
_bearer = HTTPBearer(auto_error=False)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def current_auth(
    session: Session, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> AuthSession:
    if credentials is None:
        raise unauthorized()
    found = await session.scalar(
        select(AuthSession).where(
            AuthSession.access_hash == token_hash(credentials.credentials),
            AuthSession.revoked_at.is_(None),
            AuthSession.access_expires_at > datetime.now(UTC),
        )
    )
    if found is None:
        raise unauthorized()
    return found


CurrentAuth = Annotated[AuthSession, Depends(current_auth)]


async def current_user(session: Session, auth: CurrentAuth) -> User:
    user = await session.get(User, auth.user_id)
    if user is None:
        raise unauthorized()
    return user


async def current_collection(session: Session, auth: CurrentAuth) -> Collection:
    found = await session.scalar(select(Collection).where(Collection.user_id == auth.user_id))
    if found is None:
        raise unauthorized()
    return found


def _check(expected: str, given: str | None) -> None:
    if not expected or given is None or not hmac.compare_digest(expected.encode(), given.encode()):
        raise unauthorized("Неверный служебный ключ")


async def require_bot(x_bot_token: Annotated[str | None, Header()] = None) -> None:
    _check(get_settings().bot_token, x_bot_token)


async def require_admin(x_admin_token: Annotated[str | None, Header()] = None) -> None:
    _check(get_settings().admin_token, x_admin_token)


CurrentUser = Annotated[User, Depends(current_user)]
CurrentCollection = Annotated[Collection, Depends(current_collection)]
