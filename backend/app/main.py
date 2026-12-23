from typing import Annotated

import email_validator
from fastapi import APIRouter, Depends, FastAPI, Response, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import install_error_handlers
from app.routers import accounts, admin, clips, groups, imports, search, telegram

# Зарезервированный домен .test нужен демо-аккаунту и тестам, наружу письма на него не уходят.
if "test" in email_validator.SPECIAL_USE_DOMAIN_NAMES:
    email_validator.SPECIAL_USE_DOMAIN_NAMES.remove("test")

app = FastAPI(title="MemSearch API", version="0.2.0")
install_error_handlers(app)
api = APIRouter(prefix="/api/v1")


@api.get("/health", tags=["Сервис"])
async def health(
    session: Annotated[AsyncSession, Depends(get_session)], response: Response
) -> dict[str, str]:
    """Проверка работоспособности: сервис отвечает и база данных доступна."""
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "error", "database": "unavailable"}
    return {"status": "ok", "database": "ok"}


for module in (accounts, telegram, clips, search, groups, imports, admin):
    api.include_router(module.router)
app.include_router(api)
