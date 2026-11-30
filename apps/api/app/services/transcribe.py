"""Local speech-to-text with faster-whisper (word-level timestamps)."""

import glob
import logging
import os
import site
import threading
import wave
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..core.config import get_settings

log = logging.getLogger("iclipper.transcribe")

SR = 16000
CHUNK_SECONDS = 30 * 60  # bounded memory for multi-hour audio
_lock = threading.Lock()


def _add_cuda_dlls() -> None:
    """Make pip-installed NVIDIA runtime DLLs (nvidia-cublas-cu12, nvidia-cudnn-cu12) loadable on Windows."""
    if os.name != "nt":
        return
    for base in site.getsitepackages():
        for d in glob.glob(os.path.join(base, "nvidia", "*", "bin")):
            os.add_dll_directory(d)
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


@lru_cache
def load_model():
    """Returns (model, description). Tries the GPU first, then falls back to CPU."""
    _add_cuda_dlls()
    from faster_whisper import WhisperModel

    s = get_settings()
    attempts = []
    if s.whisper_device in ("auto", "cuda"):
        attempts.append(("cuda", "int8_float16", "large-v3-turbo"))
    if s.whisper_device in ("auto", "cpu"):
        attempts.append(("cpu", "int8", "small"))
    errors = []
    for device, compute, default_model in attempts:
        name = default_model if s.whisper_model == "auto" else s.whisper_model
        try:
            model = WhisperModel(name, device=device, compute_type=compute)
            # A tiny dry run surfaces missing CUDA libraries now rather than mid-video.
            list(model.transcribe(np.zeros(SR, dtype=np.float32))[0])
            log.info("whisper %s on %s (%s)", name, device, compute)
            return model, f"{name} on {device.upper()}"
        except Exception as e:  # noqa: BLE001 - try the next device
            log.warning("whisper %s on %s unavailable: %s", name, device, e)
            errors.append(f"{device}: {e}")
    raise RuntimeError("No usable Whisper model. " + " | ".join(errors))


def _quietest_cut(w: wave.Wave_read, around: int, search: int = 5 * SR) -> int:
    """Frame index of the quietest 0.1 s near `around`, so chunk cuts don't split words."""
    start = max(0, around - search)
    w.setpos(start)
    audio = np.frombuffer(w.readframes(2 * search), np.int16).astype(np.float32)
    hop = SR // 10
    if len(audio) < hop:
        return around
    rms = np.sqrt(np.add.reduceat(audio**2, np.arange(0, len(audio) - hop, hop)) / hop)
    return start + int(np.argmin(rms)) * hop


def transcribe(audio_path: Path, language: str, on_progress: Callable[[float], None]) -> dict:
    """Transcribe a 16 kHz mono WAV. Returns {"language", "model", "words": [{w, s, e}], "duration"}."""
    model, desc = load_model()
    words: list[dict] = []
    detected = None
    with wave.open(str(audio_path)) as w:
        total = w.getnframes()
        cuts = [0]
        while total - cuts[-1] > CHUNK_SECONDS * SR * 1.2:
            cuts.append(_quietest_cut(w, cuts[-1] + CHUNK_SECONDS * SR))
        cuts.append(total)
        for a, b in zip(cuts, cuts[1:]):
            w.setpos(a)
            chunk = np.frombuffer(w.readframes(b - a), np.int16).astype(np.float32) / 32768.0
            offset = a / SR
            with _lock:  # one transcription at a time on the GPU
                segments, info = model.transcribe(
                    chunk,
                    language=None if language in ("", "auto") else language,
                    word_timestamps=True,
                    vad_filter=True,
                    condition_on_previous_text=False,  # avoids repetition loops on long audio
                )
                detected = detected or info.language
                for seg in segments:
                    for wd in seg.words or []:
                        text = wd.word.strip()
                        if text:
                            words.append({"w": text, "s": round(offset + wd.start, 2), "e": round(offset + wd.end, 2)})
                    on_progress(min(0.999, (offset + seg.end) / (total / SR)))
    return {"language": detected or language, "model": desc, "duration": total / SR, "words": words}
