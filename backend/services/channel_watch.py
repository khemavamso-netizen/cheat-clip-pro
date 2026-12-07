"""
Watched YouTube channels: new uploads are found with yt-dlp (flat listing, no download) and handed to the
link queue. Videos already on the channel when it is added are marked as seen, so only new uploads appear.
Stored in backend/data/channels.json.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA = Path(__file__).resolve().parents[1] / "data" / "channels.json"
_LOCK = threading.Lock()
CHANNEL_RE = re.compile(r"^https?://(www\.|m\.)?youtube\.com/(@[\w.\-]+|channel/[\w\-]+|c/[\w\-]+|user/[\w\-]+)", re.I)


def normalize_channel(url: str) -> Optional[str]:
    url = str(url or "").strip()
    if url.startswith("@"):
        url = f"https://www.youtube.com/{url}"
    if not url.startswith("http"):
        url = "https://" + url
    m = CHANNEL_RE.match(url)
    return f"https://www.youtube.com/{m.group(2)}" if m else None


def _load() -> List[Dict[str, Any]]:
    try:
        data = json.loads(DATA.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save(items: List[Dict[str, Any]]) -> None:
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def latest_uploads(channel_url: str, limit: int = 8) -> List[Dict[str, str]]:
    import yt_dlp
    opts = {"extract_flat": True, "playlistend": limit, "quiet": True, "no_warnings": True, "skip_download": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(channel_url.rstrip("/") + "/videos", download=False)
    out = []
    for e in (info or {}).get("entries") or []:
        vid = e.get("id")
        if vid and len(vid) == 11:
            out.append({"id": vid, "title": e.get("title") or vid, "url": f"https://www.youtube.com/watch?v={vid}"})
    return out


def list_channels() -> List[Dict[str, Any]]:
    return [{k: v for k, v in c.items() if k != "seen"} | {"seen_count": len(c.get("seen", []))} for c in _load()]


def add_channel(url: str) -> Dict[str, Any]:
    norm = normalize_channel(url)
    if not norm:
        raise ValueError("Use a YouTube channel link, e.g. https://www.youtube.com/@name")
    with _LOCK:
        items = _load()
        if any(c["url"] == norm for c in items):
            return {"url": norm, "added": False}
    uploads = latest_uploads(norm)             # current uploads count as already seen
    with _LOCK:
        items = _load()
        items.append({"url": norm, "name": norm.rsplit("/", 1)[-1], "added_at": int(time.time()),
                      "last_checked": int(time.time()), "seen": [u["id"] for u in uploads]})
        _save(items)
    return {"url": norm, "added": True, "existing": len(uploads)}


def remove_channel(url: str) -> bool:
    norm = normalize_channel(url) or url
    with _LOCK:
        items = _load()
        kept = [c for c in items if c["url"] != norm]
        _save(kept)
    return len(kept) != len(items)


def check_new() -> List[Dict[str, str]]:
    """New uploads on every watched channel since the last check (marked as seen)."""
    found: List[Dict[str, str]] = []
    for ch in _load():
        try:
            uploads = latest_uploads(ch["url"])
        except Exception:
            continue
        with _LOCK:
            items = _load()
            cur = next((c for c in items if c["url"] == ch["url"]), None)
            if cur is None:
                continue
            seen = set(cur.get("seen", []))
            fresh = [u for u in uploads if u["id"] not in seen]
            cur["seen"] = (cur.get("seen", []) + [u["id"] for u in fresh])[-300:]
            cur["last_checked"] = int(time.time())
            _save(items)
        found += [{**u, "channel": ch.get("name") or ch["url"]} for u in fresh]
    return found
