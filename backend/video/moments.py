"""
AI "moments" for a clip: what to emphasise, where the punchline lands and what to illustrate.

One LLM call per clip (same engine as the analysis: 9router / OpenAI-compatible / OpenRouter / Gemini /
local CLI) returns phrases quoted from the transcript. Phrases are matched to Whisper word timings, so every
effect lands on the exact word:

* keywords  -> big pop-up word + colour emoji (and a "ding")
* punchline -> fast dramatic zoom with a little shake (and a "boom")
* broll     -> AI image (local ComfyUI) shown for ~1.8 s while the phrase is spoken (and a "whoosh")

Without an engine (or when the call fails) a small heuristic picks numbers as keywords and the AI hook line
as punchline, so the features still do something sensible.
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger("cheat-clip-pro.moments")

MAX_KEYWORDS = 4
MAX_BROLL = 2
KEYWORD_SEC = 1.1
BROLL_SEC = 1.8
PUNCH_SEC = 1.2
MIN_GAP = 2.5          # between two visual effects of the same kind


# ------------------------------------------------------------------ prompt / AI call

def build_prompt(words: Sequence[Dict[str, Any]], title: str = "", lang: str = "id",
                 library_tags: Optional[Sequence[str]] = None) -> str:
    text = " ".join(str(w.get("word", "")).strip() for w in words)
    language = "Indonesian" if lang == "id" else "English"
    library = ""
    if library_tags:
        library = ("B-roll can ONLY use these available files (set \"tag\" to one of them, and only pick broll "
                   f"moments that match one): {', '.join(list(library_tags)[:80])}\n")
    return (
        "You are a short-form video editor. Below is the transcript of ONE vertical clip"
        f"{f' titled {title!r}' if title else ''}.\n"
        "Pick the moments to emphasise. Every phrase MUST be copied word-for-word from the transcript.\n"
        "Return ONLY JSON, no prose:\n"
        "{\n"
        '  "keywords": [{"phrase": "1-3 words: a number, name or shocking word", "label": "short on-screen text (max 3 words)", "emoji": "one emoji"}],\n'
        '  "punchline": {"phrase": "3-12 words: the clip\'s peak - the funniest line (the joke right before people laugh), the most shocking reveal, or the most valuable insight / key lesson"},\n'
        '  "broll": [{"phrase": "1-4 words naming something concrete that can be pictured", "prompt": "English image prompt, concrete objects/scene, no text, no people\'s faces", "tag": "library file tag when a list is given"}]\n'
        "}\n"
        f"Rules: 2-{MAX_KEYWORDS} keywords, exactly 1 punchline, 0-{MAX_BROLL} broll (only concrete things: objects, places, "
        f"money, food, animals...). Labels in {language}. Spread them across the clip.\n"
        f"{library}\n"
        f"TRANSCRIPT:\n{text}"
    )


def _extract_json(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


async def ask_engine(engine: Dict[str, Any], prompt: str, timeout: float = 90.0) -> Optional[str]:
    """Raw completion text from the analysis engine described by ``engine`` (analyze request fields)."""
    import httpx

    provider = str(engine.get("api_provider") or "").lower().strip()
    try:
        if provider == "cli":
            from backend.services.llm_providers_service import run_cli_prompt
            return await run_cli_prompt(str(engine.get("cli_tool") or "claude"), str(engine.get("cli_model") or ""),
                                         prompt, timeout=max(timeout, 180.0))
        if provider in ("ninerouter", "openai_compatible", "openrouter"):
            from backend.services.openai_compatible_service import normalize_chat_completions_url
            if provider == "ninerouter":
                from backend.services.llm_providers_service import NINEROUTER_DEFAULT_BASE_URL, detect_ninerouter_key
                base = str(engine.get("custom_base_url") or NINEROUTER_DEFAULT_BASE_URL)
                key = str(engine.get("custom_api_key") or "") or detect_ninerouter_key(base)
                model = str(engine.get("custom_model") or "")
            elif provider == "openrouter":
                base = "https://openrouter.ai/api/v1"
                key = str(engine.get("openrouter_key") or engine.get("api_key") or "")
                model = str(engine.get("openrouter_model") or "")
            else:
                base = str(engine.get("custom_base_url") or "")
                key = str(engine.get("custom_api_key") or "")
                model = str(engine.get("custom_model") or "")
            if not base or not model:
                return None
            headers = {"Content-Type": "application/json"}
            if key:
                headers["Authorization"] = f"Bearer {key}"
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(normalize_chat_completions_url(base), headers=headers, json={
                    "model": model, "temperature": 0.4, "stream": False,
                    "messages": [{"role": "user", "content": prompt}],
                })
            if r.status_code != 200:
                logger.warning(f"Moments AI call failed ({r.status_code})")
                return None
            data = r.json()
            return ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        if provider == "gemini":
            key = str(engine.get("api_key") or "")
            model = str(engine.get("model") or "gemini-2.5-flash")
            if not key:
                return None
            from google import genai
            import asyncio
            client = genai.Client(api_key=key)
            resp = await asyncio.to_thread(client.models.generate_content, model=model, contents=prompt)
            return getattr(resp, "text", "") or ""
    except Exception as e:
        logger.warning(f"Moments AI call failed: {e}")
    return None


# ------------------------------------------------------------------ phrase matching (pure)

def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).lower()
    return re.sub(r"[^0-9a-z]+", "", s)


def match_phrase(words: Sequence[Dict[str, Any]], phrase: str, used: Optional[set] = None) -> Optional[Tuple[int, int]]:
    """(first, last) word indexes of the best window matching ``phrase``; tolerant to punctuation/case."""
    target = [t for t in (_norm(x) for x in str(phrase or "").split()) if t]
    if not target or not words:
        return None
    toks = [_norm(w.get("word", "")) for w in words]
    n = len(target)
    best, best_score = None, 0.0
    for i in range(len(toks)):
        if used and i in used:
            continue
        hits = 0
        for k in range(n):
            j = i + k
            if j < len(toks) and toks[j] and (toks[j] == target[k] or (len(target[k]) > 3 and target[k] in toks[j])):
                hits += 1
        score = hits / n
        if score > best_score:
            best, best_score = (i, min(len(toks) - 1, i + n - 1)), score
    return best if best is not None and best_score >= 0.6 else None


def heuristic_moments(words: Sequence[Dict[str, Any]], hook_phrase: str = "") -> Dict[str, Any]:
    """Fallback without AI: numbers become keywords, the hook line is the punchline."""
    kws = []
    for w in words:
        txt = str(w.get("word", "")).strip()
        if re.search(r"\d", txt) and len(kws) < MAX_KEYWORDS:
            kws.append({"phrase": txt, "label": txt, "emoji": "🔥"})
    return {"keywords": kws, "punchline": {"phrase": hook_phrase} if hook_phrase else {}, "broll": []}


def plan_moments(words: Sequence[Dict[str, Any]], data: Dict[str, Any], duration: float,
                 avoid_until: float = 0.0) -> Dict[str, Any]:
    """
    Turns AI phrases into timed events on the output timeline (priority: punchline, B-roll, keywords - an
    image beats a word when the AI picked the same phrase for both). Effects never start before ``avoid_until``
    (the hook card), never overlap each other and keep MIN_GAP between effects of the same kind.
    """
    used: set = set()
    events: List[Tuple[float, float]] = []

    def free(a: float, b: float) -> bool:
        return a >= avoid_until and b <= duration - 0.2 and all(b <= x - 0.15 or a >= y + 0.15 for x, y in events)

    keywords, broll, punch = [], [], []
    p = (data or {}).get("punchline") or {}
    m = match_phrase(words, p.get("phrase", ""), used) if isinstance(p, dict) else None
    if m:
        a = float(words[m[0]]["start"])
        b = min(duration - 0.2, max(a + 0.6, float(words[m[1]]["end"]) + 0.25, a + PUNCH_SEC))
        if a >= avoid_until:
            punch.append((round(a, 3), round(b, 3)))
            used.update(range(m[0], m[1] + 1))
    for item in ((data or {}).get("broll") or [])[:MAX_BROLL * 2]:
        if not isinstance(item, dict) or len(broll) >= MAX_BROLL or not (str(item.get("prompt") or "").strip() or str(item.get("tag") or "").strip()):
            continue
        m = match_phrase(words, item.get("phrase", ""), used)
        if not m:
            continue
        a = float(words[m[0]]["start"])
        b = a + BROLL_SEC
        if not free(a, b) or any(abs(a - x["start"]) < MIN_GAP * 2 for x in broll):
            continue
        broll.append({"start": round(a, 3), "end": round(b, 3), "prompt": str(item.get("prompt") or item.get("tag") or "").strip()[:300],
                      "tag": str(item.get("tag") or "").strip()[:60], "phrase": str(item.get("phrase") or "")[:60]})
        events.append((a, b))
        used.update(range(m[0], m[1] + 1))
    for item in ((data or {}).get("keywords") or [])[:MAX_KEYWORDS * 2]:
        if not isinstance(item, dict) or len(keywords) >= MAX_KEYWORDS:
            continue
        m = match_phrase(words, item.get("phrase", ""), used)
        if not m:
            continue
        a = float(words[m[0]]["start"])
        b = a + KEYWORD_SEC
        if not free(a, b) or any(abs(a - k["start"]) < MIN_GAP for k in keywords):
            continue
        label = str(item.get("label") or item.get("phrase") or "").strip()[:28]
        keywords.append({"start": round(a, 3), "end": round(b, 3), "text": label, "emoji": str(item.get("emoji") or "").strip()[:8]})
        events.append((a, b))
        used.update(range(m[0], m[1] + 1))
    return {"keywords": keywords, "punch": punch, "broll": broll}


def sfx_events(plan: Dict[str, Any], shot_switches: Sequence[float] = ()) -> List[Tuple[float, str]]:
    """(time, kind) sound cues: ding on keywords, boom on the punchline, whoosh on B-roll and speaker switches."""
    ev = [(k["start"], "ding") for k in plan.get("keywords", [])]
    ev += [(a, "boom") for a, _ in plan.get("punch", [])]
    ev += [(max(0.0, b["start"] - 0.12), "whoosh") for b in plan.get("broll", [])]
    last = -99.0
    for t in sorted(shot_switches):
        if t - last >= 4.0 and all(abs(t - x) > 1.0 for x, _ in ev):
            ev.append((max(0.0, t - 0.15), "whoosh"))
            last = t
    return sorted(ev)
