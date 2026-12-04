"""
Brand presets per account (e.g. the SECUIL × SELA kit): every JSON file in backend/data/brands with
"presets" + "accounts" is loaded. Rendering with a brand account
* adds the account's wordmark as a small watermark (top-left, inside the working safe area), drawn as text in
  the account colours: the guideline says not to use the full avatar as a watermark;
* restyles the captions (font, size, colours, highlight, position) and the text cards (hook, headline,
  story headline, CTA, question) in the brand's fonts and colours.
Campaign rules still win: this only changes the look, never removes required elements.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("cheat-clip-pro")

BRANDS_DIR = Path(__file__).resolve().parents[1] / "data" / "brands"
FONTS_DIR = Path(__file__).resolve().parents[1] / "fonts"

# fonts the kit names that may not be installed -> closest font the app ships (logged as a warning)
FONT_FALLBACKS = {
    "Anton": "Anton",
    "Inter Bold": "Inter",
    "Inter": "Inter",
    "Fraunces Black": "DM Serif Display",
    "Fraunces": "DM Serif Display",
    "Plus Jakarta Sans Bold": "Poppins",
    "Plus Jakarta Sans": "Poppins",
    "DejaVu Sans Bold": "Inter",
}


def _installed_families() -> set:
    return {f.stem.lower() for f in FONTS_DIR.glob("*.[ot]tf")} if FONTS_DIR.exists() else set()


def resolve_font(name: str) -> Tuple[str, bool]:
    """(family to use, exact) — exact is False when a fallback replaces a font that is not installed."""
    base = re.sub(r"\s+(Bold|Black|Regular|SemiBold)$", "", name or "").strip()
    fams = _installed_families()
    if base.lower() in fams:
        return base, True
    fb = FONT_FALLBACKS.get(name) or FONT_FALLBACKS.get(base) or "Inter"
    return fb, False


def ass_family(stem: str) -> str:
    """The family name stored inside the font file (what libass matches), e.g. 'Fraunces 72pt' for Fraunces.ttf."""
    f = next((x for x in FONTS_DIR.glob("*.[ot]tf") if x.stem.lower() == stem.lower()), None)
    if not f:
        return stem
    return _legacy_family(f) or stem


def _legacy_family(path: Path) -> Optional[str]:
    """Name ID 1 (Windows platform) of a TrueType/OpenType font: the family name libass matches. Static
    instances of variable fonts often have e.g. 'Fraunces 72pt Black' here and 'Fraunces 72pt' as the
    typographic family, so the typographic name would not be found."""
    import struct
    try:
        b = path.read_bytes()
        num = struct.unpack(">H", b[4:6])[0]
        for i in range(num):
            tag, _, off, _ln = struct.unpack(">4sIII", b[12 + 16 * i: 28 + 16 * i])
            if tag != b"name":
                continue
            _fmt, count, soff = struct.unpack(">HHH", b[off: off + 6])
            for j in range(count):
                pid, _eid, _lid, nid, ln, o = struct.unpack(">HHHHHH", b[off + 6 + 12 * j: off + 18 + 12 * j])
                if nid == 1 and pid == 3:
                    return b[off + soff + o: off + soff + o + ln].decode("utf-16-be").strip() or None
    except Exception:
        return None
    return None


def load_brands() -> Dict[str, Dict[str, Any]]:
    """account_id -> account dict merged with its brand style (+ 'kit' and 'avatar_path')."""
    out: Dict[str, Dict[str, Any]] = {}
    if not BRANDS_DIR.exists():
        return out
    for f in sorted(BRANDS_DIR.glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning(f"Brand file {f.name} unreadable: {e}")
            continue
        presets, accounts = data.get("presets") or {}, data.get("accounts") or {}
        for aid, acc in accounts.items():
            style = presets.get(acc.get("brand"), {})
            avatar = acc.get("avatar")
            avatar_path = (BRANDS_DIR / avatar) if avatar else None
            out[aid] = {**acc, "id": aid, "style": style, "kit": f.stem,
                        "avatar_path": str(avatar_path) if avatar_path and avatar_path.exists() else None,
                        "canvas": data.get("canvas") or {}}
    return out


def get_account(account_id: Optional[str]) -> Optional[Dict[str, Any]]:
    if not account_id:
        return None
    return load_brands().get(str(account_id))


def public_list() -> List[Dict[str, Any]]:
    keep = ("id", "display_name", "brand", "variant", "background", "foreground", "accents", "content_focus", "wordmark",
            "username_verified")
    out = []
    for a in load_brands().values():
        item = {k: a.get(k) for k in keep}
        item["has_avatar"] = bool(a.get("avatar_path"))
        item["highlight"] = highlight_color(a)
        out.append(item)
    return out


# ── colours ────────────────────────────────────────────────────────────────────────────────────────

def _hex(c: str) -> Tuple[int, int, int]:
    c = (c or "#FFFFFF").lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def ass_color(c: str, alpha: int = 0) -> str:
    r, g, b = _hex(c)
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def _luma(c: str) -> float:
    r, g, b = _hex(c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def highlight_color(acc: Dict[str, Any]) -> str:
    """Word highlight in captions. SECUIL: the niche colour (Money/Buzz/Daily: their foreground, Network: first
    accent); SELA: the yellow label."""
    if acc.get("brand") == "sela":
        return "#FFC933"
    bg, fg = acc.get("background", "#171717"), acc.get("foreground", "#FFFFFF")
    if acc.get("variant") == "network" and acc.get("accents"):
        return acc["accents"][0]
    return fg if _luma(bg) < 60 else bg


def _darker(c: str, f: float = 0.72) -> str:
    r, g, b = _hex(c)
    return "#%02X%02X%02X" % (int(r * f), int(g * f), int(b * f))


# ── wordmark watermark ─────────────────────────────────────────────────────────────────────────────

def wordmark_png(acc: Dict[str, Any], out_path: str, max_w: int = 220, max_h: int = 72) -> Optional[str]:
    """The account wordmark as text in its colours (SECUIL: 'SECUIL.' over the channel name, uppercase;
    SELA: 'rame.' + 'by sela.'), within max_w x max_h, with the brand's watermark opacity."""
    from PIL import Image, ImageDraw, ImageFont
    style = acc.get("style") or {}
    head_font, _ = resolve_font(style.get("headline_font", "Anton"))
    font_file = next((f for f in FONTS_DIR.glob("*.[ot]tf") if f.stem.lower() == head_font.lower()), None)
    if not font_file:
        return None
    words = str(acc.get("wordmark") or acc.get("display_name") or "").strip()
    if acc.get("brand") == "sela":
        parts = words.split(" ", 1)
        top, bottom = parts[0], (parts[1] if len(parts) > 1 else "")
    else:
        parts = words.upper().split(" ", 1)
        top, bottom = (parts[0], parts[1]) if len(parts) > 1 else ("", parts[0])
    bg, fg = acc.get("background", "#171717"), acc.get("foreground", "#FFFFFF")
    scale = 3                                    # draw large, scale down: crisp edges
    W, H = max_w * scale, max_h * scale
    pad = 8 * scale
    big = ImageFont.truetype(str(font_file), int(H * (0.62 if acc.get("brand") == "sela" else 0.52)))
    small = ImageFont.truetype(str(font_file), int(H * 0.3))
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if acc.get("brand") == "sela":
        tw = d.textlength(top, font=big)
        bw = d.textlength(bottom, font=small)
        box_w = int(min(W, max(tw, bw) + pad * 2))
        d.rounded_rectangle([0, 0, box_w, H], radius=14 * scale, fill=(*_hex(bg), 255))
        d.text((pad, -int(H * 0.08)), top, font=big, fill=(*_hex(fg), 255))
        d.text((pad + max(0, tw - bw), int(H * 0.62)), bottom, font=small, fill=(*_hex(fg), 255))
    else:
        tw = d.textlength(bottom, font=big)
        sw = d.textlength(top, font=small)
        box_w = int(min(W, max(tw, sw) + pad * 2))
        d.rectangle([0, 0, box_w, H], fill=(*_hex(bg), 255))
        d.text((pad, int(H * 0.04)), top, font=small, fill=(*_hex(fg), 255))
        d.text((pad, int(H * 0.30)), bottom, font=big, fill=(*_hex(fg), 255))
    img = img.crop((0, 0, box_w, H))
    if img.width > W:
        img = img.resize((W, int(H * W / img.width)))
    img = img.resize((max(1, img.width // scale), max(1, img.height // scale)), Image.LANCZOS)
    alpha = float(style.get("watermark_opacity", 0.9))
    a = img.getchannel("A").point(lambda v: int(v * alpha))
    img.putalpha(a)
    img.save(out_path)
    return out_path


def watermark_overlay(acc: Dict[str, Any], out_path: str, duration: float) -> Optional[Dict[str, Any]]:
    """Overlay entry for the renderer: wordmark at the top-left of the working safe area."""
    png = wordmark_png(acc, out_path)
    if not png:
        return None
    safe = (acc.get("canvas") or {}).get("safe_rect") or {"x": 90, "y": 220}
    return {"png": png, "start": 0.0, "end": round(duration + 1.0, 3), "x": str(int(safe.get("x", 90))), "y": str(int(safe.get("y", 220)))}


# ── captions and text cards ────────────────────────────────────────────────────────────────────────

_STYLE_FIELDS = ["Name", "Fontname", "Fontsize", "PrimaryColour", "SecondaryColour", "OutlineColour", "BackColour",
                 "Bold", "Italic", "Underline", "StrikeOut", "ScaleX", "ScaleY", "Spacing", "Angle", "BorderStyle",
                 "Outline", "Shadow", "Alignment", "MarginL", "MarginR", "MarginV", "Encoding"]


def _restyle(line: str, **changes) -> str:
    head, body = line.split(":", 1)
    vals = [v.strip() for v in body.split(",")]
    if len(vals) < len(_STYLE_FIELDS):
        return line
    for k, v in changes.items():
        vals[_STYLE_FIELDS.index(k)] = str(v)
    return f"{head}: " + ",".join(vals)


def apply_brand_to_ass(ass_path: str, acc: Dict[str, Any], subtitle_y: Optional[int] = None) -> List[str]:
    """Restyles an existing .ass in the brand's look. Returns warnings (font fallbacks)."""
    style = acc.get("style") or {}
    warnings: List[str] = []
    head_font, exact_h = resolve_font(style.get("headline_font", "Anton"))
    sub_font, exact_s = resolve_font(style.get("subtitle_font", "Inter Bold"))
    if not exact_h:
        warnings.append(f"headline font {style.get('headline_font')} not installed, using {head_font}")
    if not exact_s:
        warnings.append(f"subtitle font {style.get('subtitle_font')} not installed, using {sub_font}")
    head_font, sub_font = ass_family(head_font), ass_family(sub_font)
    bg, fg = acc.get("background", "#171717"), acc.get("foreground", "#FFFFFF")
    hi = highlight_color(acc)
    sela = acc.get("brand") == "sela"
    try:
        text = Path(ass_path).read_text(encoding="utf-8")
    except Exception:
        return warnings
    lines = text.split("\n")
    sub_size = int(style.get("subtitle_size_px", 64))
    for i, l in enumerate(lines):
        if not l.startswith("Style:"):
            continue
        name = l.split(":", 1)[1].split(",", 1)[0].strip()
        if name == "SubStyle":
            if sela:      # ink on a cream box
                lines[i] = _restyle(l, Fontname=sub_font, Fontsize=sub_size, PrimaryColour=ass_color(style.get("subtitle_fill", "#111111")),
                                    OutlineColour=ass_color(style.get("subtitle_background", "#FFF4E6")),
                                    BackColour=ass_color(style.get("subtitle_background", "#FFF4E6")), Bold=-1, BorderStyle=3, Outline=10, Shadow=0)
            else:         # white with a dark outline
                lines[i] = _restyle(l, Fontname=sub_font, Fontsize=sub_size, PrimaryColour=ass_color(style.get("subtitle_fill", "#FFFFFF")),
                                    OutlineColour=ass_color(style.get("subtitle_stroke", "#111111")), Bold=-1, BorderStyle=1,
                                    Outline=int(style.get("subtitle_stroke_px", 5)), Shadow=0)
        elif name == "HookStyle":
            lines[i] = _restyle(l, Fontname=head_font, PrimaryColour=ass_color(fg), OutlineColour=ass_color(bg), BackColour=ass_color(bg), Bold=0 if not sela else -1)
        elif name == "HeadKicker":
            lines[i] = _restyle(l, Fontname=head_font, PrimaryColour=ass_color(fg), OutlineColour=ass_color(bg), BackColour=ass_color(bg))
        elif name == "HeadHi":
            lines[i] = _restyle(l, Fontname=head_font, PrimaryColour=ass_color(bg), OutlineColour=ass_color(fg), BackColour=ass_color(fg), Italic=0)
        elif name == "HeadCtx":
            lines[i] = _restyle(l, Fontname=sub_font)
        elif name == "HeadBar":
            lines[i] = _restyle(l, PrimaryColour=ass_color(hi), SecondaryColour=ass_color(hi), OutlineColour=ass_color(hi), BackColour=ass_color(hi))
        elif name == "NarrBox":
            lines[i] = _restyle(l, PrimaryColour=ass_color(bg), SecondaryColour=ass_color(bg), OutlineColour=ass_color(bg), BackColour=ass_color(bg))
        elif name == "NarrText":
            lines[i] = _restyle(l, Fontname=head_font if sela else sub_font, PrimaryColour=ass_color(fg), SecondaryColour=ass_color(fg))
        elif name == "NarrBrand":
            lines[i] = _restyle(l, PrimaryColour=ass_color(fg), SecondaryColour=ass_color(fg))
        elif name in ("CtaStyle", "EndQ"):
            lines[i] = _restyle(l, Fontname=sub_font, PrimaryColour=ass_color(fg), OutlineColour=ass_color(bg), BackColour=ass_color(bg), BorderStyle=3)
        elif name == "TitleStyle":
            lines[i] = _restyle(l, Fontname=head_font)
    out = "\n".join(lines)
    # caption highlight colour (any inline colour other than white inside caption lines) and position
    hi_ass = ass_color(hi)
    def fix_dialogue(m: "re.Match") -> str:
        line = m.group(0)
        if ",SubStyle," not in line:
            if ",NarrBox," in line:
                line = line.replace("\\c&H00B4B4B4&", f"\\c{ass_color(_darker(bg))}&")
            return line
        if sela:
            # ink text on a cream box; the highlighted word gets a yellow label (box colour = \\3c in BorderStyle 3)
            ink, cream = ass_color(style.get("subtitle_fill", "#111111")), ass_color(style.get("subtitle_background", "#FFF4E6"))
            line = re.sub(r"\\3c&H[0-9A-Fa-f]{8}&?", "", line)                       # box colour is set below
            line = re.sub(r"\\c&H00FFFFFF&?", "\\\\cNORMAL", line)
            line = re.sub(r"\\c&H00[0-9A-Fa-f]{6}&?", "\\\\cHILITE", line)
            line = line.replace("\\cNORMAL", "\\c" + ink + "&\\3c" + cream + "&").replace("\\cHILITE", "\\c" + ink + "&\\3c" + hi_ass + "&")
        else:
            line = re.sub(r"\\c&H00(?!FFFFFF)[0-9A-Fa-f]{6}", lambda _m: "\\c" + hi_ass, line)
        if subtitle_y:
            line = re.sub(r"\\pos\((\d+),(\d+)\)", lambda p: f"\\pos({p.group(1)},{subtitle_y})", line)
        return line
    out = re.sub(r"^Dialogue:.*$", fix_dialogue, out, flags=re.M)
    out = _move_cards_to_hook_area(out, top=int(style.get("hook_top_y", 340)))
    Path(ass_path).write_text(out, encoding="utf-8")
    return warnings


def _move_cards_to_hook_area(text: str, top: int = 340) -> str:
    """Brand layout: captions sit at y≈1250, so the opening cards (hook, headline, story headline) move up to
    the hook area (top y=340) instead of the lower third. Each card group moves as a whole."""
    groups = [("HookStyle",), ("HeadKicker", "HeadHi", "HeadCtx", "HeadBar"), ("NarrBox", "NarrText", "NarrBrand")]
    pos_re = re.compile(r"\\pos\((-?\d+),(-?\d+)\)")
    lines = text.split("\n")
    for names in groups:
        idx = [i for i, l in enumerate(lines) if l.startswith("Dialogue:") and any(f",{n}," in l for n in names)]
        ys = []
        for i in idx:
            m = pos_re.search(lines[i])
            if m:
                ys.append(int(m.group(2)))
        if not ys:
            continue
        if names == ("HookStyle",):
            delta = (top + 120) - min(ys)       # centred card: its middle goes ~120 px below the top line
        else:
            delta = top - min(ys)
        if delta >= 0:
            continue                            # already high enough
        for i in idx:
            lines[i] = pos_re.sub(lambda m: f"\\pos({m.group(1)},{int(m.group(2)) + delta})", lines[i], count=1)
    return "\n".join(lines)


# ── keep text cards off faces ──────────────────────────────────────────────────────────────────────

def _group_box(lines: List[str], style: str) -> Optional[Tuple[int, int, int]]:
    """(index list is implied) -> (top y, height, count) of a card group written with \\an7 and Name 'h=...'."""
    ys, h = [], 0
    for l in lines:
        if l.startswith("Dialogue:") and f",{style}," in l:
            m = re.search(r"\\pos\((-?\d+),(-?\d+)\)", l)
            if m:
                ys.append(int(m.group(2)))
            n = re.search(rf",{style},h=(\d+),", l)
            if n:
                h = int(n.group(1))
    if not ys or not h:
        return None
    return min(ys), h, len(ys)


def choose_card_top(height: int, bands: List[Tuple[float, float]], prefer_top: int = 340, min_top: int = 300,
                    sub_top: int = 1080, sub_bottom: int = 1260, safe_bottom: int = 1470, gap: int = 18) -> Tuple[int, float]:
    """
    Where a card of `height` px goes so it covers no face band (y0, y1 in 1080x1920 output pixels):
    1. the hook area (prefer_top) when it ends above the highest face;
    2. between the lowest face and the captions;
    3. below the captions (inside the safe area);
    4. above the highest face, scaled down (never below 60 %).
    Returns (top, scale).
    """
    def clear(top: int, h: float) -> bool:
        return all(top + h + gap <= b0 or top >= b1 + gap for b0, b1 in bands)
    if not bands or clear(prefer_top, height):
        return prefer_top, 1.0
    face_top = min(b0 for b0, _ in bands)
    face_bottom = max(b1 for _, b1 in bands)
    if face_top - gap - height >= min_top:
        return max(min_top, int(face_top - gap - height)), 1.0
    if face_bottom + gap + height <= sub_top and clear(int(face_bottom + gap), height):
        return int(face_bottom + gap), 1.0
    if sub_bottom + gap + height <= safe_bottom and clear(sub_bottom + gap, height):
        return sub_bottom + gap, 1.0
    room = face_top - gap - min_top
    if room >= height * 0.6:
        return min_top, max(0.6, room / height)
    below = safe_bottom - (sub_bottom + gap)
    if below >= height * 0.6:
        return sub_bottom + gap, max(0.6, below / height)
    return prefer_top, 1.0


def face_bands_from_shots(shots: List[Dict[str, Any]], static_cy: float, until: float,
                          canvas_h: int = 1920) -> List[Tuple[float, float]]:
    """Vertical bands (output px) taken by heads during [0, until]: one per tile in stacked shots, else the
    face centre (cy of the full-height 9:16 crop) with room for hair above and the chin below."""
    def head(center: float, span: float) -> Tuple[float, float]:
        return (max(0.0, center - span * 0.62), min(float(canvas_h), center + span * 0.48))
    bands: List[Tuple[float, float]] = []
    active = [s for s in shots if float(s.get("start", 0)) < until] if shots else []
    if not active:
        return [head(static_cy * canvas_h, canvas_h * 0.27)]
    for s in active:
        tiles = s.get("tiles") or ([s["split"]["top"], s["split"]["bottom"]] if s.get("split") else None)
        if tiles and len(tiles) > 1:
            th = canvas_h / len(tiles)
            for j in range(len(tiles)):
                bands.append(head(th * (j + 0.5), th * 0.55))
        else:
            bands.append(head(float(s.get("cy", static_cy)) * canvas_h, canvas_h * 0.27))
    return bands


def hook_face_bands(hook_path: str, model_path: str, fit: str = "cover", out_w: int = 1080, out_h: int = 1920,
                    samples: int = 4) -> List[Tuple[float, float]]:
    """Face bands of a hook video as it will appear in the 9:16 frame (cover / portrait 4:5 / contain)."""
    import subprocess as sp
    from backend.video.shot_framing import _face_rows, _iter_small_frames, _probe_size, _yunet
    w, h, dur = _probe_size(hook_path)
    if not w or not h:
        return []
    sw = 640
    sh = int(round(h * sw / w / 2)) * 2
    fps = max(0.5, samples / max(0.5, dur or 3.0))
    det = _yunet(Path(model_path))
    bands: List[Tuple[float, float]] = []
    if fit in ("portrait", "contain"):
        shown_h = out_w * h / (w if fit == "contain" else min(w, h * 4 / 5))
        y0 = (out_h - shown_h) / 2 - out_h * 0.04
    else:
        shown_h, y0 = out_h, 0.0
    for _t, frame in _iter_small_frames(hook_path, sw, sh, fps):
        for r in _face_rows(frame, det):
            if r.get("conf", 1) < 0.6 or r["w"] < 0.03:
                continue
            cy, fh = y0 + r["cy"] * shown_h, r["h"] * shown_h
            bands.append((max(0.0, cy - fh * 0.95), min(float(out_h), cy + fh * 0.75)))
    return bands


def relayout_label(ass_path: str, bands: List[Tuple[float, float]], style: str = "SecHook", font_stem: str = "Anton",
                   x: int = 90, max_w: int = 750, min_top: int = 300, prefer_top: int = 340, sub_top: int = 1080,
                   sub_bottom: int = 1260, safe_bottom: int = 1470, gap: int = 18) -> Optional[Dict[str, Any]]:
    """
    Re-lays out the SECUIL label hook so it covers no face: tries the hook area above the faces, the space
    between faces and captions, then below the captions; in each it fits the text (76-96 px, then down to 60 px
    if nothing else fits, at most 3 lines). The biggest readable result wins, the hook area on ties.
    """
    from backend.video.engagement_text import label_lines
    try:
        text = Path(ass_path).read_text(encoding="utf-8")
    except Exception:
        return None
    lines = text.split("\n")
    idx = [i for i, l in enumerate(lines) if l.startswith("Dialogue:") and f",{style}," in l]
    if not idx:
        return None
    words = " ".join(re.sub(r"\{[^}]*\}", "", lines[i].split(",", 9)[9]) for i in idx).strip()
    head = lines[idx[0]].split(",", 9)
    face_top = min((b0 for b0, _ in bands), default=None)
    face_bottom = max((b1 for _, b1 in bands), default=None)
    slots = []
    if face_top is None:
        slots.append((prefer_top, safe_bottom - prefer_top, "top"))
    else:
        slots.append((min_top, face_top - gap - min_top, "top"))
        if face_bottom is not None and face_bottom + gap < sub_top:
            slots.append((int(face_bottom + gap), sub_top - int(face_bottom + gap), "middle"))
        slots.append((sub_bottom + gap, safe_bottom - sub_bottom - gap, "bottom"))
    best = None
    for sizes in (range(96, 75, -4), range(72, 59, -4)):
        for top, room, name in slots:
            if room < 70:
                continue
            fit = label_lines(words, max_w, font_stem, sizes=sizes, max_h=room)
            if fit and (best is None or fit[0] > best[2][0]):
                best = (top, name, fit)
        if best:
            break
    if not best:
        return None
    top, name, (size, out_lines) = best
    if name == "top" and face_top is None:
        top = prefer_top
    line_h = int(size * 1.22)
    h = line_h * len(out_lines)
    new = [f"{head[0]},{head[1]},{head[2]},{style},h={h},0,0,0,,{{\\an7\\pos({x},{top + n * line_h})\\fad(0,180)}}{l}"
           for n, l in enumerate(out_lines)]
    # the style carries the size
    for i, l in enumerate(lines):
        if l.startswith(f"Style: {style},"):
            lines[i] = _restyle(l, Fontsize=size)
    lines = [l for i, l in enumerate(lines) if i not in idx[1:]]
    at = lines.index(next(l for l in lines if l.startswith("Dialogue:") and f",{style}," in l))
    lines[at:at + 1] = new
    Path(ass_path).write_text("\n".join(lines), encoding="utf-8")
    return {"top": top, "slot": name, "size": size, "lines": out_lines}


def move_card_off_faces(ass_path: str, bands: List[Tuple[float, float]], style: str = "SecHook") -> Optional[Tuple[int, float]]:
    """Moves (and if needed shrinks) a card group so it does not cover faces. Returns (top, scale) or None."""
    try:
        text = Path(ass_path).read_text(encoding="utf-8")
    except Exception:
        return None
    lines = text.split("\n")
    box = _group_box(lines, style)
    if not box:
        return None
    top0, h, _n = box
    top, scale = choose_card_top(h, bands)
    if top == top0 and scale == 1.0:
        return top, scale
    pos_re = re.compile(r"\\pos\((-?\d+),(-?\d+)\)")
    for i, l in enumerate(lines):
        if not (l.startswith("Dialogue:") and f",{style}," in l):
            continue
        def repl(m: "re.Match") -> str:
            y = top + int((int(m.group(2)) - top0) * scale)
            tag = f"\\pos({m.group(1)},{y})"
            if scale != 1.0:
                tag += f"\\fscx{int(scale * 100)}\\fscy{int(scale * 100)}"
            return tag
        lines[i] = pos_re.sub(repl, l, count=1)
    Path(ass_path).write_text("\n".join(lines), encoding="utf-8")
    return top, scale

