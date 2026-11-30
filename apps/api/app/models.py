import secrets
from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .core.db import Base


def new_id() -> str:
    return secrets.token_urlsafe(8).replace("-", "a").replace("_", "b")


def utcnow() -> datetime:
    return datetime.now(UTC)


STAGES = ["ingest", "prepare", "transcribe", "analyze", "detect", "reframe"]


def initial_stages() -> list[dict]:
    return [{"stage": s, "status": "pending", "progress": 0.0, "detail": None} for s in STAGES]


class Upload(Base):
    __tablename__ = "uploads"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    file_name: Mapped[str] = mapped_column(String)
    path: Mapped[str] = mapped_column(String)  # relative to data_dir
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String, index=True)
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String)
    source_type: Mapped[str] = mapped_column(String)  # youtube | upload
    source_url: Mapped[str | None] = mapped_column(String, nullable=True)
    youtube_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    upload_id: Mapped[str | None] = mapped_column(String, nullable=True)
    source_hash: Mapped[str] = mapped_column(String, index=True)
    channel: Mapped[str | None] = mapped_column(String, nullable=True)
    duration_sec: Mapped[float] = mapped_column(Float, default=0)
    remote_thumbnail_url: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default="queued")
    progress: Mapped[float] = mapped_column(Float, default=0)
    stages: Mapped[list] = mapped_column(JSON, default=initial_stages)
    error: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    settings: Mapped[dict] = mapped_column(JSON)
    detected_category: Mapped[str | None] = mapped_column(String, nullable=True)
    summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    media: Mapped[dict] = mapped_column(JSON, default=dict)  # probe info + artifact paths
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    clips: Mapped[list["Clip"]] = relationship(back_populates="project", cascade="all, delete-orphan", passive_deletes=True)
    jobs: Mapped[list["Job"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)


class Job(Base):
    """Durable queue entry. The worker claims queued jobs atomically.

    kind="process" runs the analysis pipeline for a project; kind="render" exports one clip.
    """

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String, default="process", server_default="process")
    clip_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String, default="queued", index=True)  # queued|running|done|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Clip(Base):
    __tablename__ = "clips"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    rank: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(Text, default="")
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    score: Mapped[int] = mapped_column(Integer)
    scores: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(Text, default="")
    caption: Mapped[str] = mapped_column(Text, default="")
    hashtags: Mapped[list] = mapped_column(JSON, default=list)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    hook_line: Mapped[str] = mapped_column(Text, default="")
    words: Mapped[list] = mapped_column(JSON, default=list)
    edit: Mapped[dict] = mapped_column(JSON, default=dict)
    render_status: Mapped[str] = mapped_column(String, default="none")  # none|queued|rendering|ready|failed
    render_progress: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    render_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    render_path: Mapped[str | None] = mapped_column(String, nullable=True)  # relative to data_dir
    render_hash: Mapped[str | None] = mapped_column(String, nullable=True)  # edit state the file was made from
    preview_base: Mapped[float] = mapped_column(Float, default=0)
    preview_duration: Mapped[float] = mapped_column(Float, default=0)

    project: Mapped[Project] = relationship(back_populates="clips")
