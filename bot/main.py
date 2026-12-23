"""Telegram-бот MemSearch: вход на сайт, подключение к коллекции и приём ссылок.

    python -m bot.main

Окружение: TELEGRAM_BOT_TOKEN (токен от BotFather), BOT_TOKEN (общий секрет с сервером),
API_URL (по умолчанию http://localhost:8000/api/v1), TELEGRAM_PROXY (необязательно).
"""

import asyncio
import logging
import os
import re
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ChatType
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.api import BotApi, BotApiError

logger = logging.getLogger(__name__)

HELP = (
    "Пришлите ссылку на ролик TikTok или VK, и он появится в вашей коллекции MemSearch. "
    "Можно несколько ссылок в одном сообщении.\n\n"
    "Чтобы подключить бота, откройте в MemSearch «Профиль» → «Telegram-бот» → «Подключить»."
)
NOT_LINKED = (
    "Бот ещё не подключён к коллекции. Откройте в MemSearch «Профиль» → «Telegram-бот» → "
    "«Подключить» и перейдите по ссылке."
)
BATCH = 10  # ограничение POST /bot/clips
MAX_LINKS = 50
_URL = re.compile(
    r"https?://[^\s<>\"]+"
    r"|(?<![\w.@/-])(?:[\w-]+\.)*(?:tiktok\.com|vk\.com|vk\.ru|vkvideo\.ru)/[^\s<>\"]+",
    re.IGNORECASE,
)


def extract_urls(text: str, hidden: Sequence[str] = ()) -> list[str]:
    """Ссылки из текста и скрытые под словами, без повторов и знаков препинания в конце."""
    found = [url.rstrip(".,;:!?)]}»”'") for url in [*_URL.findall(text), *hidden]]
    full = (u if u.lower().startswith(("http://", "https://")) else f"https://{u}" for u in found)
    return list(dict.fromkeys(full))


def parse_start(argument: str | None) -> tuple[str, str] | None:
    """Параметр /start: ``login_<uuid>`` или ``link_<код>``."""
    kind, _, value = (argument or "").partition("_")
    if kind == "login":
        try:
            return kind, UUID(value).hex
        except ValueError:
            return None
    return (kind, value) if kind == "link" and value else None


def summary(items: Sequence[dict[str, Any]]) -> str:
    """Ответ по результатам добавления."""
    added = sum(item["result"] == "added" for item in items)
    known = sum(item["result"] == "duplicate" for item in items)
    lines = []
    if added == 1:
        lines.append("Добавлено. Ролик появится в поиске после обработки.")
    elif added:
        lines.append(f"Добавлено роликов: {added}. Они появятся в поиске после обработки.")
    if known:
        single = len(items) == 1
        lines.append("Этот ролик уже в коллекции." if single else f"Уже в коллекции: {known}.")
    for item in items:
        if item["result"] == "error":
            lines.append(f"Не добавлено: {item['url'][:200]}\n{item['error']['message']}.")
    return "\n".join(lines)


def explain(error: BotApiError) -> str:
    """Понятный текст для сбоев, общих для всех действий."""
    if error.status == 429:
        return "Слишком много попыток. Подождите несколько минут и повторите."
    if error.status in (0, 401) or error.status >= 500:
        # 401 здесь — неверный BOT_TOKEN: пользователь исправить это не может.
        logger.error("API error: status=%s code=%s", error.status, error.code)
        return "MemSearch сейчас недоступен. Попробуйте позже."
    return f"{error.message}."


async def start(message: Message, command: CommandObject, api: BotApi) -> None:
    user = message.from_user
    parsed = parse_start(command.args)
    if user is None or parsed is None:
        await message.answer(HELP)
        return
    kind, value = parsed
    if kind == "login":
        # Отдельное подтверждение: чужую ссылку входа могли прислать обманом.
        button = InlineKeyboardButton(text="Войти", callback_data=f"login:{value}")
        await message.answer(
            "Войти в MemSearch на сайте? Нажимайте, только если вы сами начали вход. "
            "Если ссылку вам прислали, не нажимайте: другой человек получит доступ к коллекции.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[button]]),
        )
        return
    try:
        await api.link(value, user.id, user.username)
    except BotApiError as exc:
        text = explain(exc)
        if exc.status == 404:
            text = "Ссылка уже не действует. Получите новую в профиле MemSearch."
    else:
        text = "Подключено. Присылайте ссылки на ролики TikTok и VK."
    await message.answer(text)


async def confirm(callback: CallbackQuery, api: BotApi) -> None:
    user = callback.from_user
    try:
        challenge = UUID((callback.data or "").removeprefix("login:"))
        name = user.full_name.strip()[:60].strip() or "Пользователь"
        await api.confirm_login(challenge, user.id, user.username, name)
    except (BotApiError, ValueError) as exc:
        text = explain(exc) if isinstance(exc, BotApiError) else "Начните вход заново."
    else:
        text = "Вход подтверждён. Вернитесь на страницу MemSearch."
    await callback.answer()
    if isinstance(callback.message, Message):
        await callback.message.edit_text(text)


async def add_links(message: Message, api: BotApi) -> None:
    text = message.text or message.caption or ""
    entities = message.entities or message.caption_entities or []
    urls = extract_urls(text, [entity.url for entity in entities if entity.url])
    if message.from_user is None or not urls:
        await message.answer(HELP)
        return
    items: list[dict[str, Any]] = []
    problem = ""
    try:
        for index in range(0, min(len(urls), MAX_LINKS), BATCH):
            batch = urls[index : min(index + BATCH, MAX_LINKS)]
            items += await api.add_clips(message.from_user.id, batch)
    except BotApiError as exc:
        problem = NOT_LINKED if exc.status == 404 else explain(exc)
    if not problem and len(urls) > MAX_LINKS:
        problem = f"За один раз можно добавить {MAX_LINKS} ссылок. Остальные пришлите отдельно."
    # Ограничение Telegram — 4096 знаков; сообщение о сбое важнее хвоста списка.
    await message.answer("\n".join(filter(None, [problem, summary(items)]))[:4000])


def create_router() -> Router:
    router = Router()
    # Бот работает только в личных сообщениях: в группе ссылки присылают разные люди.
    router.message.filter(F.chat.type == ChatType.PRIVATE)
    router.message.register(start, CommandStart())
    router.message.register(add_links)
    router.callback_query.register(confirm, F.data.startswith("login:"))
    return router


async def run() -> None:
    telegram_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    api_token = os.environ.get("BOT_TOKEN")
    if not telegram_token or not api_token:
        raise SystemExit("Задайте переменные окружения TELEGRAM_BOT_TOKEN и BOT_TOKEN")
    api = BotApi(os.environ.get("API_URL") or "http://localhost:8000/api/v1", api_token)
    session = AiohttpSession(proxy=os.environ.get("TELEGRAM_PROXY") or None)
    dispatcher = Dispatcher(api=api)
    dispatcher.include_router(create_router())
    try:
        async with Bot(telegram_token, session=session) as bot:
            await dispatcher.start_polling(bot)
    finally:
        await api.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # в адресах есть коды входа
    asyncio.run(run())
