from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...core import media, storage
from ...core.config import get_settings
from ...core.db import get_db
from ...schemas import MusicTrack, SystemStatus, YouTubeValidateInput, YouTubeValidation
from ...services import llm, reframe, youtube
from ...worker.queue import queued_count

router = APIRouter()


@router.get("/health")
def health():
    return {"ok": True}


@router.get("/system", response_model=SystemStatus, response_model_by_alias=True)
def system(db: Session = Depends(get_db)):
    s = get_settings()
    path, source = media.ffmpeg()
    ready, label = llm.configured()
    return SystemStatus(
        llm_provider=s.llm_provider,
        llm_ready=ready,
        llm_label=label,
        whisper_device=s.whisper_device,
        ffmpeg=path,
        ffmpeg_source=source,
        youtube_api_key=bool(s.youtube_api_key),
        youtube_media_fetch=s.youtube_media_fetch_enabled,
        anthropic_api_key=bool(s.anthropic_api_key),
        worker="embedded" if s.embedded_worker else "external",
        queued_jobs=queued_count(db),
        data_dir=str(s.data_dir),
        render_encoder=media.video_encoder(s.render_encoder) if path else "none",
        caption_burn_in=bool(path) and media.has_libass(),
        face_tracking=reframe.available(),
        music_dir=str(storage.music_dir()),
    )


@router.get("/music", response_model=list[MusicTrack], response_model_by_alias=True)
def music():
    """Background tracks: whatever audio files are in storage/music."""
    return [MusicTrack(id=p.name, name=p.stem.replace("_", " ").replace("-", " ")) for p in storage.music_tracks()]


@router.post("/sources/youtube/validate", response_model=YouTubeValidation, response_model_by_alias=True)
def validate_youtube(body: YouTubeValidateInput):
    return youtube.validate(body.url)
