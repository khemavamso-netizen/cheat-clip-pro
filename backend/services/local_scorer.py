"""Clip selection without any AI model ("Tanpa AI" engine).

Candidates are windows of whole transcript lines that fit the requested clip
length. Each window is scored from signals available offline:

- audience retention (YouTube heatmap `engagement` per line),
- the opening line: hooks such as questions, numbers, strong claims,
- excitement and reactions inside the clip (laughter, exclamations),
- words from the user's focus prompt,
- clean boundaries (no dangling connector at the start, no unfinished end,
  no channel intro).

The best windows are then picked greedily without overlap and without
near-duplicate topics.
"""

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Set

from backend.services.clip_boundaries import (
    HANGING_END_WORDS,
    ends_sentence,
    has_hanging_end,
    has_weak_start,
    is_intro_greeting,
)

# Openers that tend to stop the scroll (Indonesian and English).
_HOOK_RE = re.compile(
    r"\b(kenapa|mengapa|gimana|bagaimana|apa yang|ternyata|rahasia|jangan|harus|pertama kali|"
    r"gila|parah|serius|bayangin|tahu nggak|tau gak|tau nggak|fakta|sebenarnya|sebenernya|"
    r"why|how|what if|never|secret|truth|actually|nobody|everyone|stop|imagine|the reason|"
    r"biggest|worst|best|mistake)\b",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?\b")
_LAUGH_RE = re.compile(r"\b(?:wk(?:wk)+|ha(?:ha)+|he(?:he)+|lol|lmao)\b|\[(?:tertawa|laughter|laughs|tawa)\]", re.IGNORECASE)
_REACTION_RE = re.compile(r"\[(?:tepuk tangan|applause|cheering|sorak)\]", re.IGNORECASE)
_STOPWORDS = frozenset(
    "yang dan di ke dari ini itu aku saya kamu kita kami dia mereka ada tidak nggak gak ya juga sudah udah "
    "akan bisa jadi kalau kalo karena tapi atau dengan untuk buat sama lagi aja saja kan sih dong nah oke "
    "the a an and or but to of in on at for with is are was were be it this that i you we they he she "
    "so just like really very".split()
)
_FIRST_PERSON = frozenset({"aku", "saya", "gue", "gw", "i", "me", "my", "mine"})


def _words(text: str) -> List[str]:
    return re.findall(r"[0-9a-zA-ZÀ-ÿ']+", (text or "").lower())


def _content_words(text: str) -> Set[str]:
    return {w for w in _words(text) if len(w) > 2 and w not in _STOPWORDS}


def hook_strength(text: str) -> float:
    """0..1: how strongly a line works as an opening."""
    t = text or ""
    score = 0.0
    if "?" in t:
        score += 0.35
    if _HOOK_RE.search(t):
        score += 0.4
    if _NUMBER_RE.search(t):
        score += 0.2
    if "!" in t:
        score += 0.1
    return min(1.0, score)


def _excitement(text: str) -> float:
    t = text or ""
    return 0.5 * len(_LAUGH_RE.findall(t)) + 0.4 * len(_REACTION_RE.findall(t)) + 0.15 * t.count("!")


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def _title_from(lines: Sequence[Dict[str, Any]]) -> str:
    """Short title from the opening (max 8 words, no first person, no dangling last word)."""
    start = max(range(min(3, len(lines))), key=lambda i: hook_strength(lines[i].get("text", "")))
    text = " ".join(str(line.get("text", "")) for line in lines[start:start + 3])
    words = [w for w in text.split() if w.lower().strip(",.!?") not in _FIRST_PERSON and not w.startswith("[")]
    words = words[:8]
    while len(words) > 3 and words[-1].lower().strip(",.!?") in HANGING_END_WORDS:
        words.pop()
    title = " ".join(words).strip(" ,.;:-")
    return title[:1].upper() + title[1:] if title else "Momen menarik"


def build_candidates(
    lines: Sequence[Dict[str, Any]],
    min_duration: float,
    max_duration: float,
    start_bound: float = 0.0,
    end_bound: float = 0.0,
) -> List[Dict[str, Any]]:
    """For every start line, the best-fitting window of consecutive lines within [min, max] seconds."""
    clean = [
        line for line in lines
        if str(line.get("text", "")).strip()
        and float(line.get("end", 0.0)) > float(line.get("start", 0.0))
        and (start_bound <= 0 or float(line.get("start", 0.0)) >= start_bound - 0.5)
        and (end_bound <= 0 or float(line.get("end", 0.0)) <= end_bound + 0.5)
    ]
    out: List[Dict[str, Any]] = []
    target = (min_duration + max_duration) / 2.0
    for i in range(len(clean)):
        start = float(clean[i]["start"])
        best_j = None
        best_gap = None
        for j in range(i, len(clean)):
            dur = float(clean[j]["end"]) - start
            if dur > max_duration:
                break
            if dur < min_duration:
                continue
            # Prefer endings on a finished sentence, then lengths near the middle of the range.
            finished = ends_sentence(clean[j]["text"]) and not has_hanging_end(clean[j]["text"])
            gap = abs(dur - target) - (8.0 if finished else 0.0)
            if best_gap is None or gap < best_gap:
                best_gap, best_j = gap, j
        if best_j is not None:
            out.append({"lines": clean[i:best_j + 1]})
    return out


def score_candidate(cand: Dict[str, Any], focus: Set[str], peak_engagement: float) -> float:
    """0..100 score of one candidate window."""
    lines = cand["lines"]
    text = " ".join(str(line.get("text", "")) for line in lines)
    dur = max(1.0, float(lines[-1]["end"]) - float(lines[0]["start"]))

    retention = 0.0
    if peak_engagement > 0:
        eng = [float(line.get("engagement") or 0.0) for line in lines]
        retention = min(1.0, (0.6 * (sum(eng) / len(eng)) + 0.4 * max(eng)) / peak_engagement)

    opening = " ".join(str(line.get("text", "")) for line in lines[:2])
    hook = hook_strength(opening)
    excitement = 1.0 - math.exp(-0.6 * _excitement(text))
    density = min(1.0, len(_words(text)) / (dur * 2.6))  # ~2.6 words/s is lively speech
    focus_hit = min(1.0, len(_content_words(text) & focus) / max(1.0, min(4.0, len(focus)))) if focus else 0.0

    # weights: retention, hook, excitement, density, focus
    w = [0.38, 0.24, 0.14, 0.09, 0.15] if focus else [0.45, 0.28, 0.16, 0.11, 0.0]
    if peak_engagement <= 0:
        # No heatmap: spread the retention weight over the language signals.
        rest = sum(w[1:])
        w = [0.0] + [x / rest for x in w[1:]]
    score = 100.0 * (w[0] * retention + w[1] * hook + w[2] * excitement + w[3] * density + w[4] * focus_hit)

    first_text = str(lines[0].get("text", ""))
    last_text = str(lines[-1].get("text", ""))
    if has_weak_start(first_text):
        score -= 15
    if has_hanging_end(last_text) or not ends_sentence(last_text):
        score -= 8
    if is_intro_greeting(first_text, float(lines[0]["start"])):
        score -= 25
    return max(1.0, min(100.0, score))


def score_clips_locally(
    transcript: Sequence[Dict[str, Any]],
    target_count: int,
    min_duration: float,
    max_duration: float,
    start_bound: float = 0.0,
    end_bound: float = 0.0,
    focus: Optional[str] = None,
    max_topic_overlap: float = 0.5,
) -> List[Dict[str, Any]]:
    """Pick up to target_count non-overlapping clips, best first, in the analyzer's clip format."""
    if target_count <= 0 or not transcript:
        return []
    min_duration = max(3.0, float(min_duration))
    max_duration = max(min_duration + 1.0, float(max_duration))
    candidates = build_candidates(transcript, min_duration, max_duration, start_bound, end_bound)
    if not candidates:
        return []
    peak = max((float(line.get("engagement") or 0.0) for line in transcript), default=0.0)
    focus_terms = _content_words(focus or "")
    for cand in candidates:
        cand["score"] = score_candidate(cand, focus_terms, peak)
        cand["topic"] = _content_words(" ".join(str(line.get("text", "")) for line in cand["lines"]))
    candidates.sort(key=lambda c: c["score"], reverse=True)

    chosen: List[Dict[str, Any]] = []
    for cand in candidates:
        s = float(cand["lines"][0]["start"])
        e = float(cand["lines"][-1]["end"])
        if any(max(s, c["s"]) < min(e, c["e"]) for c in chosen):
            continue
        if any(_jaccard(cand["topic"], c["topic"]) > max_topic_overlap for c in chosen):
            continue
        chosen.append({**cand, "s": s, "e": e})
        if len(chosen) >= target_count:
            break

    clips: List[Dict[str, Any]] = []
    for cand in chosen:
        lines = cand["lines"]
        hook_line = max(lines[: min(3, len(lines))], key=lambda line: hook_strength(line.get("text", "")))
        quotes = sorted(
            lines,
            key=lambda line: hook_strength(line.get("text", "")) + _excitement(line.get("text", "")),
            reverse=True,
        )
        clips.append({
            "title": _title_from(lines),
            "start_time": round(cand["s"], 2),
            "end_time": round(cand["e"], 2),
            "hook_time": round(float(hook_line["start"]), 2),
            "virality_score": int(round(cand["score"])),
            "key_quotes": [str(q.get("text", "")).strip() for q in quotes[:2] if str(q.get("text", "")).strip()],
            "title_suggestion": "",
            "caption_suggestion": "",
            "hashtag_suggestion": "",
            "standalone": not has_weak_start(str(lines[0].get("text", ""))),
            "story_complete": ends_sentence(str(lines[-1].get("text", ""))),
        })
    return clips
