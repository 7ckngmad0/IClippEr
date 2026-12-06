"""Hands a clip to Concat (https://github.com/jub0t/Concat) for finishing touches.

IClippEr finds the moment, trims it, works out the face-tracking crop and the
word timings. This module rebuilds that as a Concat project: the source video
trimmed to the clip, the crop as scale plus offsetX keyframes, the captions as
real Concat captions (each word timed, so the spoken word lights up), the
voice volume and the music bed. Then it opens the project in Concat's window.

It talks to Concat's built-in MCP server (`concat --mcp`), newline-delimited
JSON-RPC 2.0 over stdin/stdout. Concat runs as its own program and nothing of
its code is copied here, so its AGPL licence stays with Concat.

Not carried over: loudness normalization (Concat's export has no LUFS target),
the watermark and the progress bar. Export from Concat when you're done.
"""

import json
import logging
import os
import queue
import re
import shutil
import subprocess
import threading
from pathlib import Path

from ..core.config import get_settings
from . import captions, reframe
from .render import SIZES, crop_box

log = logging.getLogger("iclipper.concat")

PROTOCOL = "2025-06-18"
CALL_TIMEOUT = 180.0
CONCAT_FONTS = {"Montserrat", "Inter", "Bebas Neue"}  # caption fonts IClippEr and Concat both have
MOTION = {"pop": "pop", "bounce": "bounce"}  # IClippEr caption animations Concat can do per word
CAPTION_Y = {"top": -0.33, "middle": 0.0, "bottom": 0.27}  # caption centre, as a fraction of frame height from the middle


class ConcatUnavailable(Exception):
    """Concat isn't installed, or isn't where the settings say."""


class ConcatError(Exception):
    """Concat refused something or stopped answering."""


def find_concat() -> Path | None:
    """The Concat binary: CONCAT_PATH when set, else the usual install locations."""
    configured = get_settings().concat_path.strip().strip('"')
    if configured:
        p = Path(os.path.expandvars(configured)).expanduser()
        return p if p.is_file() else None
    candidates = []
    if local := os.environ.get("LOCALAPPDATA"):
        candidates.append(Path(local) / "Programs" / "Concat" / "concat.exe")
    for env in ("ProgramFiles", "ProgramW6432"):
        if base := os.environ.get(env):
            candidates.append(Path(base) / "Concat" / "concat.exe")
    candidates += [Path("/Applications/Concat.app/Contents/MacOS/concat"), Path("/usr/bin/concat")]
    if found := shutil.which("concat"):
        candidates.append(Path(found))
    return next((c for c in candidates if c.is_file()), None)


def projects_dir() -> Path:
    d = get_settings().concat_projects_dir or Path.home() / "Videos" / "IClippEr"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _argv(exe: Path, *args: str) -> list[str]:
    return [str(exe), *args]


def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


class McpClient:
    """Just enough of an MCP client to call Concat's tools."""

    def __init__(self, exe: Path, mode: str = "auto", roots: list[Path] | None = None, log_file: Path | None = None):
        env = dict(os.environ)
        if roots:
            env["CONCAT_MCP_ROOTS"] = os.pathsep.join(str(r) for r in roots)
        self._err = open(log_file, "ab") if log_file else subprocess.DEVNULL  # noqa: SIM115 - closed in close()
        try:
            self.proc = subprocess.Popen(
                _argv(exe, "--mcp", mode), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._err,
                env=env, creationflags=_no_window(),
            )  # binary pipes: text mode on Windows would turn each "\n" into "\r\n"
        except OSError as e:
            self._close_log()
            raise ConcatUnavailable(f"Couldn't start Concat ({e}).") from e
        self._lines: queue.Queue[bytes | None] = queue.Queue()
        threading.Thread(target=self._read, name="concat-mcp", daemon=True).start()
        self._next_id = 0
        self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "IClippEr", "version": "1"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _read(self) -> None:
        assert self.proc.stdout
        for line in self.proc.stdout:
            self._lines.put(line)
        self._lines.put(None)

    def _send(self, msg: dict) -> None:
        assert self.proc.stdin
        try:
            self.proc.stdin.write(json.dumps(msg).encode("utf-8") + b"\n")
            self.proc.stdin.flush()
        except OSError as e:
            raise ConcatError("Concat closed unexpectedly.") from e

    def request(self, method: str, params: dict) -> dict:
        self._next_id += 1
        rid = self._next_id
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        while True:
            try:
                line = self._lines.get(timeout=CALL_TIMEOUT)
            except queue.Empty:
                raise ConcatError(f"Concat didn't answer {method} in time.") from None
            if line is None:
                raise ConcatError("Concat closed unexpectedly. Check that the installed version supports --mcp (0.2.13 or newer).")
            try:
                msg = json.loads(line)
            except ValueError:
                continue  # stdout should carry only protocol, but don't choke on stray text
            if msg.get("id") != rid:
                continue  # notifications (progress) and anything else
            if "error" in msg:
                raise ConcatError(f"{method}: {msg['error'].get('message', msg['error'])}")
            return msg.get("result") or {}

    def tool(self, tool: str, /, **arguments) -> dict:
        """Calls a tool; returns its structured result, raising on a refusal."""
        result = self.request("tools/call", {"name": tool, "arguments": arguments})
        if result.get("isError"):
            text = " ".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
            raise ConcatError(f"{tool}: {text or 'refused'}")
        return result.get("structuredContent") or {}

    def _close_log(self) -> None:
        if self._err not in (None, subprocess.DEVNULL):
            self._err.close()

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()
        finally:
            self._close_log()


# ---------- turning IClippEr's edit into Concat's numbers ----------


def fit_factor(src_w: int, src_h: int, out_w: int, out_h: int) -> float:
    """Concat's scale 1 fits the whole picture in the frame; this is how many frame pixels one source pixel is then."""
    return min(out_w / src_w, out_h / src_h)


def offset_for(centre: float, src_w: int, crop_w: int) -> float:
    """offsetX (fraction of frame width) that puts source x `centre` (0..1) in the middle of the frame,
    once the picture is scaled so `crop_w` source pixels span the frame."""
    return (0.5 - centre) * src_w / crop_w


def offset_keys(path: list[float], dur: float, src_w: int, crop_w: int, sample_fps: int = reframe.SAMPLE_FPS) -> list[tuple[float, float]]:
    """Camera path -> (at, offsetX) keyframes, `at` a fraction of the clip.

    Holds collapse to their two ends, pans keep every sample, and a cut (a jump the
    renderer would apply at once) gets a hold key one frame before it so Concat
    doesn't slide across.
    """
    if not path or dur <= 0:
        return []
    dt = 1 / sample_fps
    vals = [offset_for(c, src_w, crop_w) for c in path]
    keys: list[tuple[float, float]] = []
    for i, v in enumerate(vals):
        t = i * dt
        if t > dur:
            break
        prev = vals[i - 1] if i else None
        nxt = vals[i + 1] if i + 1 < len(vals) else None
        if prev is not None and abs(path[i] - path[i - 1]) * src_w > crop_w * 0.3:  # same rule as sendcmd_script
            keys.append((max(0.0, t - 1 / 30), prev))
            keys.append((t, v))
        elif prev is None or nxt is None or abs(v - prev) > 1e-6 or abs(nxt - v) > 1e-6:
            keys.append((t, v))
    if keys[-1][0] < dur and len(keys) > 1:
        keys.append((dur, keys[-1][1]))
    out, last_at = [], -1.0
    for t, v in keys:
        at = round(min(1.0, max(0.0, t / dur)), 5)
        if at <= last_at:
            out[-1] = (out[-1][0], round(v, 5))
            continue
        out.append((at, round(v, 5)))
        last_at = at
    return out


def caption_cues(words: list[dict], edit: dict, start: float, end: float, out_w: int, out_h: int) -> tuple[list[dict], dict, dict | None]:
    """IClippEr's caption lines as Concat captions.

    Returns (cues, style, word_looks). Each cue has start/end/text on the clip's
    timeline and `words`: Concat TimedWords (seconds into the caption, character spans).
    """
    st = captions.style_for(edit.get("captionStyleId", "bold-pop"))
    groups = [g for g in captions.group_words(words, st["per_line"], edit.get("wordOverrides")) if g["end"] > start and g["start"] < end]
    cues = []
    for gi, g in enumerate(groups):
        show = max(start, g["start"] - 0.05)
        hide = min(end, g["end"] + 0.25, groups[gi + 1]["start"] - 0.05 if gi + 1 < len(groups) else end)
        if hide - show < 0.05:
            continue
        text, timed = "", []
        for w in g["words"]:
            word = str(w["w"]).strip()
            if not word:
                continue
            if text:
                text += " "
            timed.append({"start": round(max(0.0, w["s"] - show), 3), "end": round(max(0.0, w["e"] - show), 3),
                          "from": len(text), "to": len(text) + len(word)})
            text += word
        if text:
            cues.append({"start": round(show - start, 3), "end": round(hide - start, 3), "text": text, "words": timed})

    family = edit.get("fontFamily") or "Montserrat"
    size_px = float(edit.get("captionSize", 64))  # CSS px at 1080 wide
    style = {
        "fontFamily": family if family in CONCAT_FONTS else "Montserrat",
        "fontWeight": st["weight"],
        "fontSize": round(size_px * (out_w / 1080) * 0.7 / out_h, 4),  # Concat sizes text by cap height, IClippEr by em
        "color": edit.get("captionColor") or st["color"],
        "textCase": "upper" if st["upper"] else "original",
        "shadow": bool(st["shadow"]),
    }
    if st.get("box"):
        style["background"] = st["box"]
    highlight = edit.get("highlightColor") or st["highlight"]
    looks: dict | None = None
    if highlight.lower() != style["color"].lower() or st["anim"] in MOTION:
        looks = {"spoken": {"color": highlight}}
        if st["anim"] == "karaoke":
            looks["said"] = {"color": highlight}
        if st["anim"] in MOTION:
            looks["spoken"]["scale"] = 1.12
            looks["motion"] = {"kind": MOTION[st["anim"]], "seconds": 0.15}
    return cues, style, looks


def _project_name(rank: int, title: str, clip_id: str) -> str:
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title).strip(" .")[:50] or "clip"
    return f"{rank:02d} {safe} ({clip_id[:6]})"


def _free_name(parent: Path, name: str) -> str:
    if not (parent / name).exists():
        return name
    n = 2
    while (parent / f"{name} {n}").exists():
        n += 1
    return f"{name} {n}"


def _clip(summary: dict, clip_id: str) -> dict:
    for c in (summary.get("timeline") or {}).get("clips", []):
        if c.get("id") == clip_id:
            return c
    raise ConcatError("Concat didn't report the clip it just placed.")


def _batch(mcp: McpClient, path: str, commands: list[dict]) -> dict:
    return mcp.tool("edit_apply", path=path, command={"op": "batch", "commands": commands})


# ---------- the handoff ----------


def send(*, src: Path, probe: dict, edit: dict, words: list[dict], title: str, rank: int, clip_id: str,
         music: Path | None = None, open_window: bool | None = None) -> dict:
    """Build a Concat project for one clip and (optionally) open it. Returns what was done."""
    settings = get_settings()
    exe = find_concat()
    if exe is None:
        raise ConcatUnavailable(
            "Concat isn't installed (or CONCAT_PATH in apps/api/.env points somewhere else). "
            "Get it from github.com/jub0t/Concat/releases."
        )
    open_window = settings.concat_open_after if open_window is None else open_window

    start, end = float(edit["trimStart"]), float(edit["trimEnd"])
    dur = end - start
    out_w, out_h = SIZES.get(edit.get("aspectRatio", "9:16"), SIZES["9:16"])
    src_w, src_h = int(probe.get("width") or 0), int(probe.get("height") or 0)
    has_video = bool(probe.get("has_video") and src_w and src_h)

    parent = projects_dir()
    name = _free_name(parent, _project_name(rank, title, clip_id))
    path = str(parent / name)
    notes: list[str] = []
    result = {"projectPath": path, "opened": False, "reframe": "none", "captions": 0, "notes": notes}

    mcp = McpClient(exe, settings.concat_mcp_mode, roots=[parent], log_file=parent / "concat-mcp.log")
    try:
        rate = probe.get("fps") or 30
        rate = min(rate, 60)
        rate_num, rate_den = (30000, 1001) if abs(rate - 29.97) < 0.02 else (round(rate), 1)
        mcp.tool("project_create", location=str(parent), name=name,
                 video={"width": out_w, "height": out_h, "rateNum": rate_num, "rateDen": rate_den})

        media_id = mcp.tool("media_import", path=path, file=str(src)).get("createdId")
        if not media_id:
            raise ConcatError("Concat didn't import the source video.")
        placed = mcp.tool("clips_add_sequence", path=path, mediaIds=[media_id], start=0.0)
        vid = placed.get("createdId")
        if not vid:
            raise ConcatError("Concat didn't place the source video.")
        full = float(_clip(placed, vid)["duration"])

        # Trim to the clip: the tail first (nothing moves), then the head with ripple so it starts at 0.
        if full - end > 0.01:
            mcp.tool("clip_trim", path=path, clipId=vid, edge="end", delta=-(full - end), ripple=False)
        if start > 0.01:
            mcp.tool("clip_trim", path=path, clipId=vid, edge="start", delta=start, ripple=True)
        c = _clip(mcp.tool("timeline_read", path=path), vid)
        if abs(float(c["start"])) > 0.01:
            mcp.tool("clips_move", path=path, moves=[{"clipId": vid, "start": 0.0, "trackId": c["track"]}])

        # Crop -> scale + offset (+ offsetX keyframes for the face-tracking camera).
        if has_video:
            cw, ch, pans = crop_box(src_w, src_h, out_w, out_h)
            f = fit_factor(src_w, src_h, out_w, out_h)
            if pans and cw < src_w:
                scale = out_w / (f * cw)
                path_pts: list[float] = []
                if edit.get("autoReframe", True) and reframe.available():
                    track = reframe.subject_track(src, start, dur, src_w, src_h)
                    if any(t is not None for t in track):
                        path_pts = reframe.camera_path(track, cw / src_w, float(edit.get("cropX", 0.5)))
                keys = offset_keys(path_pts, dur, src_w, cw) if path_pts else []
                if len({v for _, v in keys}) > 1:
                    mcp.tool("clip_transform", path=path, clipId=vid, scale=round(scale, 5), offsetX=keys[0][1])
                    _batch(mcp, path, [{"op": "setClipKey", "clipId": vid, "property": "offsetX", "at": at, "value": v} for at, v in keys])
                    result["reframe"] = "faces"
                else:
                    centre = path_pts[0] if path_pts else min(1 - cw / src_w / 2, max(cw / src_w / 2, float(edit.get("cropX", 0.5))))
                    mcp.tool("clip_transform", path=path, clipId=vid, scale=round(scale, 5), offsetX=round(offset_for(centre, src_w, cw), 5))
                    result["reframe"] = "faces" if path_pts else "manual"
            elif not pans and ch < src_h:
                mcp.tool("clip_transform", path=path, clipId=vid, scale=round(out_h / (f * ch), 5), offsetX=0.0, offsetY=0.0)
                result["reframe"] = "center"

        # Voice volume.
        voice = 0.0 if edit.get("muted") else float(edit.get("volume", 1))
        if abs(voice - 1) > 1e-3:
            mcp.tool("clip_update", path=path, clipId=vid, patch={"volume": voice, "muted": voice == 0})

        # Captions, then each one's word timings so the spoken word lights up like in IClippEr.
        if has_video and edit.get("captionsEnabled", True) and words:
            cues, style, looks = caption_cues(words, edit, start, end, out_w, out_h)
            if cues:
                added = mcp.tool("captions_add", path=path, style=style,
                                 offsetY=CAPTION_Y.get(edit.get("captionPosition", "bottom"), 0.27),
                                 captions=[{k: q[k] for k in ("start", "end", "text")} for q in cues])
                result["captions"] = len(cues)
                lane = added.get("createdId")
                made = sorted((x for x in (added.get("timeline") or {}).get("clips", []) if x.get("track") == lane and x.get("kind") == "text"),
                              key=lambda x: x["start"])
                if looks and len(made) == len(cues):
                    try:
                        _batch(mcp, path, [
                            {"op": "updateClip", "clipId": m["id"], "patch": {"text": {**style, "content": q["text"], "words": q["words"], "wordLooks": looks}}}
                            for m, q in zip(made, cues, strict=True)
                        ])
                    except ConcatError as e:
                        log.warning("word highlight not applied: %s", e)
                        notes.append("Captions are in, but the word-by-word highlight didn't apply. Set a caption style in Concat's Captions tab.")
                elif looks:
                    notes.append("Captions are in, but the word-by-word highlight didn't apply. Set a caption style in Concat's Captions tab.")

        # Music bed on its own lane under the video.
        if music and music.exists():
            mid = mcp.tool("media_import", path=path, file=str(music)).get("createdId")
            lane = mcp.tool("track_add", path=path, bottom=True).get("createdId")
            if mid and lane:
                put = mcp.tool("clip_add", path=path, mediaId=mid, trackId=lane, start=0.0)
                if mus := put.get("createdId"):
                    mlen = float(_clip(put, mus)["duration"])
                    if mlen - dur > 0.01:
                        mcp.tool("clip_trim", path=path, clipId=mus, edge="end", delta=-(mlen - dur), ripple=False)
                    elif mlen < dur:
                        notes.append("The music track is shorter than the clip; it isn't looped in Concat.")
                    mcp.tool("clip_update", path=path, clipId=mus, patch={"volume": float(edit.get("musicVolume", 0.15)), "fadeOut": 0.5})

        if edit.get("normalizeAudio", True):
            notes.append("Loudness isn't normalized in Concat. Export from IClippEr if you need -14 LUFS.")
        if edit.get("watermark") or edit.get("progressBar"):
            notes.append("The watermark and progress bar only exist in IClippEr's own export.")

        mcp.tool("project_close", path=path, save=True)
    finally:
        mcp.close()

    if open_window:
        try:
            subprocess.Popen(_argv(exe, "--project", path), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=os.name != "nt", close_fds=True)
            result["opened"] = True
        except OSError as e:
            notes.append(f"Saved the project but couldn't open Concat ({e}). Open it from Concat's recent projects.")
    return result
