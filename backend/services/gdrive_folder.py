"""
Google Drive folder links: lists the videos in a folder shared as "anyone with the link" (and in its
subfolders, two levels deep) so each one can go into the link queue. Uses Drive's public folder view page,
no API key; private folders return nothing.
"""
from __future__ import annotations

import html
import re
from typing import Dict, List, Optional, Set

import requests

FOLDER_RE = re.compile(r"drive\.google\.com/(?:drive/(?:u/\d+/)?folders/|folderview\?(?:.*&)?id=|embeddedfolderview\?(?:.*&)?id=)([\w-]{10,})")
ENTRY_RE = re.compile(
    r'<div class="flip-entry" id="entry-([\w-]+)".*?<a href="([^"]+)".*?<div class="flip-entry-title">(.*?)</div>', re.S)
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".wmv", ".flv", ".mts", ".3gp")


def folder_id(url: str) -> Optional[str]:
    m = FOLDER_RE.search(str(url or ""))
    return m.group(1) if m else None


def parse_folder_page(page: str) -> List[Dict[str, str]]:
    """Entries of an embeddedfolderview page: id, name, kind ('folder' | 'file')."""
    out = []
    for fid, href, name in ENTRY_RE.findall(page or ""):
        name = html.unescape(re.sub(r"<[^>]+>", "", name)).strip()
        out.append({"id": fid, "name": name, "kind": "folder" if "/folders/" in href else "file"})
    return out


def list_folder_videos(fid: str, depth: int = 2, limit: int = 200, _seen: Optional[Set[str]] = None) -> List[Dict[str, str]]:
    seen = _seen if _seen is not None else set()
    if fid in seen or len(seen) > 50:
        return []
    seen.add(fid)
    r = requests.get(f"https://drive.google.com/embeddedfolderview?id={fid}", timeout=20,
                     headers={"User-Agent": "Mozilla/5.0"})
    if r.status_code != 200:
        return []
    videos: List[Dict[str, str]] = []
    for e in parse_folder_page(r.text):
        if len(videos) >= limit:
            break
        if e["kind"] == "folder":
            if depth > 0:
                videos += list_folder_videos(e["id"], depth - 1, limit - len(videos), seen)
        elif e["name"].lower().endswith(VIDEO_EXT) and not e["name"].startswith("._"):   # skip macOS "._" metadata files
            videos.append({"id": e["id"], "name": e["name"],
                           "url": f"https://drive.google.com/file/d/{e['id']}/view"})
    return videos[:limit]
