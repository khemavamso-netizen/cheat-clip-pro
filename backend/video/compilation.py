"""
Cross-video compilations: group related clips from several analysed videos into themed compilations.

One LLM call (same engines as the analysis) gets a compact list of clips ("V1C3: title - summary") and
returns themes with an ordered list of clip ids. Without an engine, a keyword-overlap heuristic groups clips
that share topic words. Pure helpers except :func:`suggest_groups`.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

STOP = set("""yang dan di ini itu ke dari untuk dengan ada tidak nggak gak aja kalau kalo bisa jadi soal karena tapi sama
kita mereka dia saya aku kamu the and is this that of to you a an in on for with are was it be as at by or not
how why what when who video clip part bang""".split())


def clip_id(v: int, c: int) -> str:
    return f"V{v + 1}C{c + 1}"


def build_prompt(videos: Sequence[Dict[str, Any]], lang: str = "id") -> str:
    lines = []
    for vi, v in enumerate(videos):
        lines.append(f"# Video V{vi + 1}: {str(v.get('title') or '')[:90]}")
        for ci, c in enumerate(v.get("clips") or []):
            summary = str(c.get("summary") or "")[:140]
            quote = " / ".join(str(q)[:80] for q in (c.get("quotes") or [])[:1])
            lines.append(f"{clip_id(vi, ci)}: {str(c.get('title') or '')[:90]} - {summary} {quote}".strip())
    language = "Indonesian" if lang == "id" else "English"
    return (
        "You edit short-form compilations. Below are clips from several videos. Group clips that talk about the "
        "same topic or are related moments, so each group makes one compilation video.\n"
        "Rules: 1-5 groups; each group has 2-5 clips and uses clips from AT LEAST 2 different videos; order the "
        "clips so the compilation tells a story; a clip can be in only one group.\n"
        f"Return ONLY JSON: {{\"groups\": [{{\"title\": \"catchy compilation title in {language} (max 60 chars)\", "
        "\"theme\": \"one sentence why these belong together\", \"items\": [\"V1C2\", \"V2C1\"]}]}\n\n"
        + "\n".join(lines)
    )


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]{4,}", str(text).lower()) if w not in STOP}


def heuristic_groups(videos: Sequence[Dict[str, Any]], max_groups: int = 4) -> List[Dict[str, Any]]:
    """Groups clips sharing >= 2 topic words (across >= 2 videos); greedy, strongest pairs first."""
    items = []
    for vi, v in enumerate(videos):
        for ci, c in enumerate(v.get("clips") or []):
            items.append((clip_id(vi, ci), vi, _words(f"{c.get('title', '')} {c.get('summary', '')} {' '.join(c.get('quotes') or [])}"),
                          str(c.get("title") or "")))
    pairs = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if items[i][1] == items[j][1]:
                continue
            common = items[i][2] & items[j][2]
            if len(common) >= 2:
                pairs.append((len(common), i, j, common))
    pairs.sort(key=lambda p: -p[0])
    used, groups = set(), []
    for _, i, j, common in pairs:
        if i in used or j in used or len(groups) >= max_groups:
            continue
        members = [i, j]
        for k in range(len(items)):
            if k not in used and k not in members and len(members) < 5 and len(items[k][2] & common) >= 2:
                members.append(k)
        used.update(members)
        topic = " ".join(sorted(common, key=len, reverse=True)[:3]).title()
        groups.append({"title": f"Kompilasi: {topic}", "theme": f"Sama-sama membahas {topic.lower()}.",
                       "items": [items[m][0] for m in members]})
    return groups


def validate_groups(groups: Any, videos: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Keeps groups whose ids exist, with >= 2 clips from >= 2 videos; drops duplicate uses of a clip."""
    valid = {clip_id(vi, ci): (vi, ci) for vi, v in enumerate(videos) for ci, _ in enumerate(v.get("clips") or [])}
    out, used = [], set()
    for g in groups if isinstance(groups, list) else []:
        if not isinstance(g, dict):
            continue
        ids = [str(x).strip().upper() for x in (g.get("items") or []) if str(x).strip().upper() in valid]
        ids = [x for i, x in enumerate(ids) if x not in ids[:i] and x not in used][:5]
        if len(ids) < 2 or len({valid[x][0] for x in ids}) < 2:
            continue
        used.update(ids)
        out.append({"title": str(g.get("title") or "Kompilasi")[:80], "theme": str(g.get("theme") or "")[:200],
                    "items": [{"id": x, "video": valid[x][0], "clip": valid[x][1]} for x in ids]})
    return out[:5]


async def suggest_groups(videos: Sequence[Dict[str, Any]], engine: Optional[Dict[str, Any]], lang: str = "id") -> Dict[str, Any]:
    from backend.video.moments import _extract_json, ask_engine
    data, source = None, "heuristic"
    if engine:
        raw = await ask_engine(engine, build_prompt(videos, lang), timeout=120.0)
        parsed = _extract_json(raw or "")
        if parsed:
            groups = validate_groups(parsed.get("groups"), videos)
            if groups:
                data, source = groups, "ai"
    if data is None:
        data = validate_groups(heuristic_groups(videos), videos)
    return {"groups": data, "source": source}
