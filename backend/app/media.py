"""Скачивание ролика yt-dlp: метаданные, превью и временный видеофайл."""

import json
import os
import re
import secrets
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

# Дорожка «audio» у TikTok — это трек звука (часто чужая песня), а не звук ролика.
# VK: готовые файлы url480/url720 — потоки HLS идут мелкими частями и не успевают за таймаут.
FORMAT = (
    "best[format_id^=url][height<=720]/"
    "best[format_id!=audio][acodec!=none][vcodec!=none][height<=1280]"
    "/best[format_id!=audio][acodec!=none][vcodec!=none]"
    "/bestvideo[height<=720]+bestaudio[format_id!=audio]/best"
)
_REASONS = (
    ("private", ("private", "log in", "login", "comfortable for some", "доступ")),
    ("region_blocked", ("ip address is blocked", "not available in your country", "geo")),
    ("removed", ("not available", "removed", "deleted", "10204", "10231", "404", "удал")),
)


class DownloadError(RuntimeError):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        lowered = message.lower()
        self.reason = next(
            (name for name, words in _REASONS if any(w in lowered for w in words)),
            "network_error",
        )


def _run(arguments: list[str], timeout: int) -> str:
    command = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-progress", "--quiet"]
    # Доверять сертификатам ОС: за TLS-инспекцией встроенный список certifi не подходит.
    command += ["--compat-options", "no-certifi", "--retries", "3", "--socket-timeout", "30"]
    if proxy := os.environ.get("MEMSEARCH_PROXY"):
        command += ["--proxy", proxy]
    if cookies := os.environ.get("MEMSEARCH_COOKIES"):
        command += ["--cookies", cookies]
    try:
        done = subprocess.run(
            [*command, *arguments],
            capture_output=True,
            timeout=timeout,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        raise DownloadError("Платформа не ответила вовремя") from exc
    if done.returncode:
        lines = (done.stderr or "нет ответа").strip().splitlines()
        raise DownloadError(re.sub(r"^ERROR:\s*", "", lines[-1])[:300])
    return done.stdout


def short_title(text: str | None) -> str | None:
    """Название карточки: первое предложение подписи без хештегов, до 80 символов."""
    parts = re.split(r"\n|#\S+|(?<=[.!?…])\s+", text or "")
    lines = [re.sub(r"\s+", " ", part).strip(" -—|•,;:") for part in parts]
    line = next((x for x in lines if re.search(r"\w{2}", x)), "")
    if len(line) > 80:
        line = line[:80].rsplit(" ", 1)[0].rstrip(" ,.;:—-") + "…"
    return re.sub(r"(?<!\.)\.$", "", line) or None


def card_title(title: str | None, caption: str | None, summary: str | None) -> str | None:
    """VK вместо названия отдаёт «Clip by @автор» — тогда берём подпись, а без неё описание."""
    for text in (caption, summary, title):
        if text and not re.match(r"\s*clip by @?\S+\s*$", text, re.IGNORECASE):
            if found := short_title(text):
                return found
    return title


def fetch_metadata(url: str, platform: str) -> dict:
    info = json.loads(_run(["--dump-single-json", "--skip-download", "--", url], 90))
    text = (info.get("description") or "").strip()
    raw_title = (info.get("title") or "").strip()
    author = info.get("uploader") or info.get("channel")
    if platform == "tiktok" and author:
        author = f"@{author.lstrip('@')}"
    stamp = info.get("timestamp")
    return {
        "author": author,
        "title": short_title(raw_title if platform == "vk" else text or raw_title),
        "caption": text or raw_title or None,
        "duration": float(info["duration"]) if info.get("duration") else None,
        "published_at": datetime.fromtimestamp(stamp, UTC) if stamp else None,
        "thumbnail_url": info.get("thumbnail"),
    }


def save_thumbnail(data: bytes, storage: str | Path) -> str:
    """Уменьшенное превью со случайным именем; возвращает ключ ``clips.thumbnail_key``."""
    import io

    from PIL import Image

    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGB")
    image.thumbnail((480, 860))
    key = f"{secrets.token_urlsafe(18)}.jpg"
    Path(storage).mkdir(parents=True, exist_ok=True)
    image.save(Path(storage) / key, "JPEG", quality=82)
    return key


def download_thumbnail(url: str | None, storage: str | Path) -> str | None:
    if not url:
        return None
    try:
        answer = httpx.get(
            url, timeout=20, follow_redirects=True, proxy=os.environ.get("MEMSEARCH_PROXY")
        )
        answer.raise_for_status()
        return save_thumbnail(answer.content, storage)
    except (httpx.HTTPError, OSError, ValueError):
        return None  # без превью ролик всё равно находится


def download_video(url: str, directory: str | Path) -> Path:
    _run(["-f", FORMAT, "-o", str(Path(directory) / "video.%(ext)s"), "--", url], 300)
    files = [p for p in Path(directory).glob("video.*") if p.suffix not in (".part", ".ytdl")]
    if not files:
        raise DownloadError("Файл ролика не получен")
    return files[0]


def has_audio(path: Path) -> bool:
    done = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-i", str(path)],
        capture_output=True,
        check=False,
        text=True,
        errors="replace",
    )
    return "Audio:" in done.stderr
