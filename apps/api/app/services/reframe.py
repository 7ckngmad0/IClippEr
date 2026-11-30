"""Speaker-aware reframing for vertical and square exports.

Frames are sampled a few times per second, faces are found with OpenCV's YuNet
detector (Haar cascade as a fallback), and the main subject's position becomes a
camera path. The camera holds still inside a dead zone, pans smoothly when the
subject drifts, and cuts when the subject jumps (a different speaker on screen).
"""

import logging
import subprocess
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..core.media import ffmpeg_exe

log = logging.getLogger("iclipper.reframe")

MODEL = Path(__file__).resolve().parents[1] / "assets" / "models" / "face_detection_yunet_2023mar.onnx"
SAMPLE_FPS = 5
SAMPLE_W = 480


class _Detector:
    def __init__(self, w: int, h: int):
        import cv2

        self.cv2 = cv2
        self.yunet = None
        try:
            self.yunet = cv2.FaceDetectorYN.create(str(MODEL), "", (w, h), score_threshold=0.6, nms_threshold=0.3, top_k=20)
        except Exception as e:  # noqa: BLE001 - fall back to the cascade that ships with OpenCV
            log.warning("YuNet unavailable (%s); using Haar cascade", e)
            self.haar = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")

    def faces(self, frame: np.ndarray) -> list[tuple[float, float, float, float, float]]:
        """[(cx, cy, w, h, score)] in pixels."""
        if self.yunet is not None:
            _, found = self.yunet.detect(frame)
            if found is None:
                return []
            return [(f[0] + f[2] / 2, f[1] + f[3] / 2, f[2], f[3], float(f[14])) for f in found]
        gray = self.cv2.cvtColor(frame, self.cv2.COLOR_BGR2GRAY)
        found = self.haar.detectMultiScale(gray, 1.1, 5, minSize=(24, 24))
        return [(x + w / 2, y + h / 2, w, h, 0.8) for x, y, w, h in found]


@lru_cache
def available() -> bool:
    try:
        import cv2  # noqa: F401

        return True
    except ImportError:
        return False


def subject_track(src: Path, start: float, dur: float, src_w: int, src_h: int, on_progress: Callable[[float], None] | None = None) -> list[float | None]:
    """Horizontal centre (0..1) of the main face in each sample, None where no face was found."""
    w = SAMPLE_W
    h = max(2, round(SAMPLE_W * src_h / src_w / 2) * 2)
    cmd = [
        ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-i", str(src), "-t", f"{dur:.3f}",
        "-vf", f"fps={SAMPLE_FPS},scale={w}:{h}", "-an", "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1",
    ]
    det = _Detector(w, h)
    total = max(1, int(dur * SAMPLE_FPS))
    out: list[float | None] = []
    tracks: list[dict] = []  # faces followed across samples: {x, talk, patch, seen}
    following: float | None = None
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        assert proc.stdout
        size = w * h * 3
        while raw := proc.stdout.read(size):
            if len(raw) < size:
                break
            frame = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
            gray = frame.mean(axis=2)
            faces = []
            for cx, cy, fw, fh, score in det.faces(frame):
                patch = _mouth(gray, cx, cy, fw, fh)
                tr = min((t for t in tracks if abs(t["x"] - cx / w) < 0.08), key=lambda t: abs(t["x"] - cx / w), default=None)
                motion = float(np.abs(patch - tr["patch"]).mean()) if tr is not None and patch is not None and tr["patch"] is not None else 0.0
                if tr is None:
                    tr = {"x": cx / w, "talk": 0.0, "patch": None}
                    tracks.append(tr)
                # Lip movement between samples is the talking signal; smoothed so one noisy frame doesn't flip it.
                tr.update(x=cx / w, talk=0.65 * tr["talk"] + 0.35 * min(1.0, motion / 12), patch=patch, seen=len(out))
                faces.append((cx / w, fw * fh / (w * h), score, tr["talk"]))
            tracks[:] = [t for t in tracks if len(out) - t.get("seen", 0) <= SAMPLE_FPS * 2]  # forget faces gone for 2 s
            best, best_score = None, 0.0
            for x, area, score, talk in faces:
                s = np.sqrt(area) * score * (0.35 + 1.65 * talk)  # the person talking beats the biggest face
                if following is not None and abs(x - following) < 0.08:
                    s *= 1.25  # stick with whoever we're already following
                if s > best_score:
                    best, best_score = x, s
            out.append(best)
            if best is not None:
                following = best
            if on_progress:
                on_progress(min(1.0, len(out) / total))
    return out


def _mouth(gray: np.ndarray, cx: float, cy: float, fw: float, fh: float) -> np.ndarray | None:
    """Lower-face patch (mouth and jaw), normalized to a fixed size and brightness."""
    x0, x1 = int(cx - fw * 0.3), int(cx + fw * 0.3)
    y0, y1 = int(cy + fh * 0.05), int(cy + fh * 0.5)
    if x0 < 0 or y0 < 0 or x1 > gray.shape[1] or y1 > gray.shape[0] or x1 - x0 < 6 or y1 - y0 < 4:
        return None
    region = gray[y0:y1, x0:x1]
    ys = np.linspace(0, region.shape[0] - 1, 12).astype(int)
    xs = np.linspace(0, region.shape[1] - 1, 16).astype(int)
    small = region[np.ix_(ys, xs)]
    return (small - small.mean()) / (small.std() + 8) * 32


def camera_path(track: list[float | None], crop_frac: float, fallback: float = 0.5) -> list[float]:
    """Turn raw subject positions into a steady crop centre (0..1) per sample."""
    half = crop_frac / 2
    clamp = lambda x: min(1 - half, max(half, x))  # noqa: E731
    if not any(x is not None for x in track):
        return [clamp(fallback)] * len(track)
    # Fill gaps: hold the last seen position (or the first one, for leading gaps).
    first = next(x for x in track if x is not None)
    filled, last = [], first
    for x in track:
        last = x if x is not None else last
        filled.append(last)

    dead = crop_frac * 0.12  # small moves inside the frame don't move the camera
    jump = crop_frac * 0.6  # subject far outside the current framing: cut instead of panning
    # Start where the subject is for most of the first second: the very first sample has
    # no lip-motion history yet, so it tends to pick the biggest face rather than the speaker.
    cam = clamp(float(np.median(filled[: SAMPLE_FPS])))
    path, pending = [], 0
    for x in filled:
        target = clamp(x)
        d = target - cam
        if abs(d) > jump:
            pending += 1
            if pending >= 4:  # confirmed for 0.8 s: a real switch, not a stray detection or a short interjection
                cam, pending = target, 0
        else:
            pending = 0
            if abs(d) > dead:
                cam += (d - dead * np.sign(d)) * 0.3
        path.append(float(cam))
    return path


def sendcmd_script(path: list[float], crop_w: int, src_w: int, filter_name: str = "rf", step: float = 1 / 15) -> tuple[str, int]:
    """FFmpeg sendcmd file that moves the crop window, plus its initial x.

    Between samples the position is interpolated so pans are smooth; a large jump
    between two samples is a cut and is applied at once.
    """
    to_px = lambda c: int(round(min(src_w - crop_w, max(0, c * src_w - crop_w / 2))))  # noqa: E731
    if not path:
        return "", to_px(0.5)
    lines, last_px = [], None
    dt = 1 / SAMPLE_FPS
    for i, c in enumerate(path):
        nxt = path[i + 1] if i + 1 < len(path) else c
        cut = abs(nxt - c) * src_w > crop_w * 0.3
        n = 1 if cut else max(1, round(dt / step))
        for k in range(n):
            px = to_px(c + (nxt - c) * k / n)
            if px != last_px:
                lines.append(f"{i * dt + k * dt / n:.3f} crop@{filter_name} x {px};")
                last_px = px
    return "\n".join(lines) + "\n", to_px(path[0])
