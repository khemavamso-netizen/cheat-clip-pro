"""
Finishing touches for a rendered short (server render):

* progress bar     - thin bar at the top that fills over the clip (overlay of a colour source)
* end teaser       - "PART 2 👉" / "Follow for part 2 👉" card in the last seconds (PNG, colour emoji)
* series tag       - "PART 1/3" label for the first seconds (ASS)
* cover            - 1080x1920 JPG: the most expressive frame of the render with the title on it
* word fixes       - user corrections of misheard words, applied to Whisper words before captions
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

PROGRESS_H = 10
PROGRESS_COLOR = "0xFFD400"


def progress_bar_chain(in_label: str, out_label: str, duration: float, canvas_w: int = 1080) -> str:
    """Track + fill bar at y=0; the fill slides in from the left as t goes 0 -> duration."""
    d = max(0.5, float(duration))
    return (
        f"color=c=black@0.35:s={canvas_w}x{PROGRESS_H}:d={d + 1:.2f}[pb_track];"
        f"color=c={PROGRESS_COLOR}:s={canvas_w}x{PROGRESS_H}:d={d + 1:.2f}[pb_fill];"
        f"{in_label}[pb_track]overlay=x=0:y=0:shortest=1[pb_t];"
        f"[pb_t][pb_fill]overlay=x='-overlay_w+main_w*min(1,t/{d:.3f})':y=0:eval=frame:shortest=1{out_label}"
    )


def teaser_png(text: str, emoji: str, out_path: str, font_getter=None, emoji_dir: Optional[str] = None) -> Optional[str]:
    """Pill card "TEXT 👉" (white on dark), colour emoji rendered separately so it stays in colour."""
    from PIL import Image, ImageDraw

    from backend.video.effects import emoji_png

    label = (text or "").strip().upper()[:32]
    if not label:
        return None
    font = font_getter("Montserrat", 64) if font_getter else None
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    tw = int(probe.textlength(label, font=font))
    em_path = emoji_png(emoji, emoji_dir or str(Path(out_path).parent), size=84) if emoji else None
    em = Image.open(em_path).convert("RGBA") if em_path else None
    pad, h = 44, 120
    w = pad + tw + (24 + (em.width if em else 0) if em else 0) + pad
    img = Image.new("RGBA", (w + 10, h + 10), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    dr.rounded_rectangle([0, 0, w, h], radius=h // 2, fill=(14, 15, 20, 235), outline=(255, 212, 0, 255), width=5)
    dr.text((pad, h // 2), label, font=font, fill=(255, 255, 255, 255), anchor="lm")
    if em:
        img.paste(em, (pad + tw + 24, (h - em.height) // 2), em)
    img.save(out_path)
    return out_path


def series_tag_ass(ass_path: str, text: str, seconds: float = 3.0, font_name: str = "Montserrat") -> bool:
    """Small "PART 1/3" label at the top-left for the first seconds (layer 7)."""
    text = re.sub(r"[{}\\]", "", str(text or "")).strip()
    if not text:
        return False
    with open(ass_path, "r", encoding="utf-8") as f:
        content = f.read()
    style = (f"Style: SeriesStyle,{font_name},58,&H00101010,&H000000FF,&H0000D4FF,&H0000D4FF,"
             f"-1,0,0,0,100,100,1,0,3,14,0,7,48,48,0,1\n")
    if "Style: SeriesStyle" not in content and "\n[Events]" in content:
        content = content.replace("\n[Events]", "\n" + style + "\n[Events]", 1)
    end = max(1.0, float(seconds))
    m, s = divmod(end, 60)
    line = f"Dialogue: 7,0:00:00.00,0:{int(m):02d}:{s:05.2f},SeriesStyle,,0,0,0,,{{\\an7\\pos(48,120)\\fad(120,200)}}{text.upper()}\n"
    if not content.endswith("\n"):
        content += "\n"
    with open(ass_path, "w", encoding="utf-8") as f:
        f.write(content + line)
    return True


def teaser_text(lang: str, part_next: Optional[int] = None) -> str:
    if part_next:
        return f"PART {part_next}"
    return "Follow buat part 2" if lang == "id" else "Follow for part 2"


# ------------------------------------------------------------------ cover

def _frame(video: str, t: float):
    import cv2
    import numpy as np
    res = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", video,
                          "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=30)
    return cv2.imdecode(np.frombuffer(res.stdout, np.uint8), cv2.IMREAD_COLOR) if res.stdout else None


def pick_cover_time(video: str, duration: float, model_path: Path, prefer: Sequence[float] = (), samples: int = 14) -> float:
    """
    Time of the most "expressive" frame: a big, centred face, preferring the AI punchline / hook moments
    (``prefer``) and frames where the face changed most from the previous sample (mid-reaction).
    """
    from backend.video.shot_framing import _face_rows, _usable_faces, _yunet
    import cv2
    import numpy as np

    det = _yunet(model_path)
    times = [min(duration - 0.2, max(0.2, p + 0.3)) for p in prefer if 0 <= p < duration]
    times += [duration * (k + 0.5) / samples for k in range(samples)]
    best_t, best = times[0] if times else duration / 2, -1.0
    prev_face = None
    for i, t in enumerate(times):
        fr = _frame(video, t)
        if fr is None:
            continue
        small = cv2.resize(fr, (360, int(fr.shape[0] * 360 / fr.shape[1])))
        faces = _usable_faces(_face_rows(small, det))
        if not faces:
            continue
        f = max(faces, key=lambda r: r["w"])
        x, y, w, h = (int(v) for v in f["px"])
        crop = cv2.cvtColor(small[max(0, y):y + h, max(0, x):x + w], cv2.COLOR_BGR2GRAY)
        motion = 0.0
        if prev_face is not None and crop.size and prev_face.size:
            a = cv2.resize(crop, (48, 48)).astype(np.float32)
            b = cv2.resize(prev_face, (48, 48)).astype(np.float32)
            motion = float(np.mean(np.abs(a - b))) / 40.0
        prev_face = crop
        score = f["w"] * f["conf"] * (1.0 - 0.6 * abs(f["cx"] - 0.5)) * (1.0 + min(1.0, motion))
        if i < len(prefer):
            score *= 1.35
        if score > best:
            best, best_t = score, t
    return best_t


def make_cover(video: str, out_jpg: str, title: str, duration: float, model_path: Path,
               prefer: Sequence[float] = (), font_getter=None) -> Optional[str]:
    """1080x1920 cover: chosen frame, dark gradient at the bottom, big two-colour title."""
    from PIL import Image, ImageDraw
    import cv2

    t = pick_cover_time(video, duration, model_path, prefer)
    fr = _frame(video, t)
    if fr is None:
        return None
    img = Image.fromarray(cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)).convert("RGBA").resize((1080, 1920))
    grad = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for y in range(1000, 1920):
        a = int(215 * min(1.0, (y - 1000) / 600))
        gd.line([(0, y), (1080, y)], fill=(0, 0, 0, a))
    img = Image.alpha_composite(img, grad)
    words = re.sub(r"\s+", " ", str(title or "")).strip().upper().split()
    if words:
        font = font_getter("Montserrat", 104) if font_getter else None
        dr = ImageDraw.Draw(img)
        lines: List[str] = []
        cur = ""
        for w in words:
            test = f"{cur} {w}".strip()
            if dr.textlength(test, font=font) <= 960 or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        lines = lines[:4]
        y = 1880 - 122 * len(lines) - 60
        for i, ln in enumerate(lines):
            fill = (255, 212, 0, 255) if i == len(lines) - 1 else (255, 255, 255, 255)
            dr.text((540, y + i * 122), ln, font=font, fill=fill, anchor="ma", stroke_width=8, stroke_fill=(0, 0, 0, 255))
    img.convert("RGB").save(out_jpg, quality=90)
    return out_jpg


# ------------------------------------------------------------------ word fixes

def _key(s: str) -> str:
    return re.sub(r"[^\w]+", "", str(s or "").lower())


def apply_word_fixes(words: List[Dict[str, Any]], fixes: Optional[Dict[str, str]]) -> List[Dict[str, Any]]:
    """
    Replaces misheard words: keys are single words or short phrases (case/punctuation-insensitive),
    values the corrected text. Phrase keys replace the whole run of words with one caption word spanning it.
    """
    if not fixes or not words:
        return words
    table = {}
    for k, v in fixes.items():
        toks = [_key(x) for x in str(k).split() if _key(x)]
        if toks and str(v or "").strip():
            table[tuple(toks)] = str(v).strip()
    if not table:
        return words
    max_n = max(len(k) for k in table)
    out: List[Dict[str, Any]] = []
    i = 0
    keys = [_key(w.get("word", "")) for w in words]
    while i < len(words):
        hit = None
        for n in range(min(max_n, len(words) - i), 0, -1):
            rep = table.get(tuple(keys[i:i + n]))
            if rep is not None:
                hit = (n, rep)
                break
        if hit:
            n, rep = hit
            trail = re.findall(r"[.,!?;:]+$", str(words[i + n - 1].get("word", "")))
            out.append({**words[i], "word": rep + (trail[0] if trail else ""), "end": words[i + n - 1].get("end", words[i].get("end"))})
            i += n
        else:
            out.append(words[i])
            i += 1
    return out
