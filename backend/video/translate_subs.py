"""
Dual-language captions: the clip's sentences are translated by the analysis AI engine (one call per clip)
and shown in a smaller line under the main word-by-word captions, with the same timing.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

LANG_NAMES = {"en": "English", "id": "Indonesian", "ms": "Malay", "es": "Spanish", "ar": "Arabic", "ja": "Japanese"}
MAX_LINE_WORDS = 8
PAUSE = 0.6


def sentence_lines(words: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Groups timed words into short lines: break on sentence punctuation, pauses or MAX_LINE_WORDS. Pure."""
    lines: List[Dict[str, Any]] = []
    cur: List[Dict[str, Any]] = []
    for i, w in enumerate(words):
        cur.append(w)
        txt = str(w.get("word", ""))
        nxt = words[i + 1] if i + 1 < len(words) else None
        gap = (float(nxt["start"]) - float(w["end"])) if nxt else 99
        if re.search(r"[.!?…]$", txt) or gap >= PAUSE or len(cur) >= MAX_LINE_WORDS or nxt is None:
            lines.append({"start": float(cur[0]["start"]), "end": float(cur[-1]["end"]),
                          "text": " ".join(str(x.get("word", "")).strip() for x in cur).strip()})
            cur = []
    return [l for l in lines if l["text"]]


def build_prompt(lines: Sequence[Dict[str, Any]], target: str) -> str:
    lang = LANG_NAMES.get(target, target)
    numbered = "\n".join(f"{i + 1}. {l['text']}" for i, l in enumerate(lines))
    return (f"Translate each numbered subtitle line into natural, short, spoken {lang} (casual tone, keep names). "
            f"Return ONLY JSON: {{\"lines\": [\"...\", ...]}} with exactly {len(lines)} items in the same order.\n\n{numbered}")


def parse_translation(raw: str, n: int) -> Optional[List[str]]:
    from backend.video.moments import _extract_json
    data = _extract_json(raw or "")
    items = data.get("lines") if isinstance(data, dict) else None
    if not isinstance(items, list) or len(items) != n:
        return None
    return [re.sub(r"[{}\\]", "", str(x)).strip()[:120] for x in items]


def append_translation_to_ass(ass_path: str, lines: Sequence[Dict[str, Any]], translations: Sequence[str],
                              font_name: str = "Montserrat") -> int:
    """Adds the translated lines (layer 1) right under / above the main caption position. Returns count."""
    with open(ass_path, "r", encoding="utf-8") as f:
        content = f.read()
    m = re.search(r"SubStyle,,0,0,0,,\{\\q2\\an(\d)\\pos\(540,(\d+)\)", content)
    an, y = (int(m.group(1)), int(m.group(2))) if m else (2, 1500)
    # main caption anchored at its bottom (an2) or centre (an5): put the translation just below it,
    # or above it when the caption already sits near the bottom edge
    if an == 2:
        pos = ("\\an8", y + 14) if y < 1760 else ("\\an2", y - 112)
    else:
        pos = ("\\an8", y + 64)
    style = ("Style: TransStyle," + font_name + ",46,&H00FFFFFF,&H000000FF,&H00000000,&H96000000,"
             "0,0,0,0,100,100,0,0,3,8,0,2,80,80,0,1\n")
    if "Style: TransStyle" not in content and "\n[Events]" in content:
        content = content.replace("\n[Events]", "\n" + style + "\n[Events]", 1)

    def ts(t: float) -> str:
        h, rem = divmod(max(0.0, t), 3600)
        mm, ss = divmod(rem, 60)
        return f"{int(h)}:{int(mm):02d}:{ss:05.2f}"

    out = []
    for l, tr in zip(lines, translations):
        if tr:
            out.append(f"Dialogue: 1,{ts(l['start'] - 0.12)},{ts(l['end'] + 0.35)},TransStyle,,0,0,0,,"
                       f"{{{pos[0]}\\pos(540,{pos[1]})\\fad(80,80)}}{tr}\n")
    if not content.endswith("\n"):
        content += "\n"
    with open(ass_path, "w", encoding="utf-8") as f:
        f.write(content + "".join(out))
    return len(out)
