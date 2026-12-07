"""
"Gameplay + speakers" layout for gaming streams / Discord calls:

* finds 1-4 webcams in the source: faces that stay at the same place for most of the clip (in-game faces
  move around and are ignored),
* half of the 1080x1920 canvas shows the speakers (1 full, 2 side by side, 3 columns, 4 as a 2x2 grid),
  the other half the gameplay (centre of the screen); speakers on top or at the bottom,
* a Discord-style green ring marks whoever is talking (mouth / head motion, same detector as the
  speaker framing).

Pure helpers (grid geometry, ring timeline) are unit-tested; :func:`detect_cams` reads the video.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

CAM_MIN_W = 0.018          # webcams in a 1080p stream can be small (face ~35 px)
CAM_PRESENCE = 0.3         # share of sampled frames a webcam face must be visible in
CAM_SAME = 0.05            # centres closer than this (frame width) are the same webcam
MAX_CAMS = 4
HALF_W, HALF_H = 1080, 960
RING_COLOR = "0x23A55A"    # Discord "speaking" green
RING_T = 10


def cam_grid(n: int) -> List[Tuple[int, int, int, int]]:
    """Tile rectangles (x, y, w, h) inside the 1080x960 speakers half for n webcams."""
    if n <= 1:
        return [(0, 0, HALF_W, HALF_H)]
    if n == 2:
        return [(0, 0, 540, 960), (540, 0, 540, 960)]
    if n == 3:
        return [(0, 0, 360, 960), (360, 0, 360, 960), (720, 0, 360, 960)]
    return [(0, 0, 540, 480), (540, 0, 540, 480), (0, 480, 540, 480), (540, 480, 540, 480)]


def ring_windows(window_speakers: Sequence[Optional[int]], window_sec: float, n_cams: int) -> List[List[Tuple[float, float]]]:
    """Per webcam: merged time windows where it is the one talking."""
    out: List[List[Tuple[float, float]]] = [[] for _ in range(n_cams)]
    for k, spk in enumerate(window_speakers):
        if spk is None or spk >= n_cams:
            continue
        a, b = k * window_sec, (k + 1) * window_sec
        if out[spk] and abs(out[spk][-1][1] - a) < 1e-6:
            out[spk][-1] = (out[spk][-1][0], b)
        else:
            out[spk].append((a, b))
    return out


def detect_cams(video_path: str, model_path: Path, fps: float = 5.0) -> Dict[str, Any]:
    """
    {"cams": [{"cx","cy","w","h"}...] left-to-right, "rings": [[(a,b)...] per cam]}; empty cams when the
    clip has no webcam (then the caller falls back to another layout).
    """
    import cv2

    from backend.video.shot_framing import (SAMPLE_WIDTH, WINDOW_SEC, _face_rows, _iter_small_frames, _probe_size,
                                            _yunet, choose_speakers, mouth_activity)

    src_w, src_h, duration = _probe_size(video_path)
    if not src_w or duration <= 1.0:
        return {"cams": [], "rings": []}
    width = min(max(SAMPLE_WIDTH, 960), src_w)
    height = int(round(src_h * width / src_w / 2.0)) * 2
    det = _yunet(model_path)

    tracks: List[Dict[str, Any]] = []
    frames: List[Tuple[float, List[Tuple[int, Optional[float]]]]] = []
    prev_gray = None
    n = 0
    for t, frame in _iter_small_frames(video_path, width, height, fps=fps):
        n += 1
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        hits = []
        for f in _face_rows(frame, det):
            if f["w"] < CAM_MIN_W or f["conf"] < 0.7:
                continue
            best, dist = None, CAM_SAME
            for i, tr in enumerate(tracks):
                d = ((tr["cx"] - f["cx"]) ** 2 + (tr["cy"] - f["cy"]) ** 2) ** 0.5
                if d < dist:
                    best, dist = i, d
            if best is None:
                tracks.append({"cx": f["cx"], "cy": f["cy"], "w": f["w"], "h": f["h"], "n": 0})
                best = len(tracks) - 1
            tr = tracks[best]
            tr["n"] += 1
            tr["cx"] += (f["cx"] - tr["cx"]) * 0.1
            tr["cy"] += (f["cy"] - tr["cy"]) * 0.1
            tr["w"] = max(tr["w"], f["w"])
            tr["h"] = max(tr["h"], f["h"])
            hits.append((best, mouth_activity(prev_gray, gray, f) if prev_gray is not None else None))
        frames.append((t, hits))
        prev_gray = gray

    steady = [i for i, tr in enumerate(tracks) if tr["n"] >= CAM_PRESENCE * max(1, n)]
    steady = sorted(steady, key=lambda i: -tracks[i]["n"])[:MAX_CAMS]
    steady.sort(key=lambda i: (round(tracks[i]["cy"] * 3), tracks[i]["cx"]))   # reading order
    index = {tid: k for k, tid in enumerate(steady)}
    cams = [{"cx": round(tracks[i]["cx"], 4), "cy": round(tracks[i]["cy"], 4),
             "w": round(tracks[i]["w"], 4), "h": round(tracks[i]["h"], 4)} for i in steady]
    if len(cams) < 2:
        return {"cams": cams, "rings": [[] for _ in cams]}

    n_win = max(1, int(round(duration / WINDOW_SEC)))
    sums = [dict() for _ in range(n_win)]
    cnt = [dict() for _ in range(n_win)]
    for t, hits in frames:
        w = min(n_win - 1, int(t / WINDOW_SEC))
        for tid, act in hits:
            if tid in index and act is not None:
                k = index[tid]
                sums[w][k] = sums[w].get(k, 0.0) + act
                cnt[w][k] = cnt[w].get(k, 0) + 1
    scores = [{k: s[k] / c[k] for k in s} for s, c in zip(sums, cnt)]
    speakers = choose_speakers(scores, min_hold_windows=2)
    return {"cams": cams, "rings": ring_windows(speakers, WINDOW_SEC, len(cams))}


def build_gameplay_graph(cams: Sequence[Dict[str, float]], rings: Sequence[Sequence[Tuple[float, float]]],
                         cams_on_top: bool = True) -> str:
    """Filtergraph fragment ``[v_pts]`` -> ``[layout_base]`` (1080x1920)."""
    n = max(1, min(MAX_CAMS, len(cams)))
    grid = cam_grid(n)
    labels = ["gp_game_raw"] + [f"gp_cam{i}_raw" for i in range(n)]
    parts = [f"[v_pts]split={n + 1}" + "".join(f"[{l}]" for l in labels)]
    # gameplay: centre of the frame, 9:8 window as tall as the source
    parts.append("[gp_game_raw]crop='min(iw,ih*9/8)':ih:'(iw-min(iw,ih*9/8))/2':0,"
                 f"scale={HALF_W}:{HALF_H}:flags=lanczos,setsar=1[gp_game]")
    for i, (cam, (_, _, tw, th)) in enumerate(zip(cams[:n], grid)):
        aspect = tw / th
        # window around the face: head-and-shoulders (~2.6 face heights) so the gameplay around a small
        # webcam overlay does not bleed into the tile
        ch = f"min(ih,max(ih*0.1,ih*{cam['h'] * 2.6:.4f}))"
        cw = f"min(iw,{ch}*{aspect:.5f})"
        x = f"max(0,min(iw-ow,iw*{cam['cx']:.4f}-ow/2))"
        y = f"max(0,min(ih-oh,ih*{cam['cy']:.4f}-oh*0.45))"
        ring = ""
        wins = rings[i] if i < len(rings) else []
        if wins:
            en = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in wins)
            ring = f",drawbox=x=0:y=0:w=iw:h=ih:color={RING_COLOR}:t={RING_T}:enable='{en}'"
        parts.append(f"[gp_cam{i}_raw]crop='{cw}':'{ch}':'{x}':'{y}',scale={tw}:{th}:flags=lanczos,setsar=1{ring}[gp_cam{i}]")
    if n == 1:
        parts.append("[gp_cam0]null[gp_cams]")
    else:
        layout = "|".join(f"{x}_{y}" for x, y, _, _ in grid)
        parts.append("".join(f"[gp_cam{i}]" for i in range(n)) + f"xstack=inputs={n}:layout={layout}[gp_cams]")
    order = "[gp_cams][gp_game]" if cams_on_top else "[gp_game][gp_cams]"
    parts.append(f"{order}vstack=inputs=2,drawbox=x=0:y=957:w=1080:h=6:color=black@0.85:t=fill[layout_base]")
    return ";".join(parts)


def remap_windows(wins: Sequence[Tuple[float, float]], keep: Optional[Sequence[Tuple[float, float]]]) -> List[Tuple[float, float]]:
    """Moves source-time windows onto the jump-cut timeline."""
    if not keep:
        return list(wins)
    out, offset = [], 0.0
    for s0, e0 in keep:
        for a, b in wins:
            x, y = max(a, s0), min(b, e0)
            if y - x > 1e-3:
                out.append((round(offset + x - s0, 3), round(offset + y - s0, 3)))
        offset += e0 - s0
    return out
