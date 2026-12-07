"""
Background-music check for a clip (copyrighted music gets videos muted or blocked on TikTok / Reels / Shorts).

Signals:
* auto-caption markers ("[musik]", "[music]", "♪") inside the clip window: the strongest hint;
* audio: in the quietest moments (pauses between phrases) a music bed keeps the same notes from frame to
  frame and the pauses are not silent; speech pauses are silent or random room noise.
Heuristic, not a fingerprint: it says "music likely", not which song.
"""
from __future__ import annotations

import re
import subprocess
from typing import Any, Dict, Optional, Sequence

RATE = 8000
MARKER_RE = re.compile(r"\[(?:musik|music|lagu|song)\]|\((?:musik|music)\)|♪|♫", re.I)


def audio_features(samples, rate: int = RATE) -> Dict[str, float]:
    import numpy as np
    x = np.asarray(samples, dtype=np.float32)
    n = int(rate * 0.064)
    k = len(x) // n
    if k < 40:
        return {"consistency": 0.0, "pause_level": 0.0}
    frames = x[: k * n].reshape(k, n)
    rms = np.sqrt((frames ** 2).mean(axis=1)) + 1e-9
    med = float(np.median(rms))
    quiet = np.sort(np.argsort(rms)[: max(12, int(k * 0.2))])
    spec = np.abs(np.fft.rfft(frames[quiet] * np.hanning(n), axis=1))
    band = spec[:, int(80 * n / rate): int(2000 * n / rate)] + 1e-9
    band = band / np.linalg.norm(band, axis=1, keepdims=True)
    consistency = float(np.mean(np.sum(band[:-1] * band[1:], axis=1)))
    return {"consistency": round(consistency, 3), "pause_level": round(float(np.mean(rms[quiet]) / med), 3)}


def audio_says_music(f: Dict[str, float]) -> float:
    """0..1: steady notes in the pauses and pauses that are not silent."""
    c = max(0.0, min(1.0, (f["consistency"] - 0.68) / 0.15))
    p = max(0.0, min(1.0, (f["pause_level"] - 0.08) / 0.12))
    return round(c * p, 3)


def marker_share(transcript: Sequence[Dict[str, Any]], start: float, end: float) -> float:
    lines = [l for l in transcript or [] if float(l.get("end", l.get("start", 0))) > start and float(l.get("start", 0)) < end]
    if not lines:
        return 0.0
    return round(sum(1 for l in lines if MARKER_RE.search(str(l.get("text", "")))) / len(lines), 3)


def read_window(source: str, start: float, end: float, timeout: float = 60.0):
    import numpy as np
    inp: Optional[str] = source
    if source.startswith("http"):
        import yt_dlp
        opts = {"format": "worstaudio/bestaudio/best", "quiet": True, "no_warnings": True, "skip_download": True}
        with yt_dlp.YoutubeDL(opts) as ydl:
            inp = (ydl.extract_info(source, download=False) or {}).get("url")
    if not inp:
        return None
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, start):.2f}", "-i", inp,
           "-t", f"{max(1.0, end - start):.2f}", "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    if proc.returncode != 0 or not proc.stdout:
        return None
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def music_check(source: Optional[str], start: float, end: float, transcript: Sequence[Dict[str, Any]] = ()) -> Dict[str, Any]:
    markers = marker_share(transcript, start, end)
    feats: Dict[str, float] = {}
    audio = 0.0
    if source:
        try:
            samples = read_window(source, start, end)
            if samples is not None:
                feats = audio_features(samples)
                audio = audio_says_music(feats)
        except Exception:
            pass
    likelihood = round(max(audio, min(1.0, markers * 3)), 3)
    return {"likelihood": likelihood, "music": likelihood >= 0.5, "markers": markers, "audio": audio, **feats}
