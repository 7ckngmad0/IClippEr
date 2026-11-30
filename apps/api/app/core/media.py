"""FFmpeg helpers. Uses ffmpeg on PATH when present, else the binary bundled by imageio-ffmpeg."""

import re
import shutil
import subprocess
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from .errors import ApiError


@lru_cache
def ffmpeg() -> tuple[str | None, str]:
    """Return (path, source) where source is "system", "bundled" or "missing"."""
    system = shutil.which("ffmpeg")
    if system:
        return system, "system"
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe(), "bundled"
    except Exception:
        return None, "missing"


def ffmpeg_exe() -> str:
    path, _ = ffmpeg()
    if not path:
        raise ApiError(500, "ffmpeg_missing", "FFmpeg isn't available. Install it or `pip install imageio-ffmpeg`.")
    return path


class MediaError(Exception):
    """A media file couldn't be read or converted (not retryable)."""


_DURATION = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")
_VIDEO = re.compile(r"Stream #\S+.*?: Video: (\w+).*?, (\d{2,5})x(\d{2,5})")
_FPS = re.compile(r"(\d+(?:\.\d+)?) fps")
_AUDIO = re.compile(r"Stream #\S+.*?: Audio: (\w+)")


def probe(path: Path) -> dict:
    """Read container info by parsing `ffmpeg -i` (works with the bundled binary, which has no ffprobe)."""
    out = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True, errors="replace").stderr
    d = _DURATION.search(out)
    if not d:
        raise MediaError("Couldn't read this file as a video. Is it a supported format (MP4, MOV, MKV, WebM)?")
    h, m, s = d.groups()
    info: dict = {"duration": int(h) * 3600 + int(m) * 60 + float(s), "has_video": False, "has_audio": False}
    if v := _VIDEO.search(out):
        info.update(has_video=True, vcodec=v.group(1), width=int(v.group(2)), height=int(v.group(3)))
        if f := _FPS.search(out[v.start() :]):
            info["fps"] = float(f.group(1))
    if a := _AUDIO.search(out):
        info.update(has_audio=True, acodec=a.group(1))
    return info


def run(args: list[str], duration: float | None = None, on_progress: Callable[[float], None] | None = None) -> None:
    """Run ffmpeg, reporting 0..1 progress from `-progress` output when duration is known."""
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-y", *args]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    assert proc.stdout
    for line in proc.stdout:
        if on_progress and duration and line.startswith("out_time_us="):
            try:
                on_progress(min(1.0, int(line.split("=", 1)[1]) / 1e6 / duration))
            except ValueError:
                pass
    stderr = proc.stderr.read() if proc.stderr else ""
    if proc.wait() != 0:
        raise MediaError(f"FFmpeg failed: {stderr.strip()[-400:] or 'unknown error'}")


def extract_audio(src: Path, dst: Path, duration: float, on_progress: Callable[[float], None] | None = None) -> None:
    """16 kHz mono PCM, the input format speech-to-text models expect."""
    tmp = dst.with_suffix(".tmp.wav")
    run(["-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(tmp)], duration, on_progress)
    tmp.replace(dst)


def thumbnail(src: Path, dst: Path, at: float) -> None:
    run(["-ss", f"{at:.2f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(dst)])
