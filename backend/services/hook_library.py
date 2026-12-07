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
MAX_CLIP_SEC = 20.0      # longest piece saved from a link (bumpers / outros can be longer than hooks)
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


def _meta_path(path: Path) -> Path:
    return path.with_name(path.name + ".json")


def read_meta(path: Path) -> Dict[str, Any]:
    """Per-hook settings kept next to the file: focus (0 = left .. 1 = right of a landscape video), muted."""
    try:
        data = json.loads(_meta_path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_meta(path: Path, meta: Dict[str, Any]) -> None:
    _meta_path(path).write_text(json.dumps(meta), encoding="utf-8")


def edit_hook(project: str, name: str, start: Optional[float] = None, end: Optional[float] = None,
              mute: Optional[bool] = None, rename: Optional[str] = None, focus: Optional[float] = None,
              fit: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Trim (start/end in seconds of the current file), mute, rename and set the crop focus of one hook."""
    path = resolve(project, name)
    if not path:
        return None
    meta = read_meta(path)
    dur = _dur(path)
    a = max(0.0, float(start)) if start is not None else 0.0
    b = min(dur, float(end)) if end is not None and dur else dur
    trim = dur > 0 and b - a >= 0.5 and (a > 0.05 or b < dur - 0.05)
    want_mute = bool(mute) and not meta.get("muted")
    if trim or want_mute:
        tmp = path.with_name(f".edit_{path.stem}.mp4")
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
        if trim:
            cmd += ["-ss", f"{a:.3f}", "-i", str(path), "-t", f"{b - a:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]
        else:
            cmd += ["-i", str(path), "-c:v", "copy"]
        cmd += (["-an"] if (mute or meta.get("muted")) else ["-c:a", "aac", "-b:a", "192k"]) + ["-movflags", "+faststart", str(tmp)]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
        if proc.returncode != 0 or not tmp.exists():
            tmp.unlink(missing_ok=True)
            return None
        final = path.with_suffix(".mp4")
        os.replace(tmp, final)
        if final != path:
            path.unlink(missing_ok=True)
            old_meta = _meta_path(path)
            if old_meta.exists():
                os.replace(old_meta, _meta_path(final))
            path = final
    if mute:
        meta["muted"] = True        # the audio track is gone from the file: muting cannot be undone
    if focus is not None:
        meta["focus"] = round(max(0.0, min(1.0, float(focus))), 3)
    if fit in ("cover", "portrait", "contain"):
        meta["fit"] = fit
    if rename:
        new = safe(os.path.splitext(os.path.basename(rename))[0], 70)
        if new and new + path.suffix != path.name:
            dest = _unique(path.parent, new + path.suffix)
            os.replace(path, dest)
            if _meta_path(path).exists():
                os.replace(_meta_path(path), _meta_path(dest))
            path = dest
    _write_meta(path, meta)
    return {"project": path.parent.name, "name": path.name, "duration": _dur(path), **meta}


def remove_hook(project: str, name: str) -> Optional[str]:
    path = resolve(project, name)
    if not path:
        return None
    path.unlink()
    _meta_path(path).unlink(missing_ok=True)
    return path.name


def list_projects() -> List[Dict[str, Any]]:
    LIB.mkdir(parents=True, exist_ok=True)
    out = []
    for d in sorted(p for p in LIB.iterdir() if p.is_dir()):
        items = []
        for f in sorted(d.iterdir()):
            if f.is_file() and f.suffix.lower() in VIDEO_EXT:
                meta = read_meta(f)
                items.append({"name": f.name, "size": f.stat().st_size, "duration": _dur(f),
                              "focus": meta.get("focus", 0.5), "muted": bool(meta.get("muted")),
                              "fit": meta.get("fit", "cover")})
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


def append_outro(clip_path: str, outro_path: str, max_sec: float = MAX_CLIP_SEC) -> bool:
    """Rewrites `clip_path` as [clip] + [outro / bumper fitted to the clip's frame]. False = untouched."""
    c, o = _probe(clip_path), _probe(outro_path)
    if not c["w"] or not o["w"]:
        return False
    w, hh = c["w"], c["h"]
    meta = read_meta(Path(outro_path))
    focus = float(meta.get("focus", 0.5))
    outro_len = min(max_sec, _dur(Path(outro_path)) or max_sec)
    if meta.get("fit", "contain") == "cover":
        outro_video = (f"[1:v]trim=0:{outro_len:.3f},setpts=PTS-STARTPTS,scale={w}:{hh}:force_original_aspect_ratio=increase,"
                       f"crop={w}:{hh}:(iw-{w})*{focus:.3f}:(ih-{hh})/2,fps=30,setsar=1,format=yuv420p[ov];")
    else:
        # bumpers carry dates / sponsor logos that must stay whole: fit inside the frame over a blurred copy
        rad = max(2, min(24, min(w, hh) // 10))
        outro_video = (f"[1:v]trim=0:{outro_len:.3f},setpts=PTS-STARTPTS,fps=30,setsar=1,split[ob][of];"
                       f"[ob]scale={w}:{hh}:force_original_aspect_ratio=increase,crop={w}:{hh},boxblur={rad}:2,eq=brightness=-0.08[obg];"
                       f"[of]scale={w}:{hh}:force_original_aspect_ratio=decrease:force_divisible_by=2[ofg];"
                       f"[obg][ofg]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p[ov];")
    clip_a = "[0:a]aresample=48000,aformat=channel_layouts=stereo[ca]" if c["audio"] else \
        "anullsrc=r=48000:cl=stereo,atrim=0:600,asetpts=PTS-STARTPTS[ca]"
    out_a = (f"[1:a]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:{outro_len:.3f},asetpts=PTS-STARTPTS[oa]"
             if o["audio"] else f"anullsrc=r=48000:cl=stereo,atrim=0:{outro_len:.3f},asetpts=PTS-STARTPTS[oa]")
    graph = (
        f"[0:v]fps=30,setsar=1,format=yuv420p[cv];"
        f"{outro_video}"
        f"{clip_a};{out_a};"
        f"[cv][ca][ov][oa]concat=n=2:v=1:a=1[v][a]"
    )
    tmp = clip_path.replace(".mp4", "_outro.mp4")
    total = (_dur(Path(clip_path)) or 0) + outro_len
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", clip_path, "-i", outro_path,
           "-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", tmp]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900)
    if proc.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 10_000:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
    os.replace(tmp, clip_path)
    return True


def cover_ass(ass_path: str, out_path: str, seconds: float,
              styles: tuple = ("HookStyle", "HeadKicker", "HeadHi", "HeadCtx", "HeadBar", "NarrBox", "NarrText", "NarrBrand", "SecHook")) -> Optional[str]:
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
                 fonts_dir: Optional[str] = None, fade: float = 0.3) -> bool:
    """Rewrites `clip_path` as [hook (fitted to the clip's frame, max `max_sec`)] + [clip], joined with a short
    video + audio cross-fade and the hook's loudness matched to the clip. False = untouched."""
    c, h = _probe(clip_path), _probe(hook_path)
    meta = read_meta(Path(hook_path))
    focus = float(meta.get("focus", 0.5))
    if not c["w"] or not h["w"]:
        return False
    w, hh = c["w"], c["h"]
    hook_len = min(max_sec, _dur(Path(hook_path)) or max_sec)
    fade = max(0.0, min(fade, hook_len / 3))
    # hook audio: same loudness target as the rendered clip (-14 LUFS), so the join does not jump
    hook_a = (f"[1:a]atrim=0:{hook_len:.3f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
              f"loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,apad,atrim=0:{hook_len:.3f}[ha]") if h["audio"] else \
        f"anullsrc=r=48000:cl=stereo,atrim=0:{hook_len:.3f},asetpts=PTS-STARTPTS[ha]"
    clip_a = "[0:a]aresample=48000,aformat=channel_layouts=stereo[ca]" if c["audio"] else \
        "anullsrc=r=48000:cl=stereo,atrim=0:600,asetpts=PTS-STARTPTS[ca]"
    fit = meta.get("fit", "cover")
    rad = max(2, min(24, min(w, hh) // 10))
    head = f"[1:v]trim=0:{hook_len:.3f},setpts=PTS-STARTPTS,fps=30,setsar=1"
    if fit in ("contain", "portrait"):
        if fit == "portrait":
            # wide footage cut to a 4:5 window around the subject, as large as the frame width allows
            cw = min(h["w"], int(h["h"] * 4 / 5)) // 2 * 2
            cx = int((h["w"] - cw) * focus) // 2 * 2
            front = f"crop={cw}:{h['h'] // 2 * 2}:{cx}:0,scale={w}:-2"
        else:
            # shown whole over a blurred copy (keeps every person in frame)
            front = f"scale={w}:{hh}:force_original_aspect_ratio=decrease:force_divisible_by=2"
        hook_fit = (f"{head},split[hb][hf];"
                    f"[hb]scale={w}:{hh}:force_original_aspect_ratio=increase,crop={w}:{hh},boxblur={rad}:2,eq=brightness=-0.1[hbg];"
                    f"[hf]{front}[hfg];"
                    f"[hbg][hfg]overlay=(W-w)/2:(H-h)/2-{int(hh * 0.04)},")
    else:
        hook_fit = (f"{head},scale={w}:{hh}:force_original_aspect_ratio=increase,"
                    f"crop={w}:{hh}:(iw-{w})*{focus:.3f}:(ih-{hh})/2,")
    burn = ""
    if overlay_ass:
        esc = overlay_ass.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
        burn = f",ass='{esc}'" + (f":fontsdir='{fonts_dir}'" if fonts_dir else "")
    if fade > 0.05:
        join = (f"[hv][cv]xfade=transition=fade:duration={fade:.3f}:offset={hook_len - fade:.3f}[v];"
                f"[ha][ca]acrossfade=d={fade:.3f}:c1=tri:c2=tri[a]")
    else:
        join = "[hv][ha][cv][ca]concat=n=2:v=1:a=1[v][a]"
    graph = (
        f"{hook_fit}fps=30,setsar=1,format=yuv420p{burn},settb=AVTB[hv];"
        f"[0:v]fps=30,setsar=1,format=yuv420p,settb=AVTB[cv];"
        f"{hook_a};{clip_a};{join}"
    )
    tmp = clip_path.replace(".mp4", "_hooked.mp4")
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", clip_path, "-i", hook_path,
           "-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", tmp]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900)
    if proc.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 10_000:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
    os.replace(tmp, clip_path)
    return True
