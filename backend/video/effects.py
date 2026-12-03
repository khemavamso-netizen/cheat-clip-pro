"""
Render-side assets for AI moments (see backend/video/moments.py):

* sound effects synthesised once with ffmpeg (no downloads, no licensing): ding, boom, whoosh
* colour emoji PNGs (Apple Color Emoji / Segoe UI Emoji via Pillow)
* keyword pop-ups written into the clip's .ass file
* B-roll "cards": the AI image with rounded corners and a white frame
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets" / "sfx"

# Synth recipes (lavfi). Short, mixed at moderate volume under speech.
_SFX = {
    "ding": "sine=f=1318:d=0.6,volume=0.7,afade=t=out:st=0.05:d=0.55[a];sine=f=2637:d=0.4,volume=0.25,afade=t=out:st=0.02:d=0.38[b];[a][b]amix=inputs=2:normalize=0",
    "boom": "sine=f=55:d=0.9,volume=1.6,afade=t=in:d=0.01,afade=t=out:st=0.05:d=0.85[a];anoisesrc=d=0.35:c=brown:a=0.6,lowpass=f=180,afade=t=out:st=0.02:d=0.33[b];[a][b]amix=inputs=2:normalize=0",
    "bleep": "sine=f=1000:d=1.0,volume=0.6",
    "whoosh": "anoisesrc=d=0.55:c=pink:a=0.5,bandpass=f=1400:w=1800,afade=t=in:d=0.3:curve=qsin,afade=t=out:st=0.3:d=0.25,volume=1.4",
}
SFX_VOLUME = {"ding": 0.55, "boom": 0.8, "whoosh": 0.45, "bleep": 0.35}


def sfx_path(kind: str) -> Optional[str]:
    """WAV for a sound cue, synthesised on first use."""
    recipe = _SFX.get(kind)
    if not recipe:
        return None
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    out = ASSETS_DIR / f"{kind}.wav"
    if out.exists() and out.stat().st_size > 1000:
        return str(out)
    graph = recipe if "[a]" in recipe else recipe
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
           "-filter_complex", f"{graph},aformat=sample_rates=48000:channel_layouts=stereo[out]",
           "-map", "[out]", "-t", "1.0", str(out)]
    # recipes start from their own sources; the anullsrc input only satisfies ffmpeg's need for an input
    try:
        subprocess.run(cmd, capture_output=True, timeout=30)
    except Exception:
        return None
    return str(out) if out.exists() and out.stat().st_size > 1000 else None


def _emoji_font(size: int):
    from PIL import ImageFont
    for path, sz in (("/System/Library/Fonts/Apple Color Emoji.ttc", 160),
                     (str(Path(__file__).resolve().parents[1] / "fonts" / "seguiemj.ttf"), size),
                     ("C:/Windows/Fonts/seguiemj.ttf", size)):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, sz)
            except Exception:
                continue
    return None


def emoji_png(emoji: str, out_dir: str, size: int = 190) -> Optional[str]:
    """Transparent PNG of one colour emoji (cached by codepoints)."""
    emoji = (emoji or "").strip()
    if not emoji:
        return None
    from PIL import Image, ImageDraw
    key = "-".join(f"{ord(c):x}" for c in emoji)[:60]
    out = Path(out_dir) / f"emoji_{key}_{size}.png"
    if out.exists():
        return str(out)
    font = _emoji_font(size)
    if font is None:
        return None
    canvas = Image.new("RGBA", (220, 220), (0, 0, 0, 0))
    try:
        ImageDraw.Draw(canvas).text((110, 110), emoji, font=font, embedded_color=True, anchor="mm")
    except Exception:
        return None
    bbox = canvas.getbbox()
    if not bbox:
        return None
    img = canvas.crop(bbox)
    img.thumbnail((size, size), Image.LANCZOS)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    img.save(out)
    return str(out)


def append_keywords_to_ass(ass_path: str, keywords: Sequence[Dict[str, Any]], font_name: str = "Montserrat",
                           y: int = 1150, color_hex: str = "#FFD400") -> int:
    """Big pop-up keyword lines (layer 8). Returns how many were added."""
    from backend.video.shot_framing import _ass_color  # same &HBBGGRR helper
    if not keywords:
        return 0
    with open(ass_path, "r", encoding="utf-8") as f:
        content = f.read()
    style = (f"Style: KeywordStyle,{font_name},132,{_ass_color(color_hex)},&H000000FF,&H00000000,&H64000000,"
             f"-1,0,0,0,100,100,1,-4,1,9,4,5,60,60,0,1\n")
    if "Style: KeywordStyle" not in content and "\n[Events]" in content:
        content = content.replace("\n[Events]", "\n" + style + "\n[Events]", 1)

    def ts(t: float) -> str:
        h, rem = divmod(max(0.0, t), 3600)
        m, s = divmod(rem, 60)
        return f"{int(h)}:{int(m):02d}:{s:05.2f}"

    lines = []
    for k in keywords:
        text = str(k.get("text") or "").replace("{", "").replace("}", "").replace("\\", "").upper()
        if not text:
            continue
        anim = ("{\\an5\\pos(540," + str(y) + ")\\fad(0,160)\\fscx40\\fscy40\\frz-6"
                "\\t(0,140,\\fscx118\\fscy118\\frz3)\\t(140,260,\\fscx100\\fscy100\\frz0)}")
        lines.append(f"Dialogue: 8,{ts(k['start'])},{ts(k['end'])},KeywordStyle,,0,0,0,,{anim}{text}\n")
    if not content.endswith("\n"):
        content += "\n"
    with open(ass_path, "w", encoding="utf-8") as f:
        f.write(content + "".join(lines))
    return len(lines)


def broll_card_png(image_path: str, out_dir: str, width: int = 760) -> Optional[str]:
    """The AI image as a card: rounded corners, white frame, soft shadow."""
    from PIL import Image, ImageDraw, ImageFilter, ImageOps
    try:
        src = Image.open(image_path).convert("RGB")
    except Exception:
        return None
    key = hashlib.sha1(f"{image_path}|{width}".encode()).hexdigest()[:12]
    out = Path(out_dir) / f"broll_card_{key}.png"
    if out.exists():
        return str(out)
    h = int(width * 0.8)
    photo = ImageOps.fit(src, (width, h), Image.LANCZOS)
    border, radius, pad = 12, 36, 30
    W, H = width + 2 * border + 2 * pad, h + 2 * border + 2 * pad
    card = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([pad, pad + 10, W - pad, H - pad + 10], radius=radius + border, fill=(0, 0, 0, 150))
    card = Image.alpha_composite(card, shadow.filter(ImageFilter.GaussianBlur(14)))
    ImageDraw.Draw(card).rounded_rectangle([pad, pad, W - pad, H - pad], radius=radius + border, fill=(255, 255, 255, 255))
    mask = Image.new("L", (width, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, width - 1, h - 1], radius=radius, fill=255)
    card.paste(photo, (pad + border, pad + border), mask)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    card.save(out)
    return str(out)


def overlay_chain(input_idx: int, in_label: str, out_label: str, a: float, b: float, x: str, y: str,
                  rise: int = 40) -> str:
    """Fade + slight upward slide for an image input shown during [a, b]."""
    fade_out = max(a + 0.05, b - 0.18)
    return (
        f"[{input_idx}:v]format=rgba,fade=t=in:st={a:.3f}:d=0.14:alpha=1,"
        f"fade=t=out:st={fade_out:.3f}:d=0.18:alpha=1[fx{input_idx}];"
        f"{in_label}[fx{input_idx}]overlay=x={x}:y='{y}+{rise}*max(0,1-(t-{a:.3f})/0.2)':"
        f"eof_action=pass:enable='between(t,{a:.3f},{b:.3f})'{out_label}"
    )


def shot_switch_times(shots: Sequence[Dict[str, Any]]) -> List[float]:
    """Output times where the framed speaker changes (for whoosh cues)."""
    out = []
    for prev, cur in zip(shots, shots[1:]):
        if prev.get("speaker") is not None and cur.get("speaker") is not None and prev.get("speaker") != cur.get("speaker"):
            out.append(float(cur["start"]))
    return out
