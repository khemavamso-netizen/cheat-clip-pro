"""Extra LLM backends for clip analysis.

* 9router  - local OpenAI-compatible gateway (default http://localhost:20128/v1)
             that fronts OAuth-connected accounts: Antigravity (``ag/``),
             Codex (``cx/``), Claude Code (``cc/``) and others. The actual
             analysis request goes through ``openai_compatible_service``.
* CLI      - run an installed, already-logged-in agent CLI in headless mode
             (``claude -p``, ``codex exec``, ``gemini -p``). Each CLI uses its
             own official login, so no credentials pass through this app.

CLI calls run with tools disabled / read-only, in an empty temp directory,
with the prompt passed on stdin.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from backend.config import logger
from backend.schemas.analyze import VideoAnalysis
from backend.security import mask_sensitive_text
from backend.services.openai_compatible_service import (
    SYSTEM_INSTRUCTION,
    _extract_json_object,
    _extract_model_ids,
)

# ── 9router ─────────────────────────────────────────────────────────────────

NINEROUTER_DEFAULT_BASE_URL = (
    os.environ.get("NINEROUTER_BASE_URL") or "http://localhost:20128/v1"
).strip()
NINEROUTER_DB_PATH = Path(
    os.environ.get("NINEROUTER_DB_PATH") or (Path.home() / ".9router" / "db" / "data.sqlite")
)

# Model-ID prefix -> human label. Unknown prefixes are shown as-is.
NINEROUTER_PREFIX_LABELS: Dict[str, str] = {
    "ag": "Antigravity (OAuth)",
    "cx": "Codex / ChatGPT (OAuth)",
    "cc": "Claude Code (OAuth)",
    "gc": "Gemini CLI (OAuth)",
    "oc": "OpenCode (free)",
    "mmf": "MiMo",
}
# 9router provider names as stored in its DB -> prefix above.
_NINEROUTER_PROVIDER_PREFIX = {
    "antigravity": "ag",
    "codex": "cx",
    "claude": "cc",
    "gemini-cli": "gc",
}


def _is_loopback_url(base_url: str) -> bool:
    host = (urlparse(base_url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def detect_ninerouter_key(base_url: str = NINEROUTER_DEFAULT_BASE_URL) -> str:
    """Returns the local 9router API key, if one can be found.

    Order: ``NINEROUTER_API_KEY`` env var, then the first active key in the
    local 9router database. The DB is only consulted for a loopback base URL
    so the key is never sent to another machine.
    """
    env_key = (os.environ.get("NINEROUTER_API_KEY") or "").strip()
    if env_key:
        return env_key
    if not _is_loopback_url(base_url) or not NINEROUTER_DB_PATH.is_file():
        return ""
    try:
        uri = f"file:{NINEROUTER_DB_PATH}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=2) as conn:
            row = conn.execute(
                "SELECT key FROM apiKeys WHERE isActive = 1 ORDER BY createdAt LIMIT 1"
            ).fetchone()
        return (row[0] or "").strip() if row else ""
    except Exception as exc:  # pragma: no cover - depends on local install
        logger.warning(f"Could not read 9router API key: {exc}")
        return ""


def _ninerouter_connections() -> List[Dict[str, Any]]:
    """Lists OAuth connections configured in local 9router (no secrets/emails)."""
    if not NINEROUTER_DB_PATH.is_file():
        return []
    try:
        uri = f"file:{NINEROUTER_DB_PATH}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=2) as conn:
            rows = conn.execute(
                "SELECT provider, authType, isActive FROM providerConnections"
            ).fetchall()
    except Exception:
        return []

    summary: Dict[str, Dict[str, Any]] = {}
    for provider, auth_type, is_active in rows:
        entry = summary.setdefault(
            provider,
            {
                "provider": provider,
                "prefix": _NINEROUTER_PROVIDER_PREFIX.get(provider, ""),
                "auth_type": auth_type,
                "accounts": 0,
                "active": 0,
            },
        )
        entry["accounts"] += 1
        entry["active"] += 1 if is_active else 0
    return list(summary.values())


def group_ninerouter_models(model_ids: List[str]) -> List[Dict[str, Any]]:
    groups: Dict[str, List[str]] = {}
    for mid in model_ids:
        prefix = mid.split("/", 1)[0] if "/" in mid else "other"
        groups.setdefault(prefix, []).append(mid)
    ordered = sorted(
        groups.items(),
        key=lambda kv: (list(NINEROUTER_PREFIX_LABELS).index(kv[0])
                        if kv[0] in NINEROUTER_PREFIX_LABELS else 99, kv[0]),
    )
    return [
        {
            "prefix": prefix,
            "label": NINEROUTER_PREFIX_LABELS.get(prefix, prefix),
            "models": models,
        }
        for prefix, models in ordered
    ]


async def ninerouter_status(base_url: str = "", api_key: str = "") -> Dict[str, Any]:
    """Probes 9router: reachability, model list grouped by provider, OAuth connections."""
    base = (base_url or NINEROUTER_DEFAULT_BASE_URL).strip().rstrip("/")
    key = (api_key or "").strip() or detect_ninerouter_key(base)
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"

    result: Dict[str, Any] = {
        "base_url": base,
        "reachable": False,
        "key_detected": bool(key),
        "key_source": "request" if api_key else ("auto" if key else "none"),
        "groups": [],
        "connections": _ninerouter_connections() if _is_loopback_url(base) else [],
        "error": None,
    }
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(f"{base}/models", headers=headers)
        if resp.status_code != 200:
            result["error"] = f"HTTP {resp.status_code}"
            return result
        result["reachable"] = True
        result["groups"] = group_ninerouter_models(_extract_model_ids(resp.json()))
        # _extract_model_ids sorts alphabetically; keep that within groups.
    except Exception as exc:
        result["error"] = mask_sensitive_text(str(exc))[:200]
    return result


# ── Agent CLIs ──────────────────────────────────────────────────────────────

CLI_TOOLS: Dict[str, Dict[str, Any]] = {
    "claude": {
        "label": "Claude Code",
        "binary": "claude",
        "login_hint": "claude  (lalu /login)",
        "models": ["sonnet", "opus", "haiku"],
    },
    "codex": {
        "label": "Codex CLI",
        "binary": "codex",
        "login_hint": "codex login",
        "models": ["gpt-5-codex", "gpt-5"],
    },
    "gemini": {
        "label": "Gemini CLI",
        "binary": "gemini",
        "login_hint": "gemini  (pilih Login with Google)",
        "models": ["gemini-2.5-pro", "gemini-2.5-flash"],
    },
}


def _which(binary: str) -> Optional[str]:
    found = shutil.which(binary)
    if found:
        return found
    # The backend may be started without the user's shell PATH.
    for extra in (
        Path.home() / ".local" / "bin",
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
        Path.home() / ".npm-global" / "bin",
    ):
        candidate = extra / binary
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def detect_cli_tools() -> List[Dict[str, Any]]:
    return [
        {
            "id": tool_id,
            "label": spec["label"],
            "installed": bool(_which(spec["binary"])),
            "login_hint": spec["login_hint"],
            "models": spec["models"],
        }
        for tool_id, spec in CLI_TOOLS.items()
    ]


def _cli_env() -> Dict[str, str]:
    env = dict(os.environ)
    # Allow running even when the backend itself was launched from a Claude session.
    for var in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
        env.pop(var, None)
    path_parts = env.get("PATH", "").split(os.pathsep)
    for extra in (str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin", "/usr/local/bin"):
        if extra not in path_parts:
            path_parts.append(extra)
    env["PATH"] = os.pathsep.join(p for p in path_parts if p)
    env["NO_COLOR"] = "1"
    return env


def _build_cli_command(tool: str, model: str, workdir: str, out_file: str) -> List[str]:
    spec = CLI_TOOLS.get(tool)
    if not spec:
        raise ValueError(f"Unknown CLI tool '{tool}'. Use one of: {', '.join(CLI_TOOLS)}.")
    binary = _which(spec["binary"])
    if not binary:
        raise ValueError(
            f"{spec['label']} is not installed or not on PATH. "
            f"Install it and log in first: {spec['login_hint']}"
        )
    model = (model or "").strip()

    if tool == "claude":
        cmd = [
            binary, "-p",
            "--output-format", "text",
            "--tools", "",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--system-prompt", SYSTEM_INSTRUCTION,
        ]
        if model:
            cmd += ["--model", model]
        return cmd
    if tool == "codex":
        cmd = [
            binary, "exec",
            "--skip-git-repo-check",
            "--sandbox", "read-only",
            "--cd", workdir,
            "--output-last-message", out_file,
        ]
        if model:
            cmd += ["-m", model]
        cmd.append("-")  # read prompt from stdin
        return cmd
    # gemini
    cmd = [binary, "--approval-mode", "plan", "-p", ""]
    if model:
        cmd += ["-m", model]
    return cmd


async def run_cli_prompt(tool: str, model: str, prompt: str, timeout: float = 240.0) -> str:
    """Runs one headless CLI turn and returns its text output."""
    with tempfile.TemporaryDirectory(prefix="cheatclip-cli-") as workdir:
        out_file = os.path.join(workdir, "last_message.txt")
        cmd = _build_cli_command(tool, model, workdir, out_file)
        full_prompt = prompt if tool == "claude" else f"{SYSTEM_INSTRUCTION}\n\n{prompt}"

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=workdir,
            env=_cli_env(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(full_prompt.encode("utf-8")), timeout=timeout
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError(f"{CLI_TOOLS[tool]['label']} timed out after {timeout:.0f}s.")
        except asyncio.CancelledError:
            proc.kill()
            await proc.wait()
            raise

        text = stdout.decode("utf-8", errors="replace").strip()
        if tool == "codex" and os.path.isfile(out_file):
            text = Path(out_file).read_text(encoding="utf-8", errors="replace").strip() or text

        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip() or text
            raise RuntimeError(
                f"{CLI_TOOLS[tool]['label']} exited with code {proc.returncode}: "
                f"{mask_sensitive_text(err)[-400:]}"
            )
        if not text:
            raise RuntimeError(f"{CLI_TOOLS[tool]['label']} returned no output.")
        return text


async def analyze_with_cli(tool: str, model: str, prompt: str, timeout: float = 240.0) -> VideoAnalysis:
    content = await run_cli_prompt(tool, model, prompt, timeout=timeout)
    return VideoAnalysis.model_validate(_extract_json_object(content))


async def test_cli_tool(tool: str, model: str = "") -> Dict[str, Any]:
    started = time.perf_counter()
    reply = await run_cli_prompt(tool, model, "Reply with exactly: ok", timeout=90.0)
    return {
        "status": "ok",
        "message": f"{CLI_TOOLS[tool]['label']} active",
        "reply": reply[:80],
        "latency_ms": int((time.perf_counter() - started) * 1000),
    }
