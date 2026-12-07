"""
Editing helpers added from the 2026 clipper analysis:

* jump cuts      - drop dead air and filler words using word-level timestamps
* gap clips      - join non-consecutive moments of the source into one clip
* punch-in zoom  - alternating zoom at cuts / emphasis words (hides jump cuts)
* audio cleanup  - denoise + loudness normalisation for the original voice

All timestamps are clip-local seconds (the clip file starts at 0.0). Pure functions only, so the
module is cheap to unit test. The ffmpeg wiring lives in backend/video_engine.render_clip_to_mp4.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

Segment = Tuple[float, float]

# Hesitation sounds in Indonesian and English. Deliberately conservative: real words such as "ya"
# or "kan" are NOT included because removing them changes the meaning of a sentence.
FILLER_WORDS = frozenset({
    "eh", "ehh", "ehm", "em", "emm", "emmm", "hmm", "hm", "mm", "mmm", "uh", "uhh", "uhm", "um", "umm",
    "er", "erm", "ah", "ahh", "aa", "aaa", "ee", "eee", "anu", "ehe",
})

AUDIO_CLEANUP_LEVELS = ("off", "light", "strong")

# Minimum duration of a kept segment; shorter fragments produce audible clicks / flicker.
_MIN_SEGMENT = 0.18


def _norm(word: Any) -> str:
    return re.sub(r"[^\w]+", "", str(word or "").lower(), flags=re.UNICODE)


def is_filler(word: Any) -> bool:
    return _norm(word) in FILLER_WORDS


def _clean_words(words: Sequence[Dict[str, Any]], duration: float) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for w in words or []:
        try:
            st = max(0.0, float(w.get("start", 0.0)))
            en = min(float(duration), float(w.get("end", st + 0.2)))
        except (TypeError, ValueError):
            continue
        if en <= st:
            continue
        out.append({**w, "start": st, "end": en})
    out.sort(key=lambda x: x["start"])
    return out


def compute_keep_segments(
    words: Sequence[Dict[str, Any]],
    clip_duration: float,
    max_pause: float = 0.45,
    keep_pause: float = 0.14,
    remove_fillers: bool = True,
    lead_pad: float = 0.08,
    tail_pad: float = 0.30,
) -> Optional[List[Segment]]:
    """
    Returns the clip-local segments to KEEP, or None when cutting would not change anything
    (no words, or nothing worth removing). Pauses longer than `max_pause` are shortened to
    roughly `keep_pause`; filler words are removed; leading silence is trimmed.
    """
    dur = float(clip_duration)
    ws = _clean_words(words, dur)
    if not ws or dur <= 1.0:
        return None

    kept = [w for w in ws if not (remove_fillers and is_filler(w["word"] if "word" in w else w.get("text")))]
    if not kept:
        return None

    half = keep_pause / 2.0
    segments: List[Segment] = []
    seg_start = max(0.0, kept[0]["start"] - lead_pad)
    seg_end = kept[0]["end"]
    prev_idx = ws.index(kept[0])
    for w in kept[1:]:
        idx = ws.index(w)
        gap = w["start"] - seg_end
        removed_filler_between = any(
            remove_fillers and is_filler(x.get("word", x.get("text"))) for x in ws[prev_idx + 1:idx]
        )
        if gap > max_pause or (removed_filler_between and gap > 0.12):
            segments.append((seg_start, min(dur, seg_end + half)))
            seg_start = max(seg_end + half, w["start"] - half)
        seg_end = w["end"]
        prev_idx = idx
    segments.append((seg_start, min(dur, seg_end + tail_pad)))

    segments = _merge_short(segments)
    removed = dur - sum(e - s for s, e in segments)
    if removed < 0.3:
        return None
    return [(round(s, 3), round(e, 3)) for s, e in segments]


def _merge_short(segments: List[Segment]) -> List[Segment]:
    merged: List[Segment] = []
    for s, e in segments:
        if merged and (s - merged[-1][1] < 0.02):
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        elif (e - s) < _MIN_SEGMENT and merged:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def normalize_segments(raw: Any, clip_start: float, clip_end: float) -> Optional[List[Segment]]:
    """
    Converts explicit gap-clip segments (ABSOLUTE source seconds, e.g. [{"start":12,"end":20}, ...])
    into clip-local segments. Returns None when fewer than two valid, non-overlapping segments remain.
    """
    if not isinstance(raw, (list, tuple)):
        return None
    local: List[Segment] = []
    for item in raw:
        try:
            if isinstance(item, dict):
                s, e = float(item.get("start", item.get("start_time"))), float(item.get("end", item.get("end_time")))
            else:
                s, e = float(item[0]), float(item[1])
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        s = max(s, clip_start) - clip_start
        e = min(e, clip_end) - clip_start
        if e - s >= _MIN_SEGMENT:
            local.append((round(s, 3), round(e, 3)))
    local.sort()
    cleaned: List[Segment] = []
    for s, e in local:
        if cleaned and s < cleaned[-1][1]:
            s = cleaned[-1][1]
            if e - s < _MIN_SEGMENT:
                continue
        cleaned.append((s, e))
    return cleaned if len(cleaned) >= 2 else None


def segments_duration(segments: Sequence[Segment]) -> float:
    return sum(max(0.0, e - s) for s, e in segments)


def segment_offsets(segments: Sequence[Segment]) -> List[float]:
    """Start time of every kept segment in the NEW (cut) timeline."""
    offs, acc = [], 0.0
    for s, e in segments:
        offs.append(acc)
        acc += e - s
    return offs


def remap_words(words: Sequence[Dict[str, Any]], segments: Sequence[Segment], drop_fillers: bool = True) -> List[Dict[str, Any]]:
    """Moves word timestamps into the cut timeline; words outside every segment are dropped."""
    offs = segment_offsets(segments)
    out: List[Dict[str, Any]] = []
    for w in words or []:
        try:
            st, en = float(w.get("start", 0.0)), float(w.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        if drop_fillers and is_filler(w.get("word", w.get("text"))):
            continue
        mid = (st + en) / 2.0
        for (s, e), off in zip(segments, offs):
            if s - 1e-6 <= mid <= e + 1e-6:
                ns = off + max(0.0, st - s)
                ne = off + min(e - s, max(en - s, ns - off + 0.05))
                out.append({**w, "start": round(ns, 3), "end": round(max(ne, ns + 0.05), 3)})
                break
    return out


def build_cut_filters(segments: Sequence[Segment], has_audio: bool, src_v: str = "[0:v]", src_a: str = "[0:a:0]") -> Tuple[List[str], str, Optional[str]]:
    """
    ffmpeg filter chains that trim + concatenate the kept segments. Returns (chains, video_label, audio_label).
    Short audio fades at every joint prevent clicks.
    """
    n = len(segments)
    chains: List[str] = []
    fade = 0.012
    for i, (s, e) in enumerate(segments):
        chains.append(f"{src_v}trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS[cv{i}]")
        if has_audio:
            seg_len = max(0.05, e - s)
            f = min(fade, seg_len / 4.0)
            chains.append(
                f"{src_a}atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS,"
                f"afade=t=in:d={f:.3f},afade=t=out:st={max(0.0, seg_len - f):.3f}:d={f:.3f}[ca{i}]"
            )
    if has_audio:
        inputs = "".join(f"[cv{i}][ca{i}]" for i in range(n))
        chains.append(f"{inputs}concat=n={n}:v=1:a=1[vcut][acut]")
        return chains, "[vcut]", "[acut]"
    inputs = "".join(f"[cv{i}]" for i in range(n))
    chains.append(f"{inputs}concat=n={n}:v=1:a=0[vcut]")
    return chains, "[vcut]", None


# ---------------------------------------------------------------- punch-in zoom

def compute_zoom_windows(
    words: Sequence[Dict[str, Any]],
    total_duration: float,
    cut_times: Sequence[float] = (),
    min_spacing: float = 1.9,
    max_windows: int = 14,
) -> List[Segment]:
    """
    Picks the time windows (cut-timeline seconds) that are shown zoomed in. Beats are the joints between
    jump cuts (alternating zoom hides the cut) plus emphasis words; every second beat starts a zoomed window.
    """
    beats: List[float] = [t for t in cut_times if 0.4 < t < total_duration - 0.6]
    for w in words or []:
        txt = str(w.get("word", w.get("text", "")) or "")
        core = _norm(txt)
        st = float(w.get("start", 0.0))
        emphasis = (
            any(ch.isdigit() for ch in core)
            or (len(core) >= 7)
            or txt.rstrip().endswith(("!", "?"))
        )
        if emphasis and 0.9 < st < total_duration - 0.8:
            beats.append(st)
    beats = sorted(set(round(b, 3) for b in beats))

    picked: List[float] = []
    for b in beats:
        if not picked or b - picked[-1] >= min_spacing:
            picked.append(b)

    windows: List[Segment] = []
    # picked[0] starts a zoom, picked[1] ends it (back to wide), picked[2] zooms again, ...
    for i in range(0, len(picked), 2):
        a = picked[i]
        b = picked[i + 1] if i + 1 < len(picked) else min(total_duration, a + 2.2)
        if b - a >= 0.5:
            windows.append((round(a, 3), round(min(b, total_duration), 3)))
        if len(windows) >= max_windows:
            break
    return windows


def build_zoom_filter(
    windows: Sequence[Segment],
    canvas_w: int,
    canvas_h: int,
    strength: float = 1.12,
    fps: int = 30,
    focus_y: float = 0.42,
    punch: Sequence[Segment] = (),
    punch_strength: float = 1.3,
) -> Optional[str]:
    """
    Punch-in zoom with a ~0.1s ease via zoompan (fixed output size, so the filtergraph is never reconfigured).
    Source is normalised to `fps` first so output frame number maps directly to time.
    ``punch`` windows (AI punchline) zoom harder and faster with a short decaying shake.
    """
    if not windows and not punch:
        return None
    z = max(1.02, min(1.4, float(strength)))
    zp = max(1.05, min(1.5, float(punch_strength)))
    ease = 0.10

    def activity(segs, e):
        terms = [f"clip(min((on/{fps}-{a:.3f})/{e},({b:.3f}-on/{fps})/{e}),0,1)" for a, b in segs]
        return f"max(0,min(1,{'+'.join(terms)}))"

    parts = []
    if windows:
        parts.append(f"{z - 1.0:.3f}*{activity(windows, ease)}")
    shake = "0"
    if punch:
        parts.append(f"{zp - 1.0:.3f}*{activity(punch, 0.06)}")
        # decaying shake during the first 0.45 s of each punch
        shake_terms = [f"between(on/{fps},{a:.3f},{a + 0.45:.3f})*(1-(on/{fps}-{a:.3f})/0.45)" for a, _ in punch]
        shake = f"14*sin(on*2.7)*({'+'.join(shake_terms)})"
    zexpr = f"1+{'+'.join(parts)}"
    return (
        f"fps={fps},zoompan=z='{zexpr}':"
        f"x='max(0,min(iw-iw/zoom,(iw-iw/zoom)/2+{shake}))':y='(ih-ih/zoom)*{focus_y:.2f}':d=1:s={canvas_w}x{canvas_h}:fps={fps}"
    )


# ---------------------------------------------------------------- audio

def build_audio_cleanup_chain(level: str) -> Optional[str]:
    """Voice cleanup chain for the ORIGINAL audio (applied before BGM / SFX are mixed in)."""
    lvl = (level or "off").strip().lower()
    if lvl == "light":
        return "highpass=f=70,afftdn=nr=10:nf=-28,acompressor=threshold=-20dB:ratio=2.5:attack=8:release=120,loudnorm=I=-16:TP=-1.5:LRA=11"
    if lvl == "strong":
        return "highpass=f=90,lowpass=f=14000,afftdn=nr=20:nf=-32,acompressor=threshold=-22dB:ratio=3.5:attack=5:release=100,loudnorm=I=-15:TP=-1.5:LRA=9"
    return None


# ---------------------------------------------------------------- smart trim (clip edges)

def smart_trim_window(
    words: Sequence[Dict[str, Any]],
    clip_duration: float,
    shot_cuts: Sequence[float] = (),
    pre_roll: float = 0.12,
    tail: float = 0.28,
    edge_shot: float = 0.6,
) -> Optional[Segment]:
    """
    Tidier clip edges from word timings (clip-local seconds). Returns (start, end) or None when the clip
    already starts/ends cleanly.

    * start just before the first complete word (drops dead air before speech)
    * end just after the last complete word; a word cut off by the clip end is dropped
    * a camera cut within ``edge_shot`` of either edge becomes the edge, so no 1-frame flash of another shot
    """
    dur = float(clip_duration)
    ws = _clean_words(words, dur)
    if dur < 3.0 or not ws:
        return None

    start = 0.0
    first = ws[0]
    # (A first word at 0.0 is not treated as cut off: word timing snaps speech within 0.75 s to 0.0.)
    if first["start"] > pre_roll + 0.05:
        start = max(0.0, first["start"] - pre_roll)

    last = ws[-1]
    if last["end"] >= dur - 0.04 and len(ws) > 1:
        last = ws[-2]  # last word runs into the clip end -> likely cut off
    end = min(dur, last["end"] + tail)

    # Snap an edge to a nearby camera cut only when that cut does not slice a word (speech always wins)
    for c in sorted(shot_cuts):
        if start < c <= start + edge_shot and first["start"] >= c - 0.05:
            start = c
        if end - edge_shot <= c < end and last["end"] <= c + 0.05:
            end = c
            break

    if end - start < max(2.0, dur * 0.5):
        return None  # never shrink a clip drastically
    if start < 0.05 and end > dur - 0.05:
        return None
    return (round(start, 3), round(end, 3))


def intersect_segments(segments: Sequence[Segment], window: Segment) -> List[Segment]:
    a, b = window
    out = []
    for s, e in segments:
        s2, e2 = max(s, a), min(e, b)
        if e2 - s2 >= _MIN_SEGMENT:
            out.append((round(s2, 3), round(e2, 3)))
    return out
