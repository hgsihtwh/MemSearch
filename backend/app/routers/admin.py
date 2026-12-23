"""Методы администратора: очередь обработки и выгрузка оценок."""

import csv
import io
from typing import Any, Literal

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select

from app.deps import Session, require_admin
from app.models import ProcessingJob, SearchFeedback
from app.routers.clips import Limit

router = APIRouter(
    prefix="/admin", tags=["Администрирование"], dependencies=[Depends(require_admin)]
)


@router.get("/jobs")
async def list_jobs(
    session: Session,
    status: Literal["queued", "running", "done", "failed"] | None = None,
    limit: Limit = 30,
) -> list[dict[str, Any]]:
    query = select(ProcessingJob).order_by(ProcessingJob.id.desc()).limit(limit)
    if status is not None:
        query = query.where(ProcessingJob.status == status)
    fields = ("id", "clip_id", "stage", "status", "attempts", "error", "started_at", "finished_at")
    return [{f: getattr(job, f) for f in fields} for job in await session.scalars(query)]


def _cell(text: str) -> str:
    """Текст пользователя не должен выполниться как формула в Excel."""
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


@router.get("/feedback", response_class=Response)
async def export_feedback(session: Session) -> Response:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["created_at", "query_id", "query", "clip_id", "position", "relevant"])
    for row in await session.scalars(select(SearchFeedback).order_by(SearchFeedback.id)):
        writer.writerow(
            [
                row.created_at.isoformat(),
                row.query_id,
                _cell(row.query),
                row.clip_id or "",
                row.position,
                int(row.relevant),
            ]
        )
    return Response(
        "\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="feedback.csv"'},
    )
