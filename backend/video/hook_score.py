"""
Hook score for one clip: how strong its first ~3 seconds are (0-10) and up to three stronger start points
nearby (transcript line starts). AI when an engine is configured, otherwise a heuristic on the opening line.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Sequence

FILLER_START = re.compile(r"^(jadi|nah|oke|ok|eh+|em+|hmm+|ya|terus|trus|so|um+|uh+|well|and|dan|tapi|but|okay)\b", re.I)
STRONG = [
    (re.compile(r"\?"), 2.0, "question"),
    (re.compile(r"\d"), 1.5, "number"),
    (re.compile(r"\b(rahasia|ternyata|jangan|stop|salah|bohong|gila|parah|pertama kali|nggak ada yang|secret|never|stop|wrong|nobody|truth|actually)\b", re.I), 2.0, "curiosity"),
    (re.compile(r"\b(kamu|lu|lo|anda|you)\b", re.I), 1.0, "direct"),
]


def _lines_in(transcript: Sequence[Dict[str, Any]], a: float, b: float) -> List[Dict[str, Any]]:
    return [l for l in transcript if float(l.get("end", l.get("start", 0))) > a and float(l.get("start", 0)) < b]


def opening_text(transcript: Sequence[Dict[str, Any]], start: float, seconds: float = 3.5) -> str:
    return " ".join(str(l.get("text", "")).strip() for l in _lines_in(transcript, start, start + seconds)).strip()


def heuristic_score(text: str) -> float:
    t = text.strip()
    if not t:
        return 2.0
    score = 4.0
    if FILLER_START.match(t):
        score -= 2.0
    for rx, pts, _ in STRONG:
        if rx.search(t):
            score += pts
    if len(t.split()) < 3:
        score -= 1.0
    return max(0.0, min(10.0, round(score, 1)))


def heuristic(transcript: Sequence[Dict[str, Any]], start: float, end: float) -> Dict[str, Any]:
    base = heuristic_score(opening_text(transcript, start))
    cands = []
    for l in _lines_in(transcript, start - 20, start + 20):
        s = float(l.get("start", 0))
        if abs(s - start) < 1.0 or end - s < 12:
            continue
        sc = heuristic_score(opening_text(transcript, s))
        if sc > base + 0.9:
            cands.append({"start": round(s, 2), "opening": opening_text(transcript, s)[:120], "score": sc, "why": ""})
    cands.sort(key=lambda c: -c["score"])
    return {"score": base, "reason": "", "alternatives": cands[:3], "source": "heuristic"}


def build_prompt(transcript: Sequence[Dict[str, Any]], start: float, end: float, title: str, lang: str) -> str:
    window = _lines_in(transcript, start - 25, min(end, start + 30))
    lines = "\n".join(f"{float(l.get('start', 0)):.1f} {str(l.get('text', '')).strip()}" for l in window)
    lang_name = "Indonesian" if lang == "id" else "English"
    return (
        "You judge the opening of a short-form clip (TikTok / Reels / Shorts). Viewers decide in the first 2-3 seconds.\n"
        f"Clip title: {title}\nClip runs from {start:.1f}s to {end:.1f}s.\n"
        "Transcript around the start (seconds then text):\n---\n" + lines + "\n---\n"
        "1. Score the CURRENT opening (the words in its first ~3 s) from 0 to 10: strong = starts on a surprising claim, "
        "a result, a question, a number or emotion; weak = greetings, filler, setup without tension.\n"
        "2. Suggest up to 3 alternative start times that open stronger. Each MUST be one of the line start times above, "
        f"at most 20 s before or after the current start and at least 12 s before {end:.1f}s. Only suggest clearly better openings.\n"
        f"Write `reason` and `why` in {lang_name}, max 15 words each.\n"
        'Reply with JSON only: {"score": 6.5, "reason": "...", "alternatives": [{"start": 123.4, "score": 8.5, "why": "..."}]}'
    )


def parse(raw: str, transcript: Sequence[Dict[str, Any]], start: float, end: float) -> Optional[Dict[str, Any]]:
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except Exception:
        return None
    starts = sorted({round(float(l.get("start", 0)), 2) for l in _lines_in(transcript, start - 21, start + 21)})
    alts = []
    for a in data.get("alternatives") or []:
        try:
            s = float(a.get("start"))
        except Exception:
            continue
        snap = min(starts, key=lambda x: abs(x - s)) if starts else s   # snap to a real line start
        if abs(snap - s) > 1.5 or abs(snap - start) < 1.0 or end - snap < 12:
            continue
        alts.append({"start": snap, "opening": opening_text(transcript, snap)[:120],
                     "score": max(0.0, min(10.0, float(a.get("score") or 0))), "why": str(a.get("why") or "")[:140]})
    try:
        score = max(0.0, min(10.0, float(data.get("score"))))
    except Exception:
        return None
    alts.sort(key=lambda c: -c["score"])
    return {"score": score, "reason": str(data.get("reason") or "")[:160], "alternatives": alts[:3], "source": "ai"}
