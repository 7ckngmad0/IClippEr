from app.services import detect

from .conftest import SETTINGS, FakeLLM, fake_words


def test_sentences_split_on_punctuation_and_pauses():
    words = [
        {"w": "Hello", "s": 0.0, "e": 0.4}, {"w": "there.", "s": 0.5, "e": 0.9},
        {"w": "So", "s": 1.0, "e": 1.2}, {"w": "anyway", "s": 1.3, "e": 1.6},
        {"w": "next", "s": 3.0, "e": 3.3},  # 1.4 s pause -> new sentence
    ]
    s = detect.sentences(words)
    assert [x["text"] for x in s] == ["Hello there.", "So anyway", "next"]
    assert (s[0]["s"], s[0]["e"]) == (0.0, 0.9)


def test_snap_lands_on_sentence_boundaries_and_respects_length():
    sents = detect.sentences(fake_words())
    target = 15
    a, b = detect.snap(3.3, 30.0, sents, target)
    starts = {round(s["s"], 2) for s in sents}
    assert any(abs(a - st) <= 0.15 + 1e-6 for st in starts)  # starts at a sentence (minus lead-in)
    assert 7.5 <= b - a <= target * 1.6 + 1  # within the allowed length band
    # Just inside a sentence (< 1.5 s): rewind to its start rather than open mid-sentence.
    a2, _ = detect.snap(sents[2]["s"] + 0.8, sents[2]["s"] + 16, sents, target)
    assert sents[2]["s"] - 0.16 <= a2 <= sents[2]["s"]
    # Deep inside a sentence: move forward to the next sentence start.
    a3, _ = detect.snap(sents[2]["s"] + 2.0, sents[2]["s"] + 17, sents, target)
    assert sents[3]["s"] - 0.16 <= a3 <= sents[3]["s"]


def test_windows_cover_the_whole_transcript():
    words = [{"w": f"w{i}.", "s": i * 2.0, "e": i * 2.0 + 1} for i in range(3000)]  # ~100 minutes
    sents = detect.sentences(words)
    ws = detect.windows(sents, 1200)
    assert ws[0][0]["s"] == 0.0 and ws[-1][-1]["e"] == sents[-1]["e"]
    for prev, nxt in zip(ws, ws[1:]):
        assert nxt[0]["s"] <= prev[-1]["e"]  # overlapping, no gaps


def test_detect_end_to_end_with_fake_llm():
    llm = FakeLLM()
    words = fake_words()
    sig = {"hop": 0.5, "z": [0.0] * 80, "curve": [0.2] * 120}
    out = detect.detect(llm, title="Founder talk", words=words, sig=sig, duration=40, settings=SETTINGS, on_progress=lambda f, d: None)
    assert out["category"] == "podcast" and llm.calls[0] == "category" and "rank" in llm.calls
    clips = out["clips"]
    assert 1 <= len(clips) <= SETTINGS["clipCount"]
    assert all(c["score"] >= 55 for c in clips)  # quality gate
    assert [c["score"] for c in clips] == sorted((c["score"] for c in clips), reverse=True)
    for x, y in zip(clips, clips[1:]):
        assert detect._overlap((x["start"], x["end"]), (y["start"], y["end"])) < 0.3
    assert out["summary"]["overview"] and out["summary"]["energyCurve"] == [0.2] * 120


def test_detect_needs_speech():
    import pytest

    with pytest.raises(ValueError):
        detect.detect(FakeLLM(), title="x", words=fake_words()[:10], sig=None, duration=40, settings=SETTINGS, on_progress=lambda f, d: None)


def test_scores_and_energy_blend():
    assert detect.llm_score({k: 100 for k in detect.WEIGHTS}) == 100
    sig = {"hop": 0.5, "z": [0.0] * 10 + [3.0] * 10}
    assert detect.energy_score(sig, 5.0, 10.0) > detect.energy_score(sig, 0.0, 5.0)
    assert detect.energy_score(None, 0, 1) == 50.0
