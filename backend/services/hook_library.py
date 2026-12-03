"""
Hook video library, grouped by project: short openers (a reaction, "wait for it", a dramatic moment from
another video) that are put in front of a clip when rendering. Files live in backend/hook_library/<project>/.
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

LIB = Path(__file__).resolve().parents[1] / "hook_library"
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm", ".mkv")
MAX_HOOK_SEC = 8.0
MAX_BYTES = 150 * 1024 * 1024


def safe(name: str, max_len: int = 60) -> Optional[str]:
    clean = re.sub(r"[^\w\- .()&]+", "", str(name or "")).strip().strip(".")[:max_len]
    return clean or None


def _dur(path: Path) -> float:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20).stdout.strip()
        return round(float(out), 2)
    except Exception:
        return 0.0


def list_projects() -> List[Dict[str, Any]]:
    LIB.mkdir(parents=True, exist_ok=True)
    out = []
    for d in sorted(p for p in LIB.iterdir() if p.is_dir()):
        items = []
        for f in sorted(d.iterdir()):
            if f.is_file() and f.suffix.lower() in VIDEO_EXT:
                items.append({"name": f.name, "size": f.stat().st_size, "duration": _dur(f)})
        out.append({"project": d.name, "items": items})
    return out


def resolve(project: str, name: str) -> Optional[Path]:
    p, n = safe(project), os.path.basename(str(name or ""))
    if not p or not n:
        return None
    path = (LIB / p / n).resolve()
    if LIB.resolve() not in path.parents or not path.is_file():
        return None
    return path


def _unique(folder: Path, name: str) -> Path:
    stem, ext = os.path.splitext(name)
    path, i = folder / name, 2
    while path.exists():
        path = folder / f"{stem} ({i}){ext}"
        i += 1
    return path


def save_upload(project: str, filename: str, fileobj) -> Optional[Dict[str, Any]]:
    p, n = safe(project), safe(os.path.basename(filename or ""), 80)
    if not p or not n or not n.lower().endswith(VIDEO_EXT):
        return None
    folder = LIB / p
    folder.mkdir(parents=True, exist_ok=True)
    dest = _unique(folder, n)
    size = 0
    with open(dest, "wb") as out:
        while True:
            chunk = fileobj.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_BYTES:
                out.close()
                dest.unlink(missing_ok=True)
                return None
            out.write(chunk)
    return {"project": p, "name": dest.name, "duration": _dur(dest)}


def save_from_file(project: str, src: str, name: str) -> Optional[Dict[str, Any]]:
    p, n = safe(project), safe(name, 70)
    if not p or not n or not os.path.exists(src):
        return None
    folder = LIB / p
    folder.mkdir(parents=True, exist_ok=True)
    dest = _unique(folder, n if n.lower().endswith(".mp4") else f"{n}.mp4")
    shutil.move(src, dest)
    return {"project": p, "name": dest.name, "duration": _dur(dest)}


def pick(project: str, mode: str, name: str = "", seed: Optional[int] = None) -> Optional[Path]:
    """'pick' -> that file; 'random' -> any file of the project (seeded per clip so variants differ)."""
    p = safe(project)
    if not p or mode not in ("pick", "random"):
        return None
    if mode == "pick":
        return resolve(p, name)
    folder = LIB / p
    files = sorted(f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in VIDEO_EXT) if folder.exists() else []
    if not files:
        return None
    return random.Random(seed).choice(files)


def _probe(path: str) -> Dict[str, Any]:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height", "-of", "json", path],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20).stdout
    streams = (json.loads(out or "{}").get("streams") or [])
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    return {"w": int(v.get("width") or 0), "h": int(v.get("height") or 0), "audio": any(s.get("codec_type") == "audio" for s in streams)}


def cover_ass(ass_path: str, out_path: str, seconds: float,
              styles: tuple = ("HookStyle", "HeadKicker", "HeadHi", "HeadCtx", "HeadBar")) -> Optional[str]:
    """A copy of the clip's .ass with only the opening card (hook / headline), shown for `seconds`: burned onto
    the hook video so frame 0 still works as the cover."""
    try:
        lines = Path(ass_path).read_text(encoding="utf-8").splitlines()
    except Exception:
        return None
    end = f"0:00:{min(59.99, seconds):05.2f}"
    out, n = [], 0
    for l in lines:
        if l.startswith("Dialogue:"):
            parts = l.split(",", 9)
            if len(parts) < 10 or parts[3] not in styles:
                continue
            parts[1], parts[2] = "0:00:00.00", end
            l = ",".join(parts)
            n += 1
        out.append(l)
    if not n:
        return None
    Path(out_path).write_text("\n".join(out) + "\n", encoding="utf-8")
    return out_path


def prepend_hook(clip_path: str, hook_path: str, max_sec: float = MAX_HOOK_SEC, overlay_ass: Optional[str] = None,
                 fonts_dir: Optional[str] = None) -> bool:
    """Rewrites `clip_path` as [hook (fitted to the clip's frame, max `max_sec`)] + [clip]. False = untouched."""
    c, h = _probe(clip_path), _probe(hook_path)
    if not c["w"] or not h["w"]:
        return False
    w, hh = c["w"], c["h"]
    hook_a = "[1:a]aresample=48000,aformat=channel_layouts=stereo[ha]" if h["audio"] else \
        f"anullsrc=r=48000:cl=stereo,atrim=0:{max_sec}[hraw];[hraw]asetpts=PTS-STARTPTS[ha]"
    clip_a = "[0:a]aresample=48000,aformat=channel_layouts=stereo[ca]" if c["audio"] else \
        "anullsrc=r=48000:cl=stereo[craw];[craw]atrim=0:600,asetpts=PTS-STARTPTS[ca]"
    burn = ""
    if overlay_ass:
        esc = overlay_ass.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
        burn = f",ass='{esc}'" + (f":fontsdir='{fonts_dir}'" if fonts_dir else "")
    graph = (
        f"[1:v]trim=0:{max_sec},setpts=PTS-STARTPTS,scale={w}:{hh}:force_original_aspect_ratio=increase,crop={w}:{hh},"
        f"fps=30,setsar=1,format=yuv420p{burn}[hv];"
        f"[0:v]fps=30,setsar=1,format=yuv420p[cv];"
        f"{hook_a};{clip_a};"
        f"[ha]atrim=0:{max_sec},asetpts=PTS-STARTPTS[ha2];"
        f"[hv][ha2][cv][ca]concat=n=2:v=1:a=1[v][a]"
    )
    tmp = clip_path.replace(".mp4", "_hooked.mp4")
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", clip_path, "-i", hook_path,
           "-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
           "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", tmp]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900)
    if proc.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 10_000:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
    os.replace(tmp, clip_path)
    return True
