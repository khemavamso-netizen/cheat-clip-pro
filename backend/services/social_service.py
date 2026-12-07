"""
TikTok and Instagram (Reels / posts / IGTV) as clip sources.

These videos are short, so instead of streaming segments like YouTube/Twitch the whole video is
downloaded once with yt-dlp into UPLOADS_DIR and then handled by the existing uploaded-file pipeline
(Whisper transcription, acoustic heatmap, server/browser rendering). Files are named
``tiktok_<id>_<title>.mp4`` / ``ig_<id>_<title>.mp4`` so a second analysis reuses the cached file.
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

import yt_dlp

from backend.config import UPLOADS_DIR, logger

_TIKTOK_RE = re.compile(r"^https?://(?:[\w-]+\.)*tiktok\.com/", re.I)
_INSTAGRAM_RE = re.compile(r"^https?://(?:www\.|m\.)?instagram\.com/(?:[\w.]+/)?(?:reel|reels|p|tv)/[\w-]+", re.I)

PLATFORM_PREFIX = {"tiktok": "tiktok", "instagram": "ig"}
PLATFORM_LABEL = {"tiktok": "TikTok", "instagram": "Instagram"}

# Keep downloads bounded: TikTok allows up to 60 min uploads, but long videos belong in YouTube mode.
MAX_DURATION_SEC = 60 * 60


def detect_social_platform(url: str) -> Optional[str]:
    """'tiktok' / 'instagram' for a supported link, otherwise None."""
    u = (url or "").strip()
    if _TIKTOK_RE.match(u):
        return "tiktok"
    if _INSTAGRAM_RE.match(u):
        return "instagram"
    return None


def is_social_video_id(video_id: str) -> bool:
    return bool(re.match(r"^(tiktok|ig)_", video_id or ""))


def _cookie_file(cookies_content: Optional[str]) -> Optional[str]:
    """Writes Netscape-format cookies (if the user saved any) to a temp file for yt-dlp."""
    text = (cookies_content or "").strip()
    if not text or "\t" not in text:
        return None
    fd, path = tempfile.mkstemp(prefix="social_cookies_", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        if not text.startswith("# Netscape"):
            f.write("# Netscape HTTP Cookie File\n")
        f.write(text + "\n")
    return path


def _find_cached(prefix: str, media_id: str) -> Optional[Path]:
    for f in UPLOADS_DIR.glob(f"{prefix}_{media_id}_*.*"):
        if f.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv") and f.stat().st_size > 50 * 1024:
            return f
    return None


def download_social_video(
    url: str,
    on_progress: Optional[Callable[[str, str, int], None]] = None,
    cookies_content: Optional[str] = None,
) -> Tuple[Path, Dict[str, Any]]:
    """
    Downloads a TikTok / Instagram video into UPLOADS_DIR. Returns (path, meta) where meta has
    platform, id, title, uploader and duration. Raises ValueError with a user-facing message on failure.
    """
    platform = detect_social_platform(url)
    if not platform:
        raise ValueError("Not a TikTok or Instagram video link.")
    prefix = PLATFORM_PREFIX[platform]
    label = PLATFORM_LABEL[platform]
    cookie_path = _cookie_file(cookies_content)

    def progress(stage: str, detail: str, pct: int) -> None:
        if on_progress:
            on_progress(stage, detail, pct)

    base_opts: Dict[str, Any] = {"quiet": True, "no_warnings": True, "noplaylist": True}
    if cookie_path:
        base_opts["cookiefile"] = cookie_path

    try:
        progress(f"Connecting to {label}", f"Reading {label} video details...", 10)
        try:
            with yt_dlp.YoutubeDL(base_opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as e:
            msg = str(e)
            if platform == "instagram" and re.search(r"login|rate-limit|private|not available", msg, re.I):
                raise ValueError(
                    "Instagram requires a login for this post. Save your Instagram cookies in the Cookies "
                    "manager (export cookies while logged in to instagram.com) and try again."
                ) from e
            raise ValueError(f"Could not read this {label} video: {msg[:240]}") from e

        if info.get("_type") == "playlist" and info.get("entries"):
            info = next((e for e in info["entries"] if e), info)
        media_id = re.sub(r"[^\w-]", "", str(info.get("id") or "")) or "video"
        duration = float(info.get("duration") or 0.0)
        if duration and duration > MAX_DURATION_SEC:
            raise ValueError(f"This {label} video is longer than 60 minutes; use the YouTube or upload mode instead.")

        meta = {
            "platform": platform,
            "id": media_id,
            "title": (info.get("title") or info.get("description") or f"{label} video").strip()[:150],
            "uploader": info.get("uploader") or info.get("channel") or info.get("uploader_id") or label,
            "duration": duration,
            "webpage_url": info.get("webpage_url") or url,
        }

        cached = _find_cached(prefix, media_id)
        if cached:
            progress("Video Found in Cache", f"Using cached {label} video: {cached.name}", 100)
            return cached, meta

        def hook(d: Dict[str, Any]) -> None:
            if d.get("status") != "downloading":
                return
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            pct = int(min(90, 15 + (done / total) * 75)) if total else 40
            progress("Downloading Video", f"Downloading from {label}: {done / 1048576:.1f} MB", pct)

        opts = {
            **base_opts,
            "outtmpl": str(UPLOADS_DIR / f"{prefix}_{media_id}_%(title).40B.%(ext)s"),
            "format": "bv*[ext=mp4]+ba[ext=m4a]/bv*+ba/b",
            "merge_output_format": "mp4",
            "restrictfilenames": True,
            "progress_hooks": [hook],
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([meta["webpage_url"]])
        except Exception as e:
            raise ValueError(f"Download from {label} failed: {str(e)[:240]}") from e

        path = _find_cached(prefix, media_id)
        if not path:
            raise ValueError(f"Download from {label} finished but no video file was produced.")
        logger.info(f"{label} video downloaded: {path.name}")
        progress("Download Complete", f"{label} video ready: {path.name}", 100)
        return path, meta
    finally:
        if cookie_path:
            try:
                os.unlink(cookie_path)
            except OSError:
                pass
