"""
Per-shot speaker framing for multi-camera footage (podcasts, interviews).

A single crop position for a whole clip goes wrong as soon as the edit cuts to another camera or
another person. This module:

1. finds hard cuts with ffmpeg's scene score (on a small, fast decode),
2. samples a few frames per shot and picks the main face (ignoring tiny face-like decorations),
3. returns ``[{"start", "end", "cx", "cy"}]`` in clip-local seconds.

The crop filter evaluates its x expression per frame, so the result is turned into a piecewise
``if(lt(t, ...))`` expression (see :func:`piecewise_crop_ratio_expr`). Pure helpers are unit-testable;
only :func:`detect_shot_framing` touches files.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

Shot = Dict[str, float]

SCENE_THRESHOLD = 0.32      # ffmpeg scene score for a hard cut
MIN_SHOT_SEC = 0.6          # shorter fragments are merged into the previous shot
MIN_FACE_W = 0.045          # ignore faces narrower than this (wall masks, posters, distant crowd)
MAX_SHOTS = 40

_YUNET = None


def _yunet(model_path: Path):
    global _YUNET
    if _YUNET is None:
        import cv2
        _YUNET = cv2.FaceDetectorYN.create(str(model_path), "", (320, 320), 0.65, 0.3, 5000)
    return _YUNET


def detect_cuts(video_path: str, duration: float, threshold: float = SCENE_THRESHOLD) -> List[float]:
    """Timestamps (seconds) of hard cuts, using a 320px-wide decode for speed."""
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(video_path), "-an",
        "-vf", f"scale=320:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=max(60, int(duration * 3)))
    except Exception:
        return []
    cuts = [float(m) for m in re.findall(r"pts_time:([0-9.]+)", res.stderr)]
    return sorted(c for c in cuts if 0.2 < c < duration - 0.2)


def build_shots(cuts: Sequence[float], duration: float, min_len: float = MIN_SHOT_SEC) -> List[Tuple[float, float]]:
    """Turns cut times into [start, end) shots, merging fragments shorter than ``min_len``."""
    bounds = [0.0] + [c for c in cuts if 0.0 < c < duration] + [float(duration)]
    shots: List[Tuple[float, float]] = []
    for a, b in zip(bounds, bounds[1:]):
        if b - a <= 0:
            continue
        if shots and (b - a) < min_len:
            shots[-1] = (shots[-1][0], b)
        else:
            shots.append((a, b))
    if len(shots) >= 2 and (shots[0][1] - shots[0][0]) < min_len:
        shots[1] = (shots[0][0], shots[1][1])
        shots.pop(0)
    return shots[:MAX_SHOTS]


def pick_main_face(faces: Sequence[Dict[str, float]]) -> Optional[Dict[str, float]]:
    """Largest, most confident face; tiny detections are ignored, a mild centre prior breaks ties."""
    usable = [f for f in faces if f["w"] >= MIN_FACE_W]
    if not usable:
        return None
    return max(usable, key=lambda f: f["w"] * f["h"] * f["conf"] * (1.0 - 0.25 * abs(f["cx"] - 0.5)))


def _faces_in_frame(frame, detector) -> List[Dict[str, float]]:
    h, w = frame.shape[:2]
    detector.setInputSize((w, h))
    _, raw = detector.detect(frame)
    out = []
    for row in (raw if raw is not None else []):
        x, y, bw, bh = (float(v) for v in row[:4])
        out.append({"cx": (x + bw / 2) / w, "cy": (y + bh / 2) / h, "w": bw / w, "h": bh / h, "conf": float(row[-1])})
    return out


def detect_shot_framing(video_path: str, model_path: Path, fallback_cx: float = 0.5,
                        fallback_cy: float = 0.35) -> List[Shot]:
    """
    Per-shot face centres for ``video_path`` (clip-local seconds). Shots with no usable face inherit the
    nearest shot that has one (or ``fallback_cx``). Returns [] when the clip has a single shot, so callers
    keep their existing static framing.
    """
    import cv2

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return []
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = frames / fps if frames else 0.0
    if duration <= 1.0:
        cap.release()
        return []

    shots = build_shots(detect_cuts(video_path, duration), duration)
    if len(shots) < 2:
        cap.release()
        return []

    detector = _yunet(model_path)
    result: List[Dict[str, Any]] = []
    for a, b in shots:
        span = b - a
        probes = [a + span * k for k in (0.2, 0.5, 0.8)] if span > 1.2 else [a + span / 2]
        picks = []
        for t in probes:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            face = pick_main_face(_faces_in_frame(frame, detector))
            if face:
                picks.append(face)
        if picks:
            cxs = sorted(p["cx"] for p in picks)
            cys = sorted(p["cy"] for p in picks)
            result.append({"start": round(a, 3), "end": round(b, 3), "cx": cxs[len(cxs) // 2], "cy": cys[len(cys) // 2], "found": True})
        else:
            result.append({"start": round(a, 3), "end": round(b, 3), "cx": None, "cy": None, "found": False})
    cap.release()

    _fill_missing(result, fallback_cx, fallback_cy)
    return [{"start": s["start"], "end": s["end"], "cx": round(s["cx"], 3), "cy": round(s["cy"], 3)} for s in result]


def _fill_missing(shots: List[Dict[str, Any]], fallback_cx: float, fallback_cy: float) -> None:
    known = [i for i, s in enumerate(shots) if s["found"]]
    for i, s in enumerate(shots):
        if s["found"]:
            continue
        if known:
            j = min(known, key=lambda k: abs(k - i))
            s["cx"], s["cy"] = shots[j]["cx"], shots[j]["cy"]
        else:
            s["cx"], s["cy"] = fallback_cx, fallback_cy


def remap_shots(shots: Sequence[Shot], keep_segments: Optional[Sequence[Tuple[float, float]]]) -> List[Shot]:
    """Moves shot times onto the jump-cut timeline (after pauses are removed)."""
    if not keep_segments:
        return list(shots)
    out: List[Shot] = []
    offset = 0.0
    for s0, e0 in keep_segments:
        for sh in shots:
            a, b = max(sh["start"], s0), min(sh["end"], e0)
            if b - a > 1e-3:
                out.append({**sh, "start": round(offset + a - s0, 3), "end": round(offset + b - s0, 3)})
        offset += e0 - s0
    merged: List[Shot] = []
    for sh in out:
        if merged and abs(merged[-1]["cx"] - sh["cx"]) < 1e-6 and abs(merged[-1]["end"] - sh["start"]) < 1e-3:
            merged[-1] = {**merged[-1], "end": sh["end"]}
        else:
            merged.append(sh)
    return merged


def piecewise_crop_ratio_expr(shots: Sequence[Shot], ratio_for_cx) -> Optional[str]:
    """
    ffmpeg expression giving the crop ratio (0..1) for the current frame time ``t``:
    ``if(lt(t,e1),r1,if(lt(t,e2),r2,...r_n))``. Wrap it in single quotes inside a filtergraph.
    """
    if not shots:
        return None
    ratios = [float(ratio_for_cx(s["cx"])) for s in shots]
    expr = f"{ratios[-1]:.4f}"
    for s, r in zip(reversed(shots[:-1]), reversed(ratios[:-1])):
        expr = f"if(lt(t,{s['end']:.3f}),{r:.4f},{expr})"
    return expr
