from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

API_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=API_ROOT / ".env", extra="ignore")

    # Storage & database
    data_dir: Path = API_ROOT / "storage"
    database_url: str = ""  # defaults to sqlite in data_dir

    # YouTube
    youtube_api_key: str = ""
    # Download media straight from YouTube. Only for videos you own or are
    # licensed to use; otherwise import by uploading your copy of the file.
    youtube_media_fetch_enabled: bool = False
    youtube_max_height: int = 1080

    # Limits (personal sanity limits, not billing)
    max_upload_gb: float = 8
    max_source_hours: float = 6

    # Worker
    embedded_worker: bool = True  # run the job worker inside the API process
    job_max_attempts: int = 3
    job_stale_seconds: int = 120  # requeue running jobs without a heartbeat

    # Transcription (faster-whisper, runs locally)
    whisper_model: str = "auto"  # auto = large-v3-turbo on GPU, small on CPU
    whisper_device: str = "auto"  # auto | cuda | cpu

    # AI moment detection
    llm_provider: str = "gemini"  # gemini | anthropic | ollama
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_fallback_model: str = "gemini-3.5-flash-lite"  # used when the main model's quota is exhausted
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:4b"
    llm_window_seconds: int = 1200  # transcript window per candidate-mining call
    llm_min_score: int = 55  # clips scoring below this are dropped (quality over quantity)

    # Rendering
    render_encoder: str = "auto"  # auto = NVIDIA NVENC when it works, else libx264 | libx264

    # Concat (optional editor for finishing a clip by hand: github.com/jub0t/Concat)
    concat_path: str = ""  # empty = look in the usual install folders
    concat_projects_dir: Path | None = None  # empty = ~/Videos/IClippEr
    concat_mcp_mode: str = "auto"  # auto | window | headless (see Concat's docs/MCP.md)
    concat_open_after: bool = True  # open the project in Concat's window once it's built

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{(self.data_dir / 'iclipper.db').as_posix()}"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return s
