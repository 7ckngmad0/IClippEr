import json
import sys
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services import concat_bridge as cb

from .conftest import fake_words

FAKE = Path(__file__).with_name("fake_concat.py")


@pytest.fixture
def fake_concat(tmp_path, monkeypatch):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_CONCAT_LOG", str(log))
    monkeypatch.setattr(cb, "find_concat", lambda: Path(sys.executable))
    monkeypatch.setattr(cb, "_argv", lambda exe, *args: [str(exe), str(FAKE), *args])
    monkeypatch.setattr(get_settings(), "concat_projects_dir", tmp_path / "projects")

    def calls():
        return [json.loads(line) for line in log.read_text().splitlines()]

    return calls


EDIT = {"trimStart": 10.0, "trimEnd": 25.0, "aspectRatio": "9:16", "captionStyleId": "bold-pop", "autoReframe": True, "cropX": 0.5}


def test_offset_keys_hold_pan_and_cut():
    # 4 s at 5 samples/s: hold, pan, hold, then a cut to the other side.
    path = [0.5] * 5 + [0.52, 0.54, 0.56, 0.58, 0.6] + [0.6] * 5 + [0.2] * 5
    keys = cb.offset_keys(path, 4.0, 1920, 608)
    ats = [a for a, _ in keys]
    assert ats == sorted(ats) and ats[0] == 0 and ats[-1] == 1
    assert len(keys) < len(path)  # holds collapse
    # the face at x=0.6 of the source sits in the middle of the frame
    assert any(v == pytest.approx(cb.offset_for(0.6, 1920, 608), abs=1e-4) for _, v in keys)
    # the cut has a hold key one frame before it instead of a slow slide
    cut_at = 15 * 0.2 / 4
    before = [k for k in keys if cut_at - 0.02 < k[0] < cut_at]
    assert before and before[-1][1] == pytest.approx(cb.offset_for(0.6, 1920, 608), abs=1e-4)


def test_offset_math_centres_the_face():
    # 1920x1080 into 1080x1920: the crop is 608 px wide, so the picture is scaled by 1080/608.
    f = cb.fit_factor(1920, 1080, 1080, 1920)
    scale = 1080 / (f * 608)
    assert scale == pytest.approx(3.158, abs=1e-3)
    assert cb.offset_for(0.5, 1920, 608) == 0
    # A face at x=0.75 must move left by a quarter of the source width, in frame widths.
    assert cb.offset_for(0.75, 1920, 608) == pytest.approx(-0.25 * 1920 / 608)


def test_caption_cues_carry_word_timings():
    words = fake_words()
    cues, style, looks = cb.caption_cues(words, EDIT, 10.0, 25.0, 1080, 1920)
    assert cues and all(0 <= q["start"] < q["end"] <= 15.0 for q in cues)
    q = cues[0]
    assert [q["text"][w["from"]:w["to"]] for w in q["words"]] == q["text"].split(" ")
    assert all(w["start"] >= 0 for w in q["words"])
    assert style["textCase"] == "upper" and style["fontFamily"] == "Montserrat"
    assert looks["spoken"]["color"] == "#facc15" and looks["motion"]["kind"] == "pop"


def test_send_builds_the_project(fake_concat, sample_video):
    from app.core import media

    probe = media.probe(sample_video)
    edit = {**EDIT, "volume": 0.8, "watermark": True}
    out = cb.send(src=sample_video, probe=probe, edit=edit, words=fake_words(), title="Year two kills you", rank=1,
                  clip_id="abc123xyz", open_window=False)
    assert Path(out["projectPath"], "project.concat").exists()
    assert out["projectPath"].endswith("01 Year two kills you (abc123)")
    assert out["reframe"] == "manual"  # the test pattern has no faces
    assert out["captions"] > 0 and not out["opened"]
    assert any("watermark" in n for n in out["notes"])

    calls = fake_concat()
    names = [c["name"] for c in calls]
    assert names[0] == "project_create" and names[-1] == "project_close"
    assert calls[0]["args"]["video"]["width"] == 1080 and calls[0]["args"]["video"]["height"] == 1920
    trims = [c["args"] for c in calls if c["name"] == "clip_trim"]
    assert trims[0]["edge"] == "end" and trims[0]["delta"] == pytest.approx(-(probe["duration"] - 25.0), abs=0.05)
    assert trims[1] == {**trims[1], "edge": "start", "delta": 10.0, "ripple": True}

    state = json.loads(Path(out["projectPath"], "project.concat").read_text())
    video = next(c for c in state["clips"].values() if c["kind"] == "video")
    assert video["start"] == 0 and video["duration"] == pytest.approx(15.0, abs=0.05) and video["sourceStart"] == 10.0
    texts = [c for c in state["clips"].values() if c["kind"] == "text"]
    assert texts and all("wordLooks" in c["textStyle"] and c["textStyle"]["words"] for c in texts)
    assert any(c["name"] == "clip_update" and c["args"]["patch"]["volume"] == 0.8 for c in calls)

    # A second handoff of the same clip gets its own folder instead of failing.
    again = cb.send(src=sample_video, probe=probe, edit=EDIT, words=[], title="Year two kills you", rank=1,
                    clip_id="abc123xyz", open_window=False)
    assert again["projectPath"].endswith("(abc123) 2")


def test_refusals_become_errors(fake_concat, tmp_path):
    mcp = cb.McpClient(Path(sys.executable), roots=[tmp_path])
    try:
        with pytest.raises(cb.ConcatError, match="nope"):
            mcp.tool("clip_speed", path="x", clipId="c1", speed=2)
    finally:
        mcp.close()


def test_missing_concat_is_a_clear_api_error(client, monkeypatch, tmp_path, fake_ai):
    from app.core import media
    from app.worker.runner import Worker

    from .test_pipeline import _create, _upload

    video = tmp_path / "concat.mp4"  # its own file: the other tests expect sample.mp4 to be new when they upload it
    media.run(["-f", "lavfi", "-i", "testsrc=size=320x180:rate=15:duration=40", "-f", "lavfi", "-i", "sine=frequency=300:duration=40",
               "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(video)])
    p = _create(client, _upload(client, video, "concat.mp4")["uploadId"], "concat.mp4")
    assert Worker().run_once()
    clip = client.get(f"/api/v1/projects/{p['id']}/clips").json()[0]
    monkeypatch.setattr(cb, "find_concat", lambda: None)
    r = client.post(f"/api/v1/clips/{clip['id']}/concat")
    assert r.status_code == 503 and r.json()["code"] == "concat_not_found"
    assert client.delete(f"/api/v1/projects/{p['id']}").status_code == 204  # leave the data folder as the other tests expect it
