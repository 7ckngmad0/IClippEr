import hashlib
from pathlib import Path

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core import storage
from ...core.config import get_settings
from ...core.db import get_db
from ...core.errors import ApiError
from ...models import Project, Upload, new_id
from ...schemas import UploadOut

router = APIRouter()

ALLOWED = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".mpeg", ".mpg", ".ts"}
CHUNK = 4 * 1024 * 1024


@router.post("/uploads", response_model=UploadOut, response_model_by_alias=True)
def upload(file: UploadFile = File(...), db: Session = Depends(get_db)):
    name = Path(file.filename or "video.mp4").name
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED:
        raise ApiError(415, "unsupported_type", f"Unsupported file type '{ext or 'none'}'. Use MP4, MOV, MKV or WebM.")

    limit = int(get_settings().max_upload_gb * 1024**3)
    upload_id = new_id()
    dest = storage.uploads_dir() / f"{upload_id}{ext}"
    sha = hashlib.sha256()
    size = 0
    try:
        with dest.open("wb") as out:
            while chunk := file.file.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    raise ApiError(413, "too_large", f"Files up to {get_settings().max_upload_gb:g} GB are supported.")
                sha.update(chunk)
                out.write(chunk)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    if size == 0:
        dest.unlink(missing_ok=True)
        raise ApiError(422, "empty_file", "The uploaded file is empty.")

    digest = sha.hexdigest()
    db.add(Upload(id=upload_id, file_name=name, path=storage.rel(dest), size=size, sha256=digest))
    db.commit()
    duplicate = db.scalar(select(Project.id).where(Project.source_hash == f"sha-{digest[:32]}").limit(1))
    return UploadOut(upload_id=upload_id, file_name=name, size=size, duplicate_of=duplicate)
