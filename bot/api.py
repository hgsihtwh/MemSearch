"""Методы API MemSearch, доступные боту (заголовок X-Bot-Token)."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import httpx


class BotApiError(Exception):
    """Ошибка API; ``status`` 0 — сервер не ответил."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class BotApi:
    def __init__(
        self, url: str, token: str, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        # Короткие ссылки сервер раскрывает сам, поэтому ответ может идти дольше обычного.
        # trust_env=False: прокси нужен только для Telegram, а не для своего сервера.
        self._client = httpx.AsyncClient(
            base_url=url.rstrip("/") + "/",
            headers={"X-Bot-Token": token},
            timeout=60,
            transport=transport,
            trust_env=False,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def _post(self, path: str, body: dict[str, Any]) -> Any:
        try:
            response = await self._client.post(path, json=body)
        except httpx.HTTPError as exc:
            raise BotApiError(0, "unavailable", "Сервер не отвечает") from exc
        try:
            data = response.json() if response.content else None
        except ValueError:
            data = None
        if response.is_success:
            return data
        error = data if isinstance(data, dict) else {}
        raise BotApiError(
            response.status_code,
            str(error.get("code", "error")),
            str(error.get("message", "Ошибка сервера")),
        )

    async def confirm_login(
        self, challenge: UUID, user_id: int, username: str | None, name: str
    ) -> None:
        await self._post(
            f"auth/telegram/{challenge}/confirm",
            {"telegram_user_id": user_id, "username": username, "display_name": name},
        )

    async def link(self, code: str, user_id: int, username: str | None) -> None:
        await self._post(
            "telegram/link", {"code": code, "telegram_user_id": user_id, "username": username}
        )

    async def add_clips(self, user_id: int, urls: Sequence[str]) -> list[dict[str, Any]]:
        """Результат по каждой ссылке; за один запрос не больше 10."""
        data = await self._post("bot/clips", {"telegram_user_id": user_id, "urls": list(urls)})
        return data["items"]
