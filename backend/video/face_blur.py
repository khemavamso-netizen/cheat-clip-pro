"""
Blur bystanders: faces much smaller than the main speaker's (audience, people walking by) are tracked over
time and blurred in the raw clip before framing. The people the clip is about stay sharp.
"""
from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Sequence

logger = logging.getLogger("cheat-clip-pro")

SAMPLE_FPS = 2.0
MAX_TRACKS = 12


def _iou(a, b) -> float:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    iy = max(0.0, min(ay1, by1) - max(ay0, by0))
    inter = ix * iy
    union = (ax1 - ax0) * (ay1 - ay0) + (bx1 - bx0) * (by1 - by0) - inter
    return inter / union if union > 0 else 0.0


def background_faces(samples: Sequence[tuple]) -> List[Dict[str, Any]]:
    """samples: (t, [face rows with cx, cy, w, h, conf]). Returns tracks {box (normalised x0,y0,x1,y1), t0, t1}."""
    tracks: List[Dict[str, Any]] = []
    for t, rows in samples:
        rows = [r for r in rows if r.get("conf", 1) >= 0.6 and r["w"] >= 0.012]
        if len(rows) < 2:
            continue
        top = max(r["w"] for r in rows)
        for r in rows:
            if r["w"] >= 0.45 * top:          # a main person
                continue
            pad_w, pad_h = r["w"] * 0.35, r["h"] * 0.35
            box = (max(0.0, r["cx"] - r["w"] / 2 - pad_w), max(0.0, r["cy"] - r["h"] / 2 - pad_h),
                   min(1.0, r["cx"] + r["w"] / 2 + pad_w), min(1.0, r["cy"] + r["h"] / 2 + pad_h))
            best = max(tracks, key=lambda tr: _iou(tr["box"], box) if t - tr["t1"] <= 1.6 else -1, default=None)
            if best is not None and t - best["t1"] <= 1.6 and _iou(best["box"], box) > 0.2:
                b = best["box"]
                best["box"] = (min(b[0], box[0]), min(b[1], box[1]), max(b[2], box[2]), max(b[3], box[3]))
                best["t1"] = t
            else:
                tracks.append({"box": box, "t0": t, "t1": t})
    for tr in tracks:
        tr["t0"] = max(0.0, tr["t0"] - 0.6)
        tr["t1"] = tr["t1"] + 0.6
    tracks.sort(key=lambda tr: -(tr["t1"] - tr["t0"]))
    return tracks[:MAX_TRACKS]


def blur_filter(tracks: Sequence[Dict[str, Any]], w: int, h: int) -> str:
    n = len(tracks)
    parts = [f"[0:v]split={n + 1}[base]" + "".join(f"[c{i}]" for i in range(n))]
    cur = "base"
    for i, tr in enumerate(tracks):
        x0, y0, x1, y1 = tr["box"]
        bx, by = int(x0 * w) // 2 * 2, int(y0 * h) // 2 * 2
        bw, bh = max(8, int((x1 - x0) * w) // 2 * 2), max(8, int((y1 - y0) * h) // 2 * 2)
        rad = max(4, min(bw, bh) // 6)
        parts.append(f"[c{i}]crop={bw}:{bh}:{bx}:{by},boxblur={rad}:2[b{i}]")
        nxt = f"o{i}"
        parts.append(f"[{cur}][b{i}]overlay={bx}:{by}:enable='between(t,{tr['t0']:.2f},{tr['t1']:.2f})'[{nxt}]")
        cur = nxt
    return ";".join(parts), cur


def blur_bystanders(path: str, model_path: Path) -> int:
    """Rewrites `path` with bystander faces blurred. Returns how many were blurred (0 = untouched)."""
    from backend.video.shot_framing import _face_rows, _iter_small_frames, _probe_size, _yunet
    w, h, _ = _probe_size(path)
    if not w or not h:
        return 0
    sw = 640
    sh = int(round(h * sw / w / 2)) * 2
    det = _yunet(model_path)
    samples = [(t, _face_rows(fr, det)) for t, fr in _iter_small_frames(path, sw, sh, SAMPLE_FPS)]
    tracks = background_faces(samples)
    if not tracks:
        return 0
    graph, out = blur_filter(tracks, w, h)
    tmp = path.replace(".mp4", "_blur.mp4")
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", path, "-filter_complex", graph,
           "-map", f"[{out}]", "-map", "0:a?", "-c:a", "copy", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", tmp]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900)
    if proc.returncode != 0 or not os.path.exists(tmp):
        logger.warning(f"Face blur skipped: {proc.stderr.decode(errors='ignore')[-300:]}")
        return 0
    os.replace(tmp, path)
    return len(tracks)
