"""
Caption text helpers applied to Whisper word timings before captions are written:

* censor_words  - profanity (Indonesian + English) masked in the captions; returns the time windows to
                  silence and bleep in the audio
* align_lyrics  - official song lyrics replace misheard sung words, keeping Whisper's timing
Pure functions (unit-tested).
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any, Dict, List, Sequence, Tuple

# Words matched exactly; stems (ending with *) match any word starting with them.
PROFANITY = {
    # Indonesian / Javanese
    "anjing", "anjir*", "anjrit", "bangsat", "bajingan", "babi", "kontol", "memek", "ngentot", "ngewe", "entot*",
    "goblok", "goblog", "tolol", "bego", "kampret", "keparat", "jancok", "jancuk", "cok", "asu", "tai", "taik",
    "pantek", "pepek", "perek", "lonte", "pelacur", "brengsek", "sialan", "bacot", "kimak",
    # English
    "fuck*", "motherfuck*", "shit*", "bullshit", "bitch*", "asshole*", "bastard*", "dick", "dickhead", "pussy",
    "cunt*", "whore*", "slut*", "nigga*", "nigger*",
}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).lower()
    return re.sub(r"[^0-9a-z]+", "", s)


def is_profane(word: str) -> bool:
    w = _norm(word)
    if not w:
        return False
    for p in PROFANITY:
        if p.endswith("*"):
            if w.startswith(p[:-1]):
                return True
        elif w == p:
            return True
    return False


def censor_words(words: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Tuple[float, float]]]:
    """(words with profanity masked as 'f***', windows to mute)."""
    out, windows = [], []
    for w in words:
        txt = str(w.get("word", ""))
        if is_profane(txt):
            core = re.sub(r"[^\w]", "", txt)
            trail = re.findall(r"[.,!?;:]+$", txt)
            masked = (core[:1] + "*" * max(2, len(core) - 1)) if core else "***"
            out.append({**w, "word": masked + (trail[0] if trail else "")})
            windows.append((round(max(0.0, float(w["start"]) - 0.03), 3), round(float(w["end"]) + 0.03, 3)))
        else:
            out.append(dict(w))
    return out, windows


def align_lyrics(words: Sequence[Dict[str, Any]], lyrics: str) -> List[Dict[str, Any]]:
    """
    Replaces sung words with the official lyrics. Words that match keep their timing; misheard runs take the
    lyric words spread evenly over the same time span; lyric lines outside the clip are ignored.
    """
    lyric_tokens = [t for t in re.split(r"\s+", str(lyrics or "")) if _norm(t)]
    if not words or not lyric_tokens:
        return [dict(w) for w in words]
    a = [_norm(w.get("word", "")) for w in words]
    b = [_norm(t) for t in lyric_tokens]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    blocks = [m for m in sm.get_matching_blocks() if m.size]
    if not blocks or sum(m.size for m in blocks) < max(2, len(a) * 0.25):
        return [dict(w) for w in words]     # these lyrics do not belong to this clip
    # only the part of the lyrics this clip covers
    b0 = blocks[0].b - blocks[0].a
    b1 = blocks[-1].b + blocks[-1].size + (len(a) - (blocks[-1].a + blocks[-1].size))
    b_slice = b[max(0, b0):min(len(b), b1)]
    tok_slice = lyric_tokens[max(0, b0):min(len(b), b1)]
    sm = difflib.SequenceMatcher(a=a, b=b_slice, autojunk=False)
    out: List[Dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                out.append({**words[i1 + k], "word": tok_slice[j1 + k]})
        elif tag == "replace":
            st, en = float(words[i1]["start"]), float(words[i2 - 1]["end"])
            n = j2 - j1
            step = (en - st) / max(1, n)
            for k in range(n):
                out.append({"word": tok_slice[j1 + k], "start": round(st + k * step, 3), "end": round(st + (k + 1) * step - 0.02, 3)})
        elif tag == "insert":
            # lyric words Whisper missed: squeeze them into the gap before the next word
            # (they must end before the next word, or sorting by time would scramble the order)
            n = j2 - j1
            prev_end = float(out[-1]["end"]) if out else float(words[0]["start"])
            nxt = float(words[i1]["start"]) if i1 < len(words) else prev_end + 0.3 * n
            if out and nxt - prev_end < 0.12 * n:
                # gap too small: shorten the previous word to make room
                prev_end = max(float(out[-1]["start"]) + 0.08, min(prev_end, nxt - 0.12 * n))
                out[-1] = {**out[-1], "end": round(prev_end, 3)}
            span = max(0.0, nxt - prev_end)
            step = span / n
            for k in range(j2 - j1):
                st = prev_end + k * step
                out.append({"word": tok_slice[j1 + k], "start": round(st, 3), "end": round(st + step - 0.02, 3)})
        # "delete": words Whisper heard that are not in the lyrics (ad-libs, noise) are dropped
    return out


def subtract_ranges(segments: Sequence[Tuple[float, float]], cuts: Sequence[Tuple[float, float]],
                    min_len: float = 0.15) -> List[Tuple[float, float]]:
    """Kept segments minus the cut ranges (text-based editing: struck-out words); tiny leftovers dropped."""
    out = [(float(a), float(b)) for a, b in segments if b > a]
    for ca, cb in sorted((float(a), float(b)) for a, b in cuts if b > a):
        nxt: List[Tuple[float, float]] = []
        for a, b in out:
            if cb <= a or ca >= b:
                nxt.append((a, b))
                continue
            if ca > a:
                nxt.append((a, ca))
            if cb < b:
                nxt.append((cb, b))
        out = nxt
    return [(round(a, 3), round(b, 3)) for a, b in out if b - a >= min_len]


def snap_cuts_to_words(cuts: Sequence[Tuple[float, float]], words: Sequence[Dict[str, Any]],
                       tolerance: float = 0.45) -> List[Tuple[float, float]]:
    """Moves each cut's edges onto real word edges (cuts come from line-level transcript estimates)."""
    if not words:
        return [tuple(c) for c in cuts]
    spans = [(float(w["start"]), float(w["end"])) for w in words if "start" in w and "end" in w]
    out = []
    for a, b in cuts:
        inside = [(s, e) for s, e in spans if (s + e) / 2 >= a - tolerance * 0.5 and (s + e) / 2 <= b + tolerance * 0.5]
        if not inside:
            continue                      # nothing spoken there: leave it (probably a pause the user struck)
        out.append((min(s for s, _ in inside) - 0.03, max(e for _, e in inside) + 0.03))
    return out
