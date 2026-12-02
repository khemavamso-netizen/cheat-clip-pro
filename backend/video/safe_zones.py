"""
Platform UI "safe zones" for the 1080x1920 vertical canvas.

TikTok, Instagram Reels and YouTube Shorts draw their own UI (username, caption, action buttons) on top of the
video. Text placed underneath that UI is hidden or hard to read. Margins below are in pixels on a 1080x1920 canvas.

Source: adaptlypost.com "Social media safe zones 2026 complete guide" (a secondary source - platforms mostly publish
safe-zone guidance for ads, and organic UI differs by app version and device). Keep them in this single table so
they are easy to adjust; ``universal`` is the 900x1400 box centred on the frame that is safe on all three apps.

Currently only the VERTICAL margins (top / bottom) are enforced on titles and captions.
"""

from typing import Dict, Optional

CANVAS_W = 1080
CANVAS_H = 1920

SAFE_ZONES: Dict[str, Dict[str, int]] = {
    "tiktok": {"top": 108, "bottom": 320, "left": 60, "right": 120},
    "reels": {"top": 210, "bottom": 310, "left": 0, "right": 84},
    "shorts": {"top": 120, "bottom": 300, "left": 0, "right": 96},
    "universal": {"top": 260, "bottom": 260, "left": 90, "right": 90},
}

SAFE_ZONE_NAMES = ("off",) + tuple(SAFE_ZONES.keys())

# Extra breathing room (px) between the text and the UI area
MARGIN = 12


def get_safe_zone(name: Optional[str]) -> Optional[Dict[str, int]]:
    """Returns the margins for a platform, or None when the safe zone is off / unknown."""
    key = (name or "off").strip().lower()
    return SAFE_ZONES.get(key)


def clamp_title_top(title_y: int, name: Optional[str]) -> int:
    """Title text is top-anchored: its top edge must not sit inside the platform's top UI band."""
    zone = get_safe_zone(name)
    if not zone:
        return title_y
    return max(title_y, zone["top"] + MARGIN)


def clamp_subtitle_y(sub_y: int, name: Optional[str], center_anchored: bool, est_text_h: int) -> int:
    """
    Subtitle anchor clamp.
    * bottom mode (ASS \\an2): sub_y is the BOTTOM edge of the text -> must stay above the bottom UI band
    * center mode (ASS \\an5): sub_y is the vertical CENTRE of the text
    """
    zone = get_safe_zone(name)
    if not zone:
        return sub_y
    if center_anchored:
        half = est_text_h // 2
        low = zone["top"] + MARGIN + half
        high = CANVAS_H - zone["bottom"] - MARGIN - half
    else:
        low = zone["top"] + MARGIN + est_text_h
        high = CANVAS_H - zone["bottom"] - MARGIN
    if low > high:
        return sub_y
    return max(low, min(high, sub_y))
