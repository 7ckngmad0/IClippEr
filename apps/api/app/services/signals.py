"""Non-LLM signals over the whole video: loudness, silence, speech rate, scene cuts."""

import re
import subprocess
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

from ..core.media import ffmpeg_exe

HOP = 0.5  # seconds per energy sample
CURVE_POINTS = 120


def energy(audio_path: Path, on_progress: Callable[[float], None] | None = None) -> np.ndarray:
    """RMS loudness in dBFS per 0.5 s, streamed so long files stay cheap on memory."""
    out: list[np.ndarray] = []
    with wave.open(str(audio_path)) as w:
        sr, total = w.getframerate(), w.getnframes()
        hop = int(sr * HOP)
        block = hop * 1200  # 10 minutes per read
        done = 0
        while chunk := w.readframes(block):
            a = np.frombuffer(chunk, np.int16).astype(np.float32) / 32768.0
            n = len(a) // hop
            if n:
                frames = a[: n * hop].reshape(n, hop)
                out.append(20 * np.log10(np.sqrt((frames**2).mean(axis=1)) + 1e-6))
            done += len(a)
            if on_progress:
                on_progress(done / max(total, 1))
    return np.concatenate(out) if out else np.zeros(0)


def scene_cuts(video_path: Path, threshold: float = 0.35) -> list[float]:
    """Approximate scene changes by comparing keyframes only (fast even for multi-hour video)."""
    cmd = [
        ffmpeg_exe(), "-hide_banner", "-nostats", "-skip_frame", "nokey", "-i", str(video_path),
        "-vf", f"scale=160:-2,select='gt(scene,{threshold})',showinfo", "-an", "-f", "null", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    return [round(float(t), 2) for t in re.findall(r"pts_time:([\d.]+)", proc.stderr)]


def analyze(audio_path: Path, video_path: Path | None, words: list[dict], duration: float, on_progress: Callable[[float], None]) -> dict:
    db = energy(audio_path, lambda f: on_progress(f * 0.7))
    voiced = db[db > -50]
    base = float(np.median(voiced)) if len(voiced) else -30.0
    spread = float(np.std(voiced)) if len(voiced) > 1 else 6.0
    z = (db - base) / max(spread, 1.0)

    # Downsampled curve (0..1) for the UI, covering the full video.
    if len(db):
        idx = np.linspace(0, len(db), CURVE_POINTS + 1).astype(int)
        seg = [float(db[a:b].max()) if b > a else base for a, b in zip(idx, idx[1:])]
        lo, hi = np.percentile(db, 5), max(np.percentile(db, 99.5), np.percentile(db, 5) + 1)
        curve = [round(float(np.clip((v - lo) / (hi - lo), 0, 1)), 3) for v in seg]
    else:
        curve = [0.0] * CURVE_POINTS

    # Loud moments: local maxima of smoothed z-score above 1.5 σ, at least 20 s apart.
    smooth = np.convolve(z, np.ones(5) / 5, mode="same") if len(z) > 5 else z
    peaks: list[dict] = []
    for i in np.argsort(-smooth):
        if smooth[i] < 1.5 or len(peaks) >= 200:
            break
        t = i * HOP
        if all(abs(t - p["t"]) > 20 for p in peaks):
            peaks.append({"t": round(t, 1), "z": round(float(smooth[i]), 2)})
    peaks.sort(key=lambda p: p["t"])

    # Silences ≥ 1.2 s (natural cut points).
    quiet = db < base - 2.2 * max(spread, 1.0)
    silences, run = [], None
    for i, q in enumerate(quiet):
        if q and run is None:
            run = i
        elif not q and run is not None:
            if (i - run) * HOP >= 1.2:
                silences.append([round(run * HOP, 1), round(i * HOP, 1)])
            run = None

    # Speech rate (words per minute) per minute of video.
    minutes = max(1, int(np.ceil(duration / 60)))
    wpm = np.zeros(minutes)
    for w in words:
        wpm[min(minutes - 1, int(w["s"] // 60))] += 1

    on_progress(0.75)
    cuts = scene_cuts(video_path) if video_path else []
    on_progress(1.0)
    return {
        "hop": HOP,
        "baseline_db": round(base, 2),
        "spread_db": round(spread, 2),
        "z": [round(float(v), 2) for v in z],
        "curve": curve,
        "peaks": peaks,
        "silences": silences,
        "wpm": wpm.astype(int).tolist(),
        "scene_cuts": cuts,
    }


def mean_z(sig: dict, start: float, end: float) -> float:
    z = sig["z"]
    a, b = int(start / sig["hop"]), max(int(start / sig["hop"]) + 1, int(end / sig["hop"]))
    window = z[a:b]
    return float(np.mean(window)) if window else 0.0


def peak_z(sig: dict, start: float, end: float) -> float:
    z = sig["z"]
    window = z[int(start / sig["hop"]) : max(int(start / sig["hop"]) + 1, int(end / sig["hop"]))]
    return float(max(window)) if window else 0.0
