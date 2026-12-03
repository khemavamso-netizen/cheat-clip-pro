"""
Seamless loop ending: the last moments of a clip cross-fade into its own first frame and the audio fades
out / in at the boundary, so when the platform replays the video the restart is hard to notice
(rewatches count as watch time on TikTok, Reels and Shorts).
"""
from __future__ import annotations

import logging
import os
import subprocess
from typing import List

logger = logging.getLogger("cheat-clip-pro")

FADE_SEC = 0.4


def loop_filter(duration: float, fade: float = FADE_SEC) -> str:
    """filter_complex: video ends on (a cross-fade into) frame 0, audio fades at both ends. Length unchanged."""
    off = max(0.0, duration - fade)
    return (
        f"[0:v]split=2[main][f0];"
        f"[f0]trim=end_frame=1,setpts=PTS-STARTPTS,loop=loop=-1:size=1,trim=duration={fade + 0.05:.3f},"
        f"setpts=PTS-STARTPTS,fps=30,format=yuv420p[first];"
        f"[main]fps=30,format=yuv420p[mainf];"
        f"[mainf][first]xfade=transition=fade:duration={fade:.3f}:offset={off:.3f}[v];"
        f"[0:a]afade=t=in:st=0:d=0.12,afade=t=out:st={max(0.0, duration - fade * 0.8):.3f}:d={fade * 0.8:.3f}[a]"
    )


def apply_loop_ending(path: str, duration: float, encoder_args: List[str] | None = None) -> bool:
    """Rewrites `path` in place with a loop ending. Returns False (file untouched) on any problem."""
    if not os.path.exists(path):
        return False
    try:   # the file's real length (cold open / outro may differ from the planned one)
        probed = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout.strip())
        if probed > 0:
            duration = probed
    except ValueError:
        pass
    if duration < 3.0:
        return False
    tmp = path.replace(".mp4", "_loop.mp4")
    enc = encoder_args or ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"]
    has_audio = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", path],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout.strip() != ""
    graph = loop_filter(duration)
    maps = ["-map", "[v]"]
    if has_audio:
        maps += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    else:
        graph = graph.rsplit(";", 1)[0]
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", path, "-filter_complex", graph,
           *maps, *enc, "-pix_fmt", "yuv420p", "-movflags", "+faststart", tmp]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
    except subprocess.TimeoutExpired:
        return False
    if proc.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 10_000:
        logger.warning(f"Loop ending skipped: {proc.stderr.decode(errors='ignore')[-300:]}")
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
    os.replace(tmp, path)
    return True
