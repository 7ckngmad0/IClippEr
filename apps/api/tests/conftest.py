import os
import subprocess
import tempfile
from pathlib import Path

import pytest

# Isolate settings before the app is imported (env vars override apps/api/.env).
_tmp = Path(tempfile.mkdtemp(prefix="iclipper-test-"))
os.environ.update(
    DATA_DIR=str(_tmp / "data"),
    DATABASE_URL="",
    EMBEDDED_WORKER="false",
    YOUTUBE_API_KEY="",
    YOUTUBE_MEDIA_FETCH_ENABLED="false",
)

from fastapi.testclient import TestClient  # noqa: E402

from app.core.media import ffmpeg_exe  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def sample_video() -> Path:
    """40 s 320x240 test pattern with a tone, generated with FFmpeg."""
    out = _tmp / "sample.mp4"
    subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "testsrc=size=320x240:rate=15:duration=40",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=40",
         "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(out)],
        check=True,
    )
    return out


@pytest.fixture(scope="session")
def silent_video() -> Path:
    out = _tmp / "silent.mp4"
    subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=35", "-c:v", "libx264", "-preset", "ultrafast", str(out)],
        check=True,
    )
    return out


SETTINGS = {"clipCount": 5, "clipDuration": 15, "aspectRatio": "9:16", "category": "auto", "captionStyleId": "bold-pop", "language": "auto"}

SCRIPT = (
    "Everyone is scared of year one. Year one is not what kills you. Year two is what kills you. "
    "I hired my best friend as CTO and it cost us two million dollars. We never had one hard conversation. "
    "Here is my advice. Could you fire this person on a Tuesday and still have dinner on Friday? "
    "We put a cat on slide two of the pitch deck and the investors funded us that week. "
    "Forget revenue. The only number they asked about was retention. If people stay you have a business."
)


def fake_words(duration: float = 39.0, per_word: float = 0.42) -> list[dict]:
    words, t, i, tokens = [], 0.3, 0, SCRIPT.split()
    while t + per_word < duration:
        w = tokens[i % len(tokens)]
        words.append({"w": w, "s": round(t, 2), "e": round(t + per_word * 0.85, 2)})
        t += per_word + (0.5 if w.endswith((".", "?")) else 0)
        i += 1
    return words


class FakeLLM:
    """Deterministic stand-in for Gemini/Claude/Ollama that answers each schema sensibly."""

    name = "fake"

    def __init__(self):
        self.calls: list[str] = []

    def complete_json(self, system, prompt, schema, *, max_tokens=16000):
        import re

        from app.services import detect

        times = [(float(a), float(b)) for a, b in re.findall(r"\[(\d+\.\d)-(\d+\.\d)\]", prompt)]
        if schema is detect.CATEGORY_SCHEMA:
            self.calls.append("category")
            return {"category": "podcast"}
        if schema is detect.MINE_SCHEMA:
            self.calls.append("mine")
            picks = [times[i] for i in range(0, len(times), 4)][:4]
            return {"candidates": [
                {"start": a, "end": min(a + 14, times[-1][1]), "title": f"Moment at {a:.0f}", "why": "hook and payoff", "potential": 90 - 5 * k}
                for k, (a, _) in enumerate(picks)
            ]}
        if schema is detect.RANK_SCHEMA:
            self.calls.append("rank")
            cands = re.findall(r"### Candidate (\d+)\nTime: ([\d.]+)-([\d.]+)s", prompt)
            return {"overview": "A founder talks about why startups fail.", "key_themes": ["Startups", "Hiring"], "clips": [
                {"id": int(i), "keep": int(i) != 1, "start": float(a), "end": float(b), "title": f"Clip {i}", "description": "d",
                 "reason": "Strong hook.", "hook_line": "Year two kills you.", "caption": "c", "hashtags": ["startups", "#founder"],
                 "tags": ["insight", "bogus"] if int(i) == 0 else ["funny"],
                 "scores": {k: 95 - 15 * int(i) for k in detect.WEIGHTS}}
                for i, a, b in cands
            ]}
        if schema is detect.REGEN_SCHEMA:
            self.calls.append("regen")
            a = times[0][0]
            return {"keep": True, "start": a, "end": a + 13, "title": "Regenerated", "description": "d2", "reason": "r2",
                    "hook_line": "h2", "caption": "c2", "hashtags": ["#new"], "tags": ["hype"], "scores": {k: 80 for k in detect.WEIGHTS}}
        raise AssertionError("unexpected schema")


@pytest.fixture
def fake_ai(monkeypatch):
    """Replace Whisper and the LLM so tests run offline and deterministically."""
    from app.services import llm, transcribe

    fake = FakeLLM()
    monkeypatch.setattr(transcribe, "transcribe", lambda path, lang, cb: (cb(1.0), {"language": "en", "model": "fake", "duration": 40, "words": fake_words()})[1])
    monkeypatch.setattr(llm, "get_provider", lambda: fake)
    return fake
