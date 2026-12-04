"""
Engagement text for a clip:
* headline card ("news headline" hook): a short uppercase kicker, a highlighted key phrase and one line of
  context (who says what), stacked in boxes with an accent bar; on screen from 0:00;
* comment question: one short question in the last seconds (and for the caption) that invites opinions:
  comments are a strong ranking signal on TikTok, Reels and Shorts.
AI text when an engine is configured, otherwise simple fallbacks.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import textwrap
from typing import Any, Dict, List, Optional, Sequence

PINK = "&H005F11E0"      # BGR of #E0115F
ACCENT = "&H0000D4FF"    # BGR of #FFD400
INK = "&H00141414"
WHITE = "&H00FFFFFF"


def _json(raw: str) -> Optional[Dict[str, Any]]:
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def _ts(t: float) -> str:
    h, rem = divmod(max(0.0, t), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _avoid(words: Sequence[str]) -> str:
    """Campaign rule for AI-written text (e.g. finance campaigns: no promised profits)."""
    ws = [str(w).strip() for w in (words or []) if str(w).strip()][:40]
    return ("Never use these words or claims (the campaign rejects them): " + ", ".join(ws) + ".\n") if ws else ""


def _clean(s: str, n: int) -> str:
    s = re.sub(r"[{}\\]", "", str(s or "")).strip()
    return s[:n]


# ── headline card ────────────────────────────────────────────────────────────────────────────────

def headline_prompt(title: str, text: str, lang: str, speaker: str = "", avoid: Sequence[str] = ()) -> str:
    lang_name = "Indonesian" if lang == "id" else "English"
    return (
        "Write an on-screen news-style headline card for a short video clip (TikTok / Reels / Shorts).\n"
        f"Clip title: {title}\nSpeaker (if known): {speaker or 'unknown'}\nWhat is said:\n---\n{text[:2500]}\n---\n"
        f"In {lang_name}. Three parts:\n"
        "- kicker: 2-4 words, punchy, the hook (e.g. a warning or a claim)\n"
        "- highlight: 2-4 words, the key phrase that completes the kicker\n"
        "- context: one sentence, max 12 words: who says what (use the speaker's name if known)\n"
        "No emojis, no hashtags, no quotes around the text. The transcript comes from speech recognition: fix misheard words using the title; if unsure about a name, leave it out instead of guessing.\n"
        + _avoid(avoid) +
        'Reply with JSON only: {"kicker": "...", "highlight": "...", "context": "..."}'
    )


def parse_headline(raw: str) -> Optional[Dict[str, str]]:
    d = _json(raw)
    if not d or not str(d.get("kicker") or "").strip():
        return None
    return {"kicker": _clean(d.get("kicker"), 40), "highlight": _clean(d.get("highlight"), 40), "context": _clean(d.get("context"), 110)}


def fallback_headline(title: str) -> Dict[str, str]:
    words = str(title or "").split()
    if len(words) <= 3:
        return {"kicker": " ".join(words), "highlight": "", "context": ""}
    cut = max(2, len(words) // 2)
    return {"kicker": " ".join(words[:cut]), "highlight": " ".join(words[cut:cut + 5]), "context": ""}


def headline_events(h: Dict[str, str], seconds: float, font: str, x: int = 150, y: int = 1150, fade_in: int = 160) -> List[str]:
    """ASS Style lines + Dialogue events for the card (1080x1920 canvas)."""
    styles = [
        f"Style: HeadKicker,{font},66,{INK},{INK},{WHITE},{WHITE},-1,0,0,0,100,100,0,0,3,12,0,7,0,0,0,1",
        f"Style: HeadHi,{font},66,{PINK},{PINK},{WHITE},{WHITE},-1,-1,0,0,100,100,0,0,3,12,0,7,0,0,0,1",
        f"Style: HeadCtx,{font},50,{INK},{INK},{WHITE},{WHITE},0,0,0,0,100,100,0,0,3,10,0,7,0,0,0,1",
        f"Style: HeadBar,{font},20,{ACCENT},{ACCENT},{ACCENT},{ACCENT},0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
    ]
    end = _ts(max(1.0, seconds))
    fade = f"\\fad({max(0, int(fade_in))},220)"   # 0 when frame 0 is the cover
    lines: List[tuple] = []
    if h.get("kicker"):
        lines.append(("HeadKicker", h["kicker"].upper(), 92))
    if h.get("highlight"):
        lines.append(("HeadHi", h["highlight"].upper() + ("" if h["highlight"].endswith(("!", "?", ".")) else "!"), 92))
    for part in textwrap.wrap(h.get("context") or "", 30)[:2]:
        lines.append(("HeadCtx", part, 70))
    if not lines:
        return []
    events, cy = [], y
    for style, text, step in lines:
        events.append(f"Dialogue: 8,{_ts(0)},{end},{style},,0,0,0,,{{\\an7\\pos({x},{cy}){fade}}}{text}")
        cy += step
    bar_h = cy - y - 10
    draw = f"m 0 0 l 36 0 l 36 10 l 10 10 l 10 {bar_h - 10} l 36 {bar_h - 10} l 36 {bar_h} l 0 {bar_h}"
    events.append(f"Dialogue: 7,{_ts(0)},{end},HeadBar,,0,0,0,,{{\\an7\\pos({x - 44},{y - 14}){fade}\\p1}}{draw}{{\\p0}}")
    return styles + events


# ── narrative headline: one third-person sentence on a white block (youth-media caption style) ──
def narrative_prompt(title: str, text: str, lang: str, speaker: str = "", avoid: Sequence[str] = ()) -> str:
    lang_name = "Indonesian (casual, like Indonesian media captions)" if lang == "id" else "English (casual)"
    return (
        "Write the on-screen headline sentence for a short video clip, the way Indonesian youth media accounts do: "
        "ONE sentence in third person that says who does what and makes people curious, e.g. "
        "'Cowok ini jelasin kenapa ...', 'Momen <name> cerita soal ...', 'Pakar ini bongkar alasan ...'.\n"
        f"Clip title: {title}\nSpeaker (if known): {speaker or 'unknown'}\nWhat is said:\n---\n{text[:2500]}\n---\n"
        f"In {lang_name}, 8-13 words, sentence case (not all caps), ends with a period, no emojis, no hashtags. "
        "The transcript comes from speech recognition: fix misheard words using the title; if unsure about a name, leave it out instead of guessing.\n"
        + _avoid(avoid) +
        'Reply with JSON only: {"sentence": "..."}'
    )

def parse_narrative(raw: str) -> Optional[str]:
    import json
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return None
    try:
        s = str(json.loads(m.group(0)).get("sentence") or "").strip()
    except Exception:
        return None
    s = re.sub(r"[{}\\]", "", s)[:160]
    if not s:
        return None
    return s if s[-1] in ".!?" else s + "."

def fallback_narrative(title: str) -> str:
    t = re.sub(r"\s+", " ", str(title or "")).strip()
    if not t:
        return ""
    t = t[0].upper() + t[1:].lower() if t.isupper() else t
    return t if t[-1] in ".!?" else t + "."

FONT_FILES = {
    "Helvetica Neue": ["/System/Library/Fonts/HelveticaNeue.ttc"],
    "Arial": ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf", "C:/Windows/Fonts/arial.ttf"],
}


def _measure(font: str, size: int):
    try:
        from PIL import ImageFont
        for path in FONT_FILES.get(font, []) + FONT_FILES["Arial"]:
            try:
                f = ImageFont.truetype(path, size)
                return lambda t: f.getlength(t)
            except Exception:
                continue
    except Exception:
        pass
    return lambda t: len(t) * size * 0.5          # rough fallback


def fit_lines(sentence: str, width: int, font: str):
    """Biggest size (118..72) whose greedy wrap fits in 4 lines of `width` px; lines fill the width."""
    words = sentence.split()
    for size in range(118, 70, -6):
        w = _measure(font, size)
        lines, cur = [], ""
        for word in words:
            test = f"{cur} {word}".strip()
            if w(test) <= width:
                cur = test
            else:
                if cur:
                    lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
        if len(lines) <= 4:
            return size, lines
    return 72, lines[:5]


def narrative_events(sentence: str, seconds: float, font: str = "Helvetica Neue", handle: Optional[str] = None,
                     y_bottom: int = 1690, canvas_w: int = 1080) -> List[str]:
    """One solid white block, nearly full width, big light sans text, a soft grey fade at the bottom and
    (optional) the creator's handle bold at the bottom-right: the youth-media "headline sentence" card."""
    margin, pad = 28, 18
    size, lines = fit_lines(sentence, canvas_w - 2 * margin - 24, font)
    if not lines:
        return []
    line_h = int(size * 1.14)
    brand_h = 92 if handle else 30
    box_h = pad + line_h * len(lines) + brand_h
    x0, x1 = margin, canvas_w - margin
    y0 = y_bottom - box_h
    end = _ts(max(1.0, seconds))
    styles = [
        f"Style: NarrText,{font},{size},&H00141414,&H00141414,&H00000000,&H00000000,0,0,0,0,100,100,1,0,1,0,0,7,0,0,0,1",
        "Style: NarrBox,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
        "Style: NarrBrand,Bebas Neue,78,&H00141414,&H00141414,&H00000000,&H00000000,0,0,0,0,100,100,2,0,1,0,0,9,0,0,0,1",
    ]
    w, h = x1 - x0, box_h
    ev = [f"Dialogue: 6,0:00:00.00,{end},NarrBox,,0,0,0,,{{\\an7\\pos({x0},{y0})\\p1}}m 0 0 l {w} 0 l {w} {h} l 0 {h}{{\\p0}}"]
    # soft grey fade over the bottom of the block (stacked translucent bands)
    fade_h = min(170, h // 3)
    for i in range(10):
        band_y = y0 + h - fade_h + i * fade_h // 10
        alpha = 0xF6 - i * 0x0B
        ev.append(f"Dialogue: 6,0:00:00.00,{end},NarrBox,,0,0,0,,{{\\an7\\pos({x0},{band_y})\\c&H00B4B4B4&\\alpha&H{alpha:02X}&\\p1}}m 0 0 l {w} 0 l {w} {h - (band_y - y0)} l 0 {h - (band_y - y0)}{{\\p0}}")
    ty = y0 + pad - int(size * 0.12)
    for i, line in enumerate(lines):
        ev.append(f"Dialogue: 7,0:00:00.00,{end},NarrText,,0,0,0,,{{\\an7\\pos({x0 + 12},{ty + i * line_h})}}{line}")
    if handle:
        ev.append(f"Dialogue: 7,0:00:00.00,{end},NarrBrand,,0,0,0,,{{\\an3\\pos({x1 - 14},{y_bottom - 8})}}{handle.upper().lstrip('@')}")
    return styles + ev


# ── SECUIL hook label: short uppercase headline on the account colour (brand kit: max 3 lines, 76-96 px) ──

APP_FONTS = Path(__file__).resolve().parents[1] / "fonts"


def short_hook_prompt(title: str, sentence: str, text: str, lang: str, avoid: Sequence[str] = ()) -> str:
    lang_name = "Indonesian" if lang == "id" else "English"
    return (
        "Write a very short on-screen hook headline for a short video (TikTok): 4 to 8 words, punchy, accurate to what "
        "is said, no clickbait, no emojis, no hashtags.\n"
        f"Clip title: {title}\nLonger headline: {sentence}\nWhat is said:\n---\n{text[:2000]}\n---\n"
        f"In {lang_name}. The transcript comes from speech recognition: fix misheard words using the title; if unsure "
        "about a name, leave it out.\n" + _avoid(avoid) +
        'Reply with JSON only: {"hook": "..."}'
    )


def parse_short_hook(raw: str) -> Optional[str]:
    d = _json(raw)
    h = _clean((d or {}).get("hook"), 70).rstrip(".")
    return h if 2 <= len(h.split()) <= 10 else None


def _font_path(family: str) -> Optional[str]:
    f = next((x for x in APP_FONTS.glob("*.[ot]tf") if x.stem.lower() == family.lower()), None)
    return str(f) if f else None


def _measurer(font: str, size: int):
    path = _font_path(font)
    try:
        from PIL import ImageFont
        f = ImageFont.truetype(path, size) if path else None
        if f:
            return lambda t: f.getlength(t)
    except Exception:
        pass
    return lambda t: len(t) * size * 0.45


def _balanced(words: List[str], k: int, w) -> Optional[List[str]]:
    """Split words into k lines minimising the widest line (small word counts: exhaustive)."""
    n = len(words)
    if k > n:
        return None
    if k == 1:
        return [" ".join(words)]
    best, best_w = None, None
    from itertools import combinations
    for cuts in combinations(range(1, n), k - 1):
        parts = [" ".join(words[a:b]) for a, b in zip((0,) + cuts, cuts + (n,))]
        widest = max(w(x) for x in parts)
        if best_w is None or widest < best_w:
            best, best_w = parts, widest
    return best


def label_lines(text: str, max_w: int = 750, font: str = "Anton", sizes=range(96, 75, -4), max_lines: int = 3,
                pad: int = 14, max_h: Optional[int] = None):
    """Biggest size (then fewest lines) whose evenly split lines fit `max_w` px (box padding included) and, if
    given, `max_h` px in height. None when nothing fits."""
    words = text.upper().split()
    if not words or len(words) > 14:
        return None
    for size in sizes:
        w = _measurer(font, size)
        for k in range(1, max_lines + 1):
            if max_h is not None and int(size * 1.22) * k > max_h:
                break
            lines = _balanced(words, k, w)
            if lines and all(w(l) + 2 * pad <= max_w for l in lines):
                return size, lines
    return None


def label_hook_events(text: str, seconds: float, font_family: str, fg: str, bg: str, x: int = 90, top: int = 340,
                      max_w: int = 750, font_file_stem: str = "Anton") -> List[str]:
    """Uppercase label lines on the account colour, left-aligned. The group's height is stored in the Name field
    ("h=...") so the card can be moved away from faces later."""
    fit = label_lines(text, max_w, font_file_stem)
    if not fit:
        return []
    size, lines = fit
    line_h = int(size * 1.22)
    h = line_h * len(lines)
    end = _ts(max(1.0, seconds))
    def col(c: str) -> str:
        c = c.lstrip("#")
        return f"&H00{c[4:6]}{c[2:4]}{c[0:2]}".upper()
    styles = [f"Style: SecHook,{font_family},{size},{col(fg)},{col(fg)},{col(bg)},{col(bg)},0,0,0,0,100,100,1,0,3,14,0,7,0,0,0,1"]
    return styles + [f"Dialogue: 8,0:00:00.00,{end},SecHook,h={h},0,0,0,,{{\\an7\\pos({x},{top + i * line_h})\\fad(0,180)}}{l}"
                     for i, l in enumerate(lines)]


# ── comment question ─────────────────────────────────────────────────────────────────────────────

def question_prompt(title: str, text: str, lang: str, avoid: Sequence[str] = ()) -> str:
    lang_name = "Indonesian (casual, like a TikTok caption)" if lang == "id" else "English (casual)"
    return (
        "Write ONE short question to show at the end of a short video and in its caption, so viewers comment their "
        "opinion or experience. It must be about this clip's topic, easy to answer, max 10 words, no hashtags or emojis.\n"
        f"Clip title: {title}\nWhat is said:\n---\n{text[:2500]}\n---\nIn {lang_name}.\n"
        + _avoid(avoid) +
        'Reply with JSON only: {"question": "..."}'
    )


def parse_question(raw: str) -> Optional[str]:
    d = _json(raw)
    q = _clean((d or {}).get("question"), 90)
    if not q:
        return None
    return q if q.endswith("?") else q + "?"


def fallback_question(lang: str) -> str:
    return "Kalau kamu, setuju nggak?" if lang == "id" else "Would you agree?"


def question_events(question: str, duration: float, font: str, seconds: float = 3.2, end_gap: float = 0.0) -> List[str]:
    styles = [f"Style: EndQ,{font},64,{INK},{INK},{WHITE},&H64000000,-1,0,0,0,100,100,0,0,3,16,0,5,60,60,0,1"]
    lines = textwrap.wrap(question, 22)[:3]
    if not lines:
        return []
    stop = max(0.5, duration - end_gap)
    start = max(0.0, stop - seconds)
    body = "\\N".join(lines)
    return styles + [f"Dialogue: 9,{_ts(start)},{_ts(stop)},EndQ,,0,0,0,,{{\\an5\\pos(540,1000)\\fad(180,0)\\fscx92\\fscy92\\t(0,180,\\fscx100\\fscy100)}}{body}"]


def append_to_ass(ass_path: str, lines: Sequence[str]) -> bool:
    """Adds Style lines to [V4+ Styles] and Dialogue lines to [Events]."""
    if not lines:
        return False
    styles = [l for l in lines if l.startswith("Style:")]
    events = [l for l in lines if l.startswith("Dialogue:")]
    with open(ass_path, "r", encoding="utf-8") as f:
        content = f.read()
    if styles:
        m = re.search(r"(\[V4\+ Styles\][^\[]*?Format:[^\n]*\n)", content)
        if m:
            content = content[: m.end()] + "\n".join(styles) + "\n" + content[m.end():]
    content = content.rstrip("\n") + "\n" + "\n".join(events) + "\n"
    with open(ass_path, "w", encoding="utf-8") as f:
        f.write(content)
    return True
