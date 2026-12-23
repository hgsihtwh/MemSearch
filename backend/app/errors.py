"""Единый формат ошибок API: {"code", "message"}."""

from asyncpg.exceptions import DataError
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers


def not_found(message: str = "Не найдено в вашей коллекции") -> ApiError:
    return ApiError(404, "not_found", message)


def unauthorized(message: str = "Войдите в аккаунт") -> ApiError:
    return ApiError(401, "unauthorized", message, {"WWW-Authenticate": "Bearer"})


def install_error_handlers(app: FastAPI) -> None:
    async def api_error(_request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, ApiError)
        body = {"code": exc.code, "message": exc.message}
        return JSONResponse(body, status_code=exc.status, headers=exc.headers)

    async def validation_error(_request: Request, _exc: Exception) -> JSONResponse:
        body = {"code": "validation_error", "message": "Проверьте данные запроса"}
        return JSONResponse(body, status_code=422)

    async def database_error(request: Request, exc: Exception) -> JSONResponse:
        # Число вне диапазона столбца или символ NUL — ошибка запроса, а не сервера.
        cause: BaseException | None = exc
        while cause is not None:
            if isinstance(cause, DataError):
                return await validation_error(request, exc)
            cause = cause.__cause__
        raise exc

    app.add_exception_handler(ApiError, api_error)
    app.add_exception_handler(DBAPIError, database_error)
    app.add_exception_handler(RequestValidationError, validation_error)
