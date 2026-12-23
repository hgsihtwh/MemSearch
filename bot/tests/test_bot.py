"""Бот без сети: API подменён транспортом httpx, Telegram — сессией aiogram."""

import asyncio
import json
from collections.abc import AsyncGenerator, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import Update

from bot.api import BotApi, BotApiError
from bot.main import NOT_LINKED, create_router, extract_urls, parse_start, summary

Reply = Callable[[httpx.Request], httpx.Response]
USER = {"id": 42, "is_bot": False, "first_name": "Аня", "username": "anya"}


class FakeSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list[Any] = []

    async def make_request(self, bot: Bot, method: Any, timeout: int | None = None) -> Any:
        self.sent.append(method)
        return True

    async def close(self) -> None:
        pass

    async def stream_content(self, *args: Any, **kwargs: Any) -> AsyncGenerator[bytes]:
        yield b""


def message(text: str, chat: str = "private") -> dict[str, Any]:
    return {
        "message_id": 1,
        "date": int(datetime.now(UTC).timestamp()),
        "chat": {"id": 42, "type": chat},
        "from": USER,
        "text": text,
    }


def feed(update: dict[str, Any], reply: Reply) -> tuple[list[Any], list[Any]]:
    """Прогнать событие через настоящий маршрутизатор: (ответы бота, запросы к API)."""
    requests: list[Any] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Bot-Token"] == "secret"
        requests.append((request.url.path, json.loads(request.content)))
        return reply(request)

    async def run() -> list[Any]:
        session = FakeSession()
        api = BotApi("http://api/api/v1", "secret", httpx.MockTransport(handle))
        dispatcher = Dispatcher(api=api)
        dispatcher.include_router(create_router())
        event = Update.model_validate({"update_id": 1, **update})
        await dispatcher.feed_update(Bot("1:test", session=session), event)
        await api.close()
        return session.sent

    return asyncio.run(run()), requests


def error(status: int, code: str = "x", text: str = "Причина") -> Reply:
    return lambda _: httpx.Response(status, json={"code": code, "message": text})


def text_of(method: Any) -> str:
    assert isinstance(method, SendMessage | EditMessageText)
    return method.text or ""


def test_extract_urls() -> None:
    text = (
        "Смотри https://vt.tiktok.com/ZS1/, и vk.com/clip-1_2. "
        "(https://vt.tiktok.com/ZS1/) почта a@vk.com/x"
    )
    assert extract_urls(text, ["https://vk.ru/clip3_4"]) == [
        "https://vt.tiktok.com/ZS1/",
        "https://vk.com/clip-1_2",
        "https://vk.ru/clip3_4",
    ]
    assert extract_urls("просто текст") == []


def test_parse_start() -> None:
    challenge = uuid4()
    assert parse_start(f"login_{challenge}") == ("login", challenge.hex)
    assert parse_start(f"login_{challenge.hex}") == ("login", challenge.hex)
    assert parse_start("link_a_b-c") == ("link", "a_b-c")
    for bad in (None, "", "login_1", "link_", "other_1"):
        assert parse_start(bad) is None


def test_summary() -> None:
    bad = {"url": "https://ya.ru", "result": "error", "error": {"message": "Не подходит"}}
    items = [{"url": "a", "result": "added"}, {"url": "b", "result": "duplicate"}, bad]
    assert summary(items) == (
        "Добавлено. Ролик появится в поиске после обработки.\nУже в коллекции: 1.\n"
        "Не добавлено: https://ya.ru\nНе подходит."
    )


def test_login_needs_button_press() -> None:
    challenge = uuid4()
    sent, requests = feed({"message": message(f"/start login_{challenge.hex}")}, error(500))
    assert requests == []
    data = sent[0].reply_markup.inline_keyboard[0][0].callback_data
    callback = {
        "id": "1",
        "from": USER,
        "chat_instance": "1",
        "data": data,
        "message": message("Войти?"),
    }
    sent, requests = feed({"callback_query": callback}, lambda _: httpx.Response(204))
    path, body = requests[0]
    assert UUID(path.split("/")[-2]) == challenge
    assert body == {"telegram_user_id": 42, "username": "anya", "display_name": "Аня"}
    assert isinstance(sent[0], AnswerCallbackQuery)
    assert "Вход подтверждён" in text_of(sent[1])


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (lambda _: httpx.Response(200, json={"connected": True}), "Подключено"),
        (error(404), "уже не действует"),
        (error(409, text="Этот Telegram уже связан с другим аккаунтом"), "другим аккаунтом"),
        (error(429), "Слишком много"),
        (error(401), "недоступен"),
        (lambda _: httpx.Response(502, text="<html>"), "недоступен"),
    ],
)
def test_link(reply: Reply, expected: str) -> None:
    sent, requests = feed({"message": message("/start link_code_1")}, reply)
    assert requests == [
        ("/api/v1/telegram/link", {"code": "code_1", "telegram_user_id": 42, "username": "anya"})
    ]
    assert expected in text_of(sent[0])


def test_links_are_sent_in_batches() -> None:
    def reply(request: httpx.Request) -> httpx.Response:
        urls = json.loads(request.content)["urls"]
        items = [{"url": u, "result": "added", "clip_id": 1} for u in urls]
        return httpx.Response(202, json={"items": items})

    text = "\n".join(f"https://vk.com/clip1_{n}" for n in range(12))
    sent, requests = feed({"message": message(text)}, reply)
    assert [len(body["urls"]) for _, body in requests] == [10, 2]
    assert "Добавлено роликов: 12" in text_of(sent[0])


def test_not_linked_and_offline() -> None:
    link = message("https://vk.com/clip1_1")
    sent, _ = feed({"message": link}, error(404))
    assert text_of(sent[0]) == NOT_LINKED

    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("нет связи", request=request)

    sent, _ = feed({"message": link}, offline)
    assert "недоступен" in text_of(sent[0])


def test_groups_are_ignored() -> None:
    sent, requests = feed({"message": message("https://vk.com/clip1_1", "group")}, error(500))
    assert sent == [] and requests == []


def test_api_error_keeps_code() -> None:
    async def run() -> None:
        api = BotApi("http://api", "t", httpx.MockTransport(error(400, "invalid_token")))
        with pytest.raises(BotApiError) as caught:
            await api.confirm_login(uuid4(), 1, None, "Аня")
        assert (caught.value.status, caught.value.code) == (400, "invalid_token")
        await api.close()

    asyncio.run(run())
