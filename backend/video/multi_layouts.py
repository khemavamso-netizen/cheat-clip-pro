"""
Podcast / interview / screen-share layouts for the 1080x1920 vertical canvas.

These presets were added after analysing what AI clippers (Opus Clip, Quso, Vizard) offer for
multi-speaker and screen-share footage:

* ``two_speaker``  - two people side by side in the source -> stacked, one tile each (1080x960)
* ``three_speaker`` - three people side by side in the source -> three stacked tiles (1080x640)
* ``four_speaker`` - 2x2 grid in the source (Zoom-style) -> 2x2 grid of portrait tiles (540x960)
* ``screen_bubble`` - screen content on top, speaker (from the facecam) in a circular bubble below

Design notes
------------
* Every layout always fills the 9:16 canvas (1080x1920). The "aspect ratio" selector is ignored for them,
  see :func:`normalize_aspect_for_preset`.
* ``two/three/four_speaker`` use fixed geometry (columns / quadrants of the source frame) and need NO face
  detection. They assume the speakers are arranged in the source the way the preset name says.
* ``screen_bubble`` uses the detected / chosen facecam position like ``pip_corner`` does.
"""

from typing import Any, Dict, Optional

MULTI_SPEAKER_PRESETS = ("two_speaker", "three_speaker", "four_speaker")
SCREEN_BUBBLE_PRESET = "screen_bubble"
GAMEPLAY_PRESET = "gameplay_speakers"   # 1-4 webcams (Discord / stream) on one half, gameplay on the other
NEW_LAYOUT_PRESETS = MULTI_SPEAKER_PRESETS + (SCREEN_BUBBLE_PRESET, GAMEPLAY_PRESET)

# Presets whose facecam defaults to the bottom-right corner (same behaviour as split_top_cam / pip_corner)
FACECAM_PRESETS = ("split_top_cam", "pip_corner", SCREEN_BUBBLE_PRESET)

# Default title / subtitle positions (percent of canvas height) per new layout.
# subtitle_y is "distance from the bottom edge", title_y is "distance from the top edge".
LAYOUT_DEFAULT_POSITIONS = {
    "two_speaker": {"title_y": 4.5, "subtitle_y": 18.0},
    "three_speaker": {"title_y": 4.5, "subtitle_y": 18.0},
    "four_speaker": {"title_y": 4.5, "subtitle_y": 18.0},
    "screen_bubble": {"title_y": 7.0, "subtitle_y": 14.0},
    "gameplay_speakers": {"title_y": 4.5, "subtitle_y": 46.0},   # captions sit on the divider
}

BG_BLUR = (
    "scale=360:640:force_original_aspect_ratio=increase,crop=360:640,boxblur=12:2,"
    "scale=1080:1920:flags=lanczos,eq=saturation=1.2:contrast=1.05"
)

# Screen-bubble geometry (1080x1920 canvas)
SCREEN_Y = 400            # top of the 1080x608 screen box
SCREEN_W, SCREEN_H = 1080, 608
BUBBLE_D = 480            # bubble diameter
BUBBLE_X = (1080 - BUBBLE_D) // 2
BUBBLE_Y = 1060
RING = 8                  # white ring thickness around the bubble


def is_new_layout(streamer_preset: Optional[str]) -> bool:
    return (streamer_preset or "none") in NEW_LAYOUT_PRESETS


def normalize_aspect_for_preset(aspect_ratio: Optional[str], streamer_preset: Optional[str]) -> str:
    """New layouts always render on the 9:16 portrait canvas, whatever aspect ratio was selected."""
    if is_new_layout(streamer_preset):
        return "9:16"
    return aspect_ratio or "9:16"


def _tile(cw: str, ch: str, x: str, y: str, out_w: int, out_h: int, label: str) -> str:
    return f"crop='{cw}':'{ch}':'{x}':'{y}',scale={out_w}:{out_h}:flags=lanczos[{label}]"


def build_multi_speaker_graph(preset: str) -> str:
    """Returns a filtergraph fragment turning ``[v_pts]`` into ``[layout_base]`` (1080x1920)."""
    if preset == "two_speaker":
        # Tile 1080x960 (9:8). Crop the largest 9:8 window that fits each half of the source.
        cw = "min(iw/2,ih*9/8)"
        ch = f"{cw}*8/9"
        y = "max(0,min(ih-oh,ih*0.42-oh/2))"
        return (
            "[v_pts]split=2[sa][sb];"
            f"[sa]{_tile(cw, ch, 'iw*0.25-ow/2', y, 1080, 960, 'ta')};"
            f"[sb]{_tile(cw, ch, 'iw*0.75-ow/2', y, 1080, 960, 'tb')};"
            "[ta][tb]vstack=inputs=2[layout_base]"
        )

    if preset == "three_speaker":
        # Tile 1080x640 (27:16). One tile per third of the source width.
        cw = "min(iw/3,ih*27/16)"
        ch = f"{cw}*16/27"
        y = "max(0,min(ih-oh,ih*0.42-oh/2))"
        return (
            "[v_pts]split=3[sa][sb][sc];"
            f"[sa]{_tile(cw, ch, 'iw/6-ow/2', y, 1080, 640, 'ta')};"
            f"[sb]{_tile(cw, ch, 'iw*3/6-ow/2', y, 1080, 640, 'tb')};"
            f"[sc]{_tile(cw, ch, 'iw*5/6-ow/2', y, 1080, 640, 'tc')};"
            "[ta][tb][tc]vstack=inputs=3[layout_base]"
        )

    if preset == "four_speaker":
        # Tile 540x960 (9:16). One tile per quadrant of the source.
        ch = "min(ih/2,iw/2*16/9)"
        cw = f"{ch}*9/16"
        return (
            "[v_pts]split=4[sa][sb][sc][sd];"
            f"[sa]{_tile(cw, ch, 'iw*0.25-ow/2', 'ih*0.25-oh/2', 540, 960, 'ta')};"
            f"[sb]{_tile(cw, ch, 'iw*0.75-ow/2', 'ih*0.25-oh/2', 540, 960, 'tb')};"
            f"[sc]{_tile(cw, ch, 'iw*0.25-ow/2', 'ih*0.75-oh/2', 540, 960, 'tc')};"
            f"[sd]{_tile(cw, ch, 'iw*0.75-ow/2', 'ih*0.75-oh/2', 540, 960, 'td')};"
            "[ta][tb]hstack=inputs=2[row_top];"
            "[tc][td]hstack=inputs=2[row_bot];"
            "[row_top][row_bot]vstack=inputs=2[layout_base]"
        )

    raise ValueError(f"Unknown multi-speaker preset: {preset}")


def build_screen_bubble_graph(
    background_style: str,
    face_box: Optional[Dict[str, Any]] = None,
    face_center_ratio: float = 0.85,
) -> str:
    """Screen on top, speaker in a circular bubble underneath. ``[v_pts]`` -> ``[layout_base]``."""
    face_cx = float(face_box.get("cx", face_center_ratio)) if face_box else float(face_center_ratio)
    face_cy = float(face_box.get("cy", 0.78)) if face_box else 0.78
    face_cx = max(0.05, min(0.95, face_cx))
    face_cy = max(0.05, min(0.95, face_cy))

    # Square window around the face (about 45% of the source height, never below 240px)
    cam_side = "min(ih,min(iw,max(240,ih*0.45)))"
    cam_x = f"max(0,min(iw-ow,iw*{face_cx:.3f}-ow/2))"
    cam_y = f"max(0,min(ih-oh,ih*{face_cy:.3f}-oh/2))"

    circle_alpha = "if(lte(hypot(X-W/2+0.5,Y-H/2+0.5),W/2),255,0)"
    ring_d = BUBBLE_D + 2 * RING

    screen = (
        "crop='min(iw,ih*16/9)':'min(ih,iw*9/16)':"
        "'(iw-min(iw,ih*16/9))/2':'(ih-min(ih,iw*9/16))/2',"
        f"scale={SCREEN_W}:{SCREEN_H}:flags=lanczos"
    )

    parts = ["[v_pts]split=4[bg_raw][screen_raw][cam_raw][ring_raw]"]
    if background_style == "blurred":
        parts.append(f"[bg_raw]{BG_BLUR}[bg_canvas]")
    else:
        parts.append("[bg_raw]drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill,scale=1080:1920[bg_canvas]")
    parts.append(f"[screen_raw]{screen}[screen_box]")
    parts.append(
        f"[cam_raw]crop='{cam_side}':'{cam_side}':'{cam_x}':'{cam_y}',scale={BUBBLE_D}:{BUBBLE_D}:flags=lanczos,"
        f"format=yuva420p,geq=lum='p(X,Y)':cb='p(X,Y)':cr='p(X,Y)':a='{circle_alpha}'[bubble]"
    )
    parts.append(
        f"[ring_raw]scale={ring_d}:{ring_d},format=yuva420p,"
        f"geq=lum=235:cb=128:cr=128:a='if(lte(hypot(X-W/2+0.5,Y-H/2+0.5),W/2),255,0)'[ring]"
    )
    parts.append(f"[bg_canvas][screen_box]overlay=0:{SCREEN_Y}[with_screen]")
    parts.append(f"[with_screen][ring]overlay={BUBBLE_X - RING}:{BUBBLE_Y - RING}[with_ring]")
    parts.append(f"[with_ring][bubble]overlay={BUBBLE_X}:{BUBBLE_Y}[layout_base]")
    return ";".join(parts)
