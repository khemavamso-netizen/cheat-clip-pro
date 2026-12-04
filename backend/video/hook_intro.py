"""
Hook intro templates for the first seconds of a short:

* hook text card  - a big, centred line (quote / title / teaser / custom) that pops in at 0:00 and
                    fades out after ``seconds``; written into the clip's existing .ass file.
* cold open       - the strongest 2-3 s (around the AI ``hook_time``) is played first, then the clip
                    starts from the beginning. Implemented as one more leading "keep segment", so it
                    composes with jump cuts, per-shot framing and subtitle remapping.

Pure helpers except :func:`append_hook_to_ass` (edits the .ass file in place).
"""
from __future__ import annotations

import re
import textwrap
from typing import Any, Dict, List, Optional, Sequence, Tuple

Segment = Tuple[float, float]

MIN_COLD_OPEN_OFFSET = 1.5   # hook already within the first 1.5 s -> nothing to move
MIN_COLD_OPEN_LEN = 1.0


def _ass_ts(t: float) -> str:
    h, rem = divmod(max(0.0, t), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def wrap_hook_text(text: str, max_chars: int = 15, max_lines: int = 3) -> List[str]:
    clean = re.sub(r"\s+", " ", re.sub(r"[{}\\\r\n]+", " ", str(text or ""))).strip()
    if not clean:
        return []
    lines = textwrap.wrap(clean, width=max_chars, break_long_words=False) or [clean]
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" .,;:") + "…"
    return lines


def append_hook_to_ass(ass_path: str, text: str, seconds: float = 2.5, font_name: str = "Montserrat",
                       canvas_h: int = 1920, y_percent: float = 58.0, pop: bool = True) -> bool:
    """Adds the hook card (style + one Dialogue line) to an existing .ass file. False when text is empty."""
    lines = wrap_hook_text(text)
    if not lines:
        return False
    dur = max(0.8, min(6.0, float(seconds)))
    y = int(round(canvas_h * max(15.0, min(70.0, y_percent)) / 100.0))
    with open(ass_path, "r", encoding="utf-8") as f:
        content = f.read()
    # Opaque box (BorderStyle 3) keeps the line readable over any footage; yellow-on-dark like most hook cards.
    style = (
        f"Style: HookStyle,{font_name},118,&H0000E6FF,&H000000FF,&H00101010,&H00101010,"
        f"-1,0,0,0,100,100,0,0,3,28,0,5,60,60,0,1\n"
    )
    if "Style: HookStyle" not in content and "[Events]" in content:
        content = content.replace("\n[Events]", "\n" + style + "\n[Events]", 1)
    body = "\\N".join(lines)
    anim = "{\\an5\\pos(540," + str(y) + ")\\fad(0,220)\\fscx70\\fscy70\\t(0,160,\\fscx108\\fscy108)\\t(160,260,\\fscx100\\fscy100)}"
    if not pop:   # "first frame = cover": fully readable on frame 0 (feeds show the first frame)
        anim = "{\\an5\\pos(540," + str(y) + ")\\fad(0,220)}"
    event = f"Dialogue: 9,{_ass_ts(0)},{_ass_ts(dur)},HookStyle,,0,0,0,,{anim}{body}\n"
    if not content.endswith("\n"):
        content += "\n"
    with open(ass_path, "w", encoding="utf-8") as f:
        f.write(content + event)
    return True


PEAK_MAX_LEN = 6.0           # a cold open on the peak line (+ its laugh) never runs longer than this
REACTION_FOLLOW_SEC = 2.5    # a reaction this soon after the peak line belongs to it (the laugh after a joke)
REACTION_MIN_STRENGTH = 2.8  # a loud burst must be this many times the clip's typical loudness
LAUGH_WORD_STRENGTH = 3.5    # "wkwk", "hahaha", "[tertawa]" in the words count as a strong reaction


def pick_reaction_hook(
    words: Sequence[Dict[str, Any]],
    bursts: Sequence[Tuple[float, float]],
    clip_duration: float,
    seconds: float = 2.5,
    keep_segments: Optional[Sequence[Segment]] = None,
) -> Optional[float]:
    """
    Cold open on the clip's biggest reaction (laughter, shouting, a loud burst) when the AI hook is
    already at the start: returns a clip-local ``hook_local`` for :func:`plan_cold_open`, or None.
    The cold open starts on the line just before the reaction (the setup), so it shows the cause AND the
    reaction. ``bursts`` = (clip-local time, strength) from ``reactions.loud_bursts`` on the clip's audio.
    Pure function.
    """
    from backend.video.reactions import LAUGH_RE

    dur = float(clip_duration)
    seconds = max(1.5, min(4.0, float(seconds)))
    cands = [(float(t), float(s)) for t, s in bursts or [] if float(s) >= REACTION_MIN_STRENGTH]
    for w in words or []:
        if LAUGH_RE.search(str(w.get("word", w.get("text")) or "")):
            cands.append((float(w.get("start", 0.0)), LAUGH_WORD_STRENGTH))
    lead = min(1.5, seconds * 0.6)          # how much of the setup comes before the reaction
    starts = sorted(float(w.get("start", 0.0)) for w in words or [])
    for t, _s in sorted(cands, key=lambda c: -c[1]):
        want = t - lead
        # begin on a word: the last word start at or before `want` (within 1.5 s), else `want` itself
        near = [st for st in starts if want - 1.5 <= st <= want + 0.2]
        start = near[-1] if near else want
        if start < MIN_COLD_OPEN_OFFSET or start > dur - MIN_COLD_OPEN_LEN - 0.5:
            continue
        if keep_segments and not any(a <= start and t <= b for a, b in keep_segments):
            continue                          # the reaction was cut away (pauses, text cuts, smart trim)
        return round(start + 0.15, 3)         # plan_cold_open starts 0.15 s before hook_local
    return None


def peak_window(
    words: Sequence[Dict[str, Any]],
    phrase: str,
    bursts: Sequence[Tuple[float, float]] = (),
    seconds: float = 2.5,
) -> Optional[Segment]:
    """
    Clip-local (start, end) of the clip's peak line - the AI's punchline: the joke, the reveal, the best
    insight - found word-for-word in ``words``. The window runs from the line's first word to its last, at
    least ``seconds`` long, and on to the laugh / shout right after it when there is one, up to PEAK_MAX_LEN.
    Pure function.
    """
    from backend.video.moments import match_phrase

    hit = match_phrase(words, phrase or "")
    if hit is None:
        return None
    first, last = hit
    start = float(words[first].get("start", 0.0))
    end = float(words[last].get("end", start))
    seconds = max(1.5, min(4.0, float(seconds)))
    end = max(end, start + seconds)
    after = [float(t) for t, s in bursts or [] if float(s) >= REACTION_MIN_STRENGTH and end - 1.0 <= float(t) <= end + REACTION_FOLLOW_SEC]
    if after:
        end = max(end, min(after) + 1.2)   # keep the start of the laugh
    return round(start, 3), round(min(end, start + PEAK_MAX_LEN), 3)


def plan_cold_open(
    words: Sequence[Dict[str, Any]],
    clip_duration: float,
    hook_local: Optional[float],
    seconds: float = 2.5,
    base_segments: Optional[Sequence[Segment]] = None,
    drop_fillers: bool = False,
    end_local: Optional[float] = None,
) -> Optional[Tuple[List[Segment], List[Dict[str, Any]], float]]:
    """
    Returns (segments, words_on_new_timeline, new_duration) with the hook moment prepended, or None when
    a cold open makes no sense (no hook, hook already at the start, clip too short).
    ``words`` / ``hook_local`` are clip-local (original timeline); ``base_segments`` are jump-cut keeps.
    ``end_local`` ends the cold open there (a peak line + its laugh, see :func:`peak_window`) instead of after
    ``seconds``.
    """
    from backend.video.edit_pipeline import remap_words, segments_duration

    dur = float(clip_duration)
    if hook_local is None or dur < 6.0:
        return None
    hook_local = float(hook_local)
    if hook_local < MIN_COLD_OPEN_OFFSET or hook_local > dur - MIN_COLD_OPEN_LEN:
        return None
    seconds = max(1.5, min(4.0, float(seconds)))

    # Start a hair before the hook line, and end on a word boundary when one is close
    hs = max(0.0, hook_local - 0.15)
    he = min(dur, hs + seconds)
    if end_local is not None:
        he = min(dur, max(hs + 1.5, min(float(end_local) + 0.08, hs + PEAK_MAX_LEN)))
    for w in ([] if end_local is not None else words or []):
        we = float(w.get("end", 0.0))
        if he - 0.4 <= we <= he + 0.6:
            he = min(dur, we + 0.08)
            break
    if he - hs < MIN_COLD_OPEN_LEN:
        return None

    base = list(base_segments) if base_segments else [(0.0, dur)]
    hook_words = []
    for w in words or []:
        st, en = float(w.get("start", 0.0)), float(w.get("end", 0.0))
        mid = (st + en) / 2.0
        if hs <= mid <= he:
            hook_words.append({**w, "start": round(max(0.0, st - hs), 3), "end": round(min(he - hs, en - hs), 3)})
    hook_len = he - hs
    rest = remap_words(words, base, drop_fillers=drop_fillers) if base_segments else [dict(w) for w in (words or [])]
    rest = [{**w, "start": round(float(w["start"]) + hook_len, 3), "end": round(float(w["end"]) + hook_len, 3)} for w in rest]
    segments = [(round(hs, 3), round(he, 3))] + [(float(a), float(b)) for a, b in base]
    return segments, hook_words + rest, round(segments_duration(segments), 3)
