"""Request/response schemas. Serialized in camelCase to match apps/web/src/lib/api/types.ts."""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class Schema(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


Category = Literal["auto", "gaming", "podcast", "comedy", "education", "reaction", "storytelling"]
AspectRatio = Literal["9:16", "16:9", "1:1"]


class ProjectSettings(Schema):
    clip_count: int = Field(ge=1, le=50)
    clip_duration: Literal[15, 30, 45, 60, 90]
    aspect_ratio: AspectRatio
    category: Category
    caption_style_id: str
    language: str = "auto"


class YouTubeSource(Schema):
    type: Literal["youtube"]
    url: str


class UploadSource(Schema):
    type: Literal["upload"]
    upload_id: str
    file_name: str
    # Set when the upload is the authorized copy of a YouTube video, so its metadata is kept.
    youtube_url: str | None = None


class CreateProjectInput(Schema):
    source: Annotated[YouTubeSource | UploadSource, Field(discriminator="type")]
    settings: ProjectSettings


class StageProgress(Schema):
    stage: str
    status: Literal["pending", "running", "done", "failed", "skipped"]
    progress: float
    detail: str | None = None


class ProjectError(Schema):
    code: str
    message: str
    retryable: bool


class ProjectOut(Schema):
    id: str
    title: str
    source_type: str
    source_url: str | None
    thumbnail_url: str | None
    channel: str | None
    duration_sec: float
    status: str
    progress: float
    stages: list[StageProgress]
    error: ProjectError | None
    settings: ProjectSettings
    detected_category: str | None
    clip_count: int
    top_score: int | None
    summary: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime


class ClipOut(Schema):
    id: str
    project_id: str
    rank: int
    title: str
    description: str
    start: float
    end: float
    score: int
    scores: dict[str, int]
    reason: str
    caption: str
    hashtags: list[str]
    tags: list[str]
    hook_line: str
    words: list[dict[str, Any]]
    edit: dict[str, Any]
    render_status: str
    render_progress: float = 0
    render_error: str | None = None
    download_url: str | None = None
    preview_base: float
    preview_duration: float


class ClipPatch(Schema):
    title: str | None = None
    caption: str | None = None
    hashtags: list[str] | None = None
    edit: dict[str, Any] | None = None


class YouTubeValidateInput(Schema):
    url: str


class YouTubeValidation(Schema):
    video_id: str
    title: str
    channel: str
    duration_sec: float
    thumbnail_url: str
    processable: bool
    media_access: Literal["fetch", "upload_required"]
    reasons: list[str]


class UploadOut(Schema):
    upload_id: str
    file_name: str
    size: int
    duplicate_of: str | None = None  # an existing project with the same file


class SystemStatus(Schema):
    ffmpeg: str | None
    ffmpeg_source: Literal["system", "bundled", "missing"]
    youtube_api_key: bool
    youtube_media_fetch: bool
    anthropic_api_key: bool
    llm_provider: str
    llm_ready: bool
    llm_label: str
    whisper_device: str
    worker: Literal["embedded", "external"]
    queued_jobs: int
    data_dir: str
    render_encoder: str
    caption_burn_in: bool
    face_tracking: bool
    music_dir: str


class MusicTrack(Schema):
    id: str
    name: str
