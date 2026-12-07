"""
Optional "who is talking" badge: a round face photo (cut from the clip itself) with the speaker's name,
shown while that person is on screen. Speakers come from backend/video/shot_framing.py (appearance
clusters); names are matched to people the user named before (see ``match_speaker_names``).
"""
from __future__ import annotations

import io
from typing import Any, Dict, List, Optional, Sequence

from backend.video.shot_framing import SPEAKER_COLORS

BADGE_X = 48
BADGE_Y_PERCENT = 15.5      # below the platform's top UI, above the face area
PHOTO = 132
RING = 7
DEFAULT_RING = "#FFD400"    # speaker 0 (matches the default caption highlight)


def speaker_ring_color(speaker: int) -> str:
    return DEFAULT_RING if not speaker else SPEAKER_COLORS[(speaker - 1) % len(SPEAKER_COLORS)]


def render_badge_png(photo_jpeg: Optional[bytes], name: str, ring_hex: str, out_path: str,
                     font_getter=None, mirror: bool = False) -> Optional[str]:
    """
    Transparent PNG: round photo with a coloured ring, name pill to its right (``mirror``: pill on the left,
    photo on the right, for badges placed on the right edge). None without a photo.
    """
    if not photo_jpeg:
        return None
    from PIL import Image, ImageDraw, ImageOps

    d = PHOTO + 2 * RING
    font = font_getter("Montserrat", 46) if font_getter else None
    label = (name or "").strip()[:28]
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    tw = int(probe.textlength(label, font=font)) if label else 0
    pill_h, pad = 74, 30
    width = d + (tw + 2 * pad + 6 if label else 0)
    img = Image.new("RGBA", (width + 8, d + 8), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)

    px = (width - d) if mirror else 0          # photo x
    if label:
        y0 = (d - pill_h) // 2
        if mirror:
            dr.rounded_rectangle([0, y0, width - d // 2, y0 + pill_h], radius=pill_h // 2, fill=(14, 15, 20, 225))
            dr.text((pad, y0 + pill_h // 2), label, font=font, fill=(255, 255, 255, 255), anchor="lm")
        else:
            dr.rounded_rectangle([d // 2, y0, width, y0 + pill_h], radius=pill_h // 2, fill=(14, 15, 20, 225))
            dr.text((d + pad - 6, y0 + pill_h // 2), label, font=font, fill=(255, 255, 255, 255), anchor="lm")

    dr.ellipse([px, 0, px + d - 1, d - 1], fill=ring_hex)
    photo = Image.open(io.BytesIO(photo_jpeg)).convert("RGB")
    photo = ImageOps.fit(photo, (PHOTO, PHOTO))
    mask = Image.new("L", (PHOTO, PHOTO), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, PHOTO - 1, PHOTO - 1], fill=255)
    img.paste(photo, (px + RING, RING), mask)
    img.save(out_path)
    return out_path


def badge_windows(shots: Sequence[Dict[str, Any]], speaker: int, min_len: float = 0.8) -> List[tuple]:
    """Output-timeline windows where ``speaker`` alone is framed (split segments show both: no badge)."""
    wins = []
    for sh in shots:
        if sh.get("speaker") == speaker and not sh.get("split") and sh["end"] - sh["start"] >= min_len:
            if wins and abs(wins[-1][1] - sh["start"]) < 1e-3:
                wins[-1] = (wins[-1][0], sh["end"])
            else:
                wins.append((sh["start"], sh["end"]))
    return wins


def default_name(speaker: int, lang: str = "id") -> str:
    return f"{'Pembicara' if lang == 'id' else 'Speaker'} {speaker + 1}"
