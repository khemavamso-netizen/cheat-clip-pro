#!/usr/bin/env python3
"""MCP server for Cheat Clip Pro (stdio, no extra dependencies).

Lets an AI agent such as Claude Code turn a video link into clips with the
running app. The server only calls the app's HTTP API, so the agent gets
exactly what the web UI gets.

    agent --stdio--> scripts/mcp_server.py --HTTP--> backend (default http://127.0.0.1:27889)

Register it with Claude Code (absolute paths):

    claude mcp add cheatclip -e CHEATCLIP_API=http://127.0.0.1:27889 -- \
        /path/to/cheat-clip-pro/venv/bin/python /path/to/cheat-clip-pro/scripts/mcp_server.py

Tools: app_status, analyze_video, render_clips, render_status.
Only the standard library is used; any Python 3.9+ can run it.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Iterator, List, Optional

API = os.environ.get("CHEATCLIP_API", "http://127.0.0.1:27889").rstrip("/")
PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "cheat-clip-pro", "version": "1.0.0"}

# Full analysis results by video_id, so render_clips can send clips and transcript.
_ANALYSES: Dict[str, Dict[str, Any]] = {}


def _log(msg: str) -> None:
    print(f"[cheatclip-mcp] {msg}", file=sys.stderr, flush=True)


def _request(method: str, path: str, body: Optional[dict] = None, timeout: float = 30.0):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    return urllib.request.urlopen(req, timeout=timeout)


def _sse_events(resp) -> Iterator[Dict[str, Any]]:
    for raw in resp:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line.startswith("data:"):
            continue
        try:
            yield json.loads(line[5:].strip())
        except ValueError:
            continue


def _clip_summary(index: int, clip: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "index": index,
        "title": clip.get("title"),
        "start_time": clip.get("start_time"),
        "end_time": clip.get("end_time"),
        "virality_score": clip.get("virality_score"),
        "quality_flags": clip.get("quality_flags") or [],
    }


# ── tools ──────────────────────────────────────────────────────────────────────

def tool_app_status(_: Dict[str, Any]) -> Dict[str, Any]:
    with _request("GET", "/api/health", timeout=10) as r:
        return {"api": API, "health": json.loads(r.read().decode("utf-8") or "{}")}


def tool_analyze_video(args: Dict[str, Any]) -> Dict[str, Any]:
    url = str(args.get("url") or "").strip()
    if not url:
        raise ValueError("url is required")
    provider = str(args.get("provider") or "local")
    body: Dict[str, Any] = {
        "url": url,
        "api_provider": provider,
        "duration": str(args.get("duration") or "60s"),
        "target_clip_count": args.get("clip_count") or "auto",
        "custom_prompt": args.get("focus") or "",
        "transcript_language": args.get("language") or "id",
    }
    model = str(args.get("model") or "").strip()
    if model:
        if provider == "cli":
            body["cli_tool"], _, cli_model = model.partition(":")
            body["cli_model"] = cli_model or None
        else:
            body["custom_model"] = model
    result = None
    with _request("POST", "/api/analyze", body, timeout=900) as r:
        for evt in _sse_events(r):
            if evt.get("error"):
                raise RuntimeError(str(evt["error"]))
            if evt.get("done") or "result" in evt:
                result = evt.get("result") or evt
    if not result:
        raise RuntimeError("Analysis ended without a result.")
    _ANALYSES[str(result.get("video_id"))] = result
    return {
        "video_id": result.get("video_id"),
        "title": result.get("title"),
        "summary": result.get("summary"),
        "model": result.get("model"),
        "clips": [_clip_summary(i, c) for i, c in enumerate(result.get("clips") or [])],
    }


def tool_render_clips(args: Dict[str, Any]) -> Dict[str, Any]:
    video_id = str(args.get("video_id") or "")
    analysis = _ANALYSES.get(video_id)
    if not analysis:
        raise ValueError("Unknown video_id: run analyze_video first in this session.")
    clips = analysis.get("clips") or []
    indices = args.get("clip_indices") or list(range(min(3, len(clips))))
    picked = [clips[i] for i in indices if isinstance(i, int) and 0 <= i < len(clips)]
    if not picked:
        raise ValueError("No valid clip_indices.")
    settings = {
        "aspect_ratio": args.get("aspect_ratio") or "9:16",
        "subtitle_source": args.get("subtitle_source") or "whisper",
        "subtitles_enabled": args.get("subtitles", True),
    }
    body = {
        "video_url": analysis.get("video_url") or f"https://www.youtube.com/watch?v={video_id}",
        "video_id": video_id,
        "source_title": analysis.get("title"),
        "clips": picked,
        "transcript": analysis.get("transcript"),
        "settings": settings,
    }
    with _request("POST", "/api/render-batch", body, timeout=60) as r:
        data = json.loads(r.read().decode("utf-8") or "{}")
    return {"batch_id": data.get("batch_id"), "total_clips": data.get("total_clips"),
            "next": "Call render_status with this batch_id until overall_status is completed."}


def tool_render_status(args: Dict[str, Any]) -> Dict[str, Any]:
    batch_id = str(args.get("batch_id") or "")
    if not batch_id:
        raise ValueError("batch_id is required")
    with _request("GET", f"/api/render-progress/{urllib.request.quote(batch_id)}", timeout=30) as r:
        state = next(_sse_events(r), None) or {}
    clips = []
    for c in state.get("clips") or []:
        url = c.get("download_url")
        clips.append({
            "title": c.get("title"),
            "status": c.get("status"),
            "progress_percent": c.get("progress_percent"),
            "error": c.get("error_message"),
            "download_url": (API + url) if url else None,
            "file": c.get("output_path"),
        })
    return {"batch_id": batch_id, "overall_status": state.get("overall_status"), "clips": clips}


TOOLS: Dict[str, Dict[str, Any]] = {
    "app_status": {
        "fn": tool_app_status,
        "description": "Check that the Cheat Clip Pro backend is running.",
        "schema": {"type": "object", "properties": {}},
    },
    "analyze_video": {
        "fn": tool_analyze_video,
        "description": (
            "Find clip candidates in a video (YouTube, TikTok, Instagram, Twitch, Google Drive). "
            "provider 'local' needs no AI; 'ninerouter' needs model (e.g. cc/claude-sonnet-5-5); "
            "'cli' takes model as tool:model (e.g. claude:sonnet). Takes 1-3 minutes."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Video link"},
                "provider": {"type": "string", "enum": ["local", "ninerouter", "cli"], "default": "local"},
                "model": {"type": "string"},
                "clip_count": {"type": "integer", "minimum": 1, "maximum": 30},
                "duration": {"type": "string", "enum": ["15s", "30s", "60s", "90s", "auto"], "default": "60s"},
                "focus": {"type": "string", "description": "Topic or moments to prefer"},
                "language": {"type": "string", "enum": ["id", "en"], "default": "id"},
            },
            "required": ["url"],
        },
    },
    "render_clips": {
        "fn": tool_render_clips,
        "description": "Render clips from the last analyze_video result into finished MP4 files.",
        "schema": {
            "type": "object",
            "properties": {
                "video_id": {"type": "string"},
                "clip_indices": {"type": "array", "items": {"type": "integer"}, "description": "Default: first 3"},
                "aspect_ratio": {"type": "string", "enum": ["9:16", "1:1", "4:5", "16:9"], "default": "9:16"},
                "subtitle_source": {"type": "string", "enum": ["whisper", "captions"], "default": "whisper"},
                "subtitles": {"type": "boolean", "default": True},
            },
            "required": ["video_id"],
        },
    },
    "render_status": {
        "fn": tool_render_status,
        "description": "Progress and download links of a render batch.",
        "schema": {"type": "object", "properties": {"batch_id": {"type": "string"}}, "required": ["batch_id"]},
    },
}


# ── JSON-RPC over stdio ───────────────────────────────────────────────────────

def handle(msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Response for one JSON-RPC message, or None for notifications."""
    method = msg.get("method")
    msg_id = msg.get("id")
    if msg_id is None:
        return None  # notification (e.g. notifications/initialized)

    def ok(result: Any) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    if method == "initialize":
        requested = (msg.get("params") or {}).get("protocolVersion")
        return ok({
            "protocolVersion": requested or PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        })
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [
            {"name": name, "description": t["description"], "inputSchema": t["schema"]}
            for name, t in TOOLS.items()
        ]})
    if method == "tools/call":
        params = msg.get("params") or {}
        tool = TOOLS.get(str(params.get("name")))
        if not tool:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": f"Unknown tool {params.get('name')}"}}
        fn: Callable[[Dict[str, Any]], Dict[str, Any]] = tool["fn"]
        try:
            out = fn(params.get("arguments") or {})
            return ok({"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=1)}]})
        except urllib.error.URLError as e:
            text = f"Cannot reach Cheat Clip Pro at {API} ({e}). Start the app first."
        except Exception as e:  # tool errors are reported to the agent, not as protocol errors
            text = str(e)
        return ok({"content": [{"type": "text", "text": text}], "isError": True})
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> None:
    _log(f"ready, backend {API}")
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            sys.stdout.flush()
            continue
        reply = handle(msg) if isinstance(msg, dict) else None
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
