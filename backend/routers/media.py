import asyncio
import logging
import os
import re
import subprocess
import urllib.parse
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse

from backend.utils.text import canonical_video_url
from backend.config import (
    EXPORTS_DIR,
    TEMP_DIR,
    UPLOADS_DIR,
    FONTS_DIR,
    detect_speaker_face_box,
    extract_clip_frame,
    get_video_file_metadata,
    is_valid_mp4,
    logger,
)

router = APIRouter(tags=["Media"])


MAX_VIDEO_UPLOAD_BYTES = 4 * 1024 * 1024 * 1024   # 4 GB
MAX_AUDIO_UPLOAD_BYTES = 100 * 1024 * 1024        # 100 MB
MAX_SFX_UPLOAD_BYTES = 50 * 1024 * 1024           # 50 MB
MAX_IMAGE_UPLOAD_BYTES = 25 * 1024 * 1024         # 25 MB
MAX_FONT_UPLOAD_BYTES = 50 * 1024 * 1024          # 50 MB


def _is_safe_path(target_path: Path) -> bool:
    """Ensures the resolved file path is strictly located within allowed media directories."""
    try:
        resolved = target_path.resolve()
        allowed_roots = [UPLOADS_DIR.resolve(), TEMP_DIR.resolve(), EXPORTS_DIR.resolve(), FONTS_DIR.resolve()]
        return any(resolved == root or resolved.is_relative_to(root) for root in allowed_roots)
    except Exception:
        return False


async def _save_uploaded_file_chunked(file: UploadFile, save_path: Path, max_bytes: int) -> int:
    """
    Streams upload content in 1MB chunks to disk while enforcing a strict maximum size limit
    to prevent memory exhaustion (OOM) and disk flood attacks.
    """
    total_written = 0
    chunk_size = 1024 * 1024  # 1 MB
    try:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        with open(save_path, "wb") as f:
            while chunk := await file.read(chunk_size):
                total_written += len(chunk)
                if total_written > max_bytes:
                    f.close()
                    if save_path.exists():
                        save_path.unlink()
                    limit_mb = round(max_bytes / (1024 * 1024))
                    raise HTTPException(
                        status_code=413,
                        detail=f"Uploaded file exceeds the maximum allowed size limit of {limit_mb} MB."
                    )
                f.write(chunk)
        return total_written
    except HTTPException:
        raise
    except Exception as e:
        if save_path.exists():
            try:
                save_path.unlink()
            except Exception:
                pass
        raise HTTPException(status_code=500, detail=f"Failed to save upload: {str(e)}")


@router.post("/api/upload-video")
async def upload_video(
    file: UploadFile = File(...),
    client_duration: Optional[float] = Form(None),
    client_width: Optional[int] = Form(None),
    client_height: Optional[int] = Form(None),
    original_filename: Optional[str] = Form(None),
):
    """
    Handles local video or browser-extracted audio uploads (.mp4, .mov, .mkv, .webm, .avi, .wav, .mp3, etc.).
    Extracts metadata and saves to uploads folder.
    """
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file provided")
    
    display_filename = original_filename or file.filename
    ext = os.path.splitext(file.filename)[1].lower()
    allowed = [".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".flv", ".wmv", ".wav", ".mp3", ".m4a", ".ogg", ".aac", ".flac"]
    if ext not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported media format. Allowed: {', '.join(allowed)}")
    
    actual_ext = os.path.splitext(file.filename)[1].lower()
    base_display = os.path.splitext(display_filename)[0]
    clean_base = re.sub(r'[^a-zA-Z0-9_.-]', '_', base_display)
    unique_id = f"upload_{uuid.uuid4().hex[:10]}"
    unique_name = f"{unique_id}_{clean_base}{actual_ext}"
    save_path = UPLOADS_DIR / unique_name
    
    try:
        bytes_written = await _save_uploaded_file_chunked(file, save_path, MAX_VIDEO_UPLOAD_BYTES)
        meta = await asyncio.to_thread(get_video_file_metadata, save_path)
        
        final_duration = meta.get("duration") or (client_duration if client_duration and client_duration > 0 else 0.0)
        final_width = (client_width if client_width and client_width > 0 else meta.get("width")) or 1920
        final_height = (client_height if client_height and client_height > 0 else meta.get("height")) or 1080
        
        logger.info(f"Uploaded media '{display_filename}' -> saved as '{unique_name}' ({final_duration}s, {final_width}x{final_height}, {bytes_written} bytes)")
        
        return {
            "success": True,
            "video_id": save_path.stem,
            "unique_id": unique_id,
            "filename": display_filename,
            "saved_name": unique_name,
            "file_path": str(save_path),
            "video_url": f"/api/video/{unique_name}",
            "duration": final_duration,
            "width": final_width,
            "height": final_height,
            "has_audio": True,
            "size_bytes": bytes_written
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to upload video: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to process video upload: {str(e)}")


def _find_video_file_on_disk(file_name: str) -> Optional[Path]:
    import urllib.parse
    clean_name = urllib.parse.unquote(os.path.basename(file_name.split("?")[0])).strip()
    
    # Check direct paths (never return audio-only or whisper cache files)
    for base in [UPLOADS_DIR, TEMP_DIR, EXPORTS_DIR]:
        candidate = base / clean_name
        if candidate.exists() and candidate.is_file() and _is_safe_path(candidate):
            if not candidate.name.startswith("yt_audio_") and not candidate.name.startswith("twitch_audio_"):
                return candidate

    # Search directory listings without regex/glob pitfalls
    all_files: list[Path] = []
    for d in [UPLOADS_DIR, TEMP_DIR, EXPORTS_DIR]:
        if d.exists():
            all_files.extend([
                f for f in d.iterdir()
                if f.is_file() and _is_safe_path(f) and not f.name.startswith("yt_audio_") and not f.name.startswith("twitch_audio_")
            ])

    # Prioritize real video files over raw audio / temp clips
    video_exts = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v"}
    all_files.sort(key=lambda f: (0 if f.suffix.lower() in video_exts else 1, -f.stat().st_size if f.exists() else 0))

    clean_lower = clean_name.lower()
    
    # 1. Exact case-insensitive match
    for f in all_files:
        if f.name.lower() == clean_lower:
            return f

    # 2. Match without extension
    stem_lower = os.path.splitext(clean_lower)[0]
    for f in all_files:
        if f.stem.lower() == stem_lower or f.stem.lower() == clean_lower:
            return f

    # 3. Match Google Drive or Upload ID substring
    drive_match = re.search(r'([a-zA-Z0-9_-]{20,})', clean_name)
    if drive_match:
        fid = drive_match.group(1)
        for f in all_files:
            if fid in f.name:
                return f

    upload_match = re.search(r'(upload_[a-zA-Z0-9]{6,})', clean_name)
    if upload_match:
        uid = upload_match.group(1)
        for f in all_files:
            if uid in f.name:
                return f

    # 4. Containment matching
    for f in all_files:
        if clean_lower in f.name.lower() or f.stem.lower() in clean_lower:
            return f

    return None


def resolve_media_source_path(source_str: str) -> Optional[Path]:
    """
    Resolves a file path on disk from raw filename, relative API path, or URL.
    Handles /api/download-rendered/, /api/video/, /api/audio/, and raw filenames.
    """
    if not source_str:
        return None
    clean = source_str.strip()
    if "://" in clean:
        clean = urllib.parse.urlparse(clean).path
    if clean.startswith("/api/download-rendered/"):
        clean = clean[len("/api/download-rendered/"):]
    elif clean.startswith("/api/video/"):
        clean = clean[len("/api/video/"):]
    elif clean.startswith("/api/audio/"):
        clean = clean[len("/api/audio/"):]

    clean = clean.split("?")[0]
    clean = urllib.parse.unquote(os.path.basename(clean)).strip()
    return _find_video_file_on_disk(clean)


@router.get("/api/clip-audio")
async def extract_clip_audio_stream(
    source_url: Optional[str] = None,
    file_name: Optional[str] = None,
    start_time: float = 0.0,
    duration: Optional[float] = None,
):
    """
    Extracts high-fidelity uncompressed 44.1kHz stereo WAV audio from a media file on the server.
    Used by Client GPU (WebCodecs) renderer to reliably decode and mux audio without container errors.
    """
    target = file_name or source_url
    if not target:
        raise HTTPException(status_code=400, detail="Missing source_url or file_name parameter")

    file_path = resolve_media_source_path(target)
    if not file_path or not file_path.exists() or not _is_safe_path(file_path):
        raise HTTPException(status_code=404, detail="Media source file not found on server")

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", str(max(0.0, start_time)),
        "-i", str(file_path),
    ]
    if duration and duration > 0:
        cmd.extend(["-t", str(duration)])

    cmd.extend([
        "-vn",
        "-af", "aresample=async=1:first_pts=0",
        "-c:a", "pcm_s16le",
        "-ar", "44100",
        "-ac", "2",
        "-f", "wav",
        "pipe:1"
    ])

    try:
        proc = await asyncio.to_thread(
            subprocess.run,
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=max(30, int((duration or 10) * 2) + 15)
        )
        if proc.returncode != 0 or not proc.stdout:
            err = proc.stderr.decode("utf-8", errors="ignore")
            logger.warning(f"Audio extraction ffmpeg error for {file_path.name}: {err}")
            raise HTTPException(status_code=500, detail="Failed to extract audio track")

        safe_stem = re.sub(r'[\r\n"\\]', "", file_path.stem).strip() or "clip"
        return Response(
            content=proc.stdout,
            media_type="audio/wav",
            headers={
                "Content-Disposition": f'inline; filename="{safe_stem}_audio.wav"',
                "Content-Type": "audio/wav",
                "Cache-Control": "public, max-age=3600"
            }
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="Audio extraction timed out")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in extract_clip_audio_stream: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/clip-face")
async def clip_face_box(payload: dict):
    """
    Speaker / subject position for ONE clip file, using the same multi-frame detector as the server
    renderer. The browser (WebCodecs) renderer calls this per clip so every clip is framed on its own
    speaker instead of reusing the single box detected for the Studio preview.
    """
    from backend.config import detect_speaker_face_box

    source = str(payload.get("source_url") or "").strip()
    file_path = resolve_media_source_path(source) if source else None
    if not file_path or not file_path.exists() or not _is_safe_path(file_path):
        raise HTTPException(status_code=404, detail="Media source file not found on server")
    facecam_position = str(payload.get("facecam_position") or "auto")
    streamer_preset = str(payload.get("streamer_preset") or "none")
    box = await asyncio.to_thread(detect_speaker_face_box, str(file_path), facecam_position, streamer_preset)
    stacked = {"two_speaker": 2, "three_speaker": 3, "four_speaker": 4}.get(streamer_preset, 0)
    if stacked or (streamer_preset == "none" and facecam_position == "auto" and box.get("found")):
        # Multi-camera clips: speaker centre per shot so the crop follows every cut
        try:
            from backend.video.shot_framing import detect_shot_framing
            from backend.video_engine import YUNET_MODEL_PATH
            speakers: dict = {}
            shots = await asyncio.to_thread(detect_shot_framing, str(file_path), YUNET_MODEL_PATH,
                                            float(box.get("cx", 0.5)), float(box.get("cy", 0.35)),
                                            payload.get("auto_split", True) is not False, speakers, stacked,
                                            bool(payload.get("smart_split")) and not stacked)
            if shots:
                box = {**box, "shots": shots, "speakers": _speakers_payload(speakers, payload.get("speaker_profiles"))}
        except Exception as exc:
            logger.warning(f"Per-shot framing skipped for {file_path.name}: {exc}")
    return box


_PREVIEW_FRAMING_CACHE: dict = {}
PREVIEW_RENDER_HEIGHT = 1080   # the preview analyses a 360p copy; renders use the <=1080p source (anti-blur check)
MIN_SPEAKER_SEC = 2.0


def _speakers_payload(speakers: dict, profiles=None) -> list:
    """Speaker list for the UI / browser renderer: id, photo (data URL), signature and matched name."""
    import base64
    from backend.video.shot_framing import match_speaker_names
    names = match_speaker_names(speakers, profiles if isinstance(profiles, list) else [])
    out = []
    for sid, sp in sorted(speakers.items()):
        if float(sp.get("seconds") or 0) < MIN_SPEAKER_SEC:
            continue  # extras passing through the frame
        photo = sp.get("photo")
        out.append({
            "id": sid,
            "seconds": sp.get("seconds", 0),
            "sig": sp.get("sig"),
            "emb": sp.get("emb"),
            "name": names.get(sid, ""),
            "photo": ("data:image/jpeg;base64," + base64.b64encode(photo).decode("ascii")) if photo else None,
        })
    return out


@router.post("/api/preview-framing")
async def preview_framing(payload: dict):
    """
    Framing timeline for the Studio preview of one clip window: per-shot / per-speaker face centres in
    clip-local seconds (same detector as the renderers), so the preview crop follows cuts and speakers.
    """
    from backend.video_engine import YUNET_MODEL_PATH, preview_clip_file
    from backend.video.shot_framing import detect_shot_framing

    video_id = str(payload.get("video_id") or "").strip()
    try:
        start = max(0.0, float(payload.get("start") or 0.0))
        end = float(payload.get("end") or 0.0)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="start/end must be numbers")
    if not video_id or end <= start or end - start > 600:
        raise HTTPException(status_code=400, detail="Invalid clip window")
    allow_split = payload.get("auto_split", True) is not False
    smart_split = bool(payload.get("smart_split"))
    # the "2/3/4 speakers" presets stack every shot like the render does (force_tiles), so the preview matches
    stacked = {"two_speaker": 2, "three_speaker": 3, "four_speaker": 4}.get(str(payload.get("streamer_preset") or ""), 0)
    key = (video_id, round(start, 2), round(end, 2), allow_split, smart_split, stacked)
    if key in _PREVIEW_FRAMING_CACHE:
        return _PREVIEW_FRAMING_CACHE[key]
    video_url = str(payload.get("video_url") or "") or canonical_video_url(video_id)
    path = await asyncio.to_thread(preview_clip_file, video_url, video_id, start, end, payload.get("cookies") or None)
    if not path:
        return {"shots": [], "ready": False}
    speakers: dict = {}
    shots = await asyncio.to_thread(detect_shot_framing, path, YUNET_MODEL_PATH, 0.5, 0.35, allow_split, speakers,
                                     force_tiles=stacked, smart_split=smart_split and not stacked,
                                     render_height=PREVIEW_RENDER_HEIGHT)
    result = {"shots": shots, "ready": True, "speakers": _speakers_payload(speakers)}
    _PREVIEW_FRAMING_CACHE[key] = result
    return result


@router.post("/api/clip-moments")
async def clip_moments(payload: dict, http_request: Request):
    """
    AI moments for one clip (keywords + emoji, punchline, B-roll prompts) from its word timings, so the
    Studio preview can show them. The returned ``data`` is sent back with the render, which then uses
    the very same choices instead of asking the AI again.
    """
    from backend.video.moments import _extract_json, ask_engine, build_prompt, heuristic_moments, plan_moments

    words = [w for w in (payload.get("words") or []) if isinstance(w, dict) and str(w.get("word", "")).strip()][:1500]
    if not words:
        raise HTTPException(status_code=400, detail="No words")
    engine = payload.get("engine") if isinstance(payload.get("engine"), dict) else None
    if engine and str(engine.get("api_provider") or "").lower() in ("cli", "ninerouter"):
        host = http_request.client.host if http_request.client else ""
        if host not in ("127.0.0.1", "::1", "localhost"):
            engine = None
    from backend.services.broll_library import all_tags, best_match, heuristic_broll
    broll_mode = str(payload.get("broll_source") or "library").lower()
    lib_tags = all_tags() if broll_mode in ("library", "both") else None
    data, source = None, "heuristic"
    if engine:
        raw = await ask_engine(engine, build_prompt(words, str(payload.get("title") or ""), str(payload.get("lang") or "id"),
                                                    lib_tags if broll_mode == "library" else None))
        data = _extract_json(raw or "")
        source = "ai" if data else "heuristic"
    if not data:
        data = heuristic_moments(words, str(payload.get("hook_phrase") or ""))
        if lib_tags:
            data["broll"] = heuristic_broll(words)
    duration = max(float(w.get("end", 0) or 0) for w in words) + 0.5
    plan = plan_moments(words, data, duration, avoid_until=float(payload.get("avoid_until") or 0.3))
    used: list = []
    for b in plan["broll"]:
        item = best_match(b.get("tag") or f"{b.get('phrase', '')} {b.get('prompt', '')}", used) if lib_tags else None
        if item:
            used.append(item["file"])
            b["file"], b["kind"] = item["file"], item["kind"]
    if broll_mode == "library":
        plan["broll"] = [b for b in plan["broll"] if b.get("file")]
    return {"data": data, "plan": plan, "source": source}


@router.post("/api/gdrive-folder")
async def gdrive_folder(payload: dict):
    """Videos in a public Google Drive folder (and its subfolders), as file links for the link queue."""
    from backend.services.gdrive_folder import folder_id, list_folder_videos
    fid = folder_id(str(payload.get("url") or ""))
    if not fid:
        raise HTTPException(status_code=400, detail="Not a Google Drive folder link")
    try:
        files = await asyncio.to_thread(list_folder_videos, fid)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not read the folder: {e}")
    return {"folder_id": fid, "files": files}


@router.post("/api/music-check")
async def music_check_ep(payload: dict):
    """Is there (probably copyrighted) background music in a clip? Caption markers + audio heuristic."""
    from backend.video.music_check import music_check
    start, end = float(payload.get("start") or 0), float(payload.get("end") or 0)
    if end <= start or end - start > 600:
        raise HTTPException(status_code=400, detail="start/end (max 10 min) required")
    source = str(payload.get("source") or "").strip() or None
    if source and not source.startswith("http"):
        local = resolve_media_source_path(source)
        source = str(local) if local and local.exists() and _is_safe_path(local) else None
    transcript = [l for l in (payload.get("transcript") or []) if isinstance(l, dict)][:3000]
    return await asyncio.to_thread(music_check, source, start, end, transcript)


@router.post("/api/comment-question")
async def comment_question_ep(payload: dict, http_request: Request):
    """One short question for the caption / end card that invites comments."""
    from backend.video.engagement_text import fallback_question, parse_question, question_prompt
    from backend.video.moments import ask_engine
    lang = str(payload.get("lang") or "id")
    engine = payload.get("engine") if isinstance(payload.get("engine"), dict) else None
    if engine and str(engine.get("api_provider") or "").lower() in ("cli", "ninerouter"):
        host = http_request.client.host if http_request.client else ""
        if host not in ("127.0.0.1", "::1", "localhost"):
            engine = None
    q = None
    if engine:
        avoid = [str(x)[:60] for x in (payload.get("avoid") or []) if str(x).strip()][:40]
        q = parse_question(await ask_engine(engine, question_prompt(str(payload.get("title") or ""), str(payload.get("text") or ""), lang, avoid), timeout=45) or "")
    return {"question": q or fallback_question(lang), "source": "ai" if q else "fallback"}


@router.get("/api/rendered-ranges")
async def rendered_ranges_ep(video_id: str):
    """Earlier renders of one source video (start/end/title/created), to flag repeats."""
    from backend.services.clip_registry import rendered_ranges
    return {"ranges": await asyncio.to_thread(rendered_ranges, video_id)}


@router.post("/api/hook-score")
async def hook_score(payload: dict, http_request: Request):
    """Score of a clip's opening (0-10) and up to 3 stronger start points nearby."""
    from backend.video.hook_score import build_prompt, heuristic, parse
    from backend.video.moments import ask_engine

    transcript = [l for l in (payload.get("transcript") or []) if isinstance(l, dict)][:4000]
    start, end = float(payload.get("start") or 0), float(payload.get("end") or 0)
    if not transcript or end <= start:
        raise HTTPException(status_code=400, detail="transcript, start and end are required")
    engine = payload.get("engine") if isinstance(payload.get("engine"), dict) else None
    if engine and str(engine.get("api_provider") or "").lower() in ("cli", "ninerouter"):
        host = http_request.client.host if http_request.client else ""
        if host not in ("127.0.0.1", "::1", "localhost"):
            engine = None
    if engine:
        raw = await ask_engine(engine, build_prompt(transcript, start, end, str(payload.get("title") or ""),
                                                    str(payload.get("lang") or "id")), timeout=60)
        out = parse(raw or "", transcript, start, end)
        if out:
            return out
    return heuristic(transcript, start, end)


@router.post("/api/compile-topics")
async def compile_topics(payload: dict, http_request: Request):
    """Themed compilations across several analysed videos (AI grouping of related clips)."""
    from backend.video.compilation import suggest_groups

    videos = [v for v in (payload.get("videos") or []) if isinstance(v, dict) and v.get("clips")][:8]
    if len(videos) < 2:
        raise HTTPException(status_code=400, detail="Pick at least 2 analysed videos")
    for v in videos:
        v["clips"] = [c for c in v["clips"] if isinstance(c, dict)][:15]
    engine = payload.get("engine") if isinstance(payload.get("engine"), dict) else None
    if engine and str(engine.get("api_provider") or "").lower() in ("cli", "ninerouter"):
        host = http_request.client.host if http_request.client else ""
        if host not in ("127.0.0.1", "::1", "localhost"):
            engine = None
    return await suggest_groups(videos, engine, str(payload.get("lang") or "id"))


@router.get("/api/broll-library")
async def broll_library_list():
    """The user's own B-roll files (names are the tags matched against what is said)."""
    from backend.services.broll_library import list_items
    return {"items": list_items()}


@router.post("/api/broll-library")
async def broll_library_upload(file: UploadFile = File(...)):
    from backend.services.broll_library import save_upload
    saved = await asyncio.to_thread(save_upload, file.filename or "", file.file)
    if not saved:
        raise HTTPException(status_code=400, detail="Use an image (jpg/png/webp) or a short video (mp4/mov/webm) under 200 MB")
    return saved


@router.delete("/api/broll-library/{name}")
async def broll_library_delete(name: str):
    from backend.services.broll_library import resolve
    path = resolve(name)
    if not path:
        raise HTTPException(status_code=404, detail="Not found")
    path.unlink()
    return {"deleted": path.name}


@router.get("/api/broll-library/file/{name}")
async def broll_library_file(name: str):
    from backend.services.broll_library import resolve
    path = resolve(name)
    if not path:
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(str(path))


@router.get("/api/campaign-presets")
async def campaign_presets():
    """Campaign presets kept on this computer (backend/data/campaign_presets.json); the app merges them in."""
    import json
    from backend.services.channel_watch import DATA as CH
    path = CH.parent / "campaign_presets.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {"presets": data if isinstance(data, list) else []}
    except Exception:
        return {"presets": []}


@router.get("/api/brands")
async def brands_list():
    """Brand accounts from backend/data/brands (e.g. SECUIL × SELA): colours, wordmark, highlight."""
    from backend.services.brands import public_list
    return {"accounts": await asyncio.to_thread(public_list)}


@router.get("/api/brands/wordmark/{account_id}")
async def brand_wordmark(account_id: str):
    """The account's wordmark watermark as PNG (for the Studio preview)."""
    from backend.services.brands import get_account, wordmark_png
    acc = get_account(account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="Unknown brand account")
    out = TEMP_DIR / "fx" / f"wordmark_{re.sub(r'[^a-zA-Z0-9_.-]', '_', account_id)}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    path = await asyncio.to_thread(wordmark_png, acc, str(out))
    if not path:
        raise HTTPException(status_code=500, detail="Could not draw the wordmark")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/api/hook-library")
async def hook_library_list():
    """Hook videos grouped by project."""
    from backend.services.hook_library import list_projects
    return {"projects": await asyncio.to_thread(list_projects)}


@router.post("/api/hook-library")
async def hook_library_upload(project: str = Form(...), file: UploadFile = File(...)):
    from backend.services.hook_library import save_upload
    saved = await asyncio.to_thread(save_upload, project, file.filename or "", file.file)
    if not saved:
        raise HTTPException(status_code=400, detail="Use a video file (mp4/mov/webm) under 150 MB and a project name")
    return saved


@router.post("/api/hook-library/from-source")
async def hook_library_from_source(payload: dict):
    """Saves a few seconds of any analysed video (start/end) as a hook in a project."""
    from backend.services.hook_library import MAX_CLIP_SEC as MAX_HOOK_SEC, save_from_file
    from backend.video_engine import download_clip_segment
    source = str(payload.get("source_url") or "").strip()
    start, end = float(payload.get("start") or 0), float(payload.get("end") or 0)
    project, name = str(payload.get("project") or ""), str(payload.get("name") or "hook")
    if not source or end <= start or end - start > MAX_HOOK_SEC + 0.01 or not project.strip():
        raise HTTPException(status_code=400, detail=f"source_url, project and a window of up to {MAX_HOOK_SEC:.0f}s are required")
    tmp_name = f"hooksrc_{uuid.uuid4().hex[:8]}.mp4"
    try:
        path = await asyncio.to_thread(download_clip_segment, source, start, end, tmp_name)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not get the segment: {e}")
    saved = await asyncio.to_thread(save_from_file, project, path, name)
    if not saved:
        raise HTTPException(status_code=400, detail="Could not save the hook")
    return saved


@router.delete("/api/hook-library/{project}/{name}")
async def hook_library_delete(project: str, name: str):
    from backend.services.hook_library import remove_hook
    deleted = await asyncio.to_thread(remove_hook, project, name)
    if not deleted:
        raise HTTPException(status_code=404, detail="Not found")
    return {"deleted": deleted}


@router.patch("/api/hook-library/{project}/{name}")
async def hook_library_edit(project: str, name: str, payload: dict):
    """Trim / mute / rename / crop focus of one hook video."""
    from backend.services.hook_library import edit_hook
    num = lambda k: float(payload[k]) if payload.get(k) is not None else None
    out = await asyncio.to_thread(edit_hook, project, name, num("start"), num("end"),
                                  payload.get("mute") if payload.get("mute") is not None else None,
                                  str(payload.get("rename") or "") or None, num("focus"), payload.get("fit"))
    if not out:
        raise HTTPException(status_code=400, detail="Could not edit this hook")
    return out


@router.get("/api/hook-library/file/{project}/{name}")
async def hook_library_file(project: str, name: str):
    from backend.services.hook_library import resolve
    path = resolve(project, name)
    if not path:
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(str(path))


@router.get("/api/projects")
async def list_projects():
    """Rendered output per source video (exports/by_video/<title> [<id>]/): one folder = one project."""
    from backend.services.clip_registry import BY_VIDEO
    out = []
    if BY_VIDEO.exists():
        for d in sorted(BY_VIDEO.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            if not d.is_dir():
                continue
            files = []
            for f in sorted(d.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
                if f.is_file() and f.suffix.lower() in (".mp4", ".jpg", ".json"):
                    st = f.stat()
                    files.append({"name": f.name, "size": st.st_size, "mtime": int(st.st_mtime),
                                  "kind": {".mp4": "video", ".jpg": "cover", ".json": "proof"}[f.suffix.lower()],
                                  "url": f"/api/project-file/{urllib.parse.quote(d.name)}/{urllib.parse.quote(f.name)}"})
            m = re.search(r"\[([A-Za-z0-9_-]+)\]$", d.name)
            out.append({"folder": d.name, "video_id": m.group(1) if m else None, "files": files,
                        "videos": sum(1 for f in files if f["kind"] == "video")})
    return {"projects": out}


@router.get("/api/project-file/{folder}/{name}")
async def project_file(folder: str, name: str):
    from backend.services.clip_registry import BY_VIDEO
    base = BY_VIDEO.resolve()
    path = (BY_VIDEO / Path(folder).name / Path(name).name).resolve()
    if base not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(str(path), filename=path.name)


@router.get("/api/channels")
async def channels_list():
    from backend.services.channel_watch import list_channels
    return {"channels": list_channels()}


@router.post("/api/channels")
async def channels_add(payload: dict):
    from backend.services.channel_watch import add_channel
    try:
        return await asyncio.to_thread(add_channel, str(payload.get("url") or ""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not read the channel: {e}")


@router.delete("/api/channels")
async def channels_remove(url: str):
    from backend.services.channel_watch import remove_channel
    return {"removed": remove_channel(url)}


@router.post("/api/channels/check")
async def channels_check():
    """New uploads on the watched channels since the last check."""
    from backend.services.channel_watch import check_new
    return {"new": await asyncio.to_thread(check_new)}


_CLIP_WORDS_CACHE: dict = {}
_CLIP_WORDS_LOCK = asyncio.Lock()


@router.post("/api/clip-words")
async def clip_word_timestamps(payload: dict):
    """
    Word-level caption timings for one clip, measured from the clip's own audio with Whisper
    (same engine the server renderer uses). Used by the browser (WebCodecs) renderer so its
    burned-in captions are acoustically in sync instead of estimated from subtitle lines.

    Body: {source_url, start_time=0, duration, language?}. Returned word times are relative
    to ``start_time`` (0.0 = first frame of the clip).
    """
    from backend.config import transcribe_clip_words

    source = str(payload.get("source_url") or "").strip()
    start_time = max(0.0, float(payload.get("start_time") or 0.0))
    duration = float(payload.get("duration") or 0.0)
    language = (payload.get("language") or None)
    if language not in (None, "id", "en"):
        language = None
    if not source or duration <= 0 or duration > 900:
        raise HTTPException(status_code=400, detail="source_url and a duration between 0 and 900s are required")

    file_path = resolve_media_source_path(source)
    if not file_path or not file_path.exists() or not _is_safe_path(file_path):
        raise HTTPException(status_code=404, detail="Media source file not found on server")

    cache_key = (str(file_path), round(start_time, 2), round(duration, 2), language, file_path.stat().st_mtime)
    if cache_key in _CLIP_WORDS_CACHE:
        return {"words": _CLIP_WORDS_CACHE[cache_key], "cached": True}

    wav_path = TEMP_DIR / f"clipwords_{uuid.uuid4().hex}.wav"
    try:
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{start_time:.3f}", "-i", str(file_path), "-t", f"{duration:.3f}",
            "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav_path),
        ]
        proc = await asyncio.to_thread(subprocess.run, cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        if proc.returncode != 0 or not wav_path.exists():
            raise HTTPException(status_code=500, detail="Failed to extract clip audio for word timing")

        # One transcription at a time: Whisper is CPU/GPU heavy and not re-entrant.
        async with _CLIP_WORDS_LOCK:
            words = await asyncio.to_thread(transcribe_clip_words, str(wav_path), None, 0.0, duration, language)
        words = [
            {"word": w["word"], "start": float(w["start"]), "end": float(w["end"])}
            for w in (words or [])
            if w.get("word") and float(w.get("start", 0)) < duration + 0.5
        ]
        if len(_CLIP_WORDS_CACHE) > 200:
            _CLIP_WORDS_CACHE.clear()
        _CLIP_WORDS_CACHE[cache_key] = words
        return {"words": words, "cached": False}
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="Audio extraction timed out")
    finally:
        try:
            wav_path.unlink(missing_ok=True)
        except Exception:
            pass


@router.get("/api/video/{file_name:path}")
def get_video_file(file_name: str, request: Request):
    """
    Streams local video files with HTTP byte ranges support (HTTP 206 Partial Content)
    for smooth seeking, immediate playback start, and previewing without loading the whole file.
    """
    file_path = _find_video_file_on_disk(file_name)
    if not file_path or not file_path.exists() or not _is_safe_path(file_path):
        raise HTTPException(status_code=404, detail="Video file not found")

    file_size = file_path.stat().st_size
    ext = os.path.splitext(file_path.name)[1].lower()
    if ext == ".webm":
        media_type = "video/webm"
    elif ext == ".mov":
        media_type = "video/quicktime"
    elif ext == ".mkv":
        media_type = "video/x-matroska"
    elif ext == ".avi":
        media_type = "video/x-msvideo"
    elif ext == ".wav":
        media_type = "audio/wav"
    elif ext == ".mp3":
        media_type = "audio/mpeg"
    elif ext in [".m4a", ".aac", ".ogg", ".flac"]:
        media_type = f"audio/{ext[1:]}"
    else:
        media_type = "video/mp4"

    range_header = request.headers.get("range")
    if not range_header:
        # Full file streaming response with Accept-Ranges
        def iter_full():
            with open(file_path, "rb") as f:
                while chunk := f.read(1024 * 512):
                    yield chunk

        return StreamingResponse(
            iter_full(),
            status_code=200,
            media_type=media_type,
            headers={
                "Content-Length": str(file_size),
                "Accept-Ranges": "bytes",
                "Content-Type": media_type,
                "Content-Disposition": f'inline; filename="{file_path.name}"'
            }
        )

    # Parse Range: bytes=start-end
    range_match = re.match(r"bytes=(\d+)-(\d*)", range_header)
    if not range_match:
        return Response(status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE)

    start = int(range_match.group(1))
    end = int(range_match.group(2)) if range_match.group(2) else file_size - 1

    if start >= file_size or end >= file_size or start > end:
        return Response(
            status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{file_size}"}
        )

    content_length = end - start + 1

    def iter_range():
        with open(file_path, "rb") as f:
            f.seek(start)
            bytes_left = content_length
            while bytes_left > 0:
                chunk_size = min(1024 * 512, bytes_left)
                data = f.read(chunk_size)
                if not data:
                    break
                bytes_left -= len(data)
                yield data

    return StreamingResponse(
        iter_range(),
        status_code=206,
        media_type=media_type,
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Content-Type": media_type,
            "Content-Disposition": f'inline; filename="{file_path.name}"'
        }
    )


@router.post("/api/upload-bgm")
async def upload_bgm(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file provided")
    ext = os.path.splitext(file.filename)[1].lower()
    allowed = [".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"]
    if ext not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported audio format. Allowed: {', '.join(allowed)}")
    
    clean_name = re.sub(r'[^a-zA-Z0-9_.-]', '_', file.filename)
    unique_name = f"bgm_{uuid.uuid4().hex[:8]}_{clean_name}"
    save_path = UPLOADS_DIR / unique_name
    
    try:
        bytes_written = await _save_uploaded_file_chunked(file, save_path, MAX_AUDIO_UPLOAD_BYTES)
        return {
            "success": True,
            "filename": file.filename,
            "saved_name": unique_name,
            "file_path": str(save_path),
            "url": f"/api/audio/{unique_name}",
            "size_bytes": bytes_written
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to upload BGM: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/audio/{file_name}")
def get_audio_file(file_name: str):
    clean_name = os.path.basename(file_name)
    file_path = UPLOADS_DIR / clean_name
    if not file_path.exists() or not _is_safe_path(file_path):
        raise HTTPException(status_code=404, detail="Audio file not found")
    media_type = "audio/mpeg" if clean_name.endswith(".mp3") else "audio/wav" if clean_name.endswith(".wav") else "application/octet-stream"
    return FileResponse(file_path, media_type=media_type, filename=clean_name)


@router.post("/api/upload-sfx")
async def upload_hook_sfx(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file provided")
    ext = os.path.splitext(file.filename)[1].lower()
    allowed = [".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"]
    if ext not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported audio format. Allowed: {', '.join(allowed)}")

    clean_name = re.sub(r'[^a-zA-Z0-9_.-]', '_', file.filename)
    unique_name = f"sfx_{uuid.uuid4().hex[:8]}_{clean_name}"
    save_path = UPLOADS_DIR / unique_name

    try:
        bytes_written = await _save_uploaded_file_chunked(file, save_path, MAX_SFX_UPLOAD_BYTES)
        return {
            "success": True,
            "filename": file.filename,
            "saved_name": unique_name,
            "file_path": str(save_path),
            "url": f"/api/audio/{unique_name}",
            "size_bytes": bytes_written
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to upload Hook SFX: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/upload-watermark")
async def upload_watermark(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file provided")
    ext = os.path.splitext(file.filename)[1].lower()
    allowed = [".png", ".jpg", ".jpeg", ".webp", ".svg"]
    if ext not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported image format. Allowed: {', '.join(allowed)}")
    #fix watermark image upload error
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    clean_name = re.sub(r'[^a-zA-Z0-9_.-]', '_', file.filename)
    unique_name = f"wm_{uuid.uuid4().hex[:8]}_{clean_name}"
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    save_path = UPLOADS_DIR / unique_name
    
    try:
        bytes_written = await _save_uploaded_file_chunked(file, save_path, MAX_IMAGE_UPLOAD_BYTES)
        return {
            "success": True,
            "filename": file.filename,
            "saved_name": unique_name,
            "file_path": str(save_path),
            "url": f"/api/watermark/{unique_name}",
            "size_bytes": bytes_written
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to upload watermark: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/watermark/{file_name}")
def get_watermark_file(file_name: str):
    clean_name = os.path.basename(file_name)
    file_path = UPLOADS_DIR / clean_name
    if not file_path.exists() or not _is_safe_path(file_path):
        raise HTTPException(status_code=404, detail="Watermark file not found")
    media_type = (
        "image/svg+xml" if clean_name.endswith(".svg")
        else "image/png" if clean_name.endswith(".png")
        else "image/jpeg" if (clean_name.endswith(".jpg") or clean_name.endswith(".jpeg"))
        else "image/webp"
    )
    headers = {}
    if media_type == "image/svg+xml":
        # Prevent script execution if SVG watermark is opened directly in browser
        headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return FileResponse(file_path, media_type=media_type, filename=clean_name, headers=headers)


@router.get("/api/clip-frame")
async def get_clip_frame(
    video_id: str,
    timestamp: float = 0.0,
    video_url: Optional[str] = None,
    cookies: Optional[str] = None
):
    """
    Returns an extracted real video frame at timestamp for the real video preview.
    Guarantees returning a real video frame, never a promotional thumbnail.
    """
    try:
        safe_id = re.sub(r'[^a-zA-Z0-9_-]', '_', video_id)
        effective_vurl = video_url or canonical_video_url(safe_id)
        frame_path = await asyncio.to_thread(extract_clip_frame, effective_vurl, safe_id, timestamp, cookies)
        if frame_path and os.path.exists(frame_path) and _is_safe_path(Path(frame_path)):
            return FileResponse(frame_path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})
    except Exception as e:
        logger.warning(f"Failed to serve extracted frame for {video_id}: {e}")

    raise HTTPException(status_code=404, detail="Real video frame could not be extracted yet")


@router.get("/api/detect-face")
async def detect_face(
    video_id: str,
    timestamp: float = 0.0,
    video_url: Optional[str] = None,
    facecam_position: Optional[str] = "auto",
    streamer_preset: Optional[str] = "none",
    cookies: Optional[str] = None
):
    """
    Detects speaker face coordinates (cx, cy, w, h) on the video at timestamp.
    Returns normalized coordinates and the frame URL.
    """
    from backend.video.multi_layouts import FACECAM_PRESETS
    is_streamer = (streamer_preset or "none") in FACECAM_PRESETS
    default_cx = 0.85 if is_streamer else 0.5
    default_cy = 0.78 if is_streamer else 0.35
    default_res = {
        "found": False,
        "cx": default_cx,
        "cy": default_cy,
        "w": 0.22,
        "h": 0.25,
        "frame_url": f"/api/clip-frame?video_id={video_id}&timestamp={timestamp}"
    }
    try:
        # First try to extract or get the cached frame
        effective_vurl = video_url or canonical_video_url(video_id)
        frame_path = await asyncio.to_thread(extract_clip_frame, effective_vurl, video_id, timestamp, cookies)
        if frame_path and os.path.exists(frame_path):
            box = await asyncio.to_thread(
                detect_speaker_face_box,
                frame_path,
                facecam_position or "auto",
                streamer_preset or "none"
            )
            box["frame_url"] = f"/api/clip-frame?video_id={video_id}&timestamp={timestamp}"
            return box

        # If frame extract didn't complete, check local candidates
        safe_id = re.sub(r'[^a-zA-Z0-9_-]', '_', video_id)
        local_candidates = list(TEMP_DIR.glob(f"*{safe_id}*.mp4")) + list(EXPORTS_DIR.glob(f"*{safe_id}*.mp4"))
        for candidate in local_candidates:
            if candidate.exists() and candidate.stat().st_size > 10000 and "slice_" not in candidate.name and is_valid_mp4(candidate):
                box = await asyncio.to_thread(
                    detect_speaker_face_box,
                    str(candidate),
                    facecam_position or "auto",
                    streamer_preset or "none"
                )
                box["frame_url"] = f"/api/clip-frame?video_id={video_id}&timestamp={timestamp}"
                return box
    except Exception as e:
        logger.warning(f"Face detection API error: {e}")

    return default_res


@router.post("/api/upload-font")
async def upload_font(file: UploadFile = File(...)):
    """
    Handles custom font file uploads (.ttf, .otf, .woff, .woff2).
    Saves to fonts directory so preview and libass / ffmpeg can immediately render with it.
    """
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file provided")
    
    ext = os.path.splitext(file.filename)[1].lower()
    allowed = [".ttf", ".otf", ".woff", ".woff2"]
    if ext not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported font format. Allowed: {', '.join(allowed)}")

    clean_stem = re.sub(r'[^a-zA-Z0-9_\-\s]', '_', os.path.splitext(file.filename)[0]).strip()
    if not clean_stem:
        clean_stem = f"CustomFont_{uuid.uuid4().hex[:6]}"
    
    saved_filename = f"{clean_stem}{ext}"
    save_path = FONTS_DIR / saved_filename

    try:
        bytes_written = await _save_uploaded_file_chunked(file, save_path, MAX_FONT_UPLOAD_BYTES)
        
        # Extract font family name using PIL ImageFont
        font_family = clean_stem
        try:
            from PIL import ImageFont
            loaded_f = ImageFont.truetype(str(save_path), 24)
            names = loaded_f.getname()
            if names and names[0]:
                font_family = str(names[0]).strip()
        except Exception as font_err:
            logger.info(f"Could not read font table name ({font_err}); using stem '{clean_stem}'")

        logger.info(f"Uploaded custom font: '{file.filename}' -> saved as '{saved_filename}' (Family: '{font_family}', {bytes_written} bytes)")

        return {
            "success": True,
            "font_name": font_family,
            "filename": saved_filename,
            "url": f"/api/font-file/{saved_filename}",
            "size_bytes": bytes_written
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to upload font: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to save custom font: {str(e)}")


@router.get("/api/fonts")
def list_available_fonts():
    """
    Returns the complete list of built-in and uploaded custom fonts.
    """
    default_builtin = [
        "Outfit",
        "Montserrat",
        "Inter",
        "Impact",
        "Bebas Neue",
        "Anton",
        "Poppins",
        "Arial Black",
    ]
    fonts_map = {}
    for name in default_builtin:
        fonts_map[name.lower()] = {
            "name": name,
            "is_custom": False,
            "filename": None,
            "url": None
        }

    # Discover fonts on disk
    if FONTS_DIR.exists():
        for f in FONTS_DIR.iterdir():
            if not f.is_file():
                continue
            ext = f.suffix.lower()
            if ext not in [".ttf", ".otf", ".woff", ".woff2"]:
                continue
            # Skip emoji helper fonts
            if f.name.lower() in ["seguiemj.ttf", "notocoloremoji.ttf"]:
                continue

            font_family = f.stem
            try:
                from PIL import ImageFont
                loaded = ImageFont.truetype(str(f), 24)
                names = loaded.getname()
                if names and names[0]:
                    font_family = str(names[0]).strip()
            except Exception:
                pass

            key = font_family.lower()
            is_builtin = key in fonts_map and not fonts_map[key]["is_custom"]
            if is_builtin:
                # Keep builtin fonts using Google Fonts / system fonts in frontend
                fonts_map[key]["filename"] = f.name
                fonts_map[key]["url"] = None
            else:
                fonts_map[key] = {
                    "name": font_family,
                    "is_custom": True,
                    "filename": f.name,
                    "url": f"/api/font-file/{f.name}"
                }

    return {"success": True, "fonts": list(fonts_map.values())}


@router.get("/api/font-file/{file_name}")
def get_font_file(file_name: str):
    """
    Serves font binary with correct MIME type for frontend FontFace and CSS loading.
    """
    clean_name = os.path.basename(file_name)
    file_path = FONTS_DIR / clean_name
    if not file_path.exists() or not _is_safe_path(file_path):
        raise HTTPException(status_code=404, detail="Font file not found")

    ext = os.path.splitext(clean_name)[1].lower()
    media_type = "font/woff2" if ext == ".woff2" else "font/woff" if ext == ".woff" else "font/otf" if ext == ".otf" else "font/ttf"
    return FileResponse(file_path, media_type=media_type, filename=clean_name)


_WAVEFORM_CACHE: dict = {}


def _audio_input_for(source: str) -> Optional[str]:
    """Local file for uploads, else a direct audio stream URL (yt-dlp, no download)."""
    local = resolve_media_source_path(source)
    if local and local.exists() and _is_safe_path(local):
        return str(local)
    if not source.startswith("http"):
        return None
    import yt_dlp
    # smallest audio stream: enough for an envelope, and much faster to seek than the best one
    opts = {"format": "worstaudio/bestaudio/best", "quiet": True, "no_warnings": True, "skip_download": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(source, download=False)
    return (info or {}).get("url")


@router.get("/api/waveform")
async def clip_waveform(source: str, start: float = 0.0, end: float = 0.0, points: int = 400):
    """
    Loudness envelope of [start, end) of a source, `points` values in 0..1, for the trim timeline.
    Remote sources are read as an audio stream (nothing is saved).
    """
    start = max(0.0, float(start))
    span = float(end) - start
    points = max(50, min(int(points), 1200))
    if not source or span <= 0 or span > 1800:
        raise HTTPException(status_code=400, detail="source and a window of up to 30 min are required")
    key = (source, round(start, 1), round(end, 1), points)
    if key in _WAVEFORM_CACHE:
        return {"peaks": _WAVEFORM_CACHE[key], "start": start, "end": end}
    try:
        inp = await asyncio.to_thread(_audio_input_for, source)
    except Exception:
        inp = None
    if not inp:
        raise HTTPException(status_code=404, detail="Source audio not available")
    rate = 4000
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", inp, "-t", f"{span:.2f}",
           "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"]
    try:
        proc = await asyncio.to_thread(subprocess.run, cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="Waveform timed out")
    if proc.returncode != 0 or not proc.stdout:
        raise HTTPException(status_code=500, detail="Could not read the audio")
    import numpy as np
    samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    total = int(span * rate)
    if samples.size < total:
        samples = np.pad(samples, (0, total - samples.size))
    chunks = np.array_split(samples[:total], points)
    rms = np.array([float(np.sqrt(np.mean(c * c))) if c.size else 0.0 for c in chunks])
    top = float(np.percentile(rms, 98)) or 1.0
    peaks = [round(min(1.0, v / top), 3) for v in rms]
    if len(_WAVEFORM_CACHE) > 100:
        _WAVEFORM_CACHE.clear()
    _WAVEFORM_CACHE[key] = peaks
    return {"peaks": peaks, "start": start, "end": end}
