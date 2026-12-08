import asyncio
import json
import logging
import os
import re
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import (
    EXPORTS_DIR,
    TEMP_DIR,
    download_clip_segment,
    generate_ass_file,
    has_emoji,
    is_valid_mp4,
    logger,
    render_clip_to_mp4,
    render_title_overlay_png,
    transcribe_clip_words,
)
from backend.schemas.render import RenderBatchRequest, RenderSettingsModel
from backend.services.caption_parser import words_for_range
from backend.utils.text import is_twitch_url, extract_twitch_info, get_twitch_canonical_url, canonical_video_url, extract_video_id

RENDER_BATCHES: Dict[str, Dict[str, Any]] = {}
BATCH_REQUESTS: Dict[str, RenderBatchRequest] = {}
# Concurrency gate: serialize video rendering (1 active render job at a time) to prevent CPU starvation on low-spec servers
_RENDER_SEMAPHORE = asyncio.Semaphore(1)

ACTIVE_BATCH_PROCESSES: Dict[str, subprocess.Popen] = {}

# video_id -> caption lines with per-word timings (json3). One fetch per video,
# shared by every clip of a batch and later batches; [] means "none available".
_CAPTION_WORD_LINES: Dict[str, List[Dict[str, Any]]] = {}
_CAPTION_WORD_LOCKS: Dict[str, asyncio.Lock] = {}


async def caption_word_lines(
    target_url: str,
    cookies_content: Optional[str] = None,
    language: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Caption lines that carry word timings, fetched from the video's json3 track.

    Used when the render's subtitle source is "captions": the analysis
    transcript has no word timings, so the json3 track is fetched once per video.
    """
    if is_twitch_url(target_url or ""):
        return []
    vid = extract_video_id(target_url or "")
    if not vid:
        return []
    if vid in _CAPTION_WORD_LINES:
        return _CAPTION_WORD_LINES[vid]
    lock = _CAPTION_WORD_LOCKS.setdefault(vid, asyncio.Lock())
    async with lock:
        if vid not in _CAPTION_WORD_LINES:
            lines: List[Dict[str, Any]] = []
            try:
                from backend.services.youtube_service import fetch_transcript_ytdlp
                from backend.utils.proxy import get_proxy_url
                fetched = await asyncio.to_thread(
                    fetch_transcript_ytdlp, vid, get_proxy_url(), cookies_content, language
                )
                if fetched and any(line.get("words") for line in fetched):
                    lines = fetched
            except Exception as e:
                logger.warning(f"Caption word timings unavailable for {vid}: {e}")
            _CAPTION_WORD_LINES[vid] = lines
    return _CAPTION_WORD_LINES[vid]
ACTIVE_BATCH_TASKS: Dict[str, asyncio.Task] = {}
CANCELLED_BATCH_IDS: set = set()


def kill_process_tree(pid: int):
    """Cleanly terminates a process and all its child subprocesses (FFmpeg, yt-dlp)."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
        else:
            try:
                import signal
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
    except Exception as e:
        logger.warning(f"Error terminating process {pid}: {e}")


def register_batch_process(batch_id: str, proc: subprocess.Popen):
    ACTIVE_BATCH_PROCESSES[batch_id] = proc


def unregister_batch_process(batch_id: str, proc: Optional[subprocess.Popen] = None):
    if batch_id in ACTIVE_BATCH_PROCESSES:
        if proc is None or ACTIVE_BATCH_PROCESSES[batch_id] == proc:
            ACTIVE_BATCH_PROCESSES.pop(batch_id, None)


def is_batch_cancelled(batch_id: str) -> bool:
    return batch_id in CANCELLED_BATCH_IDS


def cancel_batch_rendering(batch_id: str) -> bool:
    """Terminates active render subprocesses and flags the batch as cancelled."""
    CANCELLED_BATCH_IDS.add(batch_id)
    logger.info(f"Cancellation initiated for batch {batch_id}")

    # 1. Kill active subprocess if any
    proc = ACTIVE_BATCH_PROCESSES.get(batch_id)
    if proc:
        logger.info(f"Terminating active render process {proc.pid} for batch {batch_id}")
        kill_process_tree(proc.pid)
        ACTIVE_BATCH_PROCESSES.pop(batch_id, None)

    # 2. Cancel asyncio task if running
    task = ACTIVE_BATCH_TASKS.get(batch_id)
    if task and not task.done():
        logger.info(f"Cancelling active asyncio task for batch {batch_id}")
        task.cancel()

    # 3. Update in-memory batch state immediately so UI updates right away
    batch = RENDER_BATCHES.get(batch_id)
    if batch:
        batch["overall_status"] = "cancelled"
        batch["error_message"] = "Render process was cancelled by the user."
        for clip in batch.get("clips", []):
            if clip.get("status") in ["pending", "downloading", "transcribing", "rendering"]:
                clip["status"] = "cancelled"
                clip["error_message"] = "Cancelled by user"
        save_render_batches()

    return True

BATCH_STATE_FILE = TEMP_DIR / "render_batches_state.json"


def save_render_batches():
    """Safely saves active/completed batches to disk to survive server reloads."""
    try:
        data = {}
        for b_id, b_data in list(RENDER_BATCHES.items()):
            data[b_id] = {
                "batch_id": b_data.get("batch_id"),
                "total_clips": b_data.get("total_clips"),
                "current_clip_index": b_data.get("current_clip_index"),
                "overall_status": b_data.get("overall_status"),
                "clips": b_data.get("clips", []),
                "zip_url": b_data.get("zip_url"),
                "is_merged": b_data.get("is_merged", False),
                "merged_segments_count": b_data.get("merged_segments_count")
            }
        with open(BATCH_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
    except Exception as e:
        logger.debug(f"Failed to persist batch states: {e}")


BATCH_REQUEST_DIR = TEMP_DIR / "render_requests"
_IN_FLIGHT = ("pending", "downloading", "transcribing", "rendering")


def mark_interrupted_clips(batch: Dict[str, Any]) -> int:
    """Clips that were still queued or running when the server stopped become retryable errors."""
    count = 0
    for clip in batch.get("clips") or []:
        if clip.get("status") in _IN_FLIGHT:
            clip["status"] = "error"
            msg = "Interrupted by a server restart. Click Retry to continue."
            clip["error_message"] = msg
            clip["error"] = msg
            count += 1
    return count


def remember_batch_request(batch_id: str, request: RenderBatchRequest) -> None:
    """Keep the render request in memory and on disk so Retry still works after a restart.

    Cookies are never written to disk; a retry after a restart can pass them again.
    """
    BATCH_REQUESTS[batch_id] = request
    try:
        BATCH_REQUEST_DIR.mkdir(parents=True, exist_ok=True)
        data = request.model_dump(exclude={"cookies"})
        tmp = BATCH_REQUEST_DIR / f"{batch_id}.json.tmp"
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, BATCH_REQUEST_DIR / f"{batch_id}.json")
    except Exception as e:
        logger.debug(f"Failed to persist render request {batch_id}: {e}")


def restore_batch_request(batch_id: str) -> Optional[RenderBatchRequest]:
    """The request of a batch from before a restart, or None when it is gone (e.g. cleaned up)."""
    if batch_id in BATCH_REQUESTS:
        return BATCH_REQUESTS[batch_id]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", batch_id or ""):
        return None
    path = BATCH_REQUEST_DIR / f"{batch_id}.json"
    try:
        req = RenderBatchRequest.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        return None
    BATCH_REQUESTS[batch_id] = req
    return req


def expand_ratio_variants(clips: List[Dict[str, Any]], settings: Optional[RenderSettingsModel]) -> List[Dict[str, Any]]:
    """Multi-ratio export: each clip, followed by one copy per extra aspect ratio.

    A copy carries its ratio in "aspect_ratio"; render_single_batch_clip renders it with that ratio.
    """
    extras = list(getattr(settings, "extra_aspect_ratios", None) or []) if settings else []
    if not extras or getattr(settings, "render_mode", "separate") == "merged":
        return list(clips)
    out: List[Dict[str, Any]] = []
    for clip in clips:
        out.append(clip)
        out.extend({**clip, "aspect_ratio": ratio} for ratio in extras)
    return out


def ratio_file_tag(ratio: Optional[str]) -> str:
    """'1:1' -> '1x1', '16:9_landscape' -> '16x9land' (safe in file names)."""
    if not ratio:
        return ""
    return re.sub(r"[^A-Za-z0-9x]", "", str(ratio).replace(":", "x").replace("landscape", "land"))[:10]


def load_render_batches():
    """Loads previously saved batches on server startup."""
    if not BATCH_STATE_FILE.exists():
        return
    try:
        if BATCH_STATE_FILE.stat().st_size == 0:
            return
        with open(BATCH_STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                for b_id, b_data in data.items():
                    if b_id not in RENDER_BATCHES:
                        if b_data.get("overall_status") == "running":
                            b_data["overall_status"] = "interrupted"
                        mark_interrupted_clips(b_data)
                        RENDER_BATCHES[b_id] = b_data
    except Exception as e:
        logger.debug(f"Failed to load batch states: {e}")


load_render_batches()


async def render_single_batch_clip(
    batch_id: str,
    idx: int,
    clip: Dict[str, Any],
    settings: RenderSettingsModel,
    target_url: str,
    transcript: Optional[List[Dict[str, Any]]] = None,
    total_clips: int = 1,
    cookies_content: Optional[str] = None
):
    batch = RENDER_BATCHES.get(batch_id)
    if not batch:
        return

    # Multi-ratio export: this copy of the clip renders in its own aspect ratio
    clip_ratio = clip.get("aspect_ratio")
    if clip_ratio and settings is not None and clip_ratio != settings.aspect_ratio:
        settings = settings.model_copy(update={"aspect_ratio": clip_ratio})

    clip_status = batch["clips"][idx]
    if is_batch_cancelled(batch_id):
        clip_status["status"] = "cancelled"
        clip_status["error_message"] = "Cancelled by user"
        return

    clip_status["status"] = "downloading"
    clip_status["progress_percent"] = 15
    clip_status["current_step"] = 1
    clip_status["total_steps"] = 4
    clip_status["step_name"] = "Ambil Bahan"
    clip_status["step_progress"] = 20
    clip_status["step_detail"] = "Mengambil video bahan sumber..."
    clip_status["error_message"] = None
    clip_status["error"] = None

    raw_path = None
    ass_path = None
    title_overlay_path = None
    out_path = None

    try:
        # 1. Download
        start_t = float(clip.get("start_time", 0.0))
        end_t = float(clip.get("end_time", start_t + 30.0))
        seg_filename = f"{batch_id}_clip_{idx}_raw.mp4"

        raw_path = await asyncio.to_thread(
            download_clip_segment,
            target_url,
            start_t,
            end_t,
            seg_filename,
            cookies_content,
            lambda p: register_batch_process(batch_id, p)
        )
        unregister_batch_process(batch_id)

        if bool(getattr(settings, "blur_bystanders", False)) and raw_path and os.path.exists(raw_path):
            try:
                from backend.video.face_blur import blur_bystanders
                from backend.video_engine import YUNET_MODEL_PATH
                n_blur = await asyncio.to_thread(blur_bystanders, raw_path, YUNET_MODEL_PATH)
                if n_blur:
                    logger.info(f"Clip {idx}: blurred {n_blur} bystander face track(s)")
            except Exception as blur_err:
                logger.warning(f"Face blur skipped: {blur_err}")

        if is_batch_cancelled(batch_id):
            clip_status["status"] = "cancelled"
            clip_status["error_message"] = "Cancelled by user"
            if raw_path and os.path.exists(raw_path):
                try:
                    os.unlink(raw_path)
                except Exception:
                    pass
            return

        if not raw_path or not os.path.exists(raw_path) or not is_valid_mp4(raw_path):
            raise RuntimeError(
                "Source video segment is incomplete or corrupted ('moov atom not found'). "
                "Network lag interrupted the download. Please retry rendering this clip."
            )

        # 2. Transcribe & Generate Subtitles / Title (.ass)
        clip_status["status"] = "transcribing"
        clip_status["progress_percent"] = 40
        clip_status["current_step"] = 2
        clip_status["total_steps"] = 4
        clip_status["step_name"] = "Aset & Subtitle"
        clip_status["step_progress"] = 50
        clip_status["step_detail"] = "Sinkronisasi dialog subtitle & memuat tipografi font..."

        display_title = None
        base_title = (
            clip.get("custom_title")
            or clip.get("title_suggestion")
            or clip.get("title")
            or f"Clip {idx+1}"
        ).strip()

        if settings.title_position != "none":
            pfx = settings.title_prefix or ""
            sfx = settings.title_suffix or ""
            if pfx or sfx:
                display_title = f"{pfx}{base_title}{sfx}".strip()
            elif total_clips == 1 and settings.title_text and settings.title_text.strip() and not (clip.get("custom_title") or clip.get("title_suggestion")):
                display_title = settings.title_text.strip()
            else:
                display_title = base_title

        clip_status["title"] = display_title or base_title
        clip_status["base_title"] = base_title

        skip_ass_title = False
        duration_sec = max(1.0, end_t - start_t)

        # Check if title has emoji -> render transparent color emoji PNG overlay
        if display_title and settings.title_position != "none" and has_emoji(display_title):
            title_png_filename = f"{batch_id}_clip_{idx}_title.png"
            title_png_path = str(TEMP_DIR / title_png_filename)
            try:
                canvas_w = 1920 if (settings.aspect_ratio == "16:9_landscape") else 1080
                canvas_h = 1080 if (settings.aspect_ratio == "16:9_landscape") else 1920
                rendered_overlay = await asyncio.to_thread(
                    render_title_overlay_png,
                    title_text=display_title,
                    output_png_path=title_png_path,
                    font_name=settings.title_font or settings.caption_font or "Outfit",
                    target_aspect_ratio=settings.aspect_ratio or "9:16",
                    font_size_preset=settings.title_font_size or settings.font_size or "medium",
                    text_case=settings.title_text_case or settings.text_case or "uppercase",
                    title_position=settings.title_position or "auto",
                    title_y_percent=settings.title_y_percent,
                    canvas_w=canvas_w,
                    canvas_h=canvas_h,
                    title_font_size_preset=settings.title_font_size or settings.font_size or "medium",
                    streamer_preset=settings.streamer_preset or "none",
                    title_font_name=settings.title_font or settings.caption_font or "Outfit",
                    title_font_size_px=settings.title_font_size_px,
                    title_text_case=settings.title_text_case or settings.text_case or "uppercase",
                    title_x_percent=getattr(settings, "title_x_percent", 50.0),
                    safe_zone=getattr(settings, "safe_zone", "off") or "off"
                )
                if rendered_overlay and os.path.exists(rendered_overlay):
                    title_overlay_path = rendered_overlay
                    skip_ass_title = True
                    logger.info(f"Rendered full-color emoji title overlay: {title_overlay_path}")
            except Exception as ex:
                logger.warning(f"Could not render color emoji title overlay: {ex}")
                skip_ass_title = False

        # Detect language from transcript or video context
        target_lang = None
        if transcript:
            try:
                from backend.utils.text import detect_transcript_language
                detected = detect_transcript_language(transcript[:50], display_title or "")
                if detected and detected.get("code") in ("id", "en"):
                    target_lang = detected["code"]
            except Exception:
                pass

        # Check if subtitles are actively enabled (must be enabled AND not set to style 'none')
        cap_style = str(clip.get("caption_style_override") or settings.caption_style)  # A/B variants override it
        subtitles_active = bool(getattr(settings, "subtitles_enabled", True)) and (cap_style != "none")

        # Editing: jump cuts / gap clips / punch-in zoom (all clip-local, see backend/video/edit_pipeline.py)
        from backend.video.edit_pipeline import (
            compute_keep_segments, compute_zoom_windows, normalize_segments,
            remap_words, segment_offsets, segments_duration,
        )
        gap_segments = normalize_segments(clip.get("segments"), start_t, end_t)
        want_cut = bool(getattr(settings, "remove_pauses", False) or getattr(settings, "remove_fillers", False))
        want_zoom = bool(getattr(settings, "punch_zoom", False))
        want_cold_open = bool(clip["cold_open_override"]) if clip.get("cold_open_override") is not None else bool(getattr(settings, "cold_open", False))
        want_smart_trim = bool(getattr(settings, "smart_trim", True))
        want_kw = bool(getattr(settings, "ai_keywords", False))
        want_punch = bool(getattr(settings, "ai_punch_zoom", False))
        want_broll = bool(getattr(settings, "ai_broll", False))
        want_sfx = bool(getattr(settings, "ai_sfx", False))
        want_moments = want_kw or want_punch or want_broll or want_sfx
        words = []
        if subtitles_active or want_cut or want_zoom or gap_segments or want_cold_open or want_smart_trim or want_moments:
            try:
                if (getattr(settings, "subtitle_source", None) or "whisper") == "captions":
                    # Word timings from the video's captions, relative to start_t like Whisper's.
                    words = words_for_range(transcript or [], start_t, end_t)
                    if not words:
                        clip_status["step_detail"] = "Mengambil timing kata dari caption YouTube..."
                        word_lines = await caption_word_lines(target_url, cookies_content, target_lang)
                        words = words_for_range(word_lines, start_t, end_t)
                    if words:
                        clip_status["step_detail"] = "Memakai timing kata dari caption video (tanpa Whisper)..."
                        logger.info(f"Clip {idx}: {len(words)} caption word timings, Whisper skipped")
                if not words:
                    words = await asyncio.to_thread(
                        transcribe_clip_words,
                        raw_path,
                        transcript,
                        start_t,
                        end_t,
                        target_lang
                    )
            except Exception as ex:
                logger.warning(f"Word timing unavailable, skipping cuts/zoom: {ex}")
                words = []
            if words and getattr(settings, "word_fixes", None):
                from backend.video.finishing import apply_word_fixes
                words = apply_word_fixes(words, settings.word_fixes)
            if words and (getattr(settings, "lyrics_text", None) or "").strip():
                from backend.video.text_fixes import align_lyrics
                words = align_lyrics(words, settings.lyrics_text)

        keep_segments = None
        zoom_windows = None
        if gap_segments:
            keep_segments = gap_segments
        elif want_cut and words:
            keep_segments = compute_keep_segments(
                words,
                duration_sec,
                max_pause=0.45 if getattr(settings, "remove_pauses", False) else 1e9,
                remove_fillers=bool(getattr(settings, "remove_fillers", False)),
            )
        # Smart trim: start on the first complete word, end after the last one, never on a 1-frame shot flash
        if want_smart_trim and words and not gap_segments:
            try:
                from backend.video.edit_pipeline import intersect_segments, smart_trim_window
                from backend.video.shot_framing import detect_cuts
                shot_cuts = await asyncio.to_thread(detect_cuts, raw_path, duration_sec)
                window = smart_trim_window(words, duration_sec, shot_cuts)
                if window:
                    keep_segments = intersect_segments(keep_segments, window) if keep_segments else [window]
                    logger.info(f"Clip {idx}: smart trim -> {window[0]:.2f}-{window[1]:.2f}s of {duration_sec:.2f}s")
            except Exception as trim_err:
                logger.warning(f"Smart trim skipped: {trim_err}")

        # Text-based editing: words struck out in the transcript are cut from the video
        cut_ranges = [(float(c[0]) - start_t, float(c[1]) - start_t) for c in (clip.get("cut_ranges") or [])
                      if isinstance(c, (list, tuple)) and len(c) == 2 and float(c[1]) > float(c[0])]
        if cut_ranges and not gap_segments:
            from backend.video.text_fixes import snap_cuts_to_words, subtract_ranges
            if words:
                cut_ranges = snap_cuts_to_words(cut_ranges, words)
            kept = subtract_ranges(keep_segments or [(0.0, duration_sec)], cut_ranges)
            if kept:
                keep_segments = kept
                logger.info(f"Clip {idx}: {len(cut_ranges)} text cut(s)")

        cold_open_applied = False
        early_moments = None   # the AI's moments answer, asked here for the cold open and reused for the effects
        if want_cold_open:
            from backend.video.hook_intro import (MIN_COLD_OPEN_OFFSET, peak_window, pick_reaction_hook,
                                                  plan_cold_open)
            hook_abs = clip.get("hook_time")
            hook_local = (float(hook_abs) - start_t) if hook_abs is not None else None
            cold_seconds = float(getattr(settings, "cold_open_seconds", 2.5) or 2.5)
            cold_end = None
            bursts = []
            try:
                from backend.video.reactions import loud_bursts, read_audio
                samples = await asyncio.to_thread(read_audio, raw_path, duration_sec, 30.0)
                bursts = loud_bursts(samples) if samples is not None else []
            except Exception as react_err:
                logger.warning(f"Reaction audio unavailable: {react_err}")

            def usable(t: float, until: float) -> bool:
                inside = not keep_segments or any(a <= t and until <= b for a, b in keep_segments)
                return t >= MIN_COLD_OPEN_OFFSET and t <= duration_sec - 1.0 and inside

            # 1. the clip's peak line from the AI (the joke before the laugh, the reveal, the best insight)
            if words:
                early_moments = clip.get("ai_moments") if isinstance(clip.get("ai_moments"), dict) else None
                engine = getattr(settings, "ai_engine", None) or None
                if engine and not early_moments:
                    try:
                        from backend.video.moments import _extract_json, ask_engine, build_prompt
                        clip_status["step_detail"] = "AI mencari momen utama untuk cold open..."
                        raw = await ask_engine(engine, build_prompt(words, display_title or "", target_lang or "id"))
                        early_moments = _extract_json(raw or "")
                    except Exception as peak_err:
                        logger.warning(f"Peak line for cold open unavailable: {peak_err}")
                phrase = ((early_moments or {}).get("punchline") or {}).get("phrase") or ""
                win = peak_window(words, phrase, bursts, cold_seconds) if phrase else None
                if win and usable(win[0], win[1]):
                    hook_local, cold_end = win[0] + 0.15, win[1]
                    logger.info(f"Clip {idx}: cold open on the peak line {win[0]:.1f}-{win[1]:.1f}s ({phrase!r})")
            # 2. the AI hook line, when it is not already the opening; 3. the biggest reaction (laugh, shout)
            if cold_end is None and (hook_local is None or hook_local < MIN_COLD_OPEN_OFFSET):
                reaction = pick_reaction_hook(words, bursts, duration_sec, cold_seconds, keep_segments)
                if reaction is not None:
                    hook_local = reaction
                    logger.info(f"Clip {idx}: cold open on the biggest reaction at {reaction:.1f}s")
            plan = plan_cold_open(
                words, duration_sec, hook_local, cold_seconds,
                keep_segments, drop_fillers=bool(getattr(settings, "remove_fillers", False)), end_local=cold_end,
            )
            if plan:
                keep_segments, words, duration_sec = plan
                cold_open_applied = True
                logger.info(f"Clip {idx}: cold open {keep_segments[0][0]:.1f}-{keep_segments[0][1]:.1f}s, new duration {duration_sec:.1f}s")
        if keep_segments and not cold_open_applied:
            words = remap_words(words, keep_segments, drop_fillers=bool(getattr(settings, "remove_fillers", False)))
            duration_sec = max(1.0, segments_duration(keep_segments))
            logger.info(f"Clip {idx}: {len(keep_segments)} kept segments, new duration {duration_sec:.1f}s")
        if want_zoom and words:
            cut_times = segment_offsets(keep_segments)[1:] if keep_segments else []
            zoom_windows = compute_zoom_windows(words, duration_sec, cut_times)

        # AI moments: keywords + emoji, punchline zoom, B-roll images, sound cues
        moments_plan = None
        if want_moments and words:
            from backend.video.moments import (_extract_json, ask_engine, build_prompt, heuristic_moments,
                                               plan_moments, sfx_events)
            clip_status["step_detail"] = "AI memilih momen (kata kunci, punchline, B-roll)..."
            data = clip.get("ai_moments") if isinstance(clip.get("ai_moments"), dict) else None  # chosen in the preview
            if not data and early_moments and not (want_broll and str(getattr(settings, "broll_source", "library") or "library").lower() == "library"):
                data = early_moments  # already asked for the cold open (same prompt; library B-roll needs its tag list)
            engine = getattr(settings, "ai_engine", None) or None
            broll_mode = str(getattr(settings, "broll_source", "library") or "library").lower()
            lib_tags = None
            if want_broll and broll_mode in ("library", "both"):
                from backend.services.broll_library import all_tags
                lib_tags = all_tags()
            if engine and not data:
                raw = await ask_engine(engine, build_prompt(words, display_title or "", target_lang or "id",
                                                            lib_tags if broll_mode == "library" else None))
                data = _extract_json(raw or "")
            if not data:
                hook_line = (clip.get("key_quotes") or [""])[0] if isinstance(clip.get("key_quotes"), list) else ""
                data = heuristic_moments(words, hook_line)
                if lib_tags:
                    from backend.services.broll_library import heuristic_broll
                    data["broll"] = heuristic_broll(words)
                logger.info(f"Clip {idx}: AI moments unavailable, using heuristic")
            hook_on = (clip.get("hook_style_override") or getattr(settings, "hook_intro_style", "off") or "off").lower() != "off" and clip.get("hook_intro_text")
            avoid = float(getattr(settings, "hook_intro_seconds", 2.5) or 2.5) + 0.2 if hook_on else 0.3
            plan = plan_moments(words, data, duration_sec, avoid_until=avoid)
            if not want_kw:
                plan["keywords"] = []
            if not want_punch:
                plan["punch"] = []
            if not want_broll:
                plan["broll"] = []
            overlays = []
            from backend.video.effects import broll_card_png, emoji_png
            fx_dir = str(TEMP_DIR / "fx")
            for k in plan["keywords"]:
                png = emoji_png(k.get("emoji", ""), fx_dir) if k.get("emoji") else None
                if png:
                    overlays.append({"png": png, "start": k["start"], "end": k["end"], "x": "(main_w-overlay_w)/2", "y": "905"})
            if plan["broll"]:
                from backend.services.broll_library import best_match, resolve
                used_files: List[str] = []
                for n_b, b in enumerate(plan["broll"]):
                    item = None
                    if broll_mode in ("library", "both"):
                        item = best_match(b.get("tag") or f"{b.get('phrase', '')} {b.get('prompt', '')}", used_files)
                    if item:
                        used_files.append(item["file"])
                        path = str(resolve(item["file"]))
                        if item["kind"] == "video":
                            overlays.append({"video": path, "start": b["start"], "end": b["end"], "x": "(main_w-overlay_w)/2", "y": "230"})
                        else:
                            card = broll_card_png(path, fx_dir)
                            if card:
                                overlays.append({"png": card, "start": b["start"], "end": b["end"], "x": "(main_w-overlay_w)/2", "y": "230"})
                        continue
                    if broll_mode in ("ai", "both"):
                        from backend.services.comfy_service import generate_image
                        clip_status["step_detail"] = f"Membuat gambar B-roll AI {n_b + 1}/{len(plan['broll'])} (ComfyUI)..."
                        img = await asyncio.to_thread(generate_image, b["prompt"])
                        card = broll_card_png(img, fx_dir) if img else None
                        if card:
                            overlays.append({"png": card, "start": b["start"], "end": b["end"], "x": "(main_w-overlay_w)/2", "y": "230"})
                            continue
                    b["skip"] = True
                plan["broll"] = [b for b in plan["broll"] if not b.get("skip")]
            plan["overlays"] = overlays
            plan["sfx"] = sfx_events(plan) if want_sfx else []
            moments_plan = plan
            logger.info(f"Clip {idx}: moments -> {len(plan['keywords'])} keywords, {len(plan['punch'])} punch, "
                        f"{len(plan['broll'])} b-roll, {len(plan['sfx'])} sfx")

        # Profanity: masked captions + muted voice + bleep (output timeline, after cuts / cold open)
        mute_windows = None
        if words and bool(getattr(settings, "censor_profanity", False)):
            from backend.video.text_fixes import censor_words
            words, mute_windows = censor_words(words)
            if mute_windows:
                if moments_plan is None:
                    moments_plan = {"keywords": [], "punch": [], "broll": [], "overlays": [], "sfx": []}
                moments_plan["bleeps"] = mute_windows
                logger.info(f"Clip {idx}: censored {len(mute_windows)} word(s)")

        if subtitles_active or (display_title and settings.title_position != "none" and not skip_ass_title):
            ass_filename = f"{batch_id}_clip_{idx}.ass"
            ass_path = str(TEMP_DIR / ass_filename)
            await asyncio.to_thread(
                generate_ass_file,
                words=words if subtitles_active else [],
                style_preset=cap_style if subtitles_active else "none",
                font_name=settings.caption_font or "Outfit",
                output_ass_path=ass_path,
                target_aspect_ratio=settings.aspect_ratio,
                font_size_preset=settings.font_size,
                text_case=settings.text_case,
                title_text=display_title if not skip_ass_title else None,
                title_position=settings.title_position,
                title_duration=settings.title_duration if settings.title_duration else "entire",
                duration_seconds=duration_sec,
                title_y_percent=settings.title_y_percent,
                subtitle_y_percent=settings.subtitle_y_percent,
                subtitle_position_mode=settings.subtitle_position_mode if settings.subtitle_position_mode else "bottom",
                subtitle_center_y_percent=settings.subtitle_center_y_percent if settings.subtitle_center_y_percent is not None else 50.0,
                skip_title=skip_ass_title,
                title_font_size_preset=settings.title_font_size or settings.font_size or "medium",
                streamer_preset=settings.streamer_preset or "none",
                title_font_name=settings.title_font or settings.caption_font or "Outfit",
                font_size_px=settings.font_size_px,
                title_font_size_px=settings.title_font_size_px,
                title_text_case=settings.title_text_case or settings.text_case or "uppercase",
                title_x_percent=getattr(settings, "title_x_percent", 50.0),
                subtitle_offset_seconds=getattr(settings, "subtitle_offset_seconds", 0.0),
                safe_zone=getattr(settings, "safe_zone", "off") or "off"
            )

        # Dual-language captions: the sentences translated by the AI engine, under the main captions
        tr_lang = (getattr(settings, "translate_captions", None) or "").strip().lower()
        if tr_lang and ass_path and words and subtitles_active and getattr(settings, "ai_engine", None):
            try:
                from backend.video.moments import ask_engine
                from backend.video.translate_subs import (append_translation_to_ass, build_prompt as tr_prompt,
                                                          parse_translation, sentence_lines)
                clip_status["step_detail"] = "Menerjemahkan subtitle..."
                lines = sentence_lines(words)
                raw_tr = await ask_engine(settings.ai_engine, tr_prompt(lines, tr_lang))
                translated = parse_translation(raw_tr or "", len(lines))
                if translated:
                    n_tr = await asyncio.to_thread(append_translation_to_ass, ass_path, lines, translated,
                                                   settings.caption_font or "Montserrat")
                    logger.info(f"Clip {idx}: {n_tr} translated caption lines ({tr_lang})")
            except Exception as tr_err:
                logger.warning(f"Caption translation skipped: {tr_err}")

        # Campaign CTA (e.g. "Follow @account") for the last seconds of the clip
        cta_text = (getattr(settings, "cta_text", None) or "").strip()
        if cta_text:
            from backend.services.campaign import append_cta_to_ass
            if not ass_path:
                ass_path = str(TEMP_DIR / f"{batch_id}_clip_{idx}.ass")
                await asyncio.to_thread(
                    generate_ass_file,
                    words=[], style_preset="none", font_name=settings.caption_font or "Outfit",
                    output_ass_path=ass_path, target_aspect_ratio=settings.aspect_ratio,
                    title_text=None, duration_seconds=duration_sec, skip_title=True,
                )
            await asyncio.to_thread(
                append_cta_to_ass, ass_path, cta_text, duration_sec,
                float(getattr(settings, "cta_seconds", 3.0) or 3.0), 1920,
                settings.caption_font or "Outfit",
            )

        # Hook intro card: big text at 0:00 for the first seconds (text prepared per clip by the client)
        hook_style = (clip.get("hook_style_override") or getattr(settings, "hook_intro_style", "off") or "off").lower()   # variant C overrides it
        hook_text = str(clip.get("hook_intro_text") or "").strip()
        cover_frame = bool(getattr(settings, "first_frame_cover", False))
        hook_secs = float(getattr(settings, "hook_intro_seconds", 2.5) or 2.5)
        if cover_frame and not (hook_style != "off" and hook_text):
            # no hook card: the clip title, big, for the first 1.2 s
            hook_text = str(display_title or clip.get("title_suggestion") or clip.get("title") or "").strip()
            hook_style, hook_secs = "title", 1.2
        # Hook video from the project's library: chosen now, so the text hook card can go on top of it (and
        # the clip itself stays clean). No video in the project -> the text hook goes into the clip as usual.
        # SECUIL brand: the opening card is the brand's label hook (short uppercase headline, max 3 lines)
        secuil_acc = None
        if getattr(settings, "brand_account", None):
            from backend.services.brands import get_account as _brand_get
            _acc = _brand_get(settings.brand_account)
            if _acc and _acc.get("brand") == "secuil":
                secuil_acc = _acc
        label_card = None

        hook_video_file = None
        hook_len = float(getattr(settings, "hook_video_max_sec", 4.0) or 4.0)
        hook_pct = getattr(settings, "hook_max_pct", None)
        if hook_pct:
            # campaign rule ("hook at most 20 % of the video"): measured against the clip itself, to stay safe
            hook_len = min(hook_len, duration_sec * float(hook_pct) / 100.0)
        hv_mode = str(getattr(settings, "hook_video_mode", "off") or "off").lower()
        if hv_mode in ("pick", "random") and getattr(settings, "hook_video_project", None):
            try:
                from backend.services.hook_library import pick
                hook_video_file = pick(settings.hook_video_project, hv_mode, getattr(settings, "hook_video_file", "") or "",
                                       seed=hash((batch_id, idx, str(clip.get("variant") or ""))))
            except Exception as pick_err:
                logger.warning(f"Hook video pick failed: {pick_err}")
            if hook_video_file and hook_len < 0.8:
                logger.info(f"Clip {idx}: hook video skipped, the campaign allows only {hook_len:.1f}s of hook")
                hook_video_file = None
            if not hook_video_file:
                logger.info(f"Clip {idx}: no hook video in project, using the text hook")
        card_ass = None
        if hook_video_file and not secuil_acc and hook_style not in ("off", "narrative") and (hook_text or hook_style == "headline"):
            card_ass = str(TEMP_DIR / f"{batch_id}_clip_{idx}_hookcard.ass")
            await asyncio.to_thread(
                generate_ass_file,
                words=[], style_preset="none", font_name=settings.caption_font or "Outfit",
                output_ass_path=card_ass, target_aspect_ratio=settings.aspect_ratio,
                title_text=None, duration_seconds=hook_len, skip_title=True,
            )

        if secuil_acc and hook_style != "off":
            from backend.services.brands import ass_family
            from backend.video.engagement_text import (append_to_ass, label_hook_events, parse_short_hook,
                                                       short_hook_prompt)
            base_title = display_title or str(clip.get("title_suggestion") or clip.get("title") or "")
            short = str(clip.get("hook_short") or "").strip() or None
            if not short and getattr(settings, "ai_engine", None):
                from backend.video.moments import ask_engine
                spoken = " ".join(str(w.get("word", "")).strip() for w in (words or []))
                short = parse_short_hook(await ask_engine(settings.ai_engine, short_hook_prompt(
                    base_title, str(clip.get("narrative") or ""), spoken, target_lang or "id",
                    list(getattr(settings, "banned_phrases", None) or [])), timeout=45) or "")
            card_secs = float(getattr(settings, "narrative_seconds", 0) or 0) or 3.5
            card_secs = min(card_secs, max(1.0, duration_sec - 1.0))
            events = []
            for candidate in (short, hook_text if hook_style != "narrative" else None, base_title):
                if candidate:
                    events = label_hook_events(candidate, card_secs, ass_family("Anton"),
                                               secuil_acc.get("foreground", "#111111"), secuil_acc.get("background", "#FF0080"))
                    if events:
                        break
            if events:
                if not ass_path:
                    ass_path = str(TEMP_DIR / f"{batch_id}_clip_{idx}.ass")
                    await asyncio.to_thread(
                        generate_ass_file,
                        words=[], style_preset="none", font_name=settings.caption_font or "Outfit",
                        output_ass_path=ass_path, target_aspect_ratio=settings.aspect_ratio,
                        title_text=None, duration_seconds=duration_sec, skip_title=True,
                    )
                await asyncio.to_thread(append_to_ass, ass_path, events)
                label_card = {"style": "SecHook", "until": card_secs}
                clip_status["hook_label"] = " ".join(e.rsplit("}", 1)[-1] for e in events if e.startswith("Dialogue:"))
        if label_card is not None:
            pass
        elif hook_style == "narrative":
            # one third-person sentence ("Cowok ini jelasin kenapa ...") on a white block, for the whole clip
            from backend.video.engagement_text import (append_to_ass, fallback_narrative, narrative_events,
                                                       narrative_prompt, parse_narrative)
            sentence = str(clip.get("narrative") or "").strip() or None
            if not sentence and getattr(settings, "ai_engine", None):
                from backend.video.moments import ask_engine
                spoken = " ".join(str(w.get("word", "")).strip() for w in (words or []))
                sentence = parse_narrative(await ask_engine(settings.ai_engine, narrative_prompt(
                    display_title or str(clip.get("title_suggestion") or clip.get("title") or ""), spoken, target_lang or "id",
                    str(clip.get("speaker") or ""), avoid=list(getattr(settings, "banned_phrases", None) or [])), timeout=60) or "")
            sentence = sentence or fallback_narrative(display_title or str(clip.get("title_suggestion") or clip.get("title") or ""))
            if sentence:
                if not ass_path:
                    ass_path = str(TEMP_DIR / f"{batch_id}_clip_{idx}.ass")
                    await asyncio.to_thread(
                        generate_ass_file,
                        words=[], style_preset="none", font_name=settings.caption_font or "Outfit",
                        output_ass_path=ass_path, target_aspect_ratio=settings.aspect_ratio,
                        title_text=None, duration_seconds=duration_sec, skip_title=True,
                    )
                handle = str(getattr(settings, "handle_text", "") or "").strip() or None
                # the sentence makes room for the closing CTA (same area of the screen)
                narr_end = duration_sec - (float(getattr(settings, "cta_seconds", 3.0) or 3.0) if (getattr(settings, "cta_text", None) or "").strip() else 0.0)
                narr_secs = float(getattr(settings, "narrative_seconds", 0) or 0)
                if narr_secs > 0:
                    narr_end = min(narr_end, narr_secs)       # only the opening seconds (frees the frame for split layouts)
                await asyncio.to_thread(append_to_ass, ass_path, narrative_events(sentence, max(1.0, narr_end), "Helvetica Neue", handle))
                clip_status["narrative"] = sentence
        elif hook_style == "headline":
            # news-style headline card: kicker + highlighted key phrase + one line of context
            from backend.video.engagement_text import (append_to_ass, fallback_headline, headline_events,
                                                       headline_prompt, parse_headline)
            head = clip.get("headline") if isinstance(clip.get("headline"), dict) else None
            if not head and getattr(settings, "ai_engine", None):
                from backend.video.moments import ask_engine
                spoken = " ".join(str(w.get("word", "")).strip() for w in (words or []))
                head = parse_headline(await ask_engine(settings.ai_engine, headline_prompt(
                    display_title or str(clip.get("title_suggestion") or clip.get("title") or ""), spoken, target_lang or "id",
                    str(clip.get("speaker") or ""), avoid=list(getattr(settings, "banned_phrases", None) or [])), timeout=60) or "")
            head = head or fallback_headline(display_title or str(clip.get("title_suggestion") or clip.get("title") or ""))
            if not ass_path and not card_ass:
                ass_path = str(TEMP_DIR / f"{batch_id}_clip_{idx}.ass")
                await asyncio.to_thread(
                    generate_ass_file,
                    words=[], style_preset="none", font_name=settings.caption_font or "Outfit",
                    output_ass_path=ass_path, target_aspect_ratio=settings.aspect_ratio,
                    title_text=None, duration_seconds=duration_sec, skip_title=True,
                )
            await asyncio.to_thread(append_to_ass, card_ass or ass_path, headline_events(
                head, hook_len if card_ass else min(duration_sec, max(hook_secs, 4.0)),
                settings.title_font or settings.caption_font or "Montserrat", fade_in=0 if cover_frame else 160))
            clip_status["headline"] = head
        elif hook_style != "off" and hook_text:
            from backend.video.hook_intro import append_hook_to_ass
            if not ass_path and not card_ass:
                ass_path = str(TEMP_DIR / f"{batch_id}_clip_{idx}.ass")
                await asyncio.to_thread(
                    generate_ass_file,
                    words=[], style_preset="none", font_name=settings.caption_font or "Outfit",
                    output_ass_path=ass_path, target_aspect_ratio=settings.aspect_ratio,
                    title_text=None, duration_seconds=duration_sec, skip_title=True,
                )
            await asyncio.to_thread(
                append_hook_to_ass, card_ass or ass_path, hook_text, hook_len if card_ass else hook_secs,
                settings.title_font or settings.caption_font or "Montserrat", 1920, 58.0, not cover_frame,
            )

        # Series label ("PART 1/3") and end teaser ("PART 2 👉" / "Follow buat part 2 👉")
        series_i = int(clip.get("series_index") or 0)
        series_n = int(clip.get("series_total") or 0)
        want_teaser = bool(getattr(settings, "end_teaser", False)) or (series_n > 1 and series_i < series_n)
        if series_n > 1 and series_i:
            from backend.video.finishing import series_tag_ass
            if not ass_path:
                ass_path = str(TEMP_DIR / f"{batch_id}_clip_{idx}.ass")
                await asyncio.to_thread(
                    generate_ass_file,
                    words=[], style_preset="none", font_name=settings.caption_font or "Outfit",
                    output_ass_path=ass_path, target_aspect_ratio=settings.aspect_ratio,
                    title_text=None, duration_seconds=duration_sec, skip_title=True,
                )
            await asyncio.to_thread(series_tag_ass, ass_path, f"PART {series_i}/{series_n}", 3.0,
                                    settings.title_font or settings.caption_font or "Montserrat")
        if want_teaser and duration_sec > 6 and not (series_n > 1 and series_i >= series_n):
            from backend.video.finishing import teaser_png, teaser_text
            from backend.video_engine import get_font
            (TEMP_DIR / "fx").mkdir(parents=True, exist_ok=True)
            t_text = teaser_text(target_lang or "id", series_i + 1 if (series_n > 1 and series_i) else None)
            t_png = await asyncio.to_thread(teaser_png, t_text, "👉", str(TEMP_DIR / "fx" / f"teaser_{batch_id}_{idx}.png"),
                                            get_font, str(TEMP_DIR / "fx"))
            if t_png:
                if moments_plan is None:
                    moments_plan = {"keywords": [], "punch": [], "broll": [], "overlays": [], "sfx": []}
                moments_plan.setdefault("overlays", []).append({
                    "png": t_png, "start": round(max(0.0, duration_sec - 2.6), 3), "end": round(duration_sec, 3),
                    "x": "(main_w-overlay_w)/2", "y": "1180"})

        # Comment question in the last seconds (before the teaser when both are on)
        if bool(getattr(settings, "end_question", False)) and duration_sec > 6:
            from backend.video.engagement_text import (append_to_ass, fallback_question, parse_question,
                                                       question_events, question_prompt)
            question = str(clip.get("comment_question") or "").strip() or None
            if not question and getattr(settings, "ai_engine", None):
                from backend.video.moments import ask_engine
                spoken = " ".join(str(w.get("word", "")).strip() for w in (words or []))
                question = parse_question(await ask_engine(settings.ai_engine, question_prompt(
                    display_title or str(clip.get("title_suggestion") or clip.get("title") or ""), spoken, target_lang or "id",
                    avoid=list(getattr(settings, "banned_phrases", None) or [])), timeout=45) or "")
            question = question or fallback_question(target_lang or "id")
            if not ass_path:
                ass_path = str(TEMP_DIR / f"{batch_id}_clip_{idx}.ass")
                await asyncio.to_thread(
                    generate_ass_file,
                    words=[], style_preset="none", font_name=settings.caption_font or "Outfit",
                    output_ass_path=ass_path, target_aspect_ratio=settings.aspect_ratio,
                    title_text=None, duration_seconds=duration_sec, skip_title=True,
                )
            await asyncio.to_thread(append_to_ass, ass_path, question_events(
                question, duration_sec, settings.title_font or settings.caption_font or "Montserrat", 3.2,
                2.6 if want_teaser else 0.0))
            clip_status["comment_question"] = question

        if moments_plan and moments_plan.get("keywords"):
            from backend.video.effects import append_keywords_to_ass
            if not ass_path:
                ass_path = str(TEMP_DIR / f"{batch_id}_clip_{idx}.ass")
                await asyncio.to_thread(
                    generate_ass_file,
                    words=[], style_preset="none", font_name=settings.caption_font or "Outfit",
                    output_ass_path=ass_path, target_aspect_ratio=settings.aspect_ratio,
                    title_text=None, duration_seconds=duration_sec, skip_title=True,
                )
            await asyncio.to_thread(append_keywords_to_ass, ass_path, moments_plan["keywords"],
                                    settings.title_font or settings.caption_font or "Montserrat")

        # 3. Render Final Vertical MP4
        if is_batch_cancelled(batch_id):
            clip_status["status"] = "cancelled"
            clip_status["error_message"] = "Cancelled by user"
            if raw_path and os.path.exists(raw_path):
                try:
                    os.unlink(raw_path)
                except Exception:
                    pass
            return

        clip_status["status"] = "rendering"
        clip_status["progress_percent"] = 50
        clip_status["current_step"] = 3
        clip_status["total_steps"] = 4
        clip_status["step_name"] = "Render FFmpeg"
        clip_status["step_progress"] = 10
        clip_status["step_detail"] = "Memproses filtergraph 9:16 & encoding hardware..."

        variant = re.sub(r"[^A-Za-z0-9]", "", str(clip.get("variant") or ""))[:4]
        ratio_tag = ratio_file_tag(clip.get("aspect_ratio"))
        out_filename = f"clip_{idx+1}{('_' + variant) if variant else ''}{('_' + ratio_tag) if ratio_tag else ''}_{batch_id}.mp4"
        # Brand preset (account look): restyle captions / cards and add the account wordmark
        brand_acc = None
        if getattr(settings, "brand_account", None):
            from backend.services.brands import apply_brand_to_ass, get_account, watermark_overlay
            brand_acc = get_account(settings.brand_account)
            if not brand_acc:
                logger.warning(f"Clip {idx}: unknown brand account {settings.brand_account}, rendering without brand")
            else:
                if ass_path and os.path.exists(ass_path):
                    sub_y = int((brand_acc.get("style") or {}).get("subtitle_anchor_y", 1250)) if settings.aspect_ratio == "9:16" else None
                    for w in await asyncio.to_thread(apply_brand_to_ass, ass_path, brand_acc, sub_y):
                        logger.warning(f"Clip {idx}: brand {brand_acc['id']}: {w}")
                (TEMP_DIR / "fx").mkdir(parents=True, exist_ok=True)
                wm = await asyncio.to_thread(watermark_overlay, brand_acc, str(TEMP_DIR / "fx" / f"brand_{batch_id}_{idx}.png"), duration_sec)
                if wm:
                    if moments_plan is None:
                        moments_plan = {"keywords": [], "punch": [], "broll": [], "overlays": [], "sfx": []}
                    moments_plan.setdefault("overlays", []).append(wm)
                clip_status["brand"] = brand_acc["id"]

        # where faces are while the label hook is on screen (the hook video's faces too): it is placed around them
        card_faces = None
        if label_card:
            extra = []
            if hook_video_file:
                try:
                    from backend.services.brands import hook_face_bands
                    from backend.services.hook_library import read_meta
                    from backend.video_engine import YUNET_MODEL_PATH
                    extra = await asyncio.to_thread(hook_face_bands, str(hook_video_file), str(YUNET_MODEL_PATH),
                                                    read_meta(hook_video_file).get("fit", "cover"))
                except Exception as hb_err:
                    logger.warning(f"Hook face check skipped: {hb_err}")
            card_faces = {**label_card, "extra_bands": extra}

        out_path = str(EXPORTS_DIR / out_filename)

        def _on_single_clip_progress(frac: float):
            clip_status["progress_percent"] = min(98, int(50.0 + frac * 48.0))
            clip_status["step_progress"] = min(100, int(frac * 100))
            clip_status["step_detail"] = f"Encoding video frame ({int(frac * 100)}%)..."

        await asyncio.to_thread(
            render_clip_to_mp4,
            video_path=raw_path,
            output_mp4_path=out_path,
            aspect_ratio=settings.aspect_ratio,
            background_style=settings.background_style,
            enable_face_tracking=settings.enable_face_tracking,
            streamer_preset=settings.streamer_preset,
            facecam_position=getattr(settings, "facecam_position", "auto") or "auto",
            title_text=display_title if not skip_ass_title else None,
            title_position=settings.title_position,
            ass_subtitles_path=ass_path,
            clip_duration=duration_sec,
            title_overlay_path=title_overlay_path,
            title_duration=settings.title_duration if settings.title_duration else "entire",
            watermark_enabled=bool(settings.watermark_enabled),
            watermark_type=settings.watermark_type or "image",
            watermark_image_path=settings.watermark_file_path,
            watermark_text=settings.watermark_text,
            watermark_size=float(settings.watermark_size if settings.watermark_size is not None else 20.0),
            watermark_opacity=float((settings.watermark_opacity if settings.watermark_opacity is not None else 80.0) / 100.0),
            watermark_x_percent=float(settings.watermark_x if settings.watermark_x is not None else 90.0),
            watermark_y_percent=float(settings.watermark_y if settings.watermark_y is not None else 8.0),
            bgm_enabled=bool(settings.bgm_enabled),
            bgm_path=settings.bgm_file_path,
            bgm_volume=float((settings.bgm_volume if settings.bgm_volume is not None else 25.0) / 100.0),
            bgm_start_offset=float(settings.bgm_start_offset or 0.0),
            hook_sfx_enabled=bool(settings.hook_sfx_enabled),
            hook_sfx_path=settings.hook_sfx_file_path,
            hook_sfx_volume=float((settings.hook_sfx_volume if settings.hook_sfx_volume is not None else 100.0) / 100.0),
            original_audio_volume=float((settings.original_audio_volume if settings.original_audio_volume is not None else 100.0) / 100.0),
            hardware_accel=settings.hardware_accel or "auto",
            title_y_percent=settings.title_y_percent,
            crop_x_percent=getattr(settings, "crop_x_percent", None),
            title_x_percent=getattr(settings, "title_x_percent", 50.0),
            progress_callback=_on_single_clip_progress,
            on_process_spawned=lambda p: register_batch_process(batch_id, p),
            keep_segments=keep_segments,
            zoom_windows=zoom_windows,
            zoom_strength=float(getattr(settings, "zoom_strength", 1.12) or 1.12),
            auto_split=bool(getattr(settings, "auto_split", True)),
            smart_split=bool(getattr(settings, "smart_split", False)),
            speaker_colors=bool(getattr(settings, "speaker_colors", True)),
            speaker_badges=bool(getattr(settings, "speaker_badges", False)),
            gameplay_cams_top=bool(getattr(settings, "gameplay_cams_top", True)),
            speaker_badge_side=str(getattr(settings, "speaker_badge_side", "left") or "left"),
            speaker_badge_y=float(getattr(settings, "speaker_badge_y", 15.5) or 15.5),
            speaker_profiles=getattr(settings, "speaker_profiles", None) or None,
            shot_layouts=[o for o in (clip.get("shot_layouts") or []) if isinstance(o, dict)] or None,
            card_faces=card_faces,
            moments_plan=moments_plan,
            effect_sfx=want_sfx,
            progress_bar=bool(getattr(settings, "progress_bar", False)),
            normalize_loudness=bool(getattr(settings, "normalize_loudness", True)),
            mute_windows=mute_windows,
            duck_music=bool(getattr(settings, "duck_music", True)),
            handle_text=(getattr(settings, "handle_text", None) or None) if getattr(settings, "handle_enabled", False) else None,
            handle_size=int(getattr(settings, "handle_size", 44) or 44),
            handle_opacity=float(getattr(settings, "handle_opacity", 60.0) or 60.0) / 100.0,
            handle_x_percent=float(getattr(settings, "handle_x", 50.0) if getattr(settings, "handle_x", None) is not None else 50.0),
            handle_y_percent=float(getattr(settings, "handle_y", 55.0) if getattr(settings, "handle_y", None) is not None else 55.0),
            audio_cleanup=getattr(settings, "audio_cleanup", "off") or "off"
        )
        unregister_batch_process(batch_id)

        if is_batch_cancelled(batch_id):
            clip_status["status"] = "cancelled"
            clip_status["error_message"] = "Cancelled by user"
            if out_path and os.path.exists(out_path):
                try:
                    os.unlink(out_path)
                except Exception:
                    pass
            return

        if not os.path.exists(out_path) or not is_valid_mp4(out_path):
            raise RuntimeError("Rendered MP4 file is incomplete or missing. Please retry rendering.")

        clip_status["status"] = "completed"
        clip_status["progress_percent"] = 100
        clip_status["current_step"] = 4
        clip_status["total_steps"] = 4
        clip_status["step_name"] = "Selesai"
        clip_status["step_progress"] = 100
        clip_status["step_detail"] = "Klip berhasil dirender & disimpan!"
        clip_status["download_url"] = f"/api/download-rendered/{out_filename}"
        clip_status["output_path"] = out_path

        # Hook video from the project's library in front of the clip (before the loop, so it loops into the hook)
        if hook_video_file:
            try:
                from backend.services.hook_library import prepend_hook
                hook_file = hook_video_file
                overlay = card_ass if card_ass and os.path.exists(card_ass) else None
                # the opening card (or the story-headline sentence) also sits on the hook, so the message reads from 0:00
                if not overlay and (bool(getattr(settings, "first_frame_cover", False)) or hook_style == "narrative" or label_card) \
                        and ass_path and os.path.exists(ass_path):
                    from backend.services.hook_library import cover_ass
                    overlay = cover_ass(ass_path, ass_path.replace(".ass", "_cover.ass"), hook_len)
                from backend.video_engine import FONTS_DIR
                if hook_file and await asyncio.to_thread(prepend_hook, out_path, str(hook_file), hook_len, overlay, str(FONTS_DIR)):
                    clip_status["hook_video"] = hook_file.name
                    logger.info(f"Clip {idx}: hook video {hook_file.name}")
            except Exception as hook_err:
                logger.warning(f"Hook video skipped: {hook_err}")

        # Closing bumper / outro from the library (e.g. a film's release-date bumper the campaign requires)
        outro_applied = False
        if getattr(settings, "outro_video_project", None) and getattr(settings, "outro_video_file", None):
            try:
                from backend.services.hook_library import append_outro, resolve as resolve_hook
                outro_file = resolve_hook(settings.outro_video_project, settings.outro_video_file)
                if outro_file and await asyncio.to_thread(append_outro, out_path, str(outro_file)):
                    outro_applied = True
                    clip_status["outro_video"] = outro_file.name
                    logger.info(f"Clip {idx}: outro {outro_file.name}")
                elif not outro_file:
                    logger.warning(f"Clip {idx}: outro video not found")
            except Exception as outro_err:
                logger.warning(f"Outro skipped: {outro_err}")

        # Seamless loop: the end cross-fades into the first frame (not with a closing bumper)
        if bool(getattr(settings, "loop_ending", False)) and not outro_applied:
            try:
                from backend.video.loop_end import apply_loop_ending
                if await asyncio.to_thread(apply_loop_ending, out_path, float(duration_sec)):
                    logger.info(f"Clip {idx}: loop ending applied")
            except Exception as loop_err:
                logger.warning(f"Loop ending skipped: {loop_err}")

        # Uniqueness guard + edit proof (clipping marketplaces reject near-identical clips and may ask
        # for editing history)
        try:
            from backend.services.clip_registry import check_and_register, fingerprint, write_proof
            hashes = await asyncio.to_thread(fingerprint, out_path, duration_sec)
            similar = await asyncio.to_thread(check_and_register, out_filename, display_title or "", hashes, batch_id,
                                              "", str((BATCH_REQUESTS.get(batch_id).video_id if BATCH_REQUESTS.get(batch_id) else "") or ""),
                                              start_t, end_t)
            if similar:
                clip_status["similar_to"] = similar
                logger.info(f"Clip {idx}: looks like earlier render '{similar['title']}' ({int(similar['score'] * 100)}% of frames)")
            ass_text = ""
            if ass_path and os.path.exists(ass_path):
                with open(ass_path, "r", encoding="utf-8") as fa:
                    ass_text = fa.read()
            proof = await asyncio.to_thread(write_proof, out_path, {
                "rendered_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "app": "cheat-clip-pro",
                "source": {"url": target_url, "start": start_t, "end": end_t, "segments": clip.get("segments")},
                "title": display_title,
                "edit": {"keep_segments": keep_segments, "zoom_windows": zoom_windows, "duration": duration_sec,
                         "moments": {k: v for k, v in (moments_plan or {}).items() if k != "overlays"}},
                "words": words,
                "captions_ass": ass_text,
                "settings": settings.model_dump() if hasattr(settings, "model_dump") else dict(settings),
            })
            if proof:
                clip_status["proof_url"] = f"/api/download-rendered/{Path(proof).name}"
        except Exception as reg_err:
            logger.warning(f"Clip registry / proof skipped: {reg_err}")

        # Cover image: the most expressive frame of the render + the title
        cover_path = None
        if bool(getattr(settings, "auto_cover", False)):
            try:
                from backend.video.finishing import make_cover
                from backend.video_engine import YUNET_MODEL_PATH, get_font
                prefer = [a for a, _ in (moments_plan or {}).get("punch", [])]
                if clip.get("hook_time") is not None:
                    prefer.append(max(0.0, float(clip["hook_time"]) - start_t))
                cover_name = out_filename.replace(".mp4", "_cover.jpg")
                cover = await asyncio.to_thread(make_cover, out_path, str(EXPORTS_DIR / cover_name),
                                                display_title or "", duration_sec, YUNET_MODEL_PATH, prefer, get_font)
                if cover:
                    clip_status["cover_url"] = f"/api/download-rendered/{cover_name}"
                    cover_path = cover
            except Exception as cover_err:
                logger.warning(f"Cover generation skipped: {cover_err}")

        # File the clip (and its cover / proof) into exports/by_video/<source>/ so several sources never mix
        folder = (RENDER_BATCHES.get(batch_id) or {}).get("source_folder")
        if folder:
            from backend.services.clip_registry import file_into_folder
            proof_file = str(EXPORTS_DIR / clip_status["proof_url"].split("/")[-1]) if clip_status.get("proof_url") else None
            filed = await asyncio.to_thread(file_into_folder, folder, out_path, cover_path, proof_file)
            if filed:
                clip_status["folder"] = folder

    except Exception as e:
        if is_batch_cancelled(batch_id):
            logger.info(f"Render clip {idx} in batch {batch_id} cancelled.")
            clip_status["status"] = "cancelled"
            clip_status["error_message"] = "Cancelled by user"
            clip_status["error"] = "Cancelled by user"
            if raw_path and os.path.exists(raw_path):
                try:
                    os.unlink(raw_path)
                except Exception:
                    pass
            if out_path and os.path.exists(out_path):
                try:
                    os.unlink(out_path)
                except Exception:
                    pass
            return

        logger.error(f"Error rendering clip {idx} in batch {batch_id}: {e}")
        clip_status["status"] = "error"
        err_msg = str(e)
        if "moov atom not found" in err_msg.lower():
            err_msg = "Download interrupted by internet lag ('moov atom not found'). Click Retry to re-download."
        elif "timed out" in err_msg.lower() or "timeout" in err_msg.lower():
            if clip_status.get("status") == "rendering":
                err_msg = "Video rendering timed out. Try switching to 'Universal CPU (libx264)' in Studio Settings or retry."
            else:
                err_msg = "Video download timed out due to slow/laggy internet connection. Click Retry to try again."
        clip_status["error_message"] = err_msg
        clip_status["error"] = err_msg

        # Clean up any partial raw video
        if raw_path and os.path.exists(raw_path):
            try:
                os.unlink(raw_path)
            except Exception:
                pass


def update_batch_summary_and_zip(batch_id: str, settings: RenderSettingsModel):
    """
    Updates the batch ZIP archive and computes overall status and friendly messages.
    """
    batch = RENDER_BATCHES.get(batch_id)
    if not batch:
        return

    if is_batch_cancelled(batch_id) or batch.get("overall_status") == "cancelled":
        batch["overall_status"] = "cancelled"
        save_render_batches()
        return

    # Generate/update ZIP bundle for the batch with title-based filenames and duplicate handling
    try:
        completed_clips = [c for c in batch["clips"] if c.get("status") == "completed" and c.get("download_url")]
        if completed_clips:
            zip_filename = f"cheat_clip_pro_{batch_id}.zip"
            zip_path = EXPORTS_DIR / zip_filename
            title_counts: Dict[str, int] = {}
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
                for c in completed_clips:
                    fname = c["download_url"].split("?")[0].split("/")[-1]
                    fpath = EXPORTS_DIR / fname
                    if fpath.exists():
                        raw_title = (c.get("base_title") or c.get("title") or "").strip()
                        clean_title = re.sub(r'[\\/*?:"<>|]', "", raw_title) or f"clip_{c.get('clip_index', 1)}"
                        fn_pfx = re.sub(r'[\\/*?:"<>|]', "", settings.file_name_prefix or "")
                        fn_sfx = re.sub(r'[\\/*?:"<>|]', "", settings.file_name_suffix or "")
                        formatted_name = f"{fn_pfx}{clean_title}{fn_sfx}".strip() or clean_title
                        count = title_counts.get(formatted_name, 0)
                        title_counts[formatted_name] = count + 1
                        arc_name = f"{formatted_name}.mp4" if count == 0 else f"{formatted_name} ({count}).mp4"
                        if batch.get("source_folder"):
                            arc_name = f"{batch['source_folder']}/{arc_name}"
                        zipf.write(fpath, arcname=arc_name)
                        proof_url = c.get("proof_url")
                        if proof_url:
                            ppath = EXPORTS_DIR / proof_url.split("/")[-1]
                            if ppath.exists():
                                zipf.write(ppath, arcname=str(Path(arc_name).parent / "proof" / (Path(arc_name).stem + ".json")).lstrip("./"))
                        cover_url = c.get("cover_url")
                        if cover_url:
                            cpath = EXPORTS_DIR / cover_url.split("/")[-1]
                            if cpath.exists():
                                zipf.write(cpath, arcname=arc_name[:-4] + " (cover).jpg")
            batch["zip_url"] = f"/api/download-batch-zip/{batch_id}"
        else:
            batch["zip_url"] = None
    except Exception as e:
        logger.warning(f"Failed to create batch zip: {e}")

    # Determine overall status and error messaging
    failed_clips = [c for c in batch["clips"] if c.get("status") == "error"]
    running_clips = [c for c in batch["clips"] if c.get("status") in ["downloading", "transcribing", "rendering", "pending"]]

    if running_clips:
        batch["overall_status"] = "running"
    elif len(failed_clips) == len(batch["clips"]):
        batch["overall_status"] = "error"
        batch["error_message"] = f"All {len(batch['clips'])} clip(s) failed. You can click 'Retry' to try again."
    elif len(failed_clips) > 0:
        batch["overall_status"] = "completed"
        batch["warning_message"] = f"{len(failed_clips)} of {len(batch['clips'])} clips encountered errors. You can retry failed clips anytime."
    else:
        batch["overall_status"] = "completed"
        batch["warning_message"] = None

    save_render_batches()


async def render_merged_batch_clips(
    batch_id: str,
    clips: List[Dict[str, Any]],
    settings: RenderSettingsModel,
    target_url: str,
    transcript: Optional[List[Dict[str, Any]]] = None,
    cookies_content: Optional[str] = None
):
    batch = RENDER_BATCHES.get(batch_id)
    if not batch:
        return

    clip_status = batch["clips"][0]
    if is_batch_cancelled(batch_id):
        clip_status["status"] = "cancelled"
        clip_status["error_message"] = "Cancelled by user"
        return

    clip_status["status"] = "downloading"
    clip_status["progress_percent"] = 10
    clip_status["error_message"] = None
    clip_status["error"] = None

    part_paths: List[str] = []
    raw_merged_path: Optional[str] = None
    ass_path: Optional[str] = None
    title_overlay_path: Optional[str] = None
    out_path: Optional[str] = None

    try:
        total_segments = len(clips)
        # 1. Download / slice each segment
        for i, seg in enumerate(clips):
            if is_batch_cancelled(batch_id):
                clip_status["status"] = "cancelled"
                clip_status["error_message"] = "Cancelled by user"
                return

            clip_status["progress_percent"] = 10 + int((i / max(1, total_segments)) * 25)
            s_t = float(seg.get("start_time", 0.0))
            e_t = float(seg.get("end_time", s_t + 30.0))
            part_filename = f"{batch_id}_part_{i}_raw.mp4"
            p_path = await asyncio.to_thread(
                download_clip_segment,
                str(seg.get("source_url") or target_url),   # compilations mix several source videos
                s_t,
                e_t,
                part_filename,
                cookies_content,
                lambda p: register_batch_process(batch_id, p)
            )
            unregister_batch_process(batch_id)

            if is_batch_cancelled(batch_id):
                clip_status["status"] = "cancelled"
                clip_status["error_message"] = "Cancelled by user"
                return

            if not p_path or not os.path.exists(p_path) or not is_valid_mp4(p_path):
                raise RuntimeError(
                    f"Segment #{i+1} ({s_t:.1f}s - {e_t:.1f}s) is incomplete or corrupted. Please retry rendering."
                )
            part_paths.append(p_path)

        # 2. Concatenate raw video segments
        if is_batch_cancelled(batch_id):
            clip_status["status"] = "cancelled"
            clip_status["error_message"] = "Cancelled by user"
            return

        clip_status["status"] = "transcribing"
        clip_status["progress_percent"] = 40

        raw_merged_filename = f"{batch_id}_merged_raw.mp4"
        raw_merged_path = str(TEMP_DIR / raw_merged_filename)

        if len(part_paths) == 1:
            raw_merged_path = part_paths[0]
        else:
            inputs = []
            filter_parts = []
            norm = []
            for idx_p, p in enumerate(part_paths):
                inputs.extend(["-i", p])
                # Parts can come from different videos: same size, fps and audio format before concat
                norm.append(
                    f"[{idx_p}:v]scale=1920:1080:force_original_aspect_ratio=decrease,"
                    f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p[nv{idx_p}];"
                    f"[{idx_p}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[na{idx_p}]"
                )
                filter_parts.append(f"[nv{idx_p}][na{idx_p}]")
            filter_str = ";".join(norm) + f";{''.join(filter_parts)}concat=n={len(part_paths)}:v=1:a=1[v][a]"
            concat_cmd = [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                *inputs,
                "-filter_complex", filter_str,
                "-map", "[v]", "-map", "[a]",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                raw_merged_path
            ]
            concat_timeout = max(180, total_segments * 60)
            logger.info(f"Concatenating {len(part_paths)} segments into {raw_merged_path}")
            concat_p = subprocess.Popen(concat_cmd)
            register_batch_process(batch_id, concat_p)
            try:
                await asyncio.to_thread(concat_p.communicate, timeout=concat_timeout)
            finally:
                unregister_batch_process(batch_id)

            if is_batch_cancelled(batch_id):
                clip_status["status"] = "cancelled"
                clip_status["error_message"] = "Cancelled by user"
                return
            if concat_p.returncode != 0:
                raise RuntimeError("Failed to concatenate video segments")

        # 3. Transcribe & generate time-shifted subtitles
        target_lang = None
        if transcript:
            try:
                from backend.utils.text import detect_transcript_language
                detected = detect_transcript_language(transcript[:50])
                if detected and detected.get("code") in ("id", "en"):
                    target_lang = detected["code"]
            except Exception:
                pass

        total_duration_sec = 0.0
        join_times: List[float] = []
        merged_words = []
        subtitles_active = bool(getattr(settings, "subtitles_enabled", True)) and (settings.caption_style != "none")
        for i, seg in enumerate(clips):
            s_t = float(seg.get("start_time", 0.0))
            e_t = float(seg.get("end_time", s_t + 30.0))
            seg_dur = max(0.1, e_t - s_t)
            if subtitles_active:
                foreign = bool(seg.get("source_url")) and str(seg.get("source_url")) != str(target_url)
                seg_words = await asyncio.to_thread(
                    transcribe_clip_words,
                    part_paths[i],
                    None if foreign else transcript,
                    s_t,
                    e_t,
                    target_lang
                )
                for w in seg_words:
                    w_copy = dict(w)
                    w_start = float(w.get("start", 0.0))
                    w_end = float(w.get("end", w_start + 0.15))
                    w_copy["start"] = round(total_duration_sec + max(0.0, w_start), 3)
                    w_copy["end"] = round(max(w_copy["start"] + 0.1, total_duration_sec + max(0.0, w_end)), 3)
                    merged_words.append(w_copy)
            if i > 0:
                join_times.append(total_duration_sec)
            total_duration_sec += seg_dur

        total_duration_sec = max(1.0, total_duration_sec)
        if merged_words and getattr(settings, "word_fixes", None):
            from backend.video.finishing import apply_word_fixes
            merged_words = apply_word_fixes(merged_words, settings.word_fixes)
        # Highlight reels / compilations: whoosh on every join
        merged_plan = None
        mute_windows = None
        if join_times and (bool(getattr(settings, "transition_whoosh", False)) or bool(getattr(settings, "ai_sfx", False))):
            merged_plan = {"keywords": [], "punch": [], "broll": [], "overlays": [],
                           "sfx": [(max(0.0, t - 0.2), "whoosh") for t in join_times]}

        display_title = clip_status.get("title") or clip_status.get("base_title") or "Highlight Video"
        skip_ass_title = False

        if display_title and settings.title_position != "none" and has_emoji(display_title):
            title_png_filename = f"{batch_id}_merged_title.png"
            title_png_path = str(TEMP_DIR / title_png_filename)
            try:
                canvas_w = 1920 if (settings.aspect_ratio == "16:9_landscape") else 1080
                canvas_h = 1080 if (settings.aspect_ratio == "16:9_landscape") else 1920
                rendered_overlay = await asyncio.to_thread(
                    render_title_overlay_png,
                    title_text=display_title,
                    output_png_path=title_png_path,
                    font_name=settings.title_font or settings.caption_font or "Outfit",
                    target_aspect_ratio=settings.aspect_ratio or "9:16",
                    font_size_preset=settings.title_font_size or settings.font_size or "medium",
                    text_case=settings.title_text_case or settings.text_case or "uppercase",
                    title_position=settings.title_position or "auto",
                    title_y_percent=settings.title_y_percent,
                    canvas_w=canvas_w,
                    canvas_h=canvas_h,
                    title_font_size_preset=settings.title_font_size or settings.font_size or "medium",
                    streamer_preset=settings.streamer_preset or "none",
                    title_font_name=settings.title_font or settings.caption_font or "Outfit",
                    title_font_size_px=settings.title_font_size_px,
                    title_text_case=settings.title_text_case or settings.text_case or "uppercase",
                    title_x_percent=getattr(settings, "title_x_percent", 50.0),
                    safe_zone=getattr(settings, "safe_zone", "off") or "off"
                )
                if rendered_overlay and os.path.exists(rendered_overlay):
                    title_overlay_path = rendered_overlay
                    skip_ass_title = True
            except Exception as ex:
                logger.warning(f"Could not render color emoji title overlay for merged clip: {ex}")
                skip_ass_title = False

        if settings.caption_style != "none" or (display_title and settings.title_position != "none" and not skip_ass_title):
            ass_filename = f"{batch_id}_merged.ass"
            ass_path = str(TEMP_DIR / ass_filename)
            await asyncio.to_thread(
                generate_ass_file,
                words=merged_words,
                style_preset=settings.caption_style,
                font_name=settings.caption_font or "Outfit",
                output_ass_path=ass_path,
                target_aspect_ratio=settings.aspect_ratio,
                font_size_preset=settings.font_size,
                text_case=settings.text_case,
                title_text=display_title if not skip_ass_title else None,
                title_position=settings.title_position,
                title_duration=settings.title_duration if settings.title_duration else "entire",
                duration_seconds=total_duration_sec,
                title_y_percent=settings.title_y_percent,
                subtitle_y_percent=settings.subtitle_y_percent,
                subtitle_position_mode=settings.subtitle_position_mode if settings.subtitle_position_mode else "bottom",
                subtitle_center_y_percent=settings.subtitle_center_y_percent if settings.subtitle_center_y_percent is not None else 50.0,
                skip_title=skip_ass_title,
                title_font_size_preset=settings.title_font_size or settings.font_size or "medium",
                streamer_preset=settings.streamer_preset or "none",
                title_font_name=settings.title_font or settings.caption_font or "Outfit",
                font_size_px=settings.font_size_px,
                title_font_size_px=settings.title_font_size_px,
                title_text_case=settings.title_text_case or settings.text_case or "uppercase",
                safe_zone=getattr(settings, "safe_zone", "off") or "off"
            )

        # 4. Render Final Single MP4
        if is_batch_cancelled(batch_id):
            clip_status["status"] = "cancelled"
            clip_status["error_message"] = "Cancelled by user"
            return

        clip_status["status"] = "rendering"
        clip_status["progress_percent"] = 55

        clean_safe_title = re.sub(r'[\\/*?:"<>|]', "", clip_status.get("base_title") or "highlight_compilation")
        clean_safe_title = clean_safe_title.replace(" ", "_")[:40] or "compilation"
        out_filename = f"compilation_{clean_safe_title}_{batch_id}.mp4"
        out_path = str(EXPORTS_DIR / out_filename)

        def _on_compilation_progress(frac: float):
            clip_status["progress_percent"] = min(98, int(55.0 + frac * 43.0))

        await asyncio.to_thread(
            render_clip_to_mp4,
            video_path=raw_merged_path,
            output_mp4_path=out_path,
            aspect_ratio=settings.aspect_ratio,
            background_style=settings.background_style,
            enable_face_tracking=settings.enable_face_tracking,
            streamer_preset=settings.streamer_preset,
            facecam_position=getattr(settings, "facecam_position", "auto") or "auto",
            title_text=display_title if not skip_ass_title else None,
            title_position=settings.title_position,
            ass_subtitles_path=ass_path,
            clip_duration=total_duration_sec,
            title_overlay_path=title_overlay_path,
            title_duration=settings.title_duration if settings.title_duration else "entire",
            watermark_enabled=bool(settings.watermark_enabled),
            watermark_type=settings.watermark_type or "image",
            watermark_image_path=settings.watermark_file_path,
            watermark_text=settings.watermark_text,
            watermark_size=float(settings.watermark_size if settings.watermark_size is not None else 20.0),
            watermark_opacity=float((settings.watermark_opacity if settings.watermark_opacity is not None else 80.0) / 100.0),
            watermark_x_percent=float(settings.watermark_x if settings.watermark_x is not None else 90.0),
            watermark_y_percent=float(settings.watermark_y if settings.watermark_y is not None else 8.0),
            bgm_enabled=bool(settings.bgm_enabled),
            bgm_path=settings.bgm_file_path,
            bgm_volume=float((settings.bgm_volume if settings.bgm_volume is not None else 25.0) / 100.0),
            bgm_start_offset=float(settings.bgm_start_offset or 0.0),
            hook_sfx_enabled=bool(settings.hook_sfx_enabled),
            hook_sfx_path=settings.hook_sfx_file_path,
            hook_sfx_volume=float((settings.hook_sfx_volume if settings.hook_sfx_volume is not None else 100.0) / 100.0),
            original_audio_volume=float((settings.original_audio_volume if settings.original_audio_volume is not None else 100.0) / 100.0),
            hardware_accel=settings.hardware_accel or "auto",
            title_y_percent=settings.title_y_percent,
            crop_x_percent=getattr(settings, "crop_x_percent", None),
            title_x_percent=getattr(settings, "title_x_percent", 50.0),
            progress_callback=_on_compilation_progress,
            on_process_spawned=lambda p: register_batch_process(batch_id, p),
            moments_plan=merged_plan,
            effect_sfx=merged_plan is not None,
            progress_bar=bool(getattr(settings, "progress_bar", False)),
            normalize_loudness=bool(getattr(settings, "normalize_loudness", True)),
            mute_windows=mute_windows,
            duck_music=bool(getattr(settings, "duck_music", True)),
            handle_text=(getattr(settings, "handle_text", None) or None) if getattr(settings, "handle_enabled", False) else None,
            handle_size=int(getattr(settings, "handle_size", 44) or 44),
            handle_opacity=float(getattr(settings, "handle_opacity", 60.0) or 60.0) / 100.0,
            handle_x_percent=float(getattr(settings, "handle_x", 50.0) if getattr(settings, "handle_x", None) is not None else 50.0),
            handle_y_percent=float(getattr(settings, "handle_y", 55.0) if getattr(settings, "handle_y", None) is not None else 55.0),
        )
        unregister_batch_process(batch_id)

        if is_batch_cancelled(batch_id):
            clip_status["status"] = "cancelled"
            clip_status["error_message"] = "Cancelled by user"
            if out_path and os.path.exists(out_path):
                try:
                    os.unlink(out_path)
                except Exception:
                    pass
            return

        if not os.path.exists(out_path) or not is_valid_mp4(out_path):
            raise RuntimeError("Merged MP4 file is incomplete or missing. Please retry rendering.")

        clip_status["status"] = "completed"
        clip_status["progress_percent"] = 100
        clip_status["current_step"] = 4
        clip_status["total_steps"] = 4
        clip_status["step_name"] = "Selesai"
        clip_status["step_progress"] = 100
        clip_status["step_detail"] = "Klip berhasil dirender & disimpan!"
        clip_status["download_url"] = f"/api/download-rendered/{out_filename}"
        clip_status["output_path"] = out_path

    except Exception as e:
        if is_batch_cancelled(batch_id):
            logger.info(f"Merged batch {batch_id} cancelled.")
            clip_status["status"] = "cancelled"
            clip_status["error_message"] = "Cancelled by user"
            clip_status["error"] = "Cancelled by user"
            return

        logger.error(f"Error rendering merged batch {batch_id}: {e}")
        clip_status["status"] = "error"
        err_msg = str(e)
        clip_status["error_message"] = err_msg
        clip_status["error"] = err_msg

    finally:
        for p in part_paths:
            if p and os.path.exists(p) and p != raw_merged_path:
                try:
                    os.unlink(p)
                except Exception:
                    pass
        if raw_merged_path and os.path.exists(raw_merged_path):
            try:
                os.unlink(raw_merged_path)
            except Exception:
                pass


async def process_batch_rendering(batch_id: str, request: RenderBatchRequest):
    async with _RENDER_SEMAPHORE:
        batch = RENDER_BATCHES.get(batch_id)
        if not batch or is_batch_cancelled(batch_id):
            return

        curr_t = asyncio.current_task()
        if curr_t:
            ACTIVE_BATCH_TASKS[batch_id] = curr_t

        try:
            clips = request.clips
            settings = request.settings

            # Normalize video URL for history or direct URL
            target_url = (request.video_url or "").strip()
            if "yt_audio_" in target_url:
                match_yt = re.search(r'yt_audio_([a-zA-Z0-9_-]{11})', target_url)
                if match_yt:
                    target_url = f"https://www.youtube.com/watch?v={match_yt.group(1)}"
            elif request.video_id and (request.video_id.startswith("gdrive_") or request.video_id.startswith("upload_")):
                if not target_url.startswith("/api/video/"):
                    target_url = f"/api/video/{request.video_id}"
            elif request.video_id and is_twitch_url(request.video_id):
                tw_info = extract_twitch_info(request.video_id)
                target_url = get_twitch_canonical_url(tw_info) if tw_info else request.video_id
            elif target_url and is_twitch_url(target_url):
                tw_info = extract_twitch_info(target_url)
                target_url = get_twitch_canonical_url(tw_info) if tw_info else target_url
            elif not target_url:
                if request.video_id:
                    target_url = f"https://www.youtube.com/watch?v={request.video_id}"
            elif not target_url.startswith("http") and not target_url.startswith("/api/video/"):
                target_url = f"https://www.youtube.com/watch?v={target_url}"

            cookies_content = getattr(request, "cookies", None)
            is_merged = bool(settings and getattr(settings, "render_mode", "separate") == "merged")
            if is_merged:
                batch["current_clip_index"] = 0
                await render_merged_batch_clips(
                    batch_id=batch_id,
                    clips=clips,
                    settings=settings,
                    target_url=target_url,
                    transcript=request.transcript,
                    cookies_content=cookies_content
                )
                batch["current_clip_index"] = 1
            else:
                for idx, clip in enumerate(clips):
                    if is_batch_cancelled(batch_id):
                        break
                    batch["current_clip_index"] = idx
                    await render_single_batch_clip(
                        batch_id=batch_id,
                        idx=idx,
                        clip=clip,
                        settings=settings,
                        target_url=target_url,
                        transcript=request.transcript,
                        total_clips=len(clips),
                        cookies_content=cookies_content
                    )
                    batch["current_clip_index"] = idx + 1
                    if is_batch_cancelled(batch_id):
                        break

            if is_batch_cancelled(batch_id):
                batch["overall_status"] = "cancelled"
                batch["error_message"] = "Render process was cancelled by the user."
                for c in batch.get("clips", []):
                    if c.get("status") in ["pending", "downloading", "transcribing", "rendering"]:
                        c["status"] = "cancelled"
                        c["error_message"] = "Cancelled by user"
                save_render_batches()
                return

            update_batch_summary_and_zip(batch_id, settings)
        except asyncio.CancelledError:
            logger.info(f"Batch {batch_id} cancelled via asyncio task cancellation")
            batch["overall_status"] = "cancelled"
            batch["error_message"] = "Render process was cancelled by the user."
            for c in batch.get("clips", []):
                if c.get("status") in ["pending", "downloading", "transcribing", "rendering"]:
                    c["status"] = "cancelled"
                    c["error_message"] = "Cancelled by user"
            save_render_batches()
        finally:
            ACTIVE_BATCH_TASKS.pop(batch_id, None)
            ACTIVE_BATCH_PROCESSES.pop(batch_id, None)


async def process_batch_retry(batch_id: str, clip_indices: List[int]):
    async with _RENDER_SEMAPHORE:
        batch = RENDER_BATCHES.get(batch_id)
        request = BATCH_REQUESTS.get(batch_id)
        if not batch or not request:
            logger.error(f"Cannot retry batch {batch_id}: batch or request data not found")
            return

        CANCELLED_BATCH_IDS.discard(batch_id)
        curr_t = asyncio.current_task()
        if curr_t:
            ACTIVE_BATCH_TASKS[batch_id] = curr_t

        try:
            batch["overall_status"] = "running"
            clips = request.clips
            settings = request.settings
            target_url = (request.video_url or "").strip()
            if "yt_audio_" in target_url:
                match_yt = re.search(r'yt_audio_([a-zA-Z0-9_-]{11})', target_url)
                if match_yt:
                    target_url = f"https://www.youtube.com/watch?v={match_yt.group(1)}"
            elif request.video_id and (request.video_id.startswith("gdrive_") or request.video_id.startswith("upload_")):
                if not target_url.startswith("/api/video/"):
                    target_url = f"/api/video/{request.video_id}"
            elif not target_url:
                if request.video_id:
                    target_url = f"https://www.youtube.com/watch?v={request.video_id}"
            elif not target_url.startswith("http") and not target_url.startswith("/api/video/"):
                target_url = f"https://www.youtube.com/watch?v={target_url}"

            cookies_content = getattr(request, "cookies", None)
            is_merged = bool(batch.get("is_merged")) or bool(settings and getattr(settings, "render_mode", "separate") == "merged")
            if is_merged:
                batch["current_clip_index"] = 0
                await render_merged_batch_clips(
                    batch_id=batch_id,
                    clips=clips,
                    settings=settings,
                    target_url=target_url,
                    transcript=request.transcript,
                    cookies_content=cookies_content
                )
                batch["current_clip_index"] = 1
            else:
                for idx in clip_indices:
                    if is_batch_cancelled(batch_id):
                        break
                    if 0 <= idx < len(clips):
                        batch["current_clip_index"] = idx
                        await render_single_batch_clip(
                            batch_id=batch_id,
                            idx=idx,
                            clip=clips[idx],
                            settings=settings,
                            target_url=target_url,
                            transcript=request.transcript,
                            total_clips=len(clips),
                            cookies_content=cookies_content
                        )
                    if is_batch_cancelled(batch_id):
                        break

            if is_batch_cancelled(batch_id):
                batch["overall_status"] = "cancelled"
                batch["error_message"] = "Render process was cancelled by the user."
                for c in batch.get("clips", []):
                    if c.get("status") in ["pending", "downloading", "transcribing", "rendering"]:
                        c["status"] = "cancelled"
                        c["error_message"] = "Cancelled by user"
                save_render_batches()
                return

            update_batch_summary_and_zip(batch_id, settings)
        except asyncio.CancelledError:
            logger.info(f"Retry for batch {batch_id} cancelled via asyncio task cancellation")
            batch["overall_status"] = "cancelled"
            batch["error_message"] = "Render process was cancelled by the user."
            for c in batch.get("clips", []):
                if c.get("status") in ["pending", "downloading", "transcribing", "rendering"]:
                    c["status"] = "cancelled"
                    c["error_message"] = "Cancelled by user"
            save_render_batches()
        finally:
            ACTIVE_BATCH_TASKS.pop(batch_id, None)
            ACTIVE_BATCH_PROCESSES.pop(batch_id, None)
