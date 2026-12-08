#!/usr/bin/env python3
"""Score the clip choices of saved analysis results, to compare engines, models or prompts.

Usage:
    venv/bin/python scripts/eval_clips.py result_a.json [result_b.json ...] [--min 20 --max 60] [--json]

Each file is an /api/analyze result (the final SSE `result` object, or an
object holding it under "result"). Every clip is checked against its own
transcript with the same rules the analyzer uses:

- opening: no dangling connector ("tapi", "because"), no channel intro,
- ending: finishes a sentence, not on a connector or an unanswered question,
- length within [min, max] seconds,
- no overlap with another clip,
- AI quality flags (not_standalone, story_incomplete).

The report gives a 0-100 boundary score per clip and per file, plus counts per problem.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.services.clip_boundaries import (  # noqa: E402
    ends_sentence,
    has_hanging_end,
    has_weak_start,
    is_intro_greeting,
    is_question_end,
)

PENALTIES = {
    "weak_start": 25,
    "intro_opening": 20,
    "unfinished_end": 20,
    "question_end": 10,
    "too_short": 15,
    "too_long": 10,
    "overlap": 20,
    "not_standalone": 10,
    "story_incomplete": 10,
}


def _load(path: str) -> Dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data.get("result", data) if isinstance(data, dict) else {}


def _lines_in(transcript: List[Dict[str, Any]], start: float, end: float) -> List[Dict[str, Any]]:
    return [
        line for line in transcript
        if float(line.get("end", 0.0)) > start + 0.05 and float(line.get("start", 0.0)) < end - 0.05
        and str(line.get("text", "")).strip()
    ]


def evaluate_clip(clip: Dict[str, Any], transcript: List[Dict[str, Any]], others: List[Dict[str, Any]],
                  min_dur: Optional[float], max_dur: Optional[float]) -> Dict[str, Any]:
    start = float(clip.get("start_time") or 0.0)
    end = float(clip.get("end_time") or 0.0)
    problems: List[str] = []
    lines = _lines_in(transcript, start, end)
    if lines:
        first, last = str(lines[0]["text"]), str(lines[-1]["text"])
        if has_weak_start(first):
            problems.append("weak_start")
        if is_intro_greeting(first, start):
            problems.append("intro_opening")
        if has_hanging_end(last) or (not ends_sentence(last) and not is_question_end(last)):
            problems.append("unfinished_end")
        elif is_question_end(last):
            problems.append("question_end")
    dur = end - start
    if min_dur is not None and dur < min_dur - 0.5:
        problems.append("too_short")
    if max_dur is not None and dur > max_dur + 0.5:
        problems.append("too_long")
    if any(max(start, float(o.get("start_time") or 0)) < min(end, float(o.get("end_time") or 0)) - 0.5 for o in others):
        problems.append("overlap")
    for flag in clip.get("quality_flags") or []:
        if flag in ("not_standalone", "story_incomplete"):
            problems.append(flag)
    score = max(0, 100 - sum(PENALTIES.get(p, 0) for p in problems))
    return {
        "title": clip.get("title"),
        "start_time": start,
        "end_time": end,
        "duration": round(dur, 1),
        "virality_score": clip.get("virality_score"),
        "boundary_score": score,
        "problems": problems,
    }


def evaluate_result(result: Dict[str, Any], min_dur: Optional[float] = None, max_dur: Optional[float] = None) -> Dict[str, Any]:
    clips = list(result.get("clips") or [])
    transcript = list(result.get("transcript") or [])
    rows = [
        evaluate_clip(c, transcript, clips[:i] + clips[i + 1:], min_dur, max_dur)
        for i, c in enumerate(clips)
    ]
    counts: Dict[str, int] = {}
    for row in rows:
        for p in row["problems"]:
            counts[p] = counts.get(p, 0) + 1
    avg = round(sum(r["boundary_score"] for r in rows) / len(rows), 1) if rows else 0.0
    return {
        "video_id": result.get("video_id"),
        "model": result.get("model"),
        "clips": rows,
        "clip_count": len(rows),
        "boundary_score": avg,
        "problems": counts,
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--min", type=float, default=None, help="minimum clip length in seconds")
    ap.add_argument("--max", type=float, default=None, help="maximum clip length in seconds")
    ap.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = ap.parse_args(argv)

    reports = []
    for f in args.files:
        rep = evaluate_result(_load(f), args.min, args.max)
        rep["file"] = f
        reports.append(rep)
    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=1))
        return 0
    for rep in reports:
        print(f"\n{rep['file']}  model={rep['model']}  clips={rep['clip_count']}  boundary_score={rep['boundary_score']}")
        for row in rep["clips"]:
            probs = ", ".join(row["problems"]) or "ok"
            print(f"  {row['boundary_score']:>3}  {row['start_time']:>7.1f}-{row['end_time']:<7.1f} ({row['duration']:>5}s)  {probs}  | {row['title']}")
        if rep["problems"]:
            print("  problems: " + ", ".join(f"{k}={v}" for k, v in sorted(rep["problems"].items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
