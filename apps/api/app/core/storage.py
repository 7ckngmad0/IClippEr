"""Local filesystem storage. Layout under data_dir:

    uploads/<upload_id><ext>          raw uploads awaiting a project
    media/<source_hash>/source.<ext>  imported source (shared by projects with the same hash)
    media/<source_hash>/audio.wav     16 kHz mono audio for transcription
    media/<source_hash>/thumb.jpg     poster frame
"""

import shutil
import time
from pathlib import Path

from .config import get_settings


def data_dir() -> Path:
    return get_settings().data_dir


def uploads_dir() -> Path:
    d = data_dir() / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def media_dir(source_hash: str) -> Path:
    d = data_dir() / "media" / source_hash
    d.mkdir(parents=True, exist_ok=True)
    return d


def find_source(source_hash: str) -> Path | None:
    d = data_dir() / "media" / source_hash
    if not d.exists():
        return None
    return next((p for p in d.glob("source.*") if not p.name.endswith((".part", ".ytdl"))), None)


def rel(path: Path) -> str:
    return path.relative_to(data_dir()).as_posix()


def resolve(relative: str) -> Path:
    p = (data_dir() / relative).resolve()
    if data_dir().resolve() not in p.parents:
        raise ValueError("path escapes data dir")
    return p


def remove_media(source_hash: str) -> None:
    shutil.rmtree(data_dir() / "media" / source_hash, ignore_errors=True)


def cleanup_stale_uploads(max_age_hours: float = 24) -> int:
    """Delete uploads that never became a project."""
    cutoff = time.time() - max_age_hours * 3600
    removed = 0
    for p in uploads_dir().iterdir():
        if p.is_file() and p.stat().st_mtime < cutoff:
            p.unlink(missing_ok=True)
            removed += 1
    return removed
