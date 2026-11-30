"""Processing pipeline. Each stage is checkpointed in project.stages, so a retry
resumes after the last finished stage instead of starting over."""

import json
import logging
import shutil
import time
from collections.abc import Callable

from ..core import media, storage
from ..core.config import get_settings
from ..core.db import session_scope
from ..models import STAGES, Clip, Project, Upload
from ..services import detect as detect_svc
from ..services import llm as llm_svc
from ..services import signals as signals_svc
from ..services import transcribe as transcribe_svc
from ..services import youtube
from . import queue

log = logging.getLogger("iclipper.pipeline")

# Share of overall progress per stage.
WEIGHTS = {"ingest": 0.25, "prepare": 0.15, "transcribe": 0.25, "analyze": 0.1, "detect": 0.2, "reframe": 0.05}


class StageFailure(Exception):
    """A failure with a user-facing message. Not retried automatically."""

    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable


class Ctx:
    """Per-run context: progress reporting with throttled DB writes and job heartbeats."""

    def __init__(self, job_id: int, project_id: str):
        self.job_id, self.project_id = job_id, project_id
        self._last_write = 0.0

    def project(self) -> Project:
        with session_scope() as db:
            p = db.get(Project, self.project_id)
            if p is None:
                raise StageFailure("deleted", "Project was deleted.")
            db.expunge(p)
            return p

    def update(self, **fields) -> None:
        with session_scope() as db:
            p = db.get(Project, self.project_id)
            if p is None:
                raise StageFailure("deleted", "Project was deleted.")
            for k, v in fields.items():
                setattr(p, k, v)

    def set_stage(self, stage: str, *, force: bool = True, **fields) -> None:
        now = time.monotonic()
        if not force and now - self._last_write < 0.5:
            return
        self._last_write = now
        with session_scope() as db:
            p = db.get(Project, self.project_id)
            if p is None:
                raise StageFailure("deleted", "Project was deleted.")
            stages = [dict(s) for s in p.stages]
            for s in stages:
                if s["stage"] == stage:
                    s.update(fields)
            p.stages = stages
            p.progress = round(sum(WEIGHTS[s["stage"]] * (1.0 if s["status"] in ("done", "skipped") else s["progress"]) for s in stages), 4)
        queue.heartbeat(self.job_id)

    def progress(self, stage: str, detail: str | None = None) -> Callable[[float], None]:
        return lambda f: self.set_stage(stage, force=False, status="running", progress=round(f, 3), **({"detail": detail} if detail else {}))


# ---------------- stages ----------------


def ingest(ctx: Ctx) -> None:
    p = ctx.project()
    src = storage.find_source(p.source_hash)
    if src:
        ctx.set_stage("ingest", detail="Using cached media for this source")
        if p.source_type == "upload":
            with session_scope() as db:  # the new upload is a duplicate of cached media
                if (up := db.get(Upload, p.upload_id)) and not up.consumed:
                    storage.resolve(up.path).unlink(missing_ok=True)
                    up.consumed = True
    elif p.source_type == "upload":
        with session_scope() as db:
            up = db.get(Upload, p.upload_id)
            if up is None:
                raise StageFailure("upload_missing", "The uploaded file is missing. Upload it again.")
            up_path = storage.resolve(up.path)
            ext = up_path.suffix.lower() or ".mp4"
            if not up_path.exists():
                raise StageFailure("upload_missing", "The uploaded file is missing. Upload it again.")
            dest = storage.media_dir(p.source_hash) / f"source{ext}"
            shutil.move(up_path, dest)
            up.consumed = True
            src = dest
    else:
        if not get_settings().youtube_media_fetch_enabled:
            raise StageFailure("upload_required", "Direct YouTube download is off. Upload your copy of the video instead.")
        ctx.set_stage("ingest", detail="Downloading from YouTube")
        try:
            src = youtube.download(p.youtube_id, storage.media_dir(p.source_hash), media.ffmpeg_exe(), ctx.progress("ingest"))
        except RuntimeError as e:
            raise StageFailure("download_failed", str(e), retryable=True) from e

    ctx.set_stage("ingest", detail="Reading media info")
    try:
        info = media.probe(src)
    except media.MediaError as e:
        raise StageFailure("unreadable_media", str(e)) from e
    s = get_settings()
    if not info["has_audio"]:
        raise StageFailure("no_audio", "This video has no audio track, so there's nothing to transcribe.")
    if info["duration"] < 30:
        raise StageFailure("too_short", "Videos need to be at least 30 seconds long.")
    if info["duration"] > s.max_source_hours * 3600:
        raise StageFailure("too_long", f"Longer than the {s.max_source_hours:g}-hour limit (MAX_SOURCE_HOURS).")
    ctx.update(duration_sec=round(info["duration"], 2), media={**p.media, "probe": info, "source": storage.rel(src)})


def prepare(ctx: Ctx) -> None:
    p = ctx.project()
    src = storage.resolve(p.media["source"])
    d = storage.media_dir(p.source_hash)
    info = p.media["probe"]

    audio = d / "audio.wav"
    if not audio.exists():
        ctx.set_stage("prepare", detail="Extracting audio")
        media.extract_audio(src, audio, info["duration"], ctx.progress("prepare"))
    thumb = d / "thumb.jpg"
    if info.get("has_video") and not thumb.exists():
        ctx.set_stage("prepare", detail="Capturing thumbnail")
        media.thumbnail(src, thumb, at=min(info["duration"] * 0.1, 60))
    ctx.update(media={**p.media, "audio": storage.rel(audio), "thumb": storage.rel(thumb) if thumb.exists() else None})


def _read_json(path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except (OSError, json.JSONDecodeError):
        return None


def _write_json(path, data) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def transcribe(ctx: Ctx) -> None:
    p = ctx.project()
    lang = p.settings.get("language", "auto") or "auto"
    out = storage.media_dir(p.source_hash) / f"transcript.{lang}.json"
    if (cached := _read_json(out)) is not None:
        ctx.set_stage("transcribe", detail=f"Using cached transcript ({len(cached['words'])} words)")
    else:
        ctx.set_stage("transcribe", detail="Loading speech model")
        try:
            result = transcribe_svc.transcribe(storage.resolve(p.media["audio"]), lang, ctx.progress("transcribe", "Transcribing"))
        except RuntimeError as e:
            raise StageFailure("transcriber_unavailable", str(e)) from e
        _write_json(out, result)
        cached = result
    if not cached["words"]:
        raise StageFailure("no_speech", "No speech was detected in this video, so there's nothing to clip.")
    ctx.update(media={**p.media, "transcript": storage.rel(out), "language": cached["language"], "whisper": cached.get("model")})


def analyze(ctx: Ctx) -> None:
    p = ctx.project()
    out = storage.media_dir(p.source_hash) / "signals.json"
    if _read_json(out) is None:
        words = _read_json(storage.resolve(p.media["transcript"]))["words"]
        video = storage.resolve(p.media["source"]) if p.media["probe"].get("has_video") else None
        result = signals_svc.analyze(storage.resolve(p.media["audio"]), video, words, p.duration_sec, ctx.progress("analyze", "Measuring audio energy and scene cuts"))
        _write_json(out, result)
    ctx.update(media={**p.media, "signals": storage.rel(out)})


def default_edit(settings: dict, start: float, end: float) -> dict:
    """Initial studio state for a clip (mirrors ClipEditState in apps/web)."""
    return {
        "trimStart": start, "trimEnd": end, "aspectRatio": settings["aspectRatio"], "cropX": 0.5, "autoReframe": True,
        "captionStyleId": settings["captionStyleId"], "captionsEnabled": True, "captionPosition": "bottom", "captionSize": 64,
        "captionColor": "#ffffff", "highlightColor": "#facc15", "fontFamily": "Montserrat", "emojis": False, "progressBar": False,
        "watermark": False, "volume": 1, "muted": False, "normalizeAudio": True, "musicTrackId": None, "musicVolume": 0.15,
        "wordOverrides": {},
    }


def build_clip(project_id: str, c: dict, words: list[dict], settings: dict, duration: float) -> Clip:
    return Clip(
        project_id=project_id,
        title=c["title"][:120],
        description=c["description"],
        start=c["start"],
        end=c["end"],
        score=int(c["score"]),
        scores={k: max(0, min(100, int(v))) for k, v in c["scores"].items()},
        reason=c["reason"],
        caption=c["caption"],
        hashtags=[h if h.startswith("#") else f"#{h}" for h in c["hashtags"]][:8],
        tags=[t for t in c["tags"] if t in detect_svc.TAGS],
        hook_line=c["hook_line"],
        words=detect_svc.clip_words(words, c["start"], c["end"]),
        edit=default_edit(settings, c["start"], c["end"]),
        # The preview streams the source file itself, so the whole video is the preview window.
        preview_base=0.0,
        preview_duration=duration,
    )


def detect(ctx: Ctx) -> None:
    p = ctx.project()
    try:
        llm = llm_svc.get_provider()
    except llm_svc.LLMError as e:
        raise StageFailure("llm_not_configured", str(e), retryable=True) from e
    words = _read_json(storage.resolve(p.media["transcript"]))["words"]
    sig = _read_json(storage.resolve(p.media["signals"]))
    progress = lambda f, detail: ctx.set_stage("detect", force=False, status="running", progress=round(f, 3), detail=detail)  # noqa: E731
    try:
        result = detect_svc.detect(llm, title=p.title, words=words, sig=sig, duration=p.duration_sec, settings=p.settings, on_progress=progress)
    except llm_svc.LLMError as e:
        raise StageFailure("llm_error", str(e), retryable=True) from e
    except ValueError as e:
        raise StageFailure("not_enough_speech", str(e)) from e

    with session_scope() as db:
        db.query(Clip).filter(Clip.project_id == p.id).delete()
        for rank, c in enumerate(result["clips"], 1):
            clip = build_clip(p.id, c, words, p.settings, p.duration_sec)
            clip.rank = rank
            db.add(clip)
        proj = db.get(Project, p.id)
        proj.detected_category = result["category"]
        proj.summary = result["summary"]


def reframe(ctx: Ctx) -> str:
    # Framing is worked out per clip at export time, from the clip's own trim and aspect ratio.
    ctx.set_stage("reframe", detail="Each clip is reframed when you export it")
    return "skipped"


HANDLERS: dict[str, Callable[[Ctx], str | None]] = {
    "ingest": ingest,
    "prepare": prepare,
    "transcribe": transcribe,
    "analyze": analyze,
    "detect": detect,
    "reframe": reframe,
}


# ---------------- runner ----------------


def run_job(job_id: int, project_id: str, attempt: int) -> None:
    ctx = Ctx(job_id, project_id)
    try:
        p = ctx.project()
    except StageFailure:
        queue.finish(job_id, "failed", "project deleted")
        return
    ctx.update(status="processing", error=None)

    current = None
    try:
        for stage in STAGES:
            if next(s for s in p.stages if s["stage"] == stage)["status"] in ("done", "skipped"):
                continue  # checkpoint from a previous run
            current = stage
            ctx.set_stage(stage, status="running", progress=0.0, detail=None)
            if HANDLERS[stage](ctx) == "skipped":
                ctx.set_stage(stage, status="skipped", progress=0.0)
            else:
                ctx.set_stage(stage, status="done", progress=1.0, detail=None)
            p = ctx.project()
        ctx.update(status="completed", progress=1.0, error=None)
        queue.finish(job_id, "done")
    except StageFailure as e:
        if e.code == "deleted":
            queue.finish(job_id, "failed", "project deleted")
            return
        log.info("project %s stopped at %s: %s", project_id, current, e.code)
        _fail(ctx, current, e.code, e.message, e.retryable)
        queue.finish(job_id, "failed", e.message)
    except Exception as e:  # unexpected: retry automatically a few times
        log.exception("project %s crashed in %s", project_id, current)
        if attempt < get_settings().job_max_attempts:
            if current:
                ctx.set_stage(current, status="pending", progress=0.0, detail=f"Retrying after an error (attempt {attempt + 1})")
            ctx.update(status="queued")
            queue.finish(job_id, "queued", repr(e))
        else:
            _fail(ctx, current, "internal_error", f"{type(e).__name__}: {e}"[:400], True)
            queue.finish(job_id, "failed", repr(e))


def _fail(ctx: Ctx, stage: str | None, code: str, message: str, retryable: bool) -> None:
    if stage:
        ctx.set_stage(stage, status="failed", detail=message[:200])
    ctx.update(status="failed", error={"code": code, "message": message, "retryable": retryable})
