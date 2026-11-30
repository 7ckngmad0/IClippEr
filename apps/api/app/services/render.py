"""Exports one clip to MP4: cut, reframe, captions, branding and audio in a single FFmpeg pass."""

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from ..core import media, storage
from ..core.config import get_settings
from . import captions, reframe

log = logging.getLogger("iclipper.render")

RENDER_VERSION = 1  # bump when output changes, so existing exports count as outdated
SIZES = {"9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1920, 1080)}
LOUDNESS = "loudnorm=I=-14:TP=-1.5:LRA=11"  # what TikTok/Shorts/Reels normalize to


def measure_loudness(inputs: list[str], graph: list[str], last: str) -> str | None:
    """First pass of two-pass loudnorm: measure the clip's own audio so the second pass
    lands exactly on target with linear gain (single-pass undershoots on short clips).
    Returns the loudnorm filter to use, or None for silence."""
    cmd = [media.ffmpeg_exe(), "-hide_banner", "-nostats", *inputs, "-filter_complex",
           ";".join([*graph, f"[{last}]{LOUDNESS}:print_format=json[m]"]), "-map", "[m]", "-f", "null", "-"]
    try:
        err = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=300).stderr
        m = json.loads(re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", err)[-1])
    except (IndexError, ValueError, OSError, subprocess.SubprocessError):
        return LOUDNESS  # couldn't measure: fall back to single pass
    if "inf" in m["input_i"] or float(m["input_i"]) < -60:
        return None
    return (f"{LOUDNESS}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
            f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")


def render_hash(edit: dict, words: list[dict], start: float, end: float) -> str:
    """Fingerprint of everything that affects the exported file."""
    payload = json.dumps({"v": RENDER_VERSION, "edit": edit, "words": words, "range": [start, end]}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(payload.encode()).hexdigest()[:16]


def crop_box(src_w: int, src_h: int, out_w: int, out_h: int) -> tuple[int, int, bool]:
    """Largest window with the output's aspect ratio. Returns (w, h, pans_horizontally)."""
    target = out_w / out_h
    if src_w / src_h > target + 1e-3:
        return min(src_w, round(src_h * target / 2) * 2), src_h, True
    return src_w, min(src_h, round(src_w / target / 2) * 2), False


def _fonts_arg(work: Path) -> str:
    """Path to the bundled fonts as FFmpeg can read it inside a filtergraph (relative, no special characters)."""
    try:
        rel = os.path.relpath(captions.FONTS_DIR, work).replace("\\", "/")
        if not any(c in rel for c in "':,;[]\\ "):
            return rel
    except ValueError:  # different drive on Windows
        pass
    shutil.copytree(captions.FONTS_DIR, work / "fonts", dirs_exist_ok=True)
    return "fonts"


def render(*, src: Path, probe: dict, edit: dict, words: list[dict], title: str, out: Path, work: Path, on_progress: Callable[[float], None]) -> dict:
    """Render a clip. `work` is an empty scratch folder; FFmpeg runs inside it so filter paths stay simple."""
    start, end = float(edit["trimStart"]), float(edit["trimEnd"])
    dur = end - start
    if dur < 1:
        raise media.MediaError("The clip is too short to export.")
    out_w, out_h = SIZES.get(edit.get("aspectRatio", "9:16"), SIZES["9:16"])
    src_w, src_h = int(probe.get("width") or 0), int(probe.get("height") or 0)
    has_video = probe.get("has_video") and src_w and src_h
    info: dict = {"encoder": media.video_encoder(get_settings().render_encoder), "reframe": "none"}

    inputs = ["-ss", f"{start:.3f}", "-i", str(src), "-t", f"{dur:.3f}"]
    vf: list[str] = []
    track_share = 0.0
    if has_video:
        cw, ch, pans = crop_box(src_w, src_h, out_w, out_h)
        if pans and cw < src_w:
            x0 = None
            if edit.get("autoReframe", True) and reframe.available():
                track_share = 0.25
                track = reframe.subject_track(src, start, dur, src_w, src_h, lambda f: on_progress(f * track_share))
                if any(t is not None for t in track):
                    path = reframe.camera_path(track, cw / src_w, float(edit.get("cropX", 0.5)))
                    script, x0 = reframe.sendcmd_script(path, cw, src_w)
                    (work / "reframe.cmd").write_text(script, encoding="utf-8")
                    vf.append("sendcmd=f=reframe.cmd")
                    info["reframe"] = "faces"
            if x0 is None:
                x0 = round(min(src_w - cw, max(0, float(edit.get("cropX", 0.5)) * src_w - cw / 2)))
                info["reframe"] = "manual"
            vf.append(f"crop@rf={cw}:{ch}:{x0}:0")
        elif not pans and ch < src_h:
            vf.append(f"crop={cw}:{ch}:0:{(src_h - ch) // 2}")
        vf += [f"scale={out_w}:{out_h}:flags=lanczos", "setsar=1"]
        if (probe.get("fps") or 30) > 60:
            vf.append("fps=60")

        overlays = edit.get("captionsEnabled", True) or edit.get("progressBar") or edit.get("watermark")
        if overlays:
            if not media.has_libass():
                raise media.MediaError("This FFmpeg build can't draw captions (it lacks libass). Install a full FFmpeg build, or turn captions, watermark and progress bar off.")
            ass = captions.build_ass(words=words, edit=edit, start=start, end=end, width=out_w, height=out_h)
            (work / "overlay.ass").write_text(ass, encoding="utf-8")
            vf.append(f"subtitles=overlay.ass:fontsdir={_fonts_arg(work)}")

    # Audio: volume, optional music bed, loudness normalization, tiny fades so cuts don't click.
    af: list[str] = []
    graph: list[str] = []
    music = storage.music_track(edit["musicTrackId"]) if edit.get("musicTrackId") else None
    has_audio = probe.get("has_audio")
    if has_audio or music:
        voice = 0.0 if edit.get("muted") else float(edit.get("volume", 1))
        if has_audio:
            graph.append(f"[0:a]aresample=48000,volume={voice:.2f}[voice]")
        if music:
            inputs += ["-stream_loop", "-1", "-i", str(music)]
            graph.append(f"[1:a]aresample=48000,volume={float(edit.get('musicVolume', 0.15)):.2f}[music]")
        if has_audio and music:
            graph.append("[voice][music]amix=inputs=2:duration=first:dropout_transition=0,volume=2[mix]")
            last = "mix"
        else:
            last = "voice" if has_audio else "music"
        if edit.get("normalizeAudio", True) and (voice > 0 or music):
            if norm := measure_loudness([*inputs, "-t", f"{dur:.3f}"], graph, last):
                af.append(norm)
        af += ["aresample=48000", f"afade=t=in:d=0.04,afade=t=out:st={max(0, dur - 0.08):.3f}:d=0.08", f"atrim=0:{dur:.3f}"]
        graph.append(f"[{last}]{','.join(af)}[aout]")

    if has_video:
        graph.insert(0, f"[0:v]{','.join(vf)}[vout]")
    args = [*inputs, "-filter_complex", ";".join(graph)]
    if has_video:
        args += ["-map", "[vout]", *media.encoder_args(info["encoder"])]
    if graph and graph[-1].endswith("[aout]"):
        args += ["-map", "[aout]", "-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    tmp = work / "out.mp4"
    args += ["-t", f"{dur:.3f}", "-map_metadata", "-1", "-metadata", f"title={title[:200]}", "-movflags", "+faststart", tmp.name]

    try:
        media.run(args, dur, lambda f: on_progress(track_share + f * (1 - track_share)), cwd=work)
    except media.MediaError:
        if info["encoder"] != "h264_nvenc":
            raise
        log.warning("NVENC encode failed; retrying on the CPU")
        info["encoder"] = "libx264"
        i = args.index("h264_nvenc") - 1
        args[i : i + len(media.encoder_args("h264_nvenc"))] = media.encoder_args("libx264")
        media.run(args, dur, lambda f: on_progress(track_share + f * (1 - track_share)), cwd=work)

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp.replace(out)
    info["size"] = out.stat().st_size
    return info
