"""Разбор ссылок TikTok и VK: платформа, внешний ID и единый вид ссылки."""

import re
import ssl
from dataclasses import dataclass
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

from app.errors import ApiError

VK_HOSTS = {"vk.com", "vk.ru", "vkvideo.ru"}
SHORT_HOSTS = {"vm.tiktok.com", "vt.tiktok.com"}
_VK_ID = re.compile(r"(?:^|/)(clip|video)(-?\d+_\d+)")
_TIKTOK = re.compile(r"/@([^/]+)/video/(\d+)")
_TIKTOK_SHORT = re.compile(r"/t/[\w-]+/?")
_FIND_URL = re.compile(r"https?://\S+")


@dataclass(frozen=True)
class Link:
    platform: str
    external_id: str
    url: str


def _unsupported() -> ApiError:
    return ApiError(422, "unsupported_url", "Поддерживаются ссылки на ролики TikTok и VK")


def _split(raw: str):
    text = raw.strip()
    found = _FIND_URL.search(text)  # «Поделиться» присылает текст вместе со ссылкой
    if found:
        text = found.group()
    elif "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError as exc:
        raise _unsupported() from exc
    if parts.scheme not in ("http", "https") or port or parts.username or parts.password:
        raise _unsupported()
    return parts, host


def _is_tiktok(host: str) -> bool:
    return host == "tiktok.com" or host.endswith(".tiktok.com")


def is_short(raw: str) -> bool:
    parts, host = _split(raw)
    return host in SHORT_HOSTS or (_is_tiktok(host) and bool(_TIKTOK_SHORT.fullmatch(parts.path)))


def parse_url(raw: str) -> Link:
    """Полная ссылка на ролик; короткие ссылки сначала раскрывает ``resolve_url``."""
    parts, host = _split(raw)
    if _is_tiktok(host):
        found = _TIKTOK.fullmatch(parts.path.rstrip("/"))
        if found:
            url = f"https://www.tiktok.com/@{found.group(1)}/video/{found.group(2)}"
            return Link("tiktok", found.group(2), url)
    elif host.removeprefix("www.").removeprefix("m.") in VK_HOSTS:
        candidates = [parts.path.rstrip("/"), *parse_qs(parts.query).get("z", [])]
        for candidate in candidates:
            found = _VK_ID.search(candidate)
            if found:
                kind, external_id = found.groups()
                return Link("vk", external_id, f"https://vk.com/{kind}{external_id}")
    raise _unsupported()


async def resolve_url(raw: str) -> Link:
    """Как ``parse_url``, но раскрывает короткие ссылки, не выходя за домены TikTok."""
    if not is_short(raw):
        return parse_url(raw)
    parts, host = _split(raw)
    url = f"https://{host}{parts.path}"
    failed = ApiError(422, "unresolved_url", "Не удалось раскрыть короткую ссылку")
    try:
        async with httpx.AsyncClient(timeout=8, verify=ssl.create_default_context()) as client:
            for _ in range(5):
                async with client.stream("GET", url) as response:
                    location = response.headers.get("location")
                if not location:
                    break
                url = urljoin(url, location)
                target, host = _split(url)
                if target.scheme != "https" or not _is_tiktok(host):
                    break
                if not is_short(url):
                    return parse_url(url)
    except httpx.HTTPError as exc:
        raise failed from exc
    raise failed
