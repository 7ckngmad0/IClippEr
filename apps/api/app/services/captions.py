"""Builds the ASS subtitle file that FFmpeg (libass) burns into an export.

Mirrors the studio preview (apps/web/src/components/app/caption-overlay.tsx and
lib/caption-styles.ts): same presets, same line grouping, same positions, so the
exported video looks like what you saw in the browser. The same file also carries
the watermark and the progress bar, so every overlay is drawn in one pass.
"""

from pathlib import Path

FONTS_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"

# Same ids and values as CAPTION_STYLES in apps/web/src/lib/caption-styles.ts.
STYLES: dict[str, dict] = {
    "bold-pop": dict(weight=900, upper=True, color="#ffffff", highlight="#facc15", stroke="#000000", stroke_w=6, shadow=True, anim="pop", per_line=3),
    "karaoke": dict(weight=800, upper=False, color="#ffffff", highlight="#22d3ee", stroke="#000000", stroke_w=4, shadow=True, anim="karaoke", per_line=5),
    "minimal": dict(weight=600, upper=False, color="#ffffff", highlight="#ffffff", stroke="#000000", stroke_w=0, shadow=True, anim="fade", per_line=6),
    "boxed": dict(weight=800, upper=True, color="#ffffff", highlight="#ffffff", stroke="#000000", stroke_w=3, shadow=False, anim="box", per_line=3, box="#8b5cf6"),
    "bounce": dict(weight=900, upper=True, color="#ffffff", highlight="#4ade80", stroke="#000000", stroke_w=6, shadow=True, anim="bounce", per_line=2),
    "neon": dict(weight=800, upper=False, color="#f0abfc", highlight="#ffffff", stroke="#a21caf", stroke_w=2, shadow=True, anim="pop", per_line=4),
}

# Bundled font files (assets/fonts). Each weight is its own family name inside the file.
FONT_WEIGHTS = {"Montserrat": (600, 800, 900), "Inter": (600, 800, 900), "Poppins": (600, 800, 900), "Roboto Slab": (600, 800, 900), "Bebas Neue": (400,)}
WEIGHT_NAMES = {400: "", 600: "SemiBold", 800: "ExtraBold", 900: "Black"}

POSITIONS = {"top": 0.12, "middle": 0.45, "bottom": 0.72}  # top edge of the caption block
EM_TO_ASS = 1.22  # libass sizes fonts by line height, CSS by em; this keeps them the same size
PRIMARY = "#8b5cf6"


def style_for(style_id: str) -> dict:
    return STYLES.get(style_id, STYLES["bold-pop"])


def font_name(family: str, weight: int) -> str:
    """The family name libass needs to pick the right bundled file (e.g. "Montserrat Black")."""
    weights = FONT_WEIGHTS.get(family)
    if not weights:
        return family  # not bundled: let libass find it on the system
    w = min(weights, key=lambda x: (abs(x - weight), -x))  # ties go heavier, like CSS
    return f"{family} {WEIGHT_NAMES[w]}".strip()


def ass_color(hex_color: str | None, alpha: float = 0.0) -> str:
    """'#rrggbb' -> '&HAABBGGRR' (ASS alpha: 0 = opaque)."""
    h = (hex_color or "#ffffff").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        h = "ffffff"
    return f"&H{round(alpha * 255):02X}{h[4:6]}{h[2:4]}{h[0:2]}&".upper()


def ts(t: float) -> str:
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _clean(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def group_words(words: list[dict], per_line: int, overrides: dict | None = None) -> list[dict]:
    """Same rules as groupWords() in the web app: max N words, break on sentence ends and pauses > 0.6 s."""
    overrides = overrides or {}
    groups: list[dict] = []
    cur: dict | None = None
    for i, w in enumerate(words):
        text = overrides.get(str(i), overrides.get(i, w["w"]))
        if not str(text).strip():
            continue
        prev = cur["words"][-1] if cur else None
        if cur is None or len(cur["words"]) >= per_line or (prev and (prev["w"].endswith((".", "!", "?")) or w["s"] - prev["e"] > 0.6)):
            cur = {"words": [], "start": w["s"], "end": w["e"]}
            groups.append(cur)
        cur["words"].append({**w, "w": str(text)})
        cur["end"] = w["e"]
    return groups


def _line(words: list[dict], active: int | None, st: dict, color: str, highlight: str, size: float, outline: float, shadow: float) -> str:
    """One caption line with the active word styled for the preset's animation.

    After a styled word the changed tags are set back explicitly (not with \\r), so a
    fade running on the whole line keeps going.
    """
    hl, base = ass_color(highlight), ass_color(color)
    out = []
    for k, w in enumerate(words):
        text = _clean(w["w"].upper() if st["upper"] else w["w"])
        anim = st["anim"]
        if anim == "karaoke" and active is not None and k <= active:
            text = f"{{\\c{hl}}}{text}{{\\c{base}}}"
        elif k == active and anim in ("pop", "bounce"):
            s = 112 if anim == "pop" else 120
            text = f"{{\\c{hl}\\t(0,90,\\fscx{s}\\fscy{s})}}{text}{{\\c{base}\\fscx100\\fscy100}}"
        elif k == active and anim == "box":
            pad = max(2, round(size * 0.16))
            text = (f"{{\\c{hl}\\3c{ass_color(st.get('box', PRIMARY))}\\bord{pad}\\shad0}}{text}"
                    f"{{\\c{base}\\3c{ass_color(st['stroke'])}\\bord{outline:.1f}\\shad{shadow:.1f}}}")
        out.append(text)
    return " ".join(out)


FADE_MS = 140  # same as the preview's line entrance
SHADOW_ALPHA = round(0.4 * 255)  # matches the Caption style's BackColour


def _fade(since_show: float) -> str:
    """Fade-in for an event that starts `since_show` seconds into its caption line."""
    ms = since_show * 1000
    if ms >= FADE_MS:
        return ""
    start = round(255 * (1 - ms / FADE_MS))
    shadow = max(start, SHADOW_ALPHA)
    return (f"\\1a&H{start:02X}&\\3a&H{start:02X}&\\4a&H{shadow:02X}&"
            f"\\t(0,{round(FADE_MS - ms)},\\1a&H00&\\3a&H00&\\4a&H{SHADOW_ALPHA:02X}&)")


def build_ass(*, words: list[dict], edit: dict, start: float, end: float, width: int, height: int) -> str:
    """ASS document for a clip running from source second `start` to `end`."""
    st = style_for(edit.get("captionStyleId", "bold-pop"))
    scale = width / 1080
    dur = end - start
    size = float(edit.get("captionSize", 64)) * scale
    family = edit.get("fontFamily") or "Montserrat"
    color = edit.get("captionColor") or st["color"]
    highlight = edit.get("highlightColor") or st["highlight"]
    outline = st["stroke_w"] / 2 * scale  # CSS stroke is centred on the edge; only half shows outside
    shadow = 2.5 * scale if st["shadow"] else 0
    margin = round(width * 0.06)

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font_name(family, st["weight"])},{size * EM_TO_ASS:.1f},{ass_color(color)},{ass_color(color)},{ass_color(st["stroke"])},{ass_color("#000000", 0.4)},0,0,0,0,100,100,0,0,1,{outline:.1f},{shadow:.1f},8,{margin},{margin},0,1
Style: Mark,{font_name("Montserrat", 900)},{26 * scale * EM_TO_ASS:.1f},{ass_color("#ffffff", 0.2)},{ass_color("#ffffff")},{ass_color("#000000", 0.65)},{ass_color("#000000", 0.65)},0,0,0,0,100,100,0,0,3,{6 * scale:.1f},0,9,0,0,0,1
Style: Bar,Arial,10,{ass_color("#ffffff")},{ass_color("#ffffff")},{ass_color("#000000")},{ass_color("#000000")},0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []

    if edit.get("progressBar"):
        bh = max(4, round(height * 0.012))
        y = height - bh
        shape = f"m 0 0 l {width} 0 {width} {bh} 0 {bh}"
        events.append(f"Dialogue: 0,{ts(0)},{ts(dur)},Bar,,0,0,0,,{{\\pos(0,{y})\\p1\\c{ass_color('#ffffff')}\\alpha&HCC&}}{shape}")
        events.append(
            f"Dialogue: 0,{ts(0)},{ts(dur)},Bar,,0,0,0,,{{\\pos(0,{y})\\p1\\c{ass_color(PRIMARY)}"
            f"\\clip(0,{y},0,{height})\\t(0,{round(dur * 1000)},\\clip(0,{y},{width},{height}))}}{shape}"
        )

    if edit.get("watermark"):
        events.append(f"Dialogue: 2,{ts(0)},{ts(dur)},Mark,,0,0,0,,{{\\pos({round(width * 0.96)},{round(height * 0.03)})}}IClippEr")

    if edit.get("captionsEnabled", True):
        pos = f"\\pos({width // 2},{round(height * POSITIONS.get(edit.get('captionPosition', 'bottom'), 0.72))})"
        groups = [g for g in group_words(words, st["per_line"], edit.get("wordOverrides")) if g["end"] > start and g["start"] < end]
        for gi, g in enumerate(groups):
            show = max(start, g["start"] - 0.05)
            hide = min(end, g["end"] + 0.25, groups[gi + 1]["start"] - 0.05 if gi + 1 < len(groups) else end)
            if hide <= show:
                continue
            ws = g["words"]
            if st["anim"] in ("fade", "none"):
                segs = [(show, hide, None)]
            else:
                # One event per moment the highlighted word changes.
                bounds = [show] + [max(show, w["s"]) for w in ws[1:]] + [min(hide, ws[-1]["e"] + 0.05)]
                segs = [(bounds[k], bounds[k + 1], k) for k in range(len(ws))]
                if ws[0]["s"] > show:
                    segs[0] = (max(show, ws[0]["s"]), segs[0][1], 0)
                    segs.insert(0, (show, max(show, ws[0]["s"]), None))
                if bounds[-1] < hide:
                    segs.append((bounds[-1], hide, len(ws) - 1 if st["anim"] == "karaoke" else None))
            for si, (a, b, active) in enumerate(segs):
                a, b = max(a, start), min(b, end)
                if b - a < 0.01:
                    continue
                line = _line(ws, active, st, color, highlight, size, outline, shadow)
                events.append(f"Dialogue: 1,{ts(a - start)},{ts(b - start)},Caption,,0,0,0,,{{{pos}{_fade(a - show)}}}{line}")

    return header + "\n".join(events) + "\n"
