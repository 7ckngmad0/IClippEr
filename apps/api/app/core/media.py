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


def run(args: list[str], duration: float | None = None, on_progress: Callable[[float], None] | None = None, cwd: Path | None = None) -> None:
    """Run ffmpeg, reporting 0..1 progress from `-progress` output when duration is known."""
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-y", *args]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", cwd=cwd)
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


def _lists(flag: str) -> str:
    try:
        return subprocess.run([ffmpeg_exe(), "-hide_banner", flag], capture_output=True, text=True, errors="replace", timeout=20).stdout
    except (ApiError, OSError, subprocess.SubprocessError):
        return ""


@lru_cache
def has_libass() -> bool:
    """Burned-in captions need FFmpeg built with libass (the `subtitles` filter)."""
    return bool(re.search(r"^\s*\S*\s+subtitles\s", _lists("-filters"), re.M))


@lru_cache
def video_encoder(preference: str = "auto") -> str:
    """h264_nvenc when an NVIDIA GPU can actually encode, else libx264.

    FFmpeg lists NVENC even without a usable GPU, so a tiny test encode decides.
    """
    if preference in ("libx264", "cpu"):
        return "libx264"
    if "h264_nvenc" in _lists("-encoders"):
        test = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=s=256x256:d=0.2",
                "-c:v", "h264_nvenc", "-f", "null", "-"]
        try:
            if subprocess.run(test, capture_output=True, timeout=30).returncode == 0:
                return "h264_nvenc"
        except (OSError, subprocess.SubprocessError):
            pass
    return "libx264"


def encoder_args(encoder: str) -> list[str]:
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0", "-pix_fmt", "yuv420p"]
    # veryfast keeps exports quick; CRF 20 is visually clean for short clips.
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-profile:v", "high", "-pix_fmt", "yuv420p"]
