"""Фоновая обработка роликов: Celery, очереди fast (новые ролики) и full (массовый перенос).

    celery -A app.tasks worker -Q fast,full --pool solo   # Windows
    celery -A app.tasks worker -Q fast,full -c 1          # Linux

``process_fast`` получает метаданные, превью и индексирует подпись: ролик сразу находится.
``process_full`` распознаёт речь и кадры, создаёт описание, теги и тему (``ml.pipeline``).
Видео лежит во временном каталоге и удаляется сразу после обработки.
"""

import asyncio
import logging
import tempfile
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import asyncpg
from celery import Celery, Task

from app.config import get_settings
from app.media import (
    DownloadError,
    download_thumbnail,
    download_video,
    fetch_metadata,
    has_audio,
)

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
PERMANENT = {"removed", "private", "region_blocked"}

celery_app = Celery("memsearch", broker=get_settings().redis_url)
celery_app.conf.update(
    task_default_queue="fast",
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    # Повторная выдача не раньше, чем закончится самая долгая обработка.
    broker_transport_options={"visibility_timeout": 7200},
)


def enqueue_clip(clip_id: int, queue: str = "fast") -> None:
    """Поставить ролик в очередь; вызывать после commit строки ``clips``."""
    celery_app.send_task("memsearch.process_fast", (clip_id, queue), queue=queue)


async def _connect() -> asyncpg.Connection:
    s = get_settings()
    return await asyncpg.connect(
        host=s.postgres_host,
        port=s.postgres_port,
        user=s.postgres_user,
        password=s.postgres_password,
        database=s.postgres_db,
    )


async def _start_job(db: asyncpg.Connection, clip_id: int, stage: str, queue: str, n: int) -> None:
    updated = await db.execute(
        "UPDATE processing_jobs SET status = 'running', attempts = $3, error = NULL, "
        "started_at = now(), finished_at = NULL, queue = $4 WHERE clip_id = $1 AND stage = $2",
        clip_id,
        stage,
        n,
        queue,
    )
    if updated == "UPDATE 0":
        await db.execute(
            "INSERT INTO processing_jobs (clip_id, stage, queue, status, attempts, started_at) "
            "VALUES ($1, $2, $3, 'running', $4, now())",
            clip_id,
            stage,
            queue,
            n,
        )


async def _finish_job(db: asyncpg.Connection, clip_id: int, stage: str, error: str | None) -> None:
    await db.execute(
        "UPDATE processing_jobs SET status = $3, error = $4, finished_at = now() "
        "WHERE clip_id = $1 AND stage = $2",
        clip_id,
        stage,
        "failed" if error else "done",
        error,
    )


async def _set_status(
    db: asyncpg.Connection, clip_id: int, status: str, error: str | None = None
) -> None:
    await db.execute(
        "UPDATE clips SET status = $2, error = $3, updated_at = now() WHERE id = $1",
        clip_id,
        status,
        error,
    )


async def _mark_failed(clip_id: int, error: str) -> None:
    db = await _connect()
    try:
        await _set_status(db, clip_id, "failed", error)
    finally:
        await db.close()


def _public_error(exc: Exception) -> str:
    """Причина для пользователя; подробности остаются в processing_jobs."""
    if isinstance(exc, DownloadError):
        return {
            "removed": "Ролик удалён или недоступен",
            "private": "Ролик открыт не для всех",
            "region_blocked": "Платформа не отдаёт ролик в этом регионе",
        }.get(exc.reason, "Не удалось скачать ролик")
    return "Не удалось обработать ролик"


async def _run_stage(clip_id: int, stage: str, queue: str, attempt: int) -> str:
    """Выполнить этап: ``done``, ``gone`` (ролик удалён), ``retry`` или ``failed``."""
    db = await _connect()
    try:
        clip = await db.fetchrow(
            "SELECT id, collection_id, platform, url, thumbnail_key FROM clips WHERE id = $1",
            clip_id,
        )
        if clip is None:
            return "gone"
        await _start_job(db, clip_id, stage, queue, attempt)
        try:
            await (_fast if stage == "fast" else _full)(db, clip)
        except Exception as exc:
            if not await db.fetchval("SELECT EXISTS(SELECT 1 FROM clips WHERE id = $1)", clip_id):
                return "gone"
            logger.warning("clip %s: stage %s failed (%s)", clip_id, stage, type(exc).__name__)
            reason = exc.reason if isinstance(exc, DownloadError) else None
            if reason in PERMANENT:
                await db.execute(
                    "UPDATE clips SET original_status = 'unavailable', original_reason = $2, "
                    "original_checked_at = now() WHERE id = $1",
                    clip_id,
                    reason,
                )
            await _finish_job(db, clip_id, stage, str(exc)[:1000] or type(exc).__name__)
            if attempt < MAX_ATTEMPTS and reason not in PERMANENT:
                await _set_status(db, clip_id, "queued")
                return "retry"
            await _set_status(db, clip_id, "failed", _public_error(exc))
            return "failed"
        await _finish_job(db, clip_id, stage, None)
        return "done"
    finally:
        await db.close()


async def _fast(db: asyncpg.Connection, clip: asyncpg.Record) -> None:
    from ml.index_collection import index_collection
    from ml.remote import RemoteModels

    settings = get_settings()
    await _set_status(db, clip["id"], "downloading")
    meta = await asyncio.to_thread(fetch_metadata, clip["url"], clip["platform"])
    key = clip["thumbnail_key"] or await asyncio.to_thread(
        download_thumbnail, meta["thumbnail_url"], settings.storage_dir
    )
    saved = await db.execute(
        "UPDATE clips SET author = $2, title = $3, caption = $4, duration = $5, "
        "published_at = $6, thumbnail_key = $7, original_status = 'available', "
        "original_reason = NULL, original_checked_at = now(), updated_at = now() WHERE id = $1",
        clip["id"],
        meta["author"],
        meta["title"],
        meta["caption"],
        meta["duration"],
        meta["published_at"],
        key,
    )
    if saved == "UPDATE 0" and key:  # ролик удалили, пока шла загрузка
        (Path(settings.storage_dir) / key).unlink(missing_ok=True)
        return
    adapter = RemoteModels(settings.ml_url).adapter()
    await index_collection(
        db,
        clip["collection_id"],
        {clip["id"]: None},
        {clip["id"]: clip["id"]},
        adapter,
        allow_empty=True,
    )
    await _set_status(db, clip["id"], "queued")


async def _full(db: asyncpg.Connection, clip: asyncpg.Record) -> None:
    from ml.keyframes import choose_times, extract_frames, probe
    from ml.llm import LLMClient
    from ml.pipeline import process_clip
    from ml.remote import RemoteModels

    models = RemoteModels(get_settings().ml_url)
    await _set_status(db, clip["id"], "downloading")
    with tempfile.TemporaryDirectory(prefix="memsearch_") as tmp:
        video = await asyncio.to_thread(download_video, clip["url"], tmp)
        try:
            duration, scenes = await asyncio.to_thread(probe, video)
            frames = await asyncio.to_thread(
                extract_frames, video, choose_times(duration, scenes), Path(tmp) / "frames"
            )
        except (RuntimeError, ValueError):  # нет видеодорожки — остаётся речь и подпись
            frames = None
        result = await process_clip(
            db,
            clip["collection_id"],
            clip["id"],
            video if has_audio(video) else None,
            asr_model=models,
            adapter=models.adapter(),
            llm=LLMClient.from_env(),
            frames=frames,
            ocr_reader=models if get_settings().use_ocr else None,
            scene=models,
        )
    if result["summary_error"]:  # ролик готов, но без описания
        logger.warning("clip %s: no summary (%s)", clip["id"], result["summary_error"])


def _run(coroutine: Coroutine[Any, Any, str]) -> str:
    return asyncio.run(coroutine)


def _stage(task: Task, clip_id: int, stage: str, queue: str) -> str:
    attempt = task.request.retries + 1
    result = _run(_run_stage(clip_id, stage, queue, attempt))
    if result == "retry":
        raise task.retry(countdown=20 * attempt, queue=queue, max_retries=MAX_ATTEMPTS)
    return result


@celery_app.task(bind=True, name="memsearch.process_fast")
def process_fast(self: Task, clip_id: int, queue: str = "fast") -> str:
    result = _stage(self, clip_id, "fast", queue)
    if result == "done":
        try:
            celery_app.send_task("memsearch.process_full", (clip_id, queue), queue=queue)
        except Exception:  # иначе ролик навсегда останется «в очереди»
            logger.exception("clip %s: full stage was not queued", clip_id)
            asyncio.run(_mark_failed(clip_id, "Очередь обработки недоступна, повторите"))
            return "failed"
    return result


@celery_app.task(bind=True, name="memsearch.process_full")
def process_full(self: Task, clip_id: int, queue: str = "fast") -> str:
    return _stage(self, clip_id, "full", queue)
