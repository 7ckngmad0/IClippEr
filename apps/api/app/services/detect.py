"""Viral-moment detection over the full transcript.

Pass A (mining): overlapping windows of the transcript, annotated with loudness
peaks, are each searched for self-contained moments using a category playbook.
Pass B (ranking): all candidates are scored together on a rubric, re-cut to
clean sentence boundaries, and blended with the measured audio energy.
"""

import logging
import math
from collections.abc import Callable

from ..core.config import get_settings
from . import signals as sig_mod
from .llm import Provider

log = logging.getLogger("iclipper.detect")

TRIM_PAD = 10.0  # seconds of transcript kept around a clip for trimming in the studio
CATEGORIES = ["gaming", "podcast", "comedy", "education", "reaction", "storytelling"]
TAGS = ["funny", "educational", "dramatic", "hype", "insight", "controversial", "wholesome"]
WEIGHTS = {"hook": 0.25, "emotion": 0.2, "standalone": 0.2, "payoff": 0.15, "novelty": 0.1, "shareability": 0.1}

PLAYBOOKS = {
    "gaming": "Gaming/stream: funny fails, clutch or impossible plays, unexpected wins or losses, rage or hype reactions, chat interactions that pay off, absurd glitches, banter between players.",
    "podcast": "Podcast/interview: contrarian or controversial opinions, specific actionable advice, surprising revelations or numbers, personal stories with stakes, funny exchanges, thought-provoking one-liners.",
    "comedy": "Comedy: complete jokes with setup and punchline, callbacks, crowd or co-host reactions, absurd escalations, roasts. Never cut before the punchline lands.",
    "education": "Education: 'aha' explanations, myth busting, a clear answer to a common question, step-by-step tips, surprising facts. The clip must teach one complete idea.",
    "reaction": "Reaction: peak genuine reactions (shock, laughter, disbelief), strong opinions on what's being watched, moments where the reactor's emotion is the payoff.",
    "storytelling": "Storytelling/vlog: a mini-story with a hook, tension and resolution; emotional beats; plot twists; memorable quotes.",
}

SYSTEM = """You are a top short-form video editor (TikTok, YouTube Shorts, Reels) who finds the moments in long videos that make people stop scrolling.

A great clip:
- Hooks in the first 2-3 seconds (a bold claim, a question, a reaction, conflict).
- Stands on its own: a stranger understands it without the rest of the video.
- Has a payoff: a punchline, reveal, insight, win/fail, or emotional peak.
- Starts at the beginning of a sentence and ends after a complete thought; never mid-sentence.
- Is NOT just an interesting sentence: it needs setup and payoff, energy or emotion.

Avoid: intros, outros, sponsor reads, housekeeping ("like and subscribe"), dead air, moments that need earlier context.
Transcript lines look like [start-end] text, with times in seconds. '!' marks unusually loud audio and '!!' very loud audio (shouting, laughter, hype); treat these as hints, not proof.
Only use times that appear in the transcript."""

CATEGORY_SCHEMA = {
    "type": "object",
    "properties": {"category": {"type": "string", "enum": CATEGORIES}},
    "required": ["category"],
    "additionalProperties": False,
}

MINE_SCHEMA = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                    "title": {"type": "string"},
                    "why": {"type": "string"},
                    "potential": {"type": "integer"},
                },
                "required": ["start", "end", "title", "why", "potential"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["candidates"],
    "additionalProperties": False,
}

_SCORES = {k: {"type": "integer"} for k in WEIGHTS}
CLIP_FIELDS = {
    "keep": {"type": "boolean"},
    "start": {"type": "number"},
    "end": {"type": "number"},
    "title": {"type": "string"},
    "description": {"type": "string"},
    "reason": {"type": "string"},
    "hook_line": {"type": "string"},
    "caption": {"type": "string"},
    "hashtags": {"type": "array", "items": {"type": "string"}},
    "tags": {"type": "array", "items": {"type": "string", "enum": TAGS}},
    "scores": {"type": "object", "properties": _SCORES, "required": list(WEIGHTS), "additionalProperties": False},
}

RANK_SCHEMA = {
    "type": "object",
    "properties": {
        "overview": {"type": "string"},
        "key_themes": {"type": "array", "items": {"type": "string"}},
        "clips": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, **CLIP_FIELDS},
                "required": ["id", *CLIP_FIELDS],
                "additionalProperties": False,
            },
        },
    },
    "required": ["overview", "key_themes", "clips"],
    "additionalProperties": False,
}

REGEN_SCHEMA = {
    "type": "object",
    "properties": CLIP_FIELDS,
    "required": list(CLIP_FIELDS),
    "additionalProperties": False,
}

RUBRIC = """Score each dimension 0-100 honestly (most moments are 40-75; reserve 90+ for exceptional):
- hook: do the first seconds grab attention?
- emotion: intensity of laughter, hype, anger, surprise, tension.
- standalone: understandable with zero context?
- payoff: does it deliver a punchline/reveal/insight/result?
- novelty: surprising, unusual, memorable?
- shareability: would someone send this to a friend or comment on it?"""


# ---------------- transcript helpers ----------------


def sentences(words: list[dict]) -> list[dict]:
    """Group words into sentences on end punctuation or pauses ≥ 0.7 s."""
    out: list[dict] = []
    cur: list[int] = []
    for i, w in enumerate(words):
        if cur and (w["s"] - words[cur[-1]]["e"] > 0.7):
            out.append(_sent(words, cur))
            cur = []
        cur.append(i)
        if w["w"].rstrip('"\')').endswith((".", "?", "!")) or len(cur) >= 40:
            out.append(_sent(words, cur))
            cur = []
    if cur:
        out.append(_sent(words, cur))
    return out


def _sent(words: list[dict], idx: list[int]) -> dict:
    return {
        "s": words[idx[0]]["s"],
        "e": words[idx[-1]]["e"],
        "text": " ".join(words[i]["w"] for i in idx),
        "i0": idx[0],
        "i1": idx[-1],
    }


def render(sents: list[dict], sig: dict | None) -> str:
    lines = []
    for s in sents:
        mark = ""
        if sig:
            z = sig_mod.peak_z(sig, s["s"], s["e"])
            mark = "!!" if z >= 2.5 else "!" if z >= 1.5 else ""
        lines.append(f"[{s['s']:.1f}-{s['e']:.1f}]{mark} {s['text']}")
    return "\n".join(lines)


def windows(sents: list[dict], size: float, overlap: float = 90.0) -> list[list[dict]]:
    if not sents:
        return []
    end = sents[-1]["e"]
    out, start = [], 0.0
    while start < end:
        chunk = [s for s in sents if s["e"] > start and s["s"] < start + size]
        if chunk:
            out.append(chunk)
        start += size - overlap
    return out


def snap(start: float, end: float, sents: list[dict], target: float) -> tuple[float, float] | None:
    """Move boundaries to whole sentences and keep the length near the target."""
    if not sents:
        return None
    lo, hi = max(8.0, target * 0.5), max(target * 1.6, target + 15)
    # First sentence starting at/after start-1.5 s (don't begin mid-sentence), last ending at/before end+2 s.
    si = next((i for i, s in enumerate(sents) if s["s"] >= start - 1.5), None)
    if si is None:
        return None
    ei = max((i for i, s in enumerate(sents) if s["e"] <= end + 2.0 and i >= si), default=si)
    # Too long: drop trailing sentences. Too short: extend with following sentences.
    while ei > si and sents[ei]["e"] - sents[si]["s"] > hi:
        ei -= 1
    while sents[ei]["e"] - sents[si]["s"] < lo and ei + 1 < len(sents) and sents[ei + 1]["e"] - sents[si]["s"] <= hi:
        ei += 1
    a, b = sents[si]["s"], sents[ei]["e"]
    if b - a < min(lo, 6.0):
        return None
    # Small breathing room, without overlapping neighbouring speech.
    prev_end = sents[si - 1]["e"] if si > 0 else 0.0
    next_start = sents[ei + 1]["s"] if ei + 1 < len(sents) else b + 0.6
    return round(max(prev_end, a - 0.15), 2), round(min(next_start, b + 0.35), 2)


def _overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    inter = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    return inter / max(0.1, min(a[1] - a[0], b[1] - b[0]))


def _text(sents: list[dict], a: float, b: float) -> str:
    return " ".join(s["text"] for s in sents if s["s"] >= a - 0.2 and s["e"] <= b + 0.5)


def llm_score(scores: dict) -> float:
    return sum(WEIGHTS[k] * max(0, min(100, int(scores.get(k, 0)))) for k in WEIGHTS)


def energy_score(sig: dict | None, a: float, b: float) -> float:
    if not sig:
        return 50.0
    z = 0.6 * sig_mod.peak_z(sig, a, b) + 0.4 * sig_mod.mean_z(sig, a, b)
    return max(0.0, min(100.0, 50 + z * 18))


# ---------------- passes ----------------


def detect_category(llm: Provider, title: str, sents: list[dict]) -> str:
    n = len(sents)
    sample = sents[: min(n, 40)] + (sents[n // 2 : n // 2 + 40] if n > 80 else [])
    r = llm.complete_json(
        "Classify long-form videos by format.",
        f"Video title: {title}\n\nTranscript excerpts:\n{render(sample, None)}\n\nWhich category fits best? {', '.join(CATEGORIES)}.",
        CATEGORY_SCHEMA,
        max_tokens=200,
    )
    cat = r.get("category")
    return cat if cat in CATEGORIES else "podcast"


def mine(llm: Provider, chunk: list[dict], sig: dict | None, category: str, target: int, k: int, title: str) -> list[dict]:
    prompt = (
        f"Video: {title}\nCategory: {category}. What to look for: {PLAYBOOKS[category]}\n"
        f"Target clip length: about {target} seconds (acceptable {int(target * 0.6)}-{int(target * 1.5)}s).\n\n"
        f"Transcript segment ({chunk[0]['s']:.0f}s to {chunk[-1]['e']:.0f}s):\n{render(chunk, sig)}\n\n"
        f"Find up to {k} of the strongest clip-worthy moments in THIS segment. Fewer is fine if the segment is weak; return none if nothing qualifies. "
        "Give start/end in seconds from the transcript, a working title, why it works, and potential 0-100."
    )
    r = llm.complete_json(SYSTEM, prompt, MINE_SCHEMA, max_tokens=4000)
    lo, hi = chunk[0]["s"] - 1, chunk[-1]["e"] + 1
    return [c for c in r.get("candidates", []) if lo <= c["start"] < c["end"] <= hi + 30]


def rank(llm: Provider, cands: list[dict], sents: list[dict], category: str, target: int, n: int, title: str) -> dict:
    blocks = "\n\n".join(f"### Candidate {i}\nTime: {c['start']:.1f}-{c['end']:.1f}s\nMiner's note: {c['why']}\nTranscript:\n{render([s for s in sents if s['s'] >= c['start'] - 0.2 and s['e'] <= c['end'] + 0.5], None)}" for i, c in enumerate(cands))
    prompt = (
        f"Video: {title}\nCategory: {category}. {PLAYBOOKS[category]}\nTarget length ~{target}s. The user wants up to {n} clips, but quality beats quantity.\n\n"
        f"{RUBRIC}\n\nFor every candidate return: keep (false for weak, redundant or context-dependent moments), refined start/end in seconds "
        "(adjust so the clip opens on the hook and ends right after the payoff, on sentence boundaries from its transcript), "
        "a scroll-stopping title (max 70 chars), a one-sentence description, the reason it works (cite the hook and payoff), "
        "the hook_line (the opening line viewers hear), a post caption, 3-6 hashtags, tags, and scores.\n"
        "Also write a 2-3 sentence overview of the whole video and 3-6 key themes.\n\n" + blocks
    )
    return llm.complete_json(SYSTEM, prompt, RANK_SCHEMA, max_tokens=16000)


def detect(
    llm: Provider,
    *,
    title: str,
    words: list[dict],
    sig: dict | None,
    duration: float,
    settings: dict,
    on_progress: Callable[[float, str], None],
) -> dict:
    """Run both passes. Returns {"category", "clips": [...], "summary": {...}}."""
    s = get_settings()
    sents = sentences(words)
    if len(words) < 40:
        raise ValueError("Not enough speech in this video to find moments (fewer than 40 words were transcribed).")
    target = int(settings["clipDuration"])
    n = int(settings["clipCount"])

    category = settings.get("category", "auto")
    if category == "auto":
        on_progress(0.02, "Detecting content type")
        category = detect_category(llm, title, sents)

    chunks = windows(sents, float(s.llm_window_seconds))
    per_window = max(3, min(8, math.ceil(n * 2.5 / max(1, len(chunks)))))
    cands: list[dict] = []
    for i, chunk in enumerate(chunks):
        on_progress(0.05 + 0.7 * i / len(chunks), f"Mining moments {i + 1}/{len(chunks)}")
        cands += mine(llm, chunk, sig, category, target, per_window, title)

    # Snap to sentences, then de-duplicate overlapping candidates (keep the higher potential).
    snapped = []
    for c in sorted(cands, key=lambda c: -c["potential"]):
        cut = snap(c["start"], c["end"], sents, target)
        if cut and all(_overlap(cut, (o["start"], o["end"])) < 0.5 for o in snapped):
            snapped.append({**c, "start": cut[0], "end": cut[1]})
    snapped = snapped[: max(n * 3, 12)][:40]
    log.info("mined %s candidates, %s after snapping/dedupe", len(cands), len(snapped))
    if not snapped:
        return {"category": category, "clips": [], "summary": _summary("No clip-worthy moments were found.", [], sig, [])}

    on_progress(0.8, f"Ranking {len(snapped)} candidates")
    ranked = rank(llm, snapped, sents, category, target, n, title)

    final: list[dict] = []
    for r in ranked.get("clips", []):
        if not isinstance(r.get("id"), int) or not (0 <= r["id"] < len(snapped)) or not r.get("keep"):
            continue
        cut = snap(r["start"], r["end"], sents, target) or (snapped[r["id"]]["start"], snapped[r["id"]]["end"])
        ls = llm_score(r["scores"])
        score = round(0.85 * ls + 0.15 * energy_score(sig, *cut))
        if score < s.llm_min_score:
            continue
        final.append({**r, "start": cut[0], "end": cut[1], "score": score, "llm_score": round(ls)})

    picked: list[dict] = []
    for c in sorted(final, key=lambda c: -c["score"]):
        if len(picked) < n and all(_overlap((c["start"], c["end"]), (p["start"], p["end"])) < 0.3 for p in picked):
            picked.append(c)
    on_progress(1.0, f"Selected {len(picked)} clips")
    return {"category": category, "clips": picked, "summary": _summary(ranked.get("overview", ""), ranked.get("key_themes", []), sig, picked)}


def regenerate(llm: Provider, *, title: str, words: list[dict], category: str, target: int, start: float, end: float) -> dict | None:
    """Re-cut one moment with fresh context. Returns clip fields with snapped start/end, or None."""
    sents = sentences(words)
    ctx = [x for x in sents if x["e"] > start - 90 and x["s"] < end + 90]
    prompt = (
        f"Video: {title}\nCategory: {category}. {PLAYBOOKS.get(category, '')}\n"
        f"The current clip runs {start:.1f}-{end:.1f}s. Produce the strongest possible standalone clip of this moment "
        f"(about {target}s), choosing new boundaries from the context below if that makes it better, plus fresh title, description, "
        f"reason, hook_line, caption, hashtags, tags and scores.\n\n{RUBRIC}\n\nContext:\n{render(ctx, None)}"
    )
    r = llm.complete_json(SYSTEM, prompt, REGEN_SCHEMA, max_tokens=4000)
    cut = snap(r["start"], r["end"], sents, target)
    if not cut:
        return None
    return {**r, "start": cut[0], "end": cut[1]}


def _summary(overview: str, themes: list[str], sig: dict | None, clips: list[dict]) -> dict:
    return {
        "overview": overview,
        "keyThemes": themes[:6],
        "energyCurve": sig["curve"] if sig else [],
        "highlights": [{"t": c["start"], "label": c["title"]} for c in clips[:4]],
    }


def clip_words(words: list[dict], start: float, end: float) -> list[dict]:
    return [w for w in words if w["e"] >= start - TRIM_PAD and w["s"] <= end + TRIM_PAD]
