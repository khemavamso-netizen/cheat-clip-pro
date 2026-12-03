"""
Manual B-roll library: the user's own images / short videos, named after what they show
("emas.jpg", "uang-kertas.mp4", "bank gaib 2.png"). When a clip mentions one of those words, that file is
shown as the B-roll card. Lives outside the temp folder so the auto-cleanup never deletes it.
"""
from __future__ import annotations

import re
import shutil
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

LIBRARY_DIR = Path(__file__).resolve().parents[1] / "broll_library"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm"}
MAX_BYTES = 200 * 1024 * 1024


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).lower()
    return re.sub(r"[^0-9a-z]+", " ", s).strip()


def tags_for(name: str) -> List[str]:
    """Words of a file name, without the extension and trailing numbers ("Bank Gaib 2.png" -> bank, gaib)."""
    stem = Path(name).stem
    return [t for t in _norm(stem).split() if not t.isdigit() and len(t) > 1]


def list_items() -> List[Dict[str, Any]]:
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    items = []
    for f in sorted(LIBRARY_DIR.iterdir()):
        ext = f.suffix.lower()
        if f.is_file() and (ext in IMAGE_EXT or ext in VIDEO_EXT):
            items.append({"file": f.name, "kind": "video" if ext in VIDEO_EXT else "image",
                          "tags": tags_for(f.name), "size": f.stat().st_size})
    return items


def all_tags() -> List[str]:
    seen, out = set(), []
    for it in list_items():
        label = " ".join(it["tags"])
        if label and label not in seen:
            seen.add(label)
            out.append(label)
    return out


def safe_name(name: str) -> Optional[str]:
    base = Path(str(name or "")).name
    ext = Path(base).suffix.lower()
    if ext not in IMAGE_EXT and ext not in VIDEO_EXT:
        return None
    stem = re.sub(r"[^\w\- ]+", "", Path(base).stem, flags=re.UNICODE).strip()[:60] or "broll"
    return f"{stem}{ext}"


def save_upload(name: str, fileobj) -> Optional[Dict[str, Any]]:
    clean = safe_name(name)
    if not clean:
        return None
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    dest = LIBRARY_DIR / clean
    k = 2
    while dest.exists():
        dest = LIBRARY_DIR / f"{Path(clean).stem} {k}{Path(clean).suffix}"
        k += 1
    with open(dest, "wb") as out:
        shutil.copyfileobj(fileobj, out, length=1024 * 1024)
    if dest.stat().st_size > MAX_BYTES:
        dest.unlink()
        return None
    return {"file": dest.name, "tags": tags_for(dest.name)}


def resolve(file_name: str) -> Optional[Path]:
    p = (LIBRARY_DIR / Path(str(file_name)).name).resolve()
    return p if p.parent == LIBRARY_DIR.resolve() and p.exists() else None


def best_match(text: str, used: Sequence[str] = ()) -> Optional[Dict[str, Any]]:
    """Library item whose name words best match ``text`` (a phrase, tag or prompt); None below half a match."""
    words = set(_norm(text).split())
    if not words:
        return None
    best, score = None, 0.0
    for it in list_items():
        if it["file"] in used or not it["tags"]:
            continue
        tags = set(it["tags"])
        hit = len(tags & words) + 0.5 * sum(1 for t in tags for w in words if t != w and len(t) > 3 and (t in w or w in t))
        s = hit / len(tags)
        if s > score:
            best, score = it, s
    return best if best and score >= 0.5 else None


def heuristic_broll(words: Sequence[Dict[str, Any]], max_items: int = 2) -> List[Dict[str, Any]]:
    """Without AI: library tags that are literally spoken become B-roll moments."""
    toks = [_norm(w.get("word", "")) for w in words]
    out = []
    for label in all_tags():
        parts = label.split()
        for i in range(len(toks) - len(parts) + 1):
            if toks[i:i + len(parts)] == parts:
                out.append({"phrase": " ".join(str(words[j].get("word", "")) for j in range(i, i + len(parts))),
                            "prompt": label, "tag": label})
                break
        if len(out) >= max_items:
            break
    return out
