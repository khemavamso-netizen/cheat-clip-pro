"""
Reaction moments (laughter, applause, excited outbursts) as a hint for the clip-picking AI.

Two cheap signals:
* transcript markers: "[tertawa]", "(laughs)", "hahaha", "wkwk", "[applause]", and clusters of exclamations;
* loud bursts in the audio: short windows much louder than the speaker's normal level (laughing, shouting,
  cheering), read from the source's smallest audio stream at 4 kHz mono (nothing is saved).
"""
from __future__ import annotations

import logging
import re
import subprocess
from typing import Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger("cheat-clip-pro")

LAUGH_RE = re.compile(
    r"\[(?:tertawa|tawa|ketawa|laugh\w*|chuckl\w*)\]|\((?:tertawa|tawa|ketawa|laugh\w*|chuckl\w*)\)"
    r"|\b(?:a?ha(?:ha)+h?|he(?:he){2,}|wk(?:wk)+\w*|kwk\w*|lol|lmao|ngakak)\b", re.I)
APPLAUSE_RE = re.compile(r"\[(?:applause|tepuk tangan|cheer\w*|sorak\w*)\]|\((?:applause|tepuk tangan|cheer\w*)\)", re.I)
EXCLAIM_RE = re.compile(
    r"\b(?:anjir\w*|anjay|gila+|astaga|ya ampun|buset|waduh|wah+|wow+|omg|oh my god|no way|what the|holy)\b", re.I)

AUDIO_RATE = 4000
WINDOW = 0.5


def text_reactions(transcript: Sequence[Dict]) -> List[Tuple[float, str]]:
    """(time, kind) from transcript markers; exclamations count only in clusters (2+ within 8 s)."""
    out: List[Tuple[float, str]] = []
    exclaims: List[float] = []
    for line in transcript or []:
        text = str(line.get("text") or "")
        t = float(line.get("start") or 0.0)
        if LAUGH_RE.search(text):
            out.append((t, "laughter"))
        elif APPLAUSE_RE.search(text):
            out.append((t, "applause"))
        elif EXCLAIM_RE.search(text):
            exclaims.append(t)
    for i, t in enumerate(exclaims):
        if (i > 0 and t - exclaims[i - 1] <= 8) or (i + 1 < len(exclaims) and exclaims[i + 1] - t <= 8):
            out.append((t, "outburst"))
    return out


def loud_bursts(samples, rate: int = AUDIO_RATE, window: float = WINDOW, top: int = 30) -> List[Tuple[float, float]]:
    """(time, strength) of windows far above the typical loudness; strength = ratio to the median."""
    import numpy as np
    n = int(rate * window)
    if samples is None or len(samples) < n * 20:
        return []
    k = len(samples) // n
    frames = np.asarray(samples[: k * n], dtype=np.float32).reshape(k, n)
    rms = np.sqrt((frames ** 2).mean(axis=1))
    voiced = rms[rms > 1e-4]
    if voiced.size < 20:
        return []
    med = float(np.median(voiced))
    thresh = max(med * 2.4, float(np.percentile(voiced, 97)))
    hits = np.where(rms >= thresh)[0]
    bursts: List[Tuple[float, float]] = []
    last = -10.0
    for i in hits:
        t = i * window
        strength = float(rms[i] / med)
        if t - last < 4.0 and bursts:           # merge nearby windows, keep the strongest
            if strength > bursts[-1][1]:
                bursts[-1] = (bursts[-1][0], strength)
        else:
            bursts.append((t, strength))
        last = t
    bursts.sort(key=lambda b: -b[1])
    return sorted(bursts[:top])


def read_audio(source: str, duration: float, timeout: float = 75.0):
    """Mono 4 kHz float samples of the whole source, or None. Remote links are read as a stream."""
    import numpy as np
    inp: Optional[str] = source
    if source.startswith("http"):
        try:
            import yt_dlp
            opts = {"format": "worstaudio/bestaudio/best", "quiet": True, "no_warnings": True, "skip_download": True}
            with yt_dlp.YoutubeDL(opts) as ydl:
                inp = (ydl.extract_info(source, download=False) or {}).get("url")
        except Exception as e:
            logger.info(f"Reaction audio: no stream ({e})")
            return None
    if not inp:
        return None
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", inp, "-t", f"{max(1.0, duration):.1f}",
           "-vn", "-ac", "1", "-ar", str(AUDIO_RATE), "-f", "s16le", "-"]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired:
        logger.info("Reaction audio: timed out")
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def detect_reactions(transcript: Sequence[Dict], source: Optional[str], duration: float,
                     use_audio: bool = True) -> List[Tuple[float, str]]:
    found = text_reactions(transcript)
    if use_audio and source and 0 < duration <= 3 * 3600:
        samples = read_audio(source, duration)
        if samples is not None:
            found += [(t, "loud") for t, _ in loud_bursts(samples)]
    found.sort()
    merged: List[Tuple[float, str]] = []
    for t, kind in found:
        if merged and t - merged[-1][0] < 3.0:
            if kind in ("laughter", "applause") and merged[-1][1] not in ("laughter", "applause"):
                merged[-1] = (merged[-1][0], kind)
            continue
        merged.append((t, kind))
    return merged[:40]


def reactions_prompt(reactions: Sequence[Tuple[float, str]]) -> str:
    if not reactions:
        return ""
    labels = {"laughter": "laughter", "applause": "applause", "outburst": "excited outburst", "loud": "loud audio burst"}
    items = ", ".join(f"{t:.0f}s ({labels.get(k, k)})" for t, k in reactions)
    return (
        "REACTION MOMENTS (detected laughter, applause, outbursts and loud bursts): " + items + ".\n"
        "- These are where the audience or speakers reacted. Prefer clips that contain one, with the setup before it "
        "and the reaction near the end (or open on it as the hook). A loud burst alone can be noise: check the transcript.\n\n"
    )
