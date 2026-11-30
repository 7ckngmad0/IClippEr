import tempfile
import zipfile
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ...core import storage
from ...core.db import get_db
from ...core.errors import ApiError, not_found
from ...models import Project, Upload, initial_stages
from ...schemas import ClipOut, CreateProjectInput, ProjectOut, UploadSource
from ...services import youtube
from ...worker.queue import enqueue, enqueue_render
from .clips import export_name
from .serializers import clip_out, project_out, render_state

router = APIRouter()


def _get(db: Session, project_id: str) -> Project:
    p = db.scalar(select(Project).where(Project.id == project_id).options(selectinload(Project.clips)))
    if p is None:
        raise not_found("Project")
    return p


@router.post("/projects", response_model=ProjectOut, response_model_by_alias=True, status_code=201)
def create_project(body: CreateProjectInput, db: Session = Depends(get_db)):
    src = body.source
    p = Project(settings=body.settings.model_dump(by_alias=True), stages=initial_stages(), status="queued")

    if isinstance(src, UploadSource):
        up = db.get(Upload, src.upload_id)
        if up is None or up.consumed:
            raise ApiError(404, "upload_missing", "That upload wasn't found. Upload the file again.")
        p.source_type = "upload"
        p.upload_id = up.id
        p.source_hash = f"sha-{up.sha256[:32]}"
        p.title = Path(up.file_name).stem
        if src.youtube_url:
            # Authorized copy of a YouTube video: keep its metadata. Best effort.
            try:
                v = youtube.validate(src.youtube_url)
                p.title, p.channel, p.remote_thumbnail_url = v.title, v.channel, v.thumbnail_url
                p.source_url, p.youtube_id = youtube.canonical_url(v.video_id), v.video_id
            except ApiError:
                pass
    else:
        v = youtube.validate(src.url)
        if not v.processable:
            raise ApiError(422, "not_processable", " ".join(v.reasons) or "This video can't be processed.")
        if v.media_access != "fetch":
            raise ApiError(422, "upload_required", "Direct YouTube download is off. Upload your copy of the video instead.")
        p.source_type = "youtube"
        p.youtube_id = v.video_id
        p.source_url = youtube.canonical_url(v.video_id)
        p.source_hash = f"yt-{v.video_id}"
        p.title, p.channel, p.duration_sec, p.remote_thumbnail_url = v.title, v.channel, v.duration_sec, v.thumbnail_url

    db.add(p)
    db.flush()
    enqueue(db, p.id)
    db.commit()
    return project_out(_get(db, p.id))


@router.get("/projects", response_model=list[ProjectOut], response_model_by_alias=True)
def list_projects(db: Session = Depends(get_db)):
    rows = db.scalars(select(Project).options(selectinload(Project.clips)).order_by(Project.created_at.desc())).all()
    return [project_out(p) for p in rows]


@router.get("/projects/{project_id}", response_model=ProjectOut, response_model_by_alias=True)
def get_project(project_id: str, db: Session = Depends(get_db)):
    return project_out(_get(db, project_id))


@router.post("/projects/{project_id}/retry", response_model=ProjectOut, response_model_by_alias=True)
def retry_project(project_id: str, db: Session = Depends(get_db)):
    p = _get(db, project_id)
    if p.status != "failed":
        raise ApiError(409, "not_failed", "Only failed projects can be retried.")
    # Keep finished stages (checkpoints); reset the failed one.
    p.stages = [{**s, "status": "pending", "progress": 0.0, "detail": None} if s["status"] in ("failed", "running") else s for s in p.stages]
    p.status, p.error = "queued", None
    enqueue(db, p.id)
    db.commit()
    return project_out(_get(db, p.id))


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, db: Session = Depends(get_db)):
    p = _get(db, project_id)
    source_hash, upload_id = p.source_hash, p.upload_id
    db.delete(p)
    db.commit()
    storage.remove_renders(project_id)
    if not db.scalar(select(Project.id).where(Project.source_hash == source_hash).limit(1)):
        storage.remove_media(source_hash)
    if upload_id and (up := db.get(Upload, upload_id)):
        storage.resolve(up.path).unlink(missing_ok=True)
        db.delete(up)
        db.commit()
    return Response(status_code=204)


@router.get("/projects/{project_id}/thumbnail")
def thumbnail(project_id: str, db: Session = Depends(get_db)):
    p = _get(db, project_id)
    rel = (p.media or {}).get("thumb")
    if not rel or not (path := storage.resolve(rel)).exists():
        raise not_found("Thumbnail")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


_SORTS = {
    "score": lambda c: -c.score,
    "entertaining": lambda c: -(c.score + (30 if set(c.tags) & {"funny", "hype", "dramatic"} else 0)),
    "educational": lambda c: -(c.score + (30 if set(c.tags) & {"educational", "insight"} else 0)),
    "shortest": lambda c: c.end - c.start,
    "longest": lambda c: -(c.end - c.start),
}


@router.get("/projects/{project_id}/clips", response_model=list[ClipOut], response_model_by_alias=True)
def list_clips(project_id: str, sort: str = "score", db: Session = Depends(get_db)):
    if sort not in _SORTS:
        raise ApiError(422, "invalid_sort", f"sort must be one of {', '.join(_SORTS)}")
    p = _get(db, project_id)
    return [clip_out(c) for c in sorted(p.clips, key=_SORTS[sort])]


@router.post("/projects/{project_id}/render", response_model=list[ClipOut], response_model_by_alias=True)
def render_all(project_id: str, db: Session = Depends(get_db)):
    """Queue exports for every clip that doesn't have an up-to-date one."""
    p = _get(db, project_id)
    for c in p.clips:
        if render_state(c) not in ("ready", "queued", "rendering"):
            enqueue_render(db, c)
    db.commit()
    return [clip_out(c) for c in sorted(p.clips, key=lambda c: c.rank)]


@router.get("/projects/{project_id}/download.zip")
def download_zip(project_id: str, background: BackgroundTasks, db: Session = Depends(get_db)):
    p = _get(db, project_id)
    ready = [c for c in sorted(p.clips, key=lambda c: c.rank) if render_state(c) == "ready" and c.render_path and storage.resolve(c.render_path).exists()]
    if not ready:
        raise ApiError(409, "not_rendered", "No exported clips yet. Export them first.")
    # MP4s are already compressed, so store them as-is: fast even for big batches.
    tmp = Path(tempfile.mkstemp(suffix=".zip", dir=storage.tmp_root())[1])
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
        for c in ready:
            z.write(storage.resolve(c.render_path), export_name(c))
        z.writestr("captions.txt", "\n\n".join(f"{export_name(c)}\n{c.caption}\n{' '.join(c.hashtags)}" for c in ready))
    background.add_task(tmp.unlink, missing_ok=True)
    name = "".join(ch for ch in p.title if ch.isalnum() or ch in " -_").strip()[:60] or "clips"
    return FileResponse(tmp, media_type="application/zip", filename=f"{name}.zip")
