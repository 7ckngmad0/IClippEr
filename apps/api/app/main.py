import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.v1 import clips, projects, system, uploads
from .core import storage
from .core.config import get_settings
from .core.db import init_db
from .core.errors import install_error_handlers
from .worker.runner import Worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    storage.cleanup_stale_uploads()
    if get_settings().embedded_worker:
        storage.clear_tmp()  # only the worker writes here, and it isn't running yet
    worker = Worker() if get_settings().embedded_worker else None
    if worker:
        worker.start()
    yield
    if worker:
        worker.stop()


app = FastAPI(title="IClippEr API", version="0.4.0", lifespan=lifespan)
install_error_handlers(app)
# Large uploads go straight from the browser to the API (the Next.js dev proxy
# isn't built for multi-GB bodies), so allow local web origins only.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^http://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_methods=["*"],
    allow_headers=["*"],
)
for r in (system.router, uploads.router, projects.router, clips.router):
    app.include_router(r, prefix="/api/v1")
