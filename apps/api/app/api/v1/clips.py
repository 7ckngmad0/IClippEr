import json
import mimetypes

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ...core import storage
from ...core.db import get_db
from ...core.errors import ApiError, not_found
from ...models import Clip
from ...schemas import ClipOut, ClipPatch
from ...services import detect, llm
from ...worker.pipeline import build_clip
from .serializers import clip_out

router = APIRouter()


def _get(db: Session, clip_id: str) -> Clip:
    c = db.get(Clip, clip_id)
    if c is None:
        raise not_found("Clip")
    return c


@router.get("/clips/{clip_id}", response_model=ClipOut, response_model_by_alias=True)
def get_clip(clip_id: str, db: Session = Depends(get_db)):
    return clip_out(_get(db, clip_id))


@router.patch("/clips/{clip_id}", response_model=ClipOut, response_model_by_alias=True)
def update_clip(clip_id: str, body: ClipPatch, db: Session = Depends(get_db)):
    c = _get(db, clip_id)
    if body.title is not None:
        c.title = body.title.strip() or c.title
    if body.caption is not None:
        c.caption = body.caption
    if body.hashtags is not None:
        c.hashtags = body.hashtags
    if body.edit is not None:
        edit = {**c.edit, **body.edit}
        # Trims must stay inside the clip's preview window.
        lo, hi = c.preview_base, c.preview_base + c.preview_duration
        start = min(max(float(edit.get("trimStart", c.start)), lo), hi)
        end = min(max(float(edit.get("trimEnd", c.end)), lo), hi)
        if end - start < 3:
            raise ApiError(422, "trim_too_short", "Clips must be at least 3 seconds long.")
        edit["trimStart"], edit["trimEnd"] = start, end
        c.edit = edit
    db.commit()
    return clip_out(c)


@router.post("/clips/{clip_id}/regenerate", response_model=ClipOut, response_model_by_alias=True)
def regenerate(clip_id: str, db: Session = Depends(get_db)):
    """Ask the AI for a fresh cut, title and copy for this moment."""
    c = _get(db, clip_id)
    p = c.project
    transcript = (p.media or {}).get("transcript")
    if not transcript:
        raise ApiError(409, "no_transcript", "This project has no transcript yet.")
    words = json.loads(storage.resolve(transcript).read_text(encoding="utf-8"))["words"]
    try:
        r = detect.regenerate(
            llm.get_provider(), title=p.title, words=words, category=p.detected_category or "podcast",
            target=int(p.settings["clipDuration"]), start=c.start, end=c.end,
        )
    except llm.LLMError as e:
        raise ApiError(503 if e.retryable else 422, "llm_error", str(e)) from e
    if r is None:
        raise ApiError(422, "regenerate_failed", "The AI couldn't find a better cut for this moment. Try again.")
    clip = build_clip(p.id, {**r, "score": round(0.85 * detect.llm_score(r["scores"]) + 0.15 * 50)}, words, p.settings, p.duration_sec)
    for field in ("title", "description", "start", "end", "score", "scores", "reason", "caption", "hashtags", "tags", "hook_line", "words"):
        setattr(c, field, getattr(clip, field))
    c.edit = {**c.edit, "trimStart": clip.start, "trimEnd": clip.end, "wordOverrides": {}}
    db.commit()
    return clip_out(c)


@router.post("/clips/{clip_id}/render")
def render(clip_id: str, db: Session = Depends(get_db)):
    _get(db, clip_id)
    raise ApiError(501, "not_implemented", "Rendering clips arrives in Phase 4.")


@router.get("/clips/{clip_id}/preview")
def preview(clip_id: str, db: Session = Depends(get_db)):
    """Streams the source video (range requests supported). Per-clip proxies replace this in Phase 4."""
    c = _get(db, clip_id)
    src = (c.project.media or {}).get("source")
    if not src or not (path := storage.resolve(src)).exists():
        raise not_found("Source media")
    media_type = mimetypes.guess_type(path.name)[0] or "video/mp4"
    return FileResponse(path, media_type=media_type)


@router.get("/clips/{clip_id}/download")
def download(clip_id: str, db: Session = Depends(get_db)):
    _get(db, clip_id)
    raise ApiError(404, "not_rendered", "This clip hasn't been rendered yet (Phase 4).")
