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
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

Shot = Dict[str, float]

SCENE_THRESHOLD = 0.32      # ffmpeg scene score for a hard cut
MIN_SHOT_SEC = 0.6          # shorter fragments are merged into the previous shot
MIN_FACE_W = 0.045          # ignore faces narrower than this (wall masks, posters, distant crowd)
MAX_SHOTS = 40

_YUNET_LOCAL = threading.local()


def _yunet(model_path: Path):
    """One detector per thread: setInputSize/detect on a shared instance races between parallel requests."""
    det = getattr(_YUNET_LOCAL, "det", None)
    if det is None:
        import cv2
        det = cv2.FaceDetectorYN.create(str(model_path), "", (320, 320), 0.65, 0.3, 5000)
        _YUNET_LOCAL.det = det
    return det


SFACE_FILE = "face_recognition_sface_2021dec.onnx"
FACE_SAME = 0.40            # SFace cosine similarity above which two faces are the same person (OpenCV: 0.363)
EMB_MIN_W = 0.05            # faces narrower than this give unreliable embeddings


def _sface(model_dir: Path):
    """Face-recognition model (per thread), or None when the model file is not installed."""
    rec = getattr(_YUNET_LOCAL, "sface", None)
    if rec is None:
        path = Path(model_dir) / SFACE_FILE
        if not path.exists():
            return None
        import cv2
        rec = cv2.FaceRecognizerSF.create(str(path), "")
        _YUNET_LOCAL.sface = rec
    return rec


def face_embedding(frame, face: Dict[str, Any], recognizer):
    """L2-normalised 128-d SFace embedding of one detected face (None when too small / unavailable)."""
    if recognizer is None or face.get("raw") is None or face["w"] < EMB_MIN_W:
        return None
    import numpy as np
    try:
        aligned = recognizer.alignCrop(frame, face["raw"])
        feat = recognizer.feature(aligned).flatten().astype(np.float32)
    except Exception:
        return None
    n = float(np.linalg.norm(feat))
    return feat / n if n > 0 else None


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


SAMPLE_FPS = 10.0           # analysis frame rate (consecutive frames 100 ms apart for mouth motion)
SAMPLE_WIDTH = 640
WINDOW_SEC = 0.5            # speaker decision granularity
MIN_HOLD_SEC = 2.5          # never switch speakers faster than this inside one shot
TRACK_GAP = 0.09            # faces whose centres are closer than this (frame widths) are the same person
SIG_EVERY = 5               # appearance signature every Nth analysed frame (0.5 s)
SIG_MATCH = 0.38            # Bhattacharyya distance under which two signatures are the same person
SPLIT_MIN_SEC = 2.0         # shorter two-shots keep the single crop (a split that flashes is worse)
TRACK_ROW_GAP = 0.2         # faces further apart than this vertically (frame heights) are different people (grids)
SMART_MAX_TILES = 4         # smart split: 2-4 people get a tile each, a bigger group follows the speaker
MAX_TILE_UPSCALE = 2.0      # automatic tiles never enlarge the source more than this (blurry); follow the speaker
SMART_PRESENCE = 0.6        # smart split: a person counts when seen in this share of the shot's frames
PAN_SEC = 0.4               # glide time when the speaker changes inside one camera shot
SPEAK_MARGIN = 1.35         # winner's mouth motion must beat the runner-up by this factor


def _rotation(video_path: str) -> int:
    """Display rotation of the first video stream (phone videos are often stored sideways + a rotation flag)."""
    import json as _json
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream_side_data=rotation:stream_tags=rotate", "-of", "json", str(video_path)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20).stdout
        st = (_json.loads(out or "{}").get("streams") or [{}])[0]
        rot = st.get("tags", {}).get("rotate")
        for sd in st.get("side_data_list") or []:
            if "rotation" in sd:
                rot = sd["rotation"]
        return int(float(rot or 0)) % 360
    except Exception:
        return 0


def _probe_size(video_path: str) -> Tuple[int, int, float]:
    """Width / height as displayed (ffmpeg auto-rotates frames, so a 90° flag swaps them) and duration."""
    import cv2
    cap = cv2.VideoCapture(str(video_path))
    try:
        cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 0)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    finally:
        cap.release()
    if _rotation(video_path) in (90, 270):
        w, h = h, w
    return w, h, (n / fps if n else 0.0)


def _iter_small_frames(video_path: str, width: int, height: int, fps: float = SAMPLE_FPS):
    """Yields (t, bgr_frame) at ``fps`` from a fast, downscaled ffmpeg decode."""
    import numpy as np
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(video_path), "-an",
           "-vf", f"fps={fps},scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size = width * height * 3
    i = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield i / fps, np.frombuffer(buf, dtype=np.uint8).reshape(height, width, 3)
            i += 1
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()


def _face_rows(frame, detector) -> List[Dict[str, Any]]:
    h, w = frame.shape[:2]
    detector.setInputSize((w, h))
    _, raw = detector.detect(frame)
    rows = []
    for r in (raw if raw is not None else []):
        x, y, bw, bh = (float(v) for v in r[:4])
        rows.append({
            "cx": (x + bw / 2) / w, "cy": (y + bh / 2) / h, "w": bw / w, "h": bh / h, "conf": float(r[-1]),
            "px": (x, y, bw, bh), "nose": (float(r[8]), float(r[9])),
            "mouth": (float(r[10]), float(r[11]), float(r[12]), float(r[13])),
            "raw": r,
        })
    return rows


def _usable_faces(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Real people in the frame: not tiny, and not much smaller than the biggest face (posters, crowd)."""
    big = [r for r in rows if r["w"] >= MIN_FACE_W]
    if not big:
        return []
    top = max(r["w"] for r in big)
    return [r for r in big if r["w"] >= 0.55 * top]


def _region_diff(g0, g1, x0: float, y0: float, x1: float, y1: float) -> Optional[float]:
    h, w = g0.shape[:2]
    xa, xb = max(0, int(x0)), min(w, int(x1))
    ya, yb = max(0, int(y0)), min(h, int(y1))
    if xb - xa < 3 or yb - ya < 3:
        return None
    import numpy as np
    return float(np.mean(np.abs(g1[ya:yb, xa:xb].astype(np.int16) - g0[ya:yb, xa:xb].astype(np.int16))))


def mouth_activity(g0, g1, face: Dict[str, Any]) -> Optional[float]:
    """
    How much one face is "talking" between two consecutive grey frames: lip motion plus some head motion
    (people who speak in podcasts nod, turn and gesture; listeners sit still).
    """
    x, y, bw, bh = face["px"]
    rmx, rmy, lmx, lmy = face["mouth"]
    _, ny = face["nose"]
    my = (rmy + lmy) / 2
    pad = 0.12 * bw
    mouth = _region_diff(g0, g1, min(rmx, lmx) - pad, (ny + my) / 2, max(rmx, lmx) + pad, my + 0.18 * bh)
    eyes = _region_diff(g0, g1, x + 0.15 * bw, y + 0.2 * bh, x + 0.85 * bw, y + 0.45 * bh)
    if mouth is None:
        return None
    return 0.7 * mouth + 0.3 * (eyes if eyes is not None else mouth)


def _assign_tracks(tracks: List[Dict[str, Any]], faces: Sequence[Dict[str, Any]]) -> List[int]:
    """
    Matches faces to existing tracks by horizontal position (people sit still in podcasts); faces in another
    row (video-call grids: top-left vs bottom-left) never join the same track.
    """
    ids = []
    for f in faces:
        best, dist = None, TRACK_GAP
        for i, tr in enumerate(tracks):
            if abs(tr["cy"] - f["cy"]) > TRACK_ROW_GAP:
                continue
            d = abs(tr["cx"] - f["cx"])
            if d < dist:
                best, dist = i, d
        if best is None:
            tracks.append({"cx": f["cx"], "cy": f["cy"], "n": 0, "cxs": [], "cys": [], "sigs": []})
            best = len(tracks) - 1
        tr = tracks[best]
        tr["n"] += 1
        tr["cxs"].append(f["cx"])
        tr["cys"].append(f["cy"])
        if f.get("sig") is not None:
            tr.setdefault("sigs", []).append(f["sig"])
        if f.get("emb") is not None:
            tr.setdefault("embs", []).append(f["emb"])
        tr["cx"] = 0.8 * tr["cx"] + 0.2 * f["cx"]
        tr["cy"] = 0.8 * tr["cy"] + 0.2 * f["cy"]
        ids.append(best)
    return ids


def choose_speakers(window_scores: Sequence[Dict[int, float]], margin: float = SPEAK_MARGIN,
                    min_hold_windows: int = 3, floor: float = 2.0) -> List[Optional[int]]:
    """
    Per window, the track id that is talking (mouth moving clearly more than the others), smoothed so the
    crop never flips faster than ``min_hold_windows``. Undecided windows keep the current speaker.
    Pure function (unit-tested).
    """
    raw: List[Optional[int]] = []
    for sc in window_scores:
        if not sc:
            raw.append(None)
            continue
        ranked = sorted(sc.items(), key=lambda kv: kv[1], reverse=True)
        top_id, top = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0.0
        raw.append(top_id if top >= floor and top >= margin * max(second, 1e-6) else None)

    out: List[Optional[int]] = []
    cur: Optional[int] = next((r for r in raw if r is not None), None)
    i = 0
    while i < len(raw):
        r = raw[i]
        if r is not None and r != cur:
            # switch only when the new speaker wins most of the next few windows
            look = raw[i:i + min_hold_windows]
            if sum(1 for x in look if x == r) >= max(2, (min_hold_windows + 1) // 2):
                cur = r
        out.append(cur)
        i += 1

    # drop runs shorter than the hold time (merge into the previous speaker)
    runs: List[List[Any]] = []
    for v in out:
        if runs and runs[-1][0] == v:
            runs[-1][1] += 1
        else:
            runs.append([v, 1])
    for k in range(1, len(runs)):
        if runs[k][1] < min_hold_windows and k + 1 < len(runs):
            runs[k][0] = runs[k - 1][0]
    smoothed: List[Optional[int]] = []
    for v, n in runs:
        smoothed.extend([v] * n)
    return smoothed


def wants_split(speakers: Sequence[Optional[int]], n_people: int, duration: float) -> bool:
    """
    Two people in one camera shot trading lines quickly (or nobody clearly talking - a reaction shot):
    show both stacked instead of cropping one away. Pure function.
    """
    if n_people != 2 or duration < SPLIT_MIN_SEC:
        return False
    decided = [s for s in speakers if s is not None]
    if not decided:
        return True
    switches = sum(1 for x, y in zip(decided, decided[1:]) if x != y)
    return switches >= 2


def _tiles_entry(a: float, b: float, centres: Sequence[Tuple[float, float]]) -> Dict[str, Any]:
    """Shot shown as stacked tiles, one per person (left-to-right in the source = top-to-bottom)."""
    centres, grid = sorted(centres), False
    if len(centres) == 4:
        # video-call grid (two rows of two): reading order, so the 2x2 output keeps the source arrangement
        ys = sorted(y for _, y in centres)
        if ys[2] - ys[1] > TRACK_ROW_GAP:
            mid = (ys[1] + ys[2]) / 2
            top, bottom = [c for c in centres if c[1] < mid], [c for c in centres if c[1] >= mid]
            if len(top) == 2:
                centres, grid = top + bottom, True
    tiles = [{"cx": round(x, 3), "cy": round(y, 3)} for x, y in centres]
    entry = {"start": a, "end": b, "cx": sum(x for x, _ in centres) / len(centres),
             "cy": sum(y for _, y in centres) / len(centres), "found": True, "tiles": tiles}
    if len(tiles) == 2:
        entry["split"] = {"top": tiles[0], "bottom": tiles[1]}
    if grid:
        entry["grid"] = True   # each tile is cropped inside its own cell of the source grid
    return entry


def tile_upscale(k: int, src_w: int, src_h: int, grid: bool = False) -> float:
    """How much a k-tile stack enlarges the source (output tile px / source crop px). Pure function."""
    tile_w, tile_h = (540, 960) if k == 4 else (1080, 1920 // k)
    crop_h = src_h * (GRID_CROP_H if grid else TILE_CROP_H[k])
    crop_w = min(src_w * (0.5 - 2 * GRID_INSET) if grid else src_w, crop_h * TILE_ASPECT[k])
    if crop_h <= 0 or crop_w <= 0:
        return float("inf")
    return max(tile_h / crop_h, tile_w / crop_w)


def _sharp_enough(entry: Dict[str, Any], src_w: int, src_h: int) -> bool:
    """Unknown source size counts as sharp (callers without a probe keep the old behaviour)."""
    if not src_w or not src_h:
        return True
    return tile_upscale(len(entry["tiles"]), src_w, src_h, bool(entry.get("grid"))) <= MAX_TILE_UPSCALE


def smart_tile_people(presence: Sequence[int], n_frames: int, duration: float) -> int:
    """
    Smart split: how many tiles a shot gets from how many people stay in it (``presence`` = frames each
    tracked face was seen in). 1 person -> 0 (normal crop), 2-4 -> one tile each, 5+ or a flash of a shot
    -> 0 (follow the speaker). Pure function.
    """
    if duration < SPLIT_MIN_SEC:
        return 0
    steady = sum(1 for n in presence if n >= SMART_PRESENCE * max(1, n_frames))
    return steady if 2 <= steady <= SMART_MAX_TILES else 0


def _shot_people(samples: Sequence[Tuple[float, List[Dict[str, Any]], List[Optional[float]]]]) -> List[Tuple[float, float]]:
    """Median (cx, cy) of everyone who stays in a shot (seen in SMART_PRESENCE of its frames), left to right."""
    tracks: List[Dict[str, Any]] = []
    for _t, faces, _acts in samples:
        _assign_tracks(tracks, faces)
    n = max(1, len(samples))
    out = []
    for tr in tracks:
        if tr["n"] >= SMART_PRESENCE * n:
            cxs, cys = sorted(tr["cxs"]), sorted(tr["cys"])
            out.append((cxs[len(cxs) // 2], cys[len(cys) // 2]))
    return sorted(out)


BRIDGE_TOL = 0.08           # a short shot joins a neighbour's tiles when its people sit within this of them


def bridge_short_tiles(entries: Sequence[Dict[str, Any]], tol: float = BRIDGE_TOL) -> List[Dict[str, Any]]:
    """
    A shot too short to be split on its own (< SPLIT_MIN_SEC) between tile shots of the SAME people in the
    same places (a cut the detector saw inside one camera angle) keeps the neighbour's tiles, so the layout
    does not flash split -> one person -> split. Entries carry ``people`` (from ``_shot_people``) when they are
    such a short shot. Pure function.
    """
    out = [dict(e) for e in entries]
    for i, e in enumerate(out):
        people = e.pop("people", None)
        if not people or e.get("tiles"):
            continue
        for j in (i - 1, i + 1):
            if not (0 <= j < len(out)) or not out[j].get("tiles"):
                continue
            tiles = out[j]["tiles"]
            same = len(tiles) == len(people) and all(
                any(abs(t["cx"] - x) <= tol and abs(t["cy"] - y) <= 2 * tol for x, y in people) for t in tiles)
            if same:
                for k in ("tiles", "split", "grid", "cx", "cy"):
                    if out[j].get(k) is not None:
                        e[k] = out[j][k]
                e.pop("ease", None)
                e["sig"] = e["emb"] = e["best"] = None
                e["found"] = True
                break
    return out


def _analyse_shot(samples: Sequence[Tuple[float, List[Dict[str, Any]], List[Optional[float]]]],
                  a: float, b: float, allow_split: bool = False, force_tiles: int = 0,
                  smart_split: bool = False, src_w: int = 0, src_h: int = 0) -> List[Dict[str, Any]]:
    """Sub-shots of [a, b) following the active speaker; one entry when there is a single person."""
    tracks: List[Dict[str, Any]] = []
    per_frame: List[Tuple[float, List[int], List[Optional[float]]]] = []
    for t, faces, acts in samples:
        ids = _assign_tracks(tracks, faces)
        per_frame.append((t, ids, acts))
        if not (a + 0.4 <= t <= b - 0.4):
            continue  # photo frames away from cuts (a frame near a cut may belong to the other shot)
        for tid, f in zip(ids, faces):
            best = tracks[tid].get("best")
            if best is None or f["w"] * f["conf"] > best["score"]:
                tracks[tid]["best"] = {"score": f["w"] * f["conf"], "t": t, "cx": f["cx"], "cy": f["cy"], "w": f["w"], "h": f["h"]}
    if not tracks:
        return [{"start": a, "end": b, "cx": None, "cy": None, "found": False}]

    n_frames = max(1, len(samples))
    people = [i for i, tr in enumerate(tracks) if tr["n"] >= 0.35 * n_frames]
    if not people:
        people = [max(range(len(tracks)), key=lambda i: tracks[i]["n"])]

    def sig(i: int):
        sigs = tracks[i].get("sigs") or []
        if not sigs:
            return None
        import numpy as np
        m = np.mean(np.stack(sigs), axis=0)
        return m / max(1e-9, float(m.sum()))

    def emb(i: int):
        embs = tracks[i].get("embs") or []
        if not embs:
            return None
        import numpy as np
        m = np.mean(np.stack(embs), axis=0)
        n = float(np.linalg.norm(m))
        return m / n if n > 0 else None

    def centre(i: int) -> Tuple[float, float]:
        cxs, cys = sorted(tracks[i]["cxs"]), sorted(tracks[i]["cys"])
        return cxs[len(cxs) // 2], cys[len(cys) // 2]

    if len(people) == 1:
        cx, cy = centre(people[0])
        return [{"start": a, "end": b, "cx": cx, "cy": cy, "found": True, "sig": sig(people[0]), "emb": emb(people[0]),
                 "best": tracks[people[0]].get("best")}]

    n_win = max(1, int(round((b - a) / WINDOW_SEC)))
    sums = [dict() for _ in range(n_win)]
    counts = [dict() for _ in range(n_win)]
    for t, ids, acts in per_frame:
        w = min(n_win - 1, max(0, int((t - a) / WINDOW_SEC)))
        for tid, act in zip(ids, acts):
            if tid in people and act is not None:
                sums[w][tid] = sums[w].get(tid, 0.0) + act
                counts[w][tid] = counts[w].get(tid, 0) + 1
    window_scores = [{k: s[k] / c[k] for k in s} for s, c in zip(sums, counts)]
    hold = max(2, int(round(MIN_HOLD_SEC / WINDOW_SEC)))
    speakers = choose_speakers(window_scores, min_hold_windows=hold)
    if force_tiles >= 2:
        # "2/3 speakers stacked" layouts: every person in the shot gets a tile, whoever is talking
        chosen = sorted(people, key=lambda i: -tracks[i]["n"])[:force_tiles]
        return [_tiles_entry(a, b, [centre(i) for i in chosen])]
    if smart_split:
        # one tile per person who stays in the shot (2 -> split, 3 -> three stacked, 4 -> 2x2 grid)
        k = smart_tile_people([tracks[i]["n"] for i in people], n_frames, b - a)
        if k:
            chosen = sorted(people, key=lambda i: -tracks[i]["n"])[:k]
            entry = _tiles_entry(a, b, [centre(i) for i in chosen])
            if _sharp_enough(entry, src_w, src_h):
                return [entry]
    if allow_split:
        # raw (2 s hold) decisions tell back-and-forth apart from one long answer
        quick = choose_speakers(window_scores, min_hold_windows=4)
        if wants_split(quick if any(x is not None for x in quick) else [], len(people), b - a):
            entry = _tiles_entry(a, b, [centre(i) for i in people[:2]])
            if _sharp_enough(entry, src_w, src_h):
                return [entry]
    if all(s is None for s in speakers):
        # nobody clearly talking: the most present person
        main = max(people, key=lambda i: tracks[i]["n"])
        speakers = [main] * n_win
    first = next(s for s in speakers if s is not None)
    speakers = [first if s is None else s for s in speakers]

    subs: List[Dict[str, Any]] = []
    for k, spk in enumerate(speakers):
        st = a + k * WINDOW_SEC
        if subs and subs[-1]["spk"] == spk:
            continue
        cx, cy = centre(spk)
        if subs:
            subs[-1]["end"] = round(st, 3)
        subs.append({"start": round(st if subs else a, 3), "end": round(b, 3), "cx": cx, "cy": cy, "found": True, "spk": spk,
                     "sig": sig(spk), "emb": emb(spk), "best": tracks[spk].get("best"),
                     "ease": bool(subs)})  # same camera, new speaker -> glide instead of jumping
    for s in subs:
        s.pop("spk", None)
    subs[-1]["end"] = round(b, 3)
    return subs


def _layout_key(rows: Sequence[Dict[str, Any]]) -> Tuple:
    """What the camera shows: the usable faces' positions (quarter-width bins), or a wide shot of small faces."""
    usable = _usable_faces(rows)
    if usable:
        return ("faces", tuple(sorted(int(min(3, max(0, f["cx"] * 4))) for f in usable)))
    small = [r for r in rows if r.get("conf", 1) >= 0.6]
    return ("wide", min(3, len(small)))


def layout_change_cuts(samples: Sequence[Tuple[float, Tuple]], min_run: int = 3) -> List[float]:
    """
    Cut times where the face layout changes and stays changed (``min_run`` samples on both sides). Catches
    camera switches the picture-difference detector misses (washed-out, low-contrast or re-encoded video).
    Pure function: samples are (t, layout_key).
    """
    runs: List[List] = []                      # [key, t_first, count]
    for t, key in samples:
        if runs and runs[-1][0] == key:
            runs[-1][2] += 1
        else:
            runs.append([key, t, 1])
    # drop short flickers (a missed detection for one sample) by merging them into the previous run
    stable: List[List] = []
    for r in runs:
        if r[2] < min_run and stable:
            stable[-1][2] += r[2]
            continue
        if stable and stable[-1][0] == r[0]:
            stable[-1][2] += r[2]
            continue
        stable.append(list(r))
    return [round(max(0.0, r[1] - 0.2), 2) for r in stable[1:]]


def _layout_samples(video_path: str, width: int, height: int, detector, fps: float = 2.0) -> List[Tuple[float, Tuple]]:
    return [(t, _layout_key(_face_rows(frame, detector))) for t, frame in _iter_small_frames(video_path, width, height, fps)]


def detect_shot_framing(video_path: str, model_path: Path, fallback_cx: float = 0.5,
                        fallback_cy: float = 0.35, allow_split: bool = False,
                        speakers_out: Optional[Dict[int, Dict[str, Any]]] = None,
                        force_tiles: int = 0, smart_split: bool = False, render_height: int = 0) -> List[Shot]:
    """
    Framing timeline for ``video_path`` (clip-local seconds): one entry per camera shot, split further when
    a shot shows several people and the talking one changes (mouth-motion active speaker detection).
    Shots with no usable face inherit the nearest one (or ``fallback_cx``). Returns [] when the whole clip
    is one shot of one person, so callers keep their existing static framing.
    ``smart_split`` gives every shot one tile per person in it (1 / 2 / 3 / 2x2) instead of following the speaker.
    ``render_height``: height of the video the render will actually use, when ``video_path`` is only a small
    analysis copy (the Studio preview's 360p clip) - the anti-blur check must judge the render, not the copy.
    """
    import cv2

    src_w, src_h, duration = _probe_size(video_path)
    if duration <= 1.0 or not src_w or not src_h:
        return []
    width = min(SAMPLE_WIDTH, src_w)
    height = int(round(src_h * width / src_w / 2.0)) * 2
    detector = _yunet(model_path)
    cuts = detect_cuts(video_path, duration)
    try:
        # camera switches the picture detector missed: the face layout changes (3 small faces -> 1 big face)
        extra = [c for c in layout_change_cuts(_layout_samples(video_path, width, height, detector))
                 if all(abs(c - k) > 0.8 for k in cuts)]
        cuts = sorted(cuts + extra)
    except Exception:
        pass
    shots = build_shots(cuts, duration)
    recognizer = _sface(Path(model_path).parent)

    per_shot: List[List[Tuple[float, List[Dict[str, Any]], List[Optional[float]]]]] = [[] for _ in shots]
    small_faces: List[List[Tuple[float, float]]] = [[] for _ in shots]   # wide shots: faces too small to "use"
    prev_gray, prev_shot = None, -1
    si = 0
    frame_no = 0
    for t, frame in _iter_small_frames(video_path, width, height):
        while si < len(shots) - 1 and t >= shots[si][1]:
            si += 1
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        rows = _face_rows(frame, detector)
        faces = _usable_faces(rows)
        if not faces:
            small_faces[si].extend((r["cx"], r["cy"]) for r in rows if r.get("conf", 1) >= 0.6 and r["w"] >= 0.015)
        if frame_no % SIG_EVERY == 0:
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            for f in faces:
                f["sig"] = appearance_signature(hsv, f)
                f["emb"] = face_embedding(frame, f, recognizer)
        frame_no += 1
        acts: List[Optional[float]] = []
        for f in faces:
            acts.append(mouth_activity(prev_gray, gray, f) if prev_gray is not None and prev_shot == si else None)
        per_shot[si].append((t, faces, acts))
        prev_gray, prev_shot = gray, si

    quality_size = ((int(round(src_w * render_height / src_h)), render_height) if render_height > 0
                    else (src_w, src_h))
    result: List[Dict[str, Any]] = []
    for (a, b), samples, small in zip(shots, per_shot, small_faces):
        part = _analyse_shot(samples, a, b, allow_split, force_tiles, smart_split, *quality_size)
        with_faces = sum(1 for _t, fs, _a in samples if fs)
        wide = bool(small) and (all(not e.get("found") for e in part) or with_faces < 0.4 * max(1, len(samples)))
        if wide and not any(e.get("tiles") or e.get("split") for e in part):
            # a wide shot of small faces: aim at the people it shows instead of borrowing another shot's position
            xs = sorted(x for x, _ in small)
            ys = sorted(y for _, y in small)
            for e in part:
                e.update({"cx": xs[len(xs) // 2], "cy": ys[len(ys) // 2], "found": True})
        if b - a < SPLIT_MIN_SEC and not any(e.get("tiles") for e in part):
            people = _shot_people(samples)
            if len(people) >= 2:
                for e in part:
                    e["people"] = people
        result.extend(part)
    result = bridge_short_tiles(result)

    _fill_missing(result, fallback_cx, fallback_cy)
    speaker_ids = cluster_identities([s.get("emb") for s in result], [s.get("sig") for s in result],
                                     [s["end"] - s["start"] for s in result])
    for s, sid in zip(result, speaker_ids):
        s["speaker"] = sid
    if speakers_out is not None:
        speakers_out.update(_speaker_profiles(video_path, result))
    out = snap_positions([{"start": s["start"], "end": s["end"], "cx": round(s["cx"], 3), "cy": round(s["cy"], 3),
                           **({"ease": True} if s.get("ease") else {}),
                           **({"split": s["split"]} if s.get("split") else {}),
                           **({"tiles": s["tiles"]} if s.get("tiles") else {}),
                           **({"grid": True} if s.get("grid") else {}),
                           **({"speaker": s["speaker"]} if s.get("speaker") is not None else {})} for s in result])
    if len(out) < 2 and not any(s.get("tiles") for s in out):
        return []
    return out[:MAX_SHOTS * 3]


def apply_layout_overrides(shots: Sequence[Shot], overrides: Sequence[Dict[str, Any]]) -> List[Shot]:
    """
    The user's layout choice per shot (clip-local times, from the Studio): ``single`` shows one person (``cx``),
    ``split`` stacks two people (``top`` / ``bottom`` x positions, or the pair seen elsewhere in the clip),
    ``auto`` keeps the detection. A shot is changed when its middle falls inside an override's range.
    Pure function.
    """
    if not overrides:
        return [dict(s) for s in shots]
    known_pair = next((s["split"] for s in shots if s.get("split")), None)
    out: List[Shot] = []
    for s in shots:
        mid = (float(s["start"]) + float(s["end"])) / 2
        ov = next((o for o in overrides if float(o.get("start", 0)) <= mid < float(o.get("end", 0))), None)
        mode = str((ov or {}).get("mode") or "auto")
        n = dict(s)
        if mode == "single":
            for k in ("split", "tiles", "grid"):
                n.pop(k, None)
            if ov.get("cx") is not None:
                n["cx"] = round(max(0.0, min(1.0, float(ov["cx"]))), 3)
            n.pop("ease", None)
        elif mode == "split":
            cy = float(s.get("cy", 0.35))
            if ov.get("top") is not None and ov.get("bottom") is not None:
                top, bottom = float(ov["top"]), float(ov["bottom"])
            elif s.get("split"):
                top, bottom = s["split"]["top"]["cx"], s["split"]["bottom"]["cx"]
            elif known_pair:
                top, bottom = known_pair["top"]["cx"], known_pair["bottom"]["cx"]
            else:
                out.append(n)
                continue
            e = _tiles_entry(float(s["start"]), float(s["end"]), [(top, cy), (bottom, cy)])
            n.pop("grid", None)
            n.update({"cx": round(e["cx"], 3), "split": e["split"], "tiles": e["tiles"]})
        out.append(n)
    return out


def snap_positions(shots: Sequence[Shot], tol: float = 0.05) -> List[Shot]:
    """
    Steadies the crop: shots whose centres are within ``tol`` (the same person on the same camera, measured
    with a little detector jitter) share one position, so returning to a camera never nudges the frame by a
    few pixels. Consecutive shots that end up identical are merged. Pure function.
    """
    if not shots:
        return []
    order = sorted((i for i in range(len(shots)) if not shots[i].get("split") and not shots[i].get("tiles")),
                   key=lambda i: shots[i]["cx"])
    groups: List[List[int]] = []
    for i in order:
        if groups and shots[i]["cx"] - shots[groups[-1][0]]["cx"] <= tol:
            groups[-1].append(i)
        else:
            groups.append([i])
    snapped = [dict(s) for s in shots]
    for g in groups:
        # duration-weighted median keeps the position of the longest takes
        items = sorted(((shots[i]["cx"], shots[i].get("cy", 0.35), shots[i]["end"] - shots[i]["start"]) for i in g))
        half, acc = sum(d for *_, d in items) / 2.0, 0.0
        cx, cy = items[-1][0], items[-1][1]
        for x, y, d in items:
            acc += d
            if acc >= half:
                cx, cy = x, y
                break
        for i in g:
            snapped[i]["cx"], snapped[i]["cy"] = cx, cy
    merged: List[Shot] = []
    for sh in snapped:
        if (merged and merged[-1]["cx"] == sh["cx"] and merged[-1].get("split") == sh.get("split")
                and merged[-1].get("tiles") == sh.get("tiles")
                and merged[-1].get("speaker") == sh.get("speaker")
                and abs(merged[-1]["end"] - sh["start"]) < 1e-3):
            merged[-1]["end"] = sh["end"]
        else:
            merged.append(sh)
    return merged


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
                piece = {**sh, "start": round(offset + a - s0, 3), "end": round(offset + b - s0, 3)}
                if abs(a - sh["start"]) > 1e-3:
                    piece.pop("ease", None)   # starts at a jump cut, not at the speaker switch
                out.append(piece)
        offset += e0 - s0
    merged: List[Shot] = []
    for sh in out:
        if (merged and abs(merged[-1]["cx"] - sh["cx"]) < 1e-6 and merged[-1].get("split") == sh.get("split")
                and merged[-1].get("tiles") == sh.get("tiles")
                and merged[-1].get("speaker") == sh.get("speaker")
                and abs(merged[-1]["end"] - sh["start"]) < 1e-3):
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
    for k in range(len(shots) - 2, -1, -1):
        s, r = shots[k], ratios[k]
        nxt = shots[k + 1]
        if nxt.get("ease") and abs(ratios[k + 1] - r) > 1e-4:
            # cosine ease from r to the next ratio over PAN_SEC, starting at the speaker switch
            e, r2 = float(s["end"]), ratios[k + 1]
            pan = min(PAN_SEC, max(0.05, float(nxt["end"]) - e))
            glide = f"{r:.4f}+({r2 - r:.4f})*(1-cos(PI*(t-{e:.3f})/{pan:.3f}))/2"
            expr = f"if(lt(t,{e + pan:.3f}),{glide},{expr})"
        expr = f"if(lt(t,{s['end']:.3f}),{r:.4f},{expr})"
    return expr


SPLIT_CROP_H = 0.72      # each stacked half shows a 9:8 window this tall (fraction of the source height)


def split_crop_exprs(shots: Sequence[Shot], part: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Per-frame (x, y) ratio expressions for the ``part`` ('top' | 'bottom') half of split segments: face
    centre ratios over time (non-split segments repeat the neighbouring value; they are hidden anyway).
    """
    def pick(key: str):
        out = []
        last = None
        for sh in shots:
            sp = sh.get("split")
            v = sp[part][key] if sp else last
            last = v if v is not None else last
            out.append({"start": sh["start"], "end": sh["end"], "cx": v})
        first = next((o["cx"] for o in out if o["cx"] is not None), 0.5)
        for o in out:
            if o["cx"] is None:
                o["cx"] = first
        return out
    return (piecewise_crop_ratio_expr(pick("cx"), lambda v: float(v)),
            piecewise_crop_ratio_expr(pick("cy"), lambda v: float(v)))


def split_enable_expr(shots: Sequence[Shot]) -> Optional[str]:
    """ffmpeg ``enable`` expression that is true while a split segment plays."""
    parts = [f"between(t,{sh['start']:.3f},{sh['end'] - 0.001:.3f})" for sh in shots if sh.get("split")]
    return "+".join(parts) if parts else None


def appearance_signature(hsv, face: Dict[str, Any]):
    """
    Colour signature of one person: hue/saturation histogram of the face and the clothes just below it.
    Clothes stay the same for a whole recording and differ between host and guests, which is enough to
    tell 2-4 people apart across camera angles without a face-recognition model.
    """
    import cv2
    import numpy as np
    h, w = hsv.shape[:2]
    x, y, bw, bh = face["px"]
    x0, x1 = int(max(0, x - 0.6 * bw)), int(min(w, x + 1.6 * bw))
    y0, y1 = int(max(0, y)), int(min(h, y + 3.2 * bh))
    if x1 - x0 < 6 or y1 - y0 < 6:
        return None
    roi = hsv[y0:y1, x0:x1]
    mask = cv2.inRange(roi, (0, 0, 25), (180, 255, 245))  # ignore pure black / blown highlights
    hist = cv2.calcHist([roi], [0, 1], mask, [18, 4], [0, 180, 0, 256]).astype(np.float32).flatten()
    total = float(hist.sum())
    return hist / total if total > 0 else None


def cluster_signatures(sigs: Sequence[Any], weights: Sequence[float], max_people: int = 4) -> List[Optional[int]]:
    """
    Speaker id per segment (0 = whoever appears first), greedy clustering by Bhattacharyya distance.
    Segments without a signature get None. Pure apart from OpenCV's histogram comparison.
    """
    import cv2
    import numpy as np
    centers: List[Any] = []
    masses: List[float] = []
    ids: List[Optional[int]] = []
    for sg, wt in zip(sigs, weights):
        if sg is None:
            ids.append(None)
            continue
        best, dist = None, SIG_MATCH
        for k, c in enumerate(centers):
            d = cv2.compareHist(np.asarray(sg, np.float32), np.asarray(c, np.float32), cv2.HISTCMP_BHATTACHARYYA)
            if d < dist:
                best, dist = k, d
        if best is None and len(centers) >= max_people:
            best = min(range(len(centers)), key=lambda k: cv2.compareHist(
                np.asarray(sg, np.float32), np.asarray(centers[k], np.float32), cv2.HISTCMP_BHATTACHARYYA))
        if best is None:
            centers.append(np.asarray(sg, np.float32))
            masses.append(max(0.1, float(wt)))
            ids.append(len(centers) - 1)
        else:
            m = masses[best]
            centers[best] = (centers[best] * m + np.asarray(sg, np.float32) * max(0.1, float(wt))) / (m + max(0.1, float(wt)))
            masses[best] = m + max(0.1, float(wt))
            ids.append(best)
    return ids


# Highlight colours for speakers 1..3 (speaker 0 keeps the caption style's own highlight). Hex RGB.
SPEAKER_COLORS = ["#38BDF8", "#F472B6", "#A3E635"]


def speaker_at(shots: Sequence[Shot], t: float) -> Optional[int]:
    for sh in shots:
        if t < sh["end"]:
            return sh.get("speaker")
    return shots[-1].get("speaker") if shots else None


def _ass_color(hex_rgb: str) -> str:
    h = hex_rgb.lstrip("#")
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def _ass_time(ts: str) -> float:
    hh, mm, ss = ts.split(":")
    return int(hh) * 3600 + int(mm) * 60 + float(ss)


def recolor_ass_by_speaker(ass_path: str, shots: Sequence[Shot]) -> int:
    """
    Gives each speaker their own highlight colour in an existing caption .ass (output timeline). Only the
    active-word tag (``{\\c<colour>\\3c...``) of SubStyle lines changes. Returns the number of lines recoloured;
    nothing happens when fewer than two speakers were identified.
    """
    ids = {sh.get("speaker") for sh in shots if sh.get("speaker") is not None}
    if len(ids) < 2:
        return 0
    with open(ass_path, "r", encoding="utf-8") as f:
        lines = f.read().split("\n")
    active_tag = re.compile(r"\{\\c&H[0-9A-Fa-f]{8}\\3c")
    changed = 0
    for i, line in enumerate(lines):
        if not line.startswith("Dialogue:") or ",SubStyle," not in line:
            continue
        parts = line.split(",", 9)
        try:
            mid = (_ass_time(parts[1]) + _ass_time(parts[2])) / 2.0
        except (ValueError, IndexError):
            continue
        spk = speaker_at(shots, mid)
        if not spk:
            continue
        colour = _ass_color(SPEAKER_COLORS[(spk - 1) % len(SPEAKER_COLORS)])
        new = active_tag.sub(lambda m: "{\\c" + colour + "\\3c", line)
        if new != line:
            lines[i] = new
            changed += 1
    if changed:
        with open(ass_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    return changed


def _speaker_profiles(video_path: str, segments: Sequence[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """
    One profile per identified speaker: mean appearance signature, total screen time and a square face
    photo (JPEG bytes) cut from the full-resolution clip at the moment the face was largest.
    """
    import cv2
    import numpy as np
    prof: Dict[int, Dict[str, Any]] = {}
    for sgm in segments:
        sid = sgm.get("speaker")
        if sid is None:
            continue
        p = prof.setdefault(sid, {"sigs": [], "embs": [], "seconds": 0.0, "best": None})
        p["seconds"] += float(sgm["end"] - sgm["start"])
        if sgm.get("sig") is not None:
            p["sigs"].append(np.asarray(sgm["sig"], np.float32))
        if sgm.get("emb") is not None:
            p["embs"].append(np.asarray(sgm["emb"], np.float32))
        b = sgm.get("best")
        if b and (p["best"] is None or b["score"] > p["best"]["score"]):
            p["best"] = b
    out: Dict[int, Dict[str, Any]] = {}
    for sid, p in sorted(prof.items()):
        sig = None
        if p["sigs"]:
            m = np.mean(np.stack(p["sigs"]), axis=0)
            sig = (m / max(1e-9, float(m.sum()))).round(5).tolist()
        photo = None
        b = p["best"]
        if b:
            frame = _frame_at(video_path, float(b["t"]))
            if frame is not None:
                H, W = frame.shape[:2]
                side = int(max(b["w"] * W, b["h"] * H) * 1.7)
                cx, cy = int(b["cx"] * W), int(b["cy"] * H)
                x0 = max(0, min(W - side, cx - side // 2))
                y0 = max(0, min(H - side, cy - int(side * 0.45)))
                crop = frame[y0:y0 + side, x0:x0 + side]
                if crop.size:
                    crop = cv2.resize(crop, (256, 256), interpolation=cv2.INTER_AREA)
                    ok2, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 88])
                    if ok2:
                        photo = buf.tobytes()
        emb_out = None
        if p["embs"]:
            m = np.mean(np.stack(p["embs"]), axis=0)
            nrm = float(np.linalg.norm(m))
            emb_out = (m / nrm).round(5).tolist() if nrm > 0 else None
        out[sid] = {"sig": sig, "emb": emb_out, "seconds": round(p["seconds"], 2), "photo": photo}
    return out


def _frame_at(video_path: str, t: float):
    """Frame-accurate single frame (ffmpeg decodes up to ``t``; OpenCV seeking can land on the wrong shot)."""
    import cv2
    import numpy as np
    try:
        res = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video_path),
                              "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
                             capture_output=True, timeout=30)
        if not res.stdout:
            return None
        return cv2.imdecode(np.frombuffer(res.stdout, np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None


def match_speaker_names(speakers: Dict[int, Dict[str, Any]], profiles: Sequence[Dict[str, Any]],
                        max_dist: float = 0.45) -> Dict[int, str]:
    """
    Names the user gave to people (each with the appearance signature of the clip where they were named)
    mapped onto this clip's speaker ids; one name per speaker, closest signatures first.
    """
    import cv2
    import numpy as np
    pairs = []
    for sid, sp in speakers.items():
        for k, pr in enumerate(profiles or []):
            if not str(pr.get("name") or "").strip():
                continue
            try:
                if sp.get("emb") and pr.get("emb") and len(sp["emb"]) == len(pr["emb"]):
                    sim = float(np.dot(np.asarray(sp["emb"], np.float32), np.asarray(pr["emb"], np.float32)))
                    if sim >= FACE_SAME:
                        pairs.append((1.0 - sim, sid, k))      # face match always beats a clothes match
                    continue
                if not sp.get("sig") or not pr.get("sig"):
                    continue
                d = cv2.compareHist(np.asarray(sp["sig"], np.float32), np.asarray(pr["sig"], np.float32),
                                    cv2.HISTCMP_BHATTACHARYYA)
            except Exception:
                continue
            if d < max_dist:
                pairs.append((1.0 + d, sid, k))
    names: Dict[int, str] = {}
    used = set()
    for d, sid, k in sorted(pairs):
        if sid in names or k in used:
            continue
        names[sid] = str(profiles[k]["name"]).strip()[:32]
        used.add(k)
    return names


def cluster_identities(embs: Sequence[Any], sigs: Sequence[Any], weights: Sequence[float],
                       max_people: int = 6) -> List[Optional[int]]:
    """
    Speaker id per segment (0 = first seen). Faces (SFace embeddings, cosine >= FACE_SAME) decide whenever
    both sides have one; clothes colours (Bhattacharyya < SIG_MATCH) are only the fallback for segments
    whose face was too small or turned away. Pure apart from OpenCV's histogram comparison.
    """
    import cv2
    import numpy as np
    clusters: List[Dict[str, Any]] = []
    ids: List[Optional[int]] = []
    order = sorted(range(len(weights)), key=lambda i: (embs[i] is None, -float(weights[i])))  # faces + long takes first
    assigned: Dict[int, int] = {}
    for i in order:
        e = None if embs[i] is None else np.asarray(embs[i], np.float32)
        g = None if sigs[i] is None else np.asarray(sigs[i], np.float32)
        wt = max(0.1, float(weights[i]))
        best, score = None, -1.0
        for k, c in enumerate(clusters):
            if e is not None and c["emb"] is not None:
                sim = float(np.dot(e, c["emb"] / max(1e-9, float(np.linalg.norm(c["emb"])))))
                if sim >= FACE_SAME and sim > score:
                    best, score = k, sim
            elif g is not None and c["sigs"]:
                d = min(cv2.compareHist(g, x, cv2.HISTCMP_BHATTACHARYYA) for x in c["sigs"])
                if d < SIG_MATCH and (1.0 - d) * 0.5 > score:   # clothes matches rank below face matches
                    best, score = k, (1.0 - d) * 0.5
        if best is None and e is None and g is None:
            continue
        if best is None and len(clusters) >= max_people:
            continue
        if best is None:
            clusters.append({"emb": None if e is None else e * wt, "sigs": [] if g is None else [g]})
            best = len(clusters) - 1
        else:
            c = clusters[best]
            if e is not None:
                c["emb"] = e * wt if c["emb"] is None else c["emb"] + e * wt
            if g is not None and len(c["sigs"]) < 12:
                c["sigs"].append(g)   # every outfit / lighting this person was seen in
        assigned[i] = best
    # renumber by first appearance in time
    remap: Dict[int, int] = {}
    for i in range(len(weights)):
        k = assigned.get(i)
        if k is not None and k not in remap:
            remap[k] = len(remap)
        ids.append(remap[k] if k is not None else None)
    return ids


TILE_CROP_H = {2: 0.72, 3: 0.52, 4: 0.6}   # source window height per tile (fraction of ih) for 2 / 3 / 4 people
TILE_ASPECT = {2: 9 / 8, 3: 27 / 16, 4: 9 / 16}  # tile w/h on the canvas (1080x960, 1080x640, 540x960)
GRID_INSET = 0.012          # video-call grid source: margin kept from each cell edge (call-app gaps / borders)
GRID_CROP_H = 0.5 - 2 * GRID_INSET  # ...so a tile is cropped inside its own cell (just under half the height)


def grid_stack(shots: Sequence[Shot]) -> bool:
    """The 4-tile stack uses cell-bound crops when every 4-tile shot comes from a two-row grid source."""
    four = [sh for sh in shots if len(sh.get("tiles") or []) == 4]
    return bool(four) and all(sh.get("grid") for sh in four)


def tile_crop_exprs(shots: Sequence[Shot], k: int, i: int) -> Tuple[Optional[str], Optional[str]]:
    """Per-frame (cx, cy) ratio expressions of tile ``i`` for shots stacked as ``k`` tiles."""
    def pick(key: str):
        out, last = [], None
        for sh in shots:
            tiles = sh.get("tiles") or []
            v = tiles[i][key] if len(tiles) == k and i < len(tiles) else last
            last = v if v is not None else last
            out.append({"start": sh["start"], "end": sh["end"], "cx": v})
        first = next((o["cx"] for o in out if o["cx"] is not None), 0.5)
        for o in out:
            if o["cx"] is None:
                o["cx"] = first
        return out
    return (piecewise_crop_ratio_expr(pick("cx"), lambda v: float(v)),
            piecewise_crop_ratio_expr(pick("cy"), lambda v: float(v)))


def tiles_enable_expr(shots: Sequence[Shot], k: int) -> Optional[str]:
    parts = [f"between(t,{sh['start']:.3f},{sh['end'] - 0.001:.3f})" for sh in shots if len(sh.get("tiles") or []) == k]
    return "+".join(parts) if parts else None
