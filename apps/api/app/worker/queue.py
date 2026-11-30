"""Durable job queue in the database (no Redis needed for a single machine)."""

from datetime import timedelta

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import session_scope
from ..models import Clip, Job, utcnow


def enqueue(db: Session, project_id: str) -> Job:
    """Queue processing for a project, reusing an existing queued/running job."""
    existing = db.scalar(select(Job).where(Job.project_id == project_id, Job.kind == "process", Job.status.in_(["queued", "running"])))
    if existing:
        return existing
    job = Job(project_id=project_id, kind="process")
    db.add(job)
    return job


def enqueue_render(db: Session, clip: Clip) -> Job:
    """Queue an export of one clip. A render that's already running keeps going; the
    queued one picks up any edits made since it started."""
    clip.render_status, clip.render_progress, clip.render_error = "queued", 0.0, None
    existing = db.scalar(select(Job).where(Job.clip_id == clip.id, Job.kind == "render", Job.status == "queued"))
    if existing:
        return existing
    job = Job(project_id=clip.project_id, kind="render", clip_id=clip.id)
    db.add(job)
    return job


def claim() -> tuple[int, str, str, str | None] | None:
    """Atomically move the next queued job to running. Renders go first: they take
    seconds, while processing a long video can take many minutes.

    Returns (job_id, project_id, kind, clip_id).
    """
    with session_scope() as db:
        nxt = (
            select(Job.id)
            .where(Job.status == "queued")
            .order_by(case((Job.kind == "render", 0), else_=1), Job.id)
            .limit(1)
            .scalar_subquery()
        )
        row = db.execute(
            update(Job)
            .where(Job.id == nxt, Job.status == "queued")
            .values(status="running", attempts=Job.attempts + 1, heartbeat_at=utcnow())
            .returning(Job.id, Job.project_id, Job.kind, Job.clip_id)
        ).first()
        return (row[0], row[1], row[2] or "process", row[3]) if row else None


def heartbeat(job_id: int) -> None:
    with session_scope() as db:
        db.execute(update(Job).where(Job.id == job_id).values(heartbeat_at=utcnow()))


def finish(job_id: int, status: str, error: str | None = None) -> None:
    with session_scope() as db:
        db.execute(update(Job).where(Job.id == job_id).values(status=status, last_error=error))


def requeue_stale(all_running: bool = False) -> int:
    """Running jobs whose worker died (no heartbeat) go back to the queue.

    With all_running=True every running job is requeued. The single worker uses this at
    startup: anything still marked running was interrupted by the restart.
    """
    cutoff = utcnow() - timedelta(seconds=get_settings().job_stale_seconds)
    with session_scope() as db:
        q = update(Job).where(Job.status == "running")
        if not all_running:
            q = q.where(Job.heartbeat_at < cutoff)
        res = db.execute(q.values(status="queued"))
        return res.rowcount or 0


def queued_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Job).where(Job.status.in_(["queued", "running"]))) or 0
