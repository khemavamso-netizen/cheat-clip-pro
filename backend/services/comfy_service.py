"""
B-roll stills from a LOCAL ComfyUI (text-to-image with whatever checkpoint is installed).

* Talks to ComfyUI's HTTP API at ``COMFYUI_URL`` (default http://127.0.0.1:8188, loopback only).
* When it is not running and a local install is found (``COMFYUI_DIR`` or ~/Documents/comfy/ComfyUI with a
  .venv), it is started in the background once and we wait for it to come up.
* Images are cached per prompt, so re-rendering a clip does not generate again.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import TEMP_DIR

logger = logging.getLogger("cheat-clip-pro.comfy")

COMFY_URL = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")
CACHE_DIR = Path(TEMP_DIR) / "broll"
NEGATIVE = ("text, watermark, logo, letters, words, signature, blurry, lowres, deformed, ugly, "
            "bad anatomy, extra fingers, frame, border")
_START_LOCK = threading.Lock()
_started_proc: Optional[subprocess.Popen] = None


def _is_loopback(url: str) -> bool:
    host = urllib.parse.urlparse(url).hostname or ""
    return host in ("127.0.0.1", "localhost", "::1")


def _get(path: str, timeout: float = 5.0) -> Any:
    with urllib.request.urlopen(f"{COMFY_URL}{path}", timeout=timeout) as r:
        data = r.read()
    return json.loads(data.decode("utf-8")) if path != "/view" else data


def is_running() -> bool:
    try:
        _get("/system_stats", timeout=2.0)
        return True
    except Exception:
        return False


def _local_install() -> Optional[Path]:
    cands = [os.environ.get("COMFYUI_DIR", ""), str(Path.home() / "Documents" / "comfy" / "ComfyUI"),
             str(Path.home() / "ComfyUI")]
    for c in cands:
        if c and (Path(c) / "main.py").exists():
            return Path(c)
    return None


def ensure_running(wait_sec: float = 90.0) -> bool:
    """True when ComfyUI answers; starts a local install in the background if needed."""
    global _started_proc
    if not _is_loopback(COMFY_URL):
        return False
    if is_running():
        return True
    with _START_LOCK:
        if is_running():
            return True
        root = _local_install()
        if root is None:
            return False
        py = next((p for p in (root / ".venv/bin/python", root.parent / ".venv/bin/python", root / "venv/bin/python")
                   if p.exists()), None)
        if py is None:
            return False
        if _started_proc is None or _started_proc.poll() is not None:
            port = urllib.parse.urlparse(COMFY_URL).port or 8188
            logger.info(f"Starting local ComfyUI from {root} on port {port} for B-roll...")
            log = open(Path(TEMP_DIR) / "comfyui.log", "ab")
            _started_proc = subprocess.Popen(
                [str(py), "main.py", "--listen", "127.0.0.1", "--port", str(port)],
                cwd=str(root), stdout=log, stderr=log, start_new_session=True,
            )
        deadline = time.time() + wait_sec
        while time.time() < deadline:
            if is_running():
                return True
            time.sleep(2.0)
    return False


def _checkpoint() -> Optional[str]:
    try:
        info = _get("/object_info/CheckpointLoaderSimple")
        names: List[str] = info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
    except Exception:
        return None
    pref = os.environ.get("COMFYUI_CHECKPOINT", "")
    if pref and pref in names:
        return pref
    return names[0] if names else None


def _workflow(ckpt: str, prompt: str, seed: int, w: int, h: int, steps: int) -> Dict[str, Any]:
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": NEGATIVE, "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "5": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0],
            "seed": seed, "steps": steps, "cfg": 7.0, "sampler_name": "euler_ancestral",
            "scheduler": "normal", "denoise": 1.0}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "cheatclip_broll"}},
    }


def generate_image(prompt: str, width: int = 512, height: int = 512, steps: int = 22,
                   timeout: float = 180.0) -> Optional[str]:
    """PNG path of one generated still (cached per prompt+size), or None when ComfyUI is unavailable."""
    prompt = " ".join(str(prompt or "").split())[:400]
    if not prompt:
        return None
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{prompt}|{width}x{height}|{steps}".encode()).hexdigest()[:16]
    out = CACHE_DIR / f"{key}.png"
    if out.exists() and out.stat().st_size > 1000:
        return str(out)
    if not ensure_running():
        logger.info("ComfyUI not available: B-roll skipped.")
        return None
    ckpt = _checkpoint()
    if not ckpt:
        logger.info("ComfyUI has no checkpoint installed: B-roll skipped.")
        return None
    full_prompt = f"{prompt}, cinematic photo, high detail, dramatic lighting, sharp focus"
    body = json.dumps({"prompt": _workflow(ckpt, full_prompt, random.randint(1, 2**31 - 1), width, height, steps)}).encode()
    try:
        req = urllib.request.Request(f"{COMFY_URL}/prompt", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            prompt_id = json.loads(r.read().decode())["prompt_id"]
        deadline = time.time() + timeout
        while time.time() < deadline:
            hist = _get(f"/history/{prompt_id}", timeout=5.0)
            entry = hist.get(prompt_id) if isinstance(hist, dict) else None
            if entry and entry.get("outputs"):
                for node in entry["outputs"].values():
                    for img in node.get("images", []):
                        q = urllib.parse.urlencode({"filename": img["filename"], "subfolder": img.get("subfolder", ""),
                                                    "type": img.get("type", "output")})
                        with urllib.request.urlopen(f"{COMFY_URL}/view?{q}", timeout=15) as r:
                            CACHE_DIR.mkdir(parents=True, exist_ok=True)  # temp cleanup may remove empty dirs
                            out.write_bytes(r.read())
                        return str(out)
            if entry and entry.get("status", {}).get("status_str") == "error":
                logger.warning(f"ComfyUI failed for B-roll prompt: {prompt[:60]}")
                return None
            time.sleep(1.0)
    except Exception as e:
        logger.warning(f"ComfyUI B-roll generation failed: {e}")
    return None
