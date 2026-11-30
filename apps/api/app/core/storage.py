"""Local filesystem storage. Layout under data_dir:

    uploads/<upload_id><ext>          raw uploads awaiting a project
    media/<source_hash>/source.<ext>  imported source (shared by projects with the same hash)
    media/<source_hash>/audio.wav     16 kHz mono audio for transcription
    media/<source_hash>/thumb.jpg     poster frame
    renders/<project_id>/<clip_id>.mp4  exported clips
    music/                            your own background tracks (any mp3/m4a/wav/ogg/flac)
    tmp/                              scratch space for renders, cleared automatically
"""

import os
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
    # Normalize ".." without following symlinks, so a media folder linked to another
    # drive still works while paths can't climb out of the data folder.
    root = Path(os.path.abspath(data_dir()))
    p = Path(os.path.abspath(root / relative))
    if root not in p.parents:
        raise ValueError("path escapes data dir")
    return p


def renders_dir(project_id: str) -> Path:
    d = data_dir() / "renders" / project_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def music_dir() -> Path:
    d = data_dir() / "music"
    d.mkdir(parents=True, exist_ok=True)
    return d


MUSIC_EXT = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac", ".opus"}


def music_tracks() -> list[Path]:
    return sorted((p for p in music_dir().iterdir() if p.is_file() and p.suffix.lower() in MUSIC_EXT), key=lambda p: p.name.lower())


def music_track(track_id: str) -> Path | None:
    """A track by file name; never resolves outside the music folder."""
    return next((p for p in music_tracks() if p.name == track_id), None)


def tmp_root() -> Path:
    d = data_dir() / "tmp"
    d.mkdir(parents=True, exist_ok=True)
    return d


def clear_tmp() -> None:
    """Leftovers from renders that were interrupted by a restart."""
    shutil.rmtree(data_dir() / "tmp", ignore_errors=True)


def tmp_dir(name: str) -> Path:
    d = tmp_root() / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    return d


def remove_renders(project_id: str) -> None:
    shutil.rmtree(data_dir() / "renders" / project_id, ignore_errors=True)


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
