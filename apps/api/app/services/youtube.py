"""YouTube URL parsing, metadata/access checks and (opt-in) media download."""

import re
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx

from ..core.config import get_settings
from ..core.errors import ApiError
from ..schemas import YouTubeValidation

_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtube-nocookie.com"}
_ISO = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$")

DATA_API = "https://www.googleapis.com/youtube/v3/videos"
OEMBED = "https://www.youtube.com/oembed"


def parse_video_id(url: str) -> str | None:
    """Mirror of apps/web/src/lib/youtube.ts."""
    raw = url.strip()
    if not raw:
        return None
    u = urlparse(raw if "://" in raw else f"https://{raw}")
    if u.hostname not in _HOSTS:
        return None
    if u.hostname == "youtu.be":
        vid = u.path.lstrip("/").split("/")[0]
        return vid if _ID.match(vid) else None
    if (v := parse_qs(u.query).get("v", [None])[0]) and _ID.match(v):
        return v
    parts = u.path.split("/")
    if len(parts) >= 3 and parts[1] in {"shorts", "live", "embed", "v"} and _ID.match(parts[2]):
        return parts[2]
    return None


def parse_iso_duration(value: str) -> float:
    m = _ISO.match(value or "")
    if not m:
        return 0.0
    d, h, mi, s = m.groups()
    return int(d or 0) * 86400 + int(h or 0) * 3600 + int(mi or 0) * 60 + float(s or 0)


def thumbnail_url(video_id: str) -> str:
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def canonical_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def _assess(item: dict) -> tuple[bool, list[str], float]:
    """Decide processability from a Data API `videos` item. Returns (ok, reasons, duration)."""
    s = get_settings()
    reasons: list[str] = []
    ok = True
    status = item.get("status", {})
    snippet = item.get("snippet", {})
    details = item.get("contentDetails", {})
    duration = parse_iso_duration(details.get("duration", ""))

    if status.get("privacyStatus") == "private":
        ok = False
        reasons.append("This video is private.")
    if status.get("uploadStatus") not in (None, "processed"):
        ok = False
        reasons.append("YouTube is still processing this video.")
    live = snippet.get("liveBroadcastContent")
    if live in ("live", "upcoming"):
        ok = False
        reasons.append("This is a live or upcoming stream. Import it after the broadcast ends.")
    if duration and duration > s.max_source_hours * 3600:
        ok = False
        reasons.append(f"Longer than the {s.max_source_hours:g}-hour limit (MAX_SOURCE_HOURS).")
    if duration and duration < 30:
        ok = False
        reasons.append("Too short to clip. Videos need to be at least 30 seconds.")
    if details.get("contentRating", {}).get("ytRating") == "ytAgeRestricted":
        reasons.append("Age-restricted. Direct fetching may fail, so uploading your copy is more reliable.")
    if details.get("regionRestriction"):
        reasons.append("Region-restricted in some countries.")
    return ok, reasons, duration


def validate(url: str) -> YouTubeValidation:
    vid = parse_video_id(url)
    if not vid:
        raise ApiError(422, "invalid_url", "That doesn't look like a YouTube video link.")
    s = get_settings()
    media_access = "fetch" if s.youtube_media_fetch_enabled else "upload_required"

    if s.youtube_api_key:
        try:
            r = httpx.get(DATA_API, params={"id": vid, "part": "snippet,contentDetails,status", "key": s.youtube_api_key}, timeout=15)
        except httpx.HTTPError as e:
            raise ApiError(502, "youtube_unreachable", f"Couldn't reach YouTube: {e}") from e
        if r.status_code == 403:
            raise ApiError(502, "youtube_quota", "YouTube API refused the request (quota exceeded or key restricted).")
        if r.status_code == 400:
            raise ApiError(500, "youtube_key_invalid", "The YOUTUBE_API_KEY was rejected. Check it in apps/api/.env.")
        r.raise_for_status()
        items = r.json().get("items", [])
        if not items:
            raise ApiError(404, "video_unavailable", "This video doesn't exist, was removed, or is private.")
        item = items[0]
        ok, reasons, duration = _assess(item)
        sn = item["snippet"]
        thumbs = sn.get("thumbnails", {})
        thumb = (thumbs.get("maxres") or thumbs.get("high") or thumbs.get("medium") or {}).get("url") or thumbnail_url(vid)
        return YouTubeValidation(
            video_id=vid, title=sn.get("title", vid), channel=sn.get("channelTitle", ""), duration_sec=duration,
            thumbnail_url=thumb, processable=ok, media_access=media_access, reasons=reasons + _access_reason(media_access),
        )

    # No API key: oEmbed confirms the video is public and gives title/channel, but not duration or status.
    try:
        r = httpx.get(OEMBED, params={"url": canonical_url(vid), "format": "json"}, timeout=15)
    except httpx.HTTPError as e:
        raise ApiError(502, "youtube_unreachable", f"Couldn't reach YouTube: {e}") from e
    if r.status_code in (401, 403):
        raise ApiError(403, "video_restricted", "This video is private or doesn't allow embedding.")
    if r.status_code in (400, 404):
        raise ApiError(404, "video_unavailable", "This video doesn't exist or was removed.")
    r.raise_for_status()
    data = r.json()
    return YouTubeValidation(
        video_id=vid, title=data.get("title", vid), channel=data.get("author_name", ""), duration_sec=0,
        thumbnail_url=thumbnail_url(vid), processable=True, media_access=media_access,
        reasons=["Add YOUTUBE_API_KEY to apps/api/.env for duration, privacy and live-status checks."] + _access_reason(media_access),
    )


def _access_reason(media_access: str) -> list[str]:
    if media_access == "upload_required":
        return ["Direct download is off (YOUTUBE_MEDIA_FETCH_ENABLED=false), so upload your copy of the video."]
    return []


def download(video_id: str, out_dir: Path, ffmpeg_path: str, on_progress: Callable[[float], None]) -> Path:
    """Download with yt-dlp. Only called when YOUTUBE_MEDIA_FETCH_ENABLED is on."""
    import yt_dlp

    h = get_settings().youtube_max_height

    def hook(d: dict) -> None:
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                on_progress(min(0.99, d.get("downloaded_bytes", 0) / total))

    opts = {
        "format": f"bv*[height<={h}]+ba/b[height<={h}]/b",
        "outtmpl": str(out_dir / "source.%(ext)s"),
        "merge_output_format": "mp4",
        "ffmpeg_location": ffmpeg_path,
        "progress_hooks": [hook],
        "quiet": True,
        "noprogress": True,
        "noplaylist": True,
        "retries": 3,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([canonical_url(video_id)])
    except yt_dlp.utils.DownloadError as e:
        raise RuntimeError(f"YouTube download failed: {str(e)[-300:]}") from e
    found = next((p for p in out_dir.glob("source.*") if p.suffix not in (".part", ".ytdl")), None)
    if not found:
        raise RuntimeError("YouTube download finished but no media file was produced.")
    return found
