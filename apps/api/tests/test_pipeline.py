from datetime import timedelta

from app.core import storage
from app.core.db import session_scope
from app.models import Job, utcnow
from app.services import youtube
from app.worker import queue
from app.worker.runner import Worker

from .conftest import SETTINGS, FakeLLM, fake_words


def _upload(client, path, name="clip.mp4"):
    with path.open("rb") as f:
        r = client.post("/api/v1/uploads", files={"file": (name, f, "video/mp4")})
    assert r.status_code == 200, r.text
    return r.json()


def _create(client, upload_id, name="clip.mp4"):
    r = client.post("/api/v1/projects", json={"source": {"type": "upload", "uploadId": upload_id, "fileName": name}, "settings": SETTINGS})
    assert r.status_code == 201, r.text
    return r.json()


def _stages(p):
    return {s["stage"]: s["status"] for s in p["stages"]}


def test_health_and_system(client):
    assert client.get("/api/v1/health").json() == {"ok": True}
    s = client.get("/api/v1/system").json()
    assert s["ffmpegSource"] in ("system", "bundled") and s["worker"] == "external"


def test_full_pipeline_resume_and_clip_endpoints(client, sample_video, monkeypatch):
    from app.services import llm, transcribe

    fake = FakeLLM()
    monkeypatch.setattr(transcribe, "transcribe", lambda path, lang, cb: {"language": "en", "model": "fake", "duration": 40, "words": fake_words()})
    monkeypatch.setattr(llm.get_settings(), "gemini_api_key", "")
    llm.get_provider.cache_clear()

    up = _upload(client, sample_video)
    assert up["size"] > 0 and up["duplicateOf"] is None
    p = _create(client, up["uploadId"])
    assert p["status"] == "queued" and p["title"] == "clip" and p["settings"]["clipDuration"] == 15

    # 1. No AI key yet: everything up to detection completes, then a clear, retryable stop.
    assert Worker().run_once()
    p = client.get(f"/api/v1/projects/{p['id']}").json()
    st = _stages(p)
    assert [st[k] for k in ("ingest", "prepare", "transcribe", "analyze")] == ["done"] * 4 and st["detect"] == "failed"
    assert p["error"]["code"] == "llm_not_configured" and p["error"]["retryable"] and "GEMINI_API_KEY" in p["error"]["message"]
    assert p["createdAt"].endswith(("Z", "+00:00"))  # explicit UTC so browsers don't read it as local time
    assert 39 <= p["durationSec"] <= 41

    files = {f.name for f in (storage.data_dir() / "media").glob("*/*")}
    assert {"audio.wav", "thumb.jpg", "transcript.auto.json", "signals.json"} <= files
    t = client.get(p["thumbnailUrl"])
    assert t.status_code == 200 and t.headers["content-type"] == "image/jpeg"

    # 2. Key configured: Continue resumes at detection and completes.
    monkeypatch.setattr(llm, "get_provider", lambda: fake)
    r = client.post(f"/api/v1/projects/{p['id']}/retry").json()
    assert r["status"] == "queued" and _stages(r)["analyze"] == "done" and _stages(r)["detect"] == "pending"
    assert Worker().run_once()
    p = client.get(f"/api/v1/projects/{p['id']}").json()
    assert p["status"] == "completed" and p["error"] is None and p["progress"] == 1
    assert _stages(p)["reframe"] == "skipped"
    assert fake.calls[0] == "category" and p["detectedCategory"] == "podcast"
    assert p["summary"]["overview"] and len(p["summary"]["energyCurve"]) == 120
    assert p["clipCount"] >= 1 and p["topScore"] >= 55

    clips = client.get(f"/api/v1/projects/{p['id']}/clips").json()
    c = clips[0]
    assert c["rank"] == 1 and c["score"] == p["topScore"] and c["words"] and c["edit"]["trimStart"] == c["start"]
    assert c["tags"] == ["insight"]  # unknown tags dropped
    assert all(h.startswith("#") for h in c["hashtags"])
    assert [x["end"] - x["start"] for x in client.get(f"/api/v1/projects/{p['id']}/clips?sort=shortest").json()] == sorted(x["end"] - x["start"] for x in clips)

    # Preview streams the source with range support (the player seeks).
    pr = client.get(f"/api/v1/clips/{c['id']}/preview", headers={"Range": "bytes=0-99"})
    assert pr.status_code == 206 and len(pr.content) == 100

    # Edits persist; trims are clamped; too-short trims are rejected.
    e = client.patch(f"/api/v1/clips/{c['id']}", json={"title": "Better", "edit": {"trimStart": c["start"] + 1, "captionStyleId": "karaoke"}}).json()
    assert e["title"] == "Better" and e["edit"]["captionStyleId"] == "karaoke" and e["edit"]["trimStart"] == c["start"] + 1
    bad = client.patch(f"/api/v1/clips/{c['id']}", json={"edit": {"trimStart": 10, "trimEnd": 11}})
    assert bad.status_code == 422 and bad.json()["code"] == "trim_too_short"

    # Regenerate re-cuts the moment with the AI.
    g = client.post(f"/api/v1/clips/{c['id']}/regenerate").json()
    assert g["title"] == "Regenerated" and g["tags"] == ["hype"] and g["edit"]["trimStart"] == g["start"] and g["edit"]["wordOverrides"] == {}

    # Same file again: flagged as a duplicate and reuses cached media.
    up2 = _upload(client, sample_video, "again.mp4")
    assert up2["duplicateOf"] == p["id"]
    p2 = _create(client, up2["uploadId"], "again.mp4")
    assert Worker().run_once()
    p2 = client.get(f"/api/v1/projects/{p2['id']}").json()
    assert p2["status"] == "completed"  # transcript and signals reused from cache
    assert not (storage.uploads_dir() / f"{up2['uploadId']}.mp4").exists()

    # Media is kept while another project uses it, removed with the last one.
    src_dirs = lambda: list((storage.data_dir() / "media").iterdir())  # noqa: E731
    assert client.delete(f"/api/v1/projects/{p['id']}").status_code == 204
    assert len(src_dirs()) == 1
    assert client.delete(f"/api/v1/projects/{p2['id']}").status_code == 204
    assert src_dirs() == []
    assert client.get(f"/api/v1/projects/{p['id']}").status_code == 404


def test_video_without_audio_fails_clearly(client, silent_video):
    p = _create(client, _upload(client, silent_video, "silent.mp4")["uploadId"], "silent.mp4")
    assert Worker().run_once()
    p = client.get(f"/api/v1/projects/{p['id']}").json()
    assert p["error"]["code"] == "no_audio" and not p["error"]["retryable"]


def test_upload_validation(client, tmp_path):
    bad = tmp_path / "notes.txt"
    bad.write_text("hi")
    with bad.open("rb") as f:
        r = client.post("/api/v1/uploads", files={"file": ("notes.txt", f, "text/plain")})
    assert r.status_code == 415 and r.json()["code"] == "unsupported_type"

    r = client.post("/api/v1/projects", json={"source": {"type": "upload", "uploadId": "nope", "fileName": "x.mp4"}, "settings": SETTINGS})
    assert r.status_code == 404 and r.json()["code"] == "upload_missing"

    r = client.post("/api/v1/projects", json={"source": {"type": "upload", "uploadId": "x", "fileName": "x"}, "settings": {**SETTINGS, "clipCount": 0}})
    assert r.status_code == 422 and "clipCount" in r.json()["message"]


def test_youtube_project_requires_upload_when_fetch_disabled(client, monkeypatch):
    def fake_validate(url):
        return youtube.YouTubeValidation(
            video_id="dQw4w9WgXcQ", title="T", channel="C", duration_sec=600, thumbnail_url="x",
            processable=True, media_access="upload_required", reasons=[],
        )

    monkeypatch.setattr(youtube, "validate", fake_validate)
    r = client.post("/api/v1/projects", json={"source": {"type": "youtube", "url": "https://youtu.be/dQw4w9WgXcQ"}, "settings": SETTINGS})
    assert r.status_code == 422 and r.json()["code"] == "upload_required"


def test_stale_running_job_is_requeued(client, sample_video):
    p = _create(client, _upload(client, sample_video, "stale.mp4")["uploadId"], "stale.mp4")
    claimed = queue.claim()
    assert claimed and claimed[1] == p["id"]
    with session_scope() as db:
        db.get(Job, claimed[0]).heartbeat_at = utcnow() - timedelta(hours=1)
    assert queue.requeue_stale() == 1
    assert queue.claim()[0] == claimed[0]
    client.delete(f"/api/v1/projects/{p['id']}")
