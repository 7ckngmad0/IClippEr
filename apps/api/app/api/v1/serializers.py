from datetime import UTC, datetime

from ...models import Clip, Project
from ...schemas import ClipOut, ProjectOut


def _utc(dt: datetime) -> datetime:
    # SQLite returns naive datetimes; they're stored in UTC.
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def project_out(p: Project) -> ProjectOut:
    scores = [c.score for c in p.clips]
    # Prefer YouTube's own thumbnail; fall back to the frame captured during prepare.
    thumb = p.remote_thumbnail_url or (f"/api/v1/projects/{p.id}/thumbnail" if (p.media or {}).get("thumb") else None)
    return ProjectOut(
        id=p.id,
        title=p.title,
        source_type=p.source_type,
        source_url=p.source_url,
        thumbnail_url=thumb,
        channel=p.channel,
        duration_sec=p.duration_sec,
        status=p.status,
        progress=p.progress,
        stages=p.stages,
        error=p.error,
        settings=p.settings,
        detected_category=p.detected_category,
        clip_count=len(scores),
        top_score=max(scores) if scores else None,
        summary=p.summary,
        created_at=_utc(p.created_at),
        updated_at=_utc(p.updated_at),
    )


def clip_out(c: Clip) -> ClipOut:
    return ClipOut.model_validate(c)
