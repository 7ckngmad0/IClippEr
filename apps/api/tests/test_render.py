import io
import zipfile

from sqlalchemy import inspect, text

from app.core import media, storage
from app.core.db import _add_missing_columns, engine
from app.services import captions, reframe, render
from app.worker import queue
from app.worker.runner import Worker

from .conftest import SETTINGS
from .test_pipeline import _create, _upload

WORDS = [
    {"w": "Year", "s": 0.0, "e": 0.3}, {"w": "two", "s": 0.3, "e": 0.6}, {"w": "kills", "s": 0.6, "e": 0.9},
    {"w": "you.", "s": 0.9, "e": 1.2}, {"w": "Here", "s": 1.4, "e": 1.6}, {"w": "is", "s": 1.6, "e": 1.7},
    {"w": "my", "s": 2.6, "e": 2.8}, {"w": "advice", "s": 2.8, "e": 3.2},
]
EDIT = {"trimStart": 0.0, "trimEnd": 4.0, "aspectRatio": "9:16", "captionStyleId": "bold-pop", "captionsEnabled": True,
        "captionPosition": "bottom", "captionSize": 64, "captionColor": "#ffffff", "highlightColor": "#facc15",
        "fontFamily": "Montserrat", "progressBar": True, "watermark": True, "wordOverrides": {}}


def test_caption_grouping_matches_the_preview_rules():
    groups = captions.group_words(WORDS, 3, {"1": "TWO"})
    # max 3 words, break after "you." and on the 0.9 s pause before "my"
    assert [[w["w"] for w in g["words"]] for g in groups] == [["Year", "TWO", "kills"], ["you."], ["Here", "is"], ["my", "advice"]]
    assert captions.group_words(WORDS, 3, {"0": " "})[0]["words"][0]["w"] == "two"  # blanked words are dropped


def test_ass_document():
    ass = captions.build_ass(words=WORDS, edit=EDIT, start=0.0, end=4.0, width=1080, height=1920)
    assert "PlayResX: 1080" in ass and "Style: Caption,Montserrat Black," in ass
    assert "\\c&H0015CCFA&" in ass  # yellow highlight, as BGR
    assert "YEAR" in ass  # bold-pop is uppercase
    assert "IClippEr" in ass and "\\p1" in ass  # watermark and progress bar
    dialogue = [line for line in ass.splitlines() if line.startswith("Dialogue: 1,")]
    assert len(dialogue) >= len(WORDS)  # one event per highlighted word
    off = captions.build_ass(words=WORDS, edit={**EDIT, "captionsEnabled": False, "progressBar": False, "watermark": False}, start=0, end=4, width=1080, height=1920)
    assert "Dialogue" not in off
    assert captions.ts(3725.456) == "1:02:05.46"
    assert captions.ass_color("#8b5cf6", 0.5) == "&H80F65C8B&"
    assert captions.font_name("Inter", 700) == "Inter ExtraBold" and captions.font_name("Bebas Neue", 900) == "Bebas Neue"
    assert captions.font_name("Comic Sans MS", 900) == "Comic Sans MS"


def test_bundled_fonts_exist():
    for family, weights in captions.FONT_WEIGHTS.items():
        for w in weights:
            stem = family.replace(" ", "") + "_" + {400: "400Regular", 600: "600SemiBold", 800: "800ExtraBold", 900: "900Black"}[w]
            assert (captions.FONTS_DIR / f"{stem}.ttf").exists(), stem
    assert reframe.MODEL.exists()


def test_camera_path_holds_pans_and_cuts():
    crop = 0.32
    jitter = [0.5, 0.51, 0.49, 0.5, 0.52, 0.5]
    assert len(set(reframe.camera_path(jitter, crop))) == 1  # small moves: camera holds still
    switch = [0.3] * 5 + [0.8] * 8
    path = reframe.camera_path(switch, crop)
    assert path[0] == 0.3 and path[-1] == 0.8 and path[6] == 0.3  # waits ~0.8 s, then cuts
    assert sum(1 for a, b in zip(path, path[1:]) if a != b) == 1
    assert reframe.camera_path([None, None], crop, 0.1) == [0.16, 0.16]  # no faces: manual position, clamped
    filled = reframe.camera_path([None, 0.7, None], crop)
    assert filled == [0.7, 0.7, 0.7]
    script, x0 = reframe.sendcmd_script([0.3, 0.3, 0.8], 608, 1920)
    assert x0 == 272 and "crop@rf x" in script and script.count("\n") >= 2


def test_crop_box():
    assert render.crop_box(1920, 1080, 1080, 1920) == (608, 1080, True)
    assert render.crop_box(1920, 1080, 1080, 1080) == (1080, 1080, True)
    assert render.crop_box(1080, 1920, 1080, 1080) == (1080, 1080, False)
    assert render.crop_box(1920, 1080, 1920, 1080) == (1920, 1080, False)


def test_render_hash_tracks_edits():
    h = render.render_hash(EDIT, WORDS, 0, 4)
    assert h == render.render_hash(dict(EDIT), list(WORDS), 0, 4)
    assert h != render.render_hash({**EDIT, "captionSize": 70}, WORDS, 0, 4)
    assert h != render.render_hash(EDIT, WORDS, 0, 5)


def test_renders_jump_the_queue(client, sample_video, fake_ai):
    p = _create(client, _upload(client, sample_video, "prio.mp4")["uploadId"], "prio.mp4")
    assert Worker().run_once()
    clip = client.get(f"/api/v1/projects/{p['id']}/clips").json()[0]
    p2 = _create(client, _upload(client, sample_video, "prio2.mp4")["uploadId"], "prio2.mp4")  # a queued processing job
    client.post(f"/api/v1/clips/{clip['id']}/render")
    job = queue.claim()
    assert job[2] == "render" and job[3] == clip["id"]
    queue.finish(job[0], "done")
    for x in (p, p2):
        client.delete(f"/api/v1/projects/{x['id']}")


def test_export_download_zip_and_outdated(client, sample_video, fake_ai):
    p = _create(client, _upload(client, sample_video, "export.mp4")["uploadId"], "export.mp4")
    assert Worker().run_once()
    clips = client.get(f"/api/v1/projects/{p['id']}/clips").json()
    c = clips[0]
    assert c["renderStatus"] == "none" and c["downloadUrl"] is None
    assert client.get(f"/api/v1/clips/{c['id']}/download").status_code == 409
    assert client.get(f"/api/v1/projects/{p['id']}/download.zip").status_code == 409

    # Burn in everything, with a music bed from the music folder.
    music = storage.music_dir() / "Bed Track.mp3"
    media.run(["-f", "lavfi", "-i", "sine=frequency=300:duration=3", str(music)])
    assert client.get("/api/v1/music").json() == [{"id": "Bed Track.mp3", "name": "Bed Track"}]
    client.patch(f"/api/v1/clips/{c['id']}", json={"edit": {"progressBar": True, "watermark": True, "musicTrackId": "Bed Track.mp3"}})

    r = client.post(f"/api/v1/clips/{c['id']}/render").json()
    assert r["renderStatus"] == "queued"
    assert Worker().run_once()
    c = client.get(f"/api/v1/clips/{c['id']}").json()
    assert c["renderStatus"] == "ready" and c["renderProgress"] == 1 and c["downloadUrl"].endswith("/download"), c
    # Exporting again without changes doesn't queue a new render.
    assert client.post(f"/api/v1/clips/{c['id']}/render").json()["renderStatus"] == "ready"

    d = client.get(c["downloadUrl"])
    assert d.status_code == 200 and d.headers["content-type"] == "video/mp4"
    from urllib.parse import unquote

    assert "01 - Clip" in unquote(d.headers["content-disposition"])
    out = storage.data_dir() / "check.mp4"
    out.write_bytes(d.content)
    info = media.probe(out)
    assert (info["width"], info["height"]) == (1080, 1920) and info["has_audio"]
    assert abs(info["duration"] - (c["edit"]["trimEnd"] - c["edit"]["trimStart"])) < 0.3

    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/v1/projects/{p['id']}/download.zip").content))
    assert sorted(z.namelist())[0].startswith("01 - ") and "captions.txt" in z.namelist()

    # Editing after an export makes it outdated until it's rendered again.
    client.patch(f"/api/v1/clips/{c['id']}", json={"edit": {"captionSize": 80}})
    assert client.get(f"/api/v1/clips/{c['id']}").json()["renderStatus"] == "none"

    # Render all queues every clip that isn't up to date.
    allr = client.post(f"/api/v1/projects/{p['id']}/render").json()
    assert all(x["renderStatus"] == "queued" for x in allr)
    while Worker().run_once():
        pass
    assert all(x["renderStatus"] == "ready" for x in client.get(f"/api/v1/projects/{p['id']}/clips").json())

    renders = storage.data_dir() / "renders" / p["id"]
    assert renders.exists()
    client.delete(f"/api/v1/projects/{p['id']}")
    assert not renders.exists()
    music.unlink()


def test_landscape_export_and_failures(client, sample_video, fake_ai):
    p = _create(client, _upload(client, sample_video, "wide.mp4")["uploadId"], "wide.mp4")
    assert Worker().run_once()
    c = client.get(f"/api/v1/projects/{p['id']}/clips").json()[0]
    client.patch(f"/api/v1/clips/{c['id']}", json={"edit": {"aspectRatio": "16:9", "captionsEnabled": False, "muted": True}})
    client.post(f"/api/v1/clips/{c['id']}/render")
    assert Worker().run_once()
    c = client.get(f"/api/v1/clips/{c['id']}").json()
    assert c["renderStatus"] == "ready"

    # A missing source is reported on the clip, not as a crash.
    (storage.data_dir() / "media").rename(storage.data_dir() / "media-away")
    try:
        client.post(f"/api/v1/clips/{c['id']}/render?force=true")
        assert Worker().run_once()
        c = client.get(f"/api/v1/clips/{c['id']}").json()
        assert c["renderStatus"] == "failed" and "missing" in c["renderError"]
    finally:
        (storage.data_dir() / "media-away").rename(storage.data_dir() / "media")
    client.delete(f"/api/v1/projects/{p['id']}")


def test_old_databases_gain_new_columns(client):
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE clips DROP COLUMN render_hash"))
    assert "render_hash" not in {c["name"] for c in inspect(engine).get_columns("clips")}
    _add_missing_columns()
    assert "render_hash" in {c["name"] for c in inspect(engine).get_columns("clips")}


def test_system_reports_render_capabilities(client):
    s = client.get("/api/v1/system").json()
    assert s["renderEncoder"] in ("libx264", "h264_nvenc") and s["captionBurnIn"] is True and s["faceTracking"] is True
    assert s["musicDir"].endswith("music")
