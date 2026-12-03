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


def _clean(s: str, n: int) -> str:
    s = re.sub(r"[{}\\]", "", str(s or "")).strip()
    return s[:n]


# ── headline card ────────────────────────────────────────────────────────────────────────────────

def headline_prompt(title: str, text: str, lang: str, speaker: str = "") -> str:
    lang_name = "Indonesian" if lang == "id" else "English"
    return (
        "Write an on-screen news-style headline card for a short video clip (TikTok / Reels / Shorts).\n"
        f"Clip title: {title}\nSpeaker (if known): {speaker or 'unknown'}\nWhat is said:\n---\n{text[:2500]}\n---\n"
        f"In {lang_name}. Three parts:\n"
        "- kicker: 2-4 words, punchy, the hook (e.g. a warning or a claim)\n"
        "- highlight: 2-4 words, the key phrase that completes the kicker\n"
        "- context: one sentence, max 12 words: who says what (use the speaker's name if known)\n"
        "No emojis, no hashtags, no quotes around the text.\n"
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


# ── comment question ─────────────────────────────────────────────────────────────────────────────

def question_prompt(title: str, text: str, lang: str) -> str:
    lang_name = "Indonesian (casual, like a TikTok caption)" if lang == "id" else "English (casual)"
    return (
        "Write ONE short question to show at the end of a short video and in its caption, so viewers comment their "
        "opinion or experience. It must be about this clip's topic, easy to answer, max 10 words, no hashtags or emojis.\n"
        f"Clip title: {title}\nWhat is said:\n---\n{text[:2500]}\n---\nIn {lang_name}.\n"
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
