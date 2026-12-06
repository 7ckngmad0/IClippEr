import json
import mimetypes
import re

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ...core import storage
from ...core.db import get_db
from ...core.errors import ApiError, not_found
from ...models import Clip
from ...schemas import ClipOut, ClipPatch
from ...services import concat_bridge, detect, llm
from ...worker.pipeline import _read_json, build_clip
from ...worker.queue import enqueue_render
from .serializers import clip_out, render_state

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
    sig = _read_json(storage.resolve(p.media["signals"])) if (p.media or {}).get("signals") else None
    score = round(0.85 * detect.llm_score(r["scores"]) + 0.15 * detect.energy_score(sig, r["start"], r["end"]))
    clip = build_clip(p.id, {**r, "score": score}, words, p.settings, p.duration_sec)
    for field in ("title", "description", "start", "end", "score", "scores", "reason", "caption", "hashtags", "tags", "hook_line", "words"):
        setattr(c, field, getattr(clip, field))
    c.edit = {**c.edit, "trimStart": clip.start, "trimEnd": clip.end, "wordOverrides": {}}
    db.commit()
    return clip_out(c)


@router.post("/clips/{clip_id}/render", response_model=ClipOut, response_model_by_alias=True)
def render(clip_id: str, force: bool = False, db: Session = Depends(get_db)):
    """Queue an MP4 export. Does nothing if an up-to-date export already exists (unless force)."""
    c = _get(db, clip_id)
    if force or render_state(c) not in ("ready", "queued"):
        enqueue_render(db, c)
        db.commit()
    return clip_out(c)


@router.post("/clips/{clip_id}/concat")
def open_in_concat(clip_id: str, db: Session = Depends(get_db)):
    """Rebuild the clip as a Concat project (trim, crop, captions, music) and open it there."""
    c = _get(db, clip_id)
    p = c.project
    src = (p.media or {}).get("source")
    if not src or not (path := storage.resolve(src)).exists():
        raise not_found("Source media")
    edit = dict(c.edit)
    music = storage.music_track(edit["musicTrackId"]) if edit.get("musicTrackId") else None
    snapshot = dict(src=path, probe=(p.media or {}).get("probe") or {}, edit=edit, words=list(c.words),
                    title=c.title, rank=c.rank, clip_id=c.id, music=music)
    db.close()  # building the project can take a while; don't hold the database
    try:
        return concat_bridge.send(**snapshot)
    except concat_bridge.ConcatUnavailable as e:
        raise ApiError(503, "concat_not_found", str(e)) from e
    except concat_bridge.ConcatError as e:
        raise ApiError(502, "concat_error", f"Concat: {e}") from e


@router.get("/clips/{clip_id}/preview")
def preview(clip_id: str, db: Session = Depends(get_db)):
    """Streams the source video (range requests supported) for the browser preview."""
    c = _get(db, clip_id)
    src = (c.project.media or {}).get("source")
    if not src or not (path := storage.resolve(src)).exists():
        raise not_found("Source media")
    media_type = mimetypes.guess_type(path.name)[0] or "video/mp4"
    return FileResponse(path, media_type=media_type)


def export_name(c: Clip) -> str:
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", c.title).strip(" .")[:80] or "clip"
    return f"{c.rank:02d} - {safe}.mp4"


@router.get("/clips/{clip_id}/download")
def download(clip_id: str, db: Session = Depends(get_db)):
    c = _get(db, clip_id)
    if render_state(c) != "ready" or not c.render_path or not (path := storage.resolve(c.render_path)).exists():
        raise ApiError(409, "not_rendered", "Export this clip first. Its latest edits haven't been rendered yet.")
    return FileResponse(path, media_type="video/mp4", filename=export_name(c))
