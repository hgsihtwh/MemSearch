"""Аккаунт: регистрация, вход, сессии, пароль и профиль."""

import asyncio
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from secrets import token_urlsafe
from typing import Annotated, Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, BackgroundTasks, Request, Response
from pydantic import BaseModel, EmailStr, Field, SecretStr, StringConstraints
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import DEMO_EMAIL, get_settings
from app.deps import CurrentAuth, CurrentUser, Session, token_hash
from app.errors import ApiError, not_found, unauthorized
from app.mail import send_link
from app.models import AuthSession, Collection, OneTimeToken, User
from app.ratelimit import client_ip, limit

router = APIRouter(tags=["Аккаунт"])
hasher = PasswordHasher()
ACCESS = timedelta(minutes=15)
REFRESH = timedelta(days=30)
LINK_LIFETIME = timedelta(minutes=30)
RESEND = timedelta(seconds=45)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Email = Annotated[EmailStr, Field(max_length=254)]
NewPassword = Annotated[SecretStr, Field(min_length=8, max_length=128)]
Token = Annotated[SecretStr, Field(min_length=1, max_length=200)]


class Credentials(BaseModel):
    email: Email
    password: NewPassword


class LoginBody(BaseModel):
    email: Email
    password: Annotated[SecretStr, Field(min_length=1, max_length=128)]


class RefreshBody(BaseModel):
    refresh_token: Token


class EmailBody(BaseModel):
    email: Email


class ResetBody(BaseModel):
    token: Token
    password: NewPassword


class NameBody(BaseModel):
    display_name: Name


class PasswordBody(Credentials):
    token: Token


@lru_cache
def _dummy_hash() -> str:
    return hasher.hash(token_urlsafe(32))


def _verify(password_hash: str | None, password: str) -> bool:
    # Проверка выполняется и для неизвестной почты, чтобы время ответа её не выдавало.
    try:
        return hasher.verify(password_hash or _dummy_hash(), password) and bool(password_hash)
    except (VerificationError, InvalidHashError):
        return False


async def _hash(password: SecretStr) -> str:
    return await asyncio.to_thread(hasher.hash, password.get_secret_value())


def user_dict(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "display_name": user.display_name,
        "email": user.email,
        "created_at": user.created_at,
    }


def _tokens(auth: AuthSession, user: User) -> dict[str, Any]:
    """Новая пара токенов для сессии; прежние хеши перезаписываются."""
    access, refresh, now = token_urlsafe(32), token_urlsafe(32), datetime.now(UTC)
    auth.access_hash, auth.refresh_hash = token_hash(access), token_hash(refresh)
    auth.access_expires_at, auth.refresh_expires_at = now + ACCESS, now + REFRESH
    return {
        "user": user_dict(user),
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": int(ACCESS.total_seconds()),
        "refresh_token": refresh,
        "refresh_expires_in": int(REFRESH.total_seconds()),
    }


def issue_session(session: AsyncSession, user: User) -> dict[str, Any]:
    auth = AuthSession(user_id=user.id)
    session.add(auth)
    return _tokens(auth, user)


def _conflict() -> ApiError:
    return ApiError(409, "email_already_registered", "Аккаунт с такой почтой уже существует")


def _invalid_token() -> ApiError:
    return ApiError(400, "invalid_token", "Ссылка недействительна. Запросите новую")


async def _find(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(select(User).where(User.email == email))


@router.post("/auth/register", status_code=201)
async def register(
    body: Credentials, request: Request, response: Response, session: Session
) -> dict[str, Any]:
    await limit("register", client_ip(request), 20, 3600)
    email = body.email.lower()
    if await _find(session, email) is not None:
        raise _conflict()
    name = email.rsplit("@", 1)[0][:60]
    user = User(email=email, display_name=name, password_hash=await _hash(body.password))
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise _conflict() from exc
    session.add(Collection(user_id=user.id))
    result = issue_session(session, user)
    await session.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/auth/login")
async def login(
    body: LoginBody, request: Request, response: Response, session: Session
) -> dict[str, Any]:
    email = body.email.lower()
    await limit("login-ip", client_ip(request), 60, 900)
    await limit("login", f"{client_ip(request)}|{email}", 10, 900)
    wrong = unauthorized("Неверная почта или пароль")
    user = await _find(session, email)
    checked = user.password_hash if user else None
    if not await asyncio.to_thread(_verify, checked, body.password.get_secret_value()):
        raise wrong
    # Пароль могли сменить, пока он проверялся: блокируем строку и сверяем хеш.
    query = select(User).where(User.email == email).with_for_update()
    user = await session.scalar(query.execution_options(populate_existing=True))
    if user is None or user.password_hash != checked:
        raise wrong
    result = issue_session(session, user)
    await session.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/auth/demo")
async def demo_login(request: Request, response: Response, session: Session) -> dict[str, Any]:
    """Вход в общую демо-коллекцию без пароля; работает только при DEMO_MODE=true."""
    user = await _find(session, DEMO_EMAIL) if get_settings().demo_mode else None
    if user is None:
        raise not_found("Демо-коллекция выключена")
    await limit("demo", client_ip(request), 60, 900)
    result = issue_session(session, user)
    await session.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/auth/refresh")
async def refresh(body: RefreshBody, response: Response, session: Session) -> dict[str, Any]:
    auth = await session.scalar(
        select(AuthSession)
        .where(
            AuthSession.refresh_hash == token_hash(body.refresh_token.get_secret_value()),
            AuthSession.revoked_at.is_(None),
            AuthSession.refresh_expires_at > datetime.now(UTC),
        )
        .with_for_update()
    )
    user = await session.get(User, auth.user_id) if auth else None
    if auth is None or user is None:
        raise unauthorized("Сессия недействительна. Войдите в аккаунт")
    result = _tokens(auth, user)
    await session.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/auth/logout", status_code=204)
async def logout(auth: CurrentAuth, session: Session) -> None:
    auth.revoked_at = datetime.now(UTC)
    await session.commit()


async def _issue_link(
    session: AsyncSession, user: User, purpose: str, email: str, background: BackgroundTasks
) -> None:
    """Новая одноразовая ссылка вместо прежних, не чаще раза в 45 секунд."""
    now = datetime.now(UTC)
    await session.execute(select(User.id).where(User.id == user.id).with_for_update())
    mine = (OneTimeToken.user_id == user.id, OneTimeToken.purpose == purpose)
    recent = await session.scalar(
        select(OneTimeToken.id).where(*mine, OneTimeToken.expires_at > now + LINK_LIFETIME - RESEND)
    )
    if recent is not None:
        return
    await session.execute(
        update(OneTimeToken).where(*mine, OneTimeToken.used_at.is_(None)).values(used_at=now)
    )
    token = token_urlsafe(32)
    session.add(
        OneTimeToken(
            user_id=user.id,
            token_hash=token_hash(token),
            purpose=purpose,
            email=email,
            expires_at=now + LINK_LIFETIME,
        )
    )
    await session.commit()
    background.add_task(send_link, purpose, email, token)


async def _use_token(session: AsyncSession, token: SecretStr, purpose: str) -> OneTimeToken:
    found = await session.scalar(
        select(OneTimeToken)
        .where(
            OneTimeToken.token_hash == token_hash(token.get_secret_value()),
            OneTimeToken.purpose == purpose,
            OneTimeToken.used_at.is_(None),
            OneTimeToken.expires_at > datetime.now(UTC),
        )
        .with_for_update()
    )
    if found is None:
        raise _invalid_token()
    return found


def _receipt(message: str) -> dict[str, Any]:
    return {
        "message": message,
        "retry_after": int(RESEND.total_seconds()),
        "expires_in": int(LINK_LIFETIME.total_seconds()),
    }


@router.post("/auth/password/forgot", status_code=202)
async def forgot_password(
    body: EmailBody, request: Request, background: BackgroundTasks, session: Session
) -> dict[str, Any]:
    email = body.email.lower()
    await limit("forgot-ip", client_ip(request), 30, 3600)
    await limit("forgot", email, 1, int(RESEND.total_seconds()))
    user = await _find(session, email)
    if user is not None:
        await _issue_link(session, user, "password_reset", email, background)
    return _receipt("Если аккаунт с такой почтой существует, мы отправим ссылку")


@router.post("/auth/password/reset", status_code=204)
async def reset_password(body: ResetBody, request: Request, session: Session) -> None:
    await limit("reset", client_ip(request), 30, 3600)
    token = await _use_token(session, body.token, "password_reset")
    user = await session.get(User, token.user_id, with_for_update=True)
    if user is None or user.email != token.email:
        raise _invalid_token()
    now = datetime.now(UTC)
    user.password_hash, token.used_at = await _hash(body.password), now
    await session.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await session.commit()


@router.get("/me")
async def read_profile(user: CurrentUser, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return user_dict(user)


@router.patch("/me")
async def rename_profile(body: NameBody, user: CurrentUser, session: Session) -> dict[str, Any]:
    user.display_name = body.display_name
    await session.commit()
    return user_dict(user)


async def _check_new_email(session: AsyncSession, user: User, email: str) -> None:
    if user.password_hash is not None:
        raise ApiError(409, "password_already_set", "У аккаунта уже есть вход по почте")
    owner = await _find(session, email)
    if owner is not None and owner.id != user.id:
        raise _conflict()


@router.post("/me/email-code", status_code=202)
async def email_code(
    body: EmailBody, user: CurrentUser, background: BackgroundTasks, session: Session
) -> dict[str, Any]:
    email = body.email.lower()
    await _check_new_email(session, user, email)
    await limit("email-code", str(user.id), 1, int(RESEND.total_seconds()))
    await _issue_link(session, user, "email_setup", email, background)
    return _receipt("Мы отправили ссылку для подтверждения почты")


@router.post("/me/password")
async def add_password(body: PasswordBody, user: CurrentUser, session: Session) -> dict[str, Any]:
    email = body.email.lower()
    await _check_new_email(session, user, email)
    token = await _use_token(session, body.token, "email_setup")
    if token.user_id != user.id or token.email != email:
        raise _invalid_token()
    user.email, user.password_hash = email, await _hash(body.password)
    token.used_at = datetime.now(UTC)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise _conflict() from exc
    return user_dict(user)
