"""Worker side of clip exports."""

import logging
import shutil
import time

from ..core import media, storage
from ..core.config import get_settings
from ..core.db import session_scope
from ..models import Clip, Project
from ..services import render as render_svc
from . import queue

log = logging.getLogger("iclipper.render")


def _set(clip_id: str, **fields) -> bool:
    with session_scope() as db:
        c = db.get(Clip, clip_id)
        if c is None:
            return False
        for k, v in fields.items():
            setattr(c, k, v)
        return True


def run_render(job_id: int, clip_id: str, attempt: int) -> None:
    # Snapshot the clip as it is now. Edits made while rendering mark the export
    # outdated (its hash won't match) instead of half-applying.
    with session_scope() as db:
        c = db.get(Clip, clip_id)
        p = db.get(Project, c.project_id) if c else None
        if c is None or p is None:
            queue.finish(job_id, "failed", "clip deleted")
            return
        edit, words, title, project_id = dict(c.edit), list(c.words), c.title, p.id
        start, end = c.start, c.end
        src_rel, probe = (p.media or {}).get("source"), (p.media or {}).get("probe") or {}
        c.render_status, c.render_progress, c.render_error = "rendering", 0.0, None

    work = None
    try:
        if not src_rel or not (src := storage.resolve(src_rel)).exists():
            raise media.MediaError("The source video for this project is missing. Import it again to export clips.")
        work = storage.tmp_dir(f"render-{job_id}")
        out = storage.renders_dir(project_id) / f"{clip_id}.mp4"
        last = 0.0

        def progress(f: float) -> None:
            nonlocal last
            if time.monotonic() - last >= 0.5:
                last = time.monotonic()
                _set(clip_id, render_progress=round(min(f, 0.99), 3))
                queue.heartbeat(job_id)

        t0 = time.monotonic()
        info = render_svc.render(src=src, probe=probe, edit=edit, words=words, title=title, out=out, work=work, on_progress=progress)
        log.info("rendered clip %s in %.1fs (%s, reframe=%s, %.1f MB)", clip_id, time.monotonic() - t0, info["encoder"], info["reframe"], info["size"] / 1e6)
        if not _set(clip_id, render_status="ready", render_progress=1.0, render_path=storage.rel(out),
                    render_hash=render_svc.render_hash(edit, words, start, end)):
            out.unlink(missing_ok=True)  # clip was deleted mid-render
        queue.finish(job_id, "done")
    except media.MediaError as e:
        _set(clip_id, render_status="failed", render_error=str(e)[:400])
        queue.finish(job_id, "failed", str(e))
    except Exception as e:
        log.exception("render of clip %s crashed", clip_id)
        if attempt < get_settings().job_max_attempts:
            _set(clip_id, render_status="queued", render_progress=0.0)
            queue.finish(job_id, "queued", repr(e))
        else:
            _set(clip_id, render_status="failed", render_error=f"{type(e).__name__}: {e}"[:400])
            queue.finish(job_id, "failed", repr(e))
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
