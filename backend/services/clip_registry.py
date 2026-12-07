"""
Local registry of rendered clips, for clipping marketplaces (Clippo, Konten.com, Content Rewards):

* uniqueness guard - every render gets a visual fingerprint (dHash of 16 frames); a new render that looks
  like an earlier one (same footage and edit) is flagged, because marketplaces reject "substantially
  identical" clips even from another account;
* edit proof       - a JSON next to each MP4 with the source, cut points, settings, word timings and the
  caption file, since marketplaces may ask for raw files / editing history when they review a clip.
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.config import EXPORTS_DIR

REGISTRY = Path(EXPORTS_DIR) / "clip_registry.json"
FRAMES = 16
SAME_FRAME_BITS = 10       # dHash hamming distance under which two frames show the same picture
SIMILAR_SHARE = 0.5        # share of frames that must match to call two clips near-identical
MAX_ENTRIES = 2000
_LOCK = threading.Lock()
SECRET_KEYS = {"ai_engine", "speaker_profiles", "cookies"}


def fingerprint(video: str, duration: float) -> List[int]:
    """16 dHashes (64-bit) of frames spread over the clip."""
    rate = FRAMES / max(1.0, float(duration))
    res = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", video, "-an",
                          "-vf", f"fps={rate:.5f},scale=9:8,format=gray", "-frames:v", str(FRAMES),
                          "-f", "rawvideo", "-"], capture_output=True, timeout=120)
    data = res.stdout
    hashes = []
    for i in range(len(data) // 72):
        px = data[i * 72:(i + 1) * 72]
        bits = 0
        for row in range(8):
            for col in range(8):
                bits = (bits << 1) | (1 if px[row * 9 + col] > px[row * 9 + col + 1] else 0)
        hashes.append(bits)
    return hashes


def similarity(a: Sequence[int], b: Sequence[int]) -> float:
    """Share of frames of ``a`` that have a near-identical frame in ``b``. Pure."""
    if not a or not b:
        return 0.0
    hits = sum(1 for x in a if min(bin(x ^ y).count("1") for y in b) <= SAME_FRAME_BITS)
    return hits / len(a)


def _load() -> List[Dict[str, Any]]:
    try:
        data = json.loads(REGISTRY.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def check_and_register(file_name: str, title: str, hashes: List[int], batch_id: str,
                       campaign: str = "", video_id: str = "", start: float = 0.0, end: float = 0.0) -> Optional[Dict[str, Any]]:
    """Most similar earlier clip ({title, file, created, score, same_batch}) or None; then records this one."""
    with _LOCK:
        entries = _load()
        best: Tuple[float, Optional[Dict[str, Any]]] = (0.0, None)
        for e in entries:
            if e.get("file") == file_name:
                continue
            sc = similarity(hashes, e.get("hashes") or [])
            if sc > best[0]:
                best = (sc, e)
        entries = [e for e in entries if e.get("file") != file_name]
        entries.append({"file": file_name, "title": title, "created": int(time.time()), "batch": batch_id,
                        "campaign": campaign, "hashes": hashes,
                        "video_id": video_id, "start": round(float(start), 2), "end": round(float(end), 2)})
        try:
            REGISTRY.write_text(json.dumps(entries[-MAX_ENTRIES:]), encoding="utf-8")
        except Exception:
            pass
    score, match = best
    if match is None or score < SIMILAR_SHARE:
        return None
    return {"title": match.get("title"), "file": match.get("file"), "created": match.get("created"),
            "score": round(score, 2), "same_batch": match.get("batch") == batch_id}


def rendered_ranges(video_id: str) -> List[Dict[str, Any]]:
    """Earlier renders of one source video: [{start, end, title, created}] (to flag repeats before rendering)."""
    with _LOCK:
        entries = _load()
    return [{"start": e.get("start"), "end": e.get("end"), "title": e.get("title"), "created": e.get("created")}
            for e in entries if video_id and e.get("video_id") == video_id and e.get("end")]


def write_proof(mp4_path: str, payload: Dict[str, Any]) -> Optional[str]:
    """``<clip>_proof.json`` next to the MP4 (no API keys / cookies)."""
    clean = dict(payload)
    settings = dict(clean.get("settings") or {})
    for k in SECRET_KEYS:
        settings.pop(k, None)
    clean["settings"] = settings
    out = Path(mp4_path).with_name(Path(mp4_path).stem + "_proof.json")
    try:
        out.write_text(json.dumps(clean, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        return str(out)
    except Exception:
        return None


BY_VIDEO = Path(EXPORTS_DIR) / "by_video"


def source_folder_name(title: Optional[str], video_id: Optional[str]) -> str:
    """Folder name for one source video: its title (filesystem-safe) plus a short id so titles never collide."""
    import re as _re
    clean = _re.sub(r'[\\/*?:"<>|\x00-\x1f]+', "", str(title or "")).strip().strip(".")[:60].strip()
    vid = _re.sub(r"[^A-Za-z0-9_-]", "", str(video_id or ""))[-24:]
    if clean and vid:
        return f"{clean} [{vid}]"
    return clean or vid or "video"


def file_into_folder(folder: str, *paths: Optional[str]) -> Optional[str]:
    """Hard-links (or copies) rendered files into exports/by_video/<folder>/; returns that folder."""
    import os
    import shutil
    if not folder:
        return None
    dest = BY_VIDEO / folder
    try:
        dest.mkdir(parents=True, exist_ok=True)
        for p in paths:
            if not p or not os.path.exists(p):
                continue
            target = dest / Path(p).name
            if target.exists():
                continue
            try:
                os.link(p, target)
            except OSError:
                shutil.copy2(p, target)
        return str(dest)
    except Exception:
        return None
