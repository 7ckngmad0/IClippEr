"""Worker loop. Runs inside the API process (EMBEDDED_WORKER=true) or standalone:

    python -m app.worker
"""

import logging
import threading
import time

from ..core import storage
from . import queue
from .pipeline import run_job
from .render_job import run_render

log = logging.getLogger("iclipper.worker")


class Worker:
    def __init__(self, poll_seconds: float = 1.0):
        self.poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> bool:
        """Process one job if available. Returns True if a job ran."""
        claimed = queue.claim()
        if not claimed:
            return False
        job_id, project_id, kind, clip_id = claimed
        from ..core.db import session_scope
        from ..models import Job

        with session_scope() as db:
            attempt = db.get(Job, job_id).attempts
        if kind == "render" and clip_id:
            log.info("job %s: render clip %s (attempt %s)", job_id, clip_id, attempt)
            run_render(job_id, clip_id, attempt)
        else:
            log.info("job %s: project %s (attempt %s)", job_id, project_id, attempt)
            run_job(job_id, project_id, attempt)
        return True

    def loop(self) -> None:
        # Single worker per machine: anything still "running" was cut off by a restart.
        if n := queue.requeue_stale(all_running=True):
            log.warning("requeued %s interrupted job(s)", n)
        last_housekeeping = 0.0
        while not self._stop.is_set():
            try:
                if time.monotonic() - last_housekeeping > 3600:
                    last_housekeeping = time.monotonic()
                    queue.requeue_stale()
                    storage.cleanup_stale_uploads()
                if not self.run_once():
                    self._stop.wait(self.poll_seconds)
            except Exception:
                log.exception("worker loop error")
                self._stop.wait(5)

    def start(self) -> None:
        self._thread = threading.Thread(target=self.loop, name="iclipper-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)
