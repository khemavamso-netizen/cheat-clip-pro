from typing import List, Optional, Dict, Any
from pydantic import BaseModel, model_validator

# Layout presets that always render on the 9:16 canvas (two/three/four speakers, screen + speaker bubble)
FULL_BLEED_LAYOUT_PRESETS = ("two_speaker", "three_speaker", "four_speaker", "screen_bubble")

# Ratios a clip can additionally be exported in (multi-ratio export)
EXTRA_ASPECT_RATIOS = ("9:16", "1:1", "4:3", "16:9", "16:9_landscape")
MAX_EXTRA_ASPECT_RATIOS = 3


class RenderSettingsModel(BaseModel):
    aspect_ratio: str = "9:16"
    # Also render every clip in these ratios (separate files next to the main one)
    extra_aspect_ratios: List[str] = []
    background_style: str = "black"
    enable_face_tracking: bool = True
    streamer_preset: str = "none"
    facecam_position: Optional[str] = "auto"
    title_text: Optional[str] = None
    title_prefix: Optional[str] = ""
    title_suffix: Optional[str] = ""
    file_name_prefix: Optional[str] = ""
    file_name_suffix: Optional[str] = ""
    title_position: str = "auto"
    title_duration: Optional[str] = "entire"
    subtitles_enabled: Optional[bool] = True
    caption_style: str = "viral_pop"
    caption_font: str = "Outfit"
    title_font: Optional[str] = "Outfit"
    font_size: str = "medium"
    title_font_size: Optional[str] = "medium"
    font_size_px: Optional[int] = None
    title_font_size_px: Optional[int] = None
    text_case: str = "uppercase"
    title_text_case: Optional[str] = "uppercase"
    title_y_percent: Optional[float] = None
    title_x_percent: Optional[float] = 50.0
    crop_x_percent: Optional[float] = None
    subtitle_y_percent: Optional[float] = None
    subtitle_offset_seconds: Optional[float] = 0.0
    # "whisper": transcribe each clip for word timings (most accurate, slower).
    # "captions": reuse word timings from the video's captions when available (fast),
    # falling back to Whisper when the captions have none.
    subtitle_source: Optional[str] = "whisper"
    subtitle_position_mode: Optional[str] = "bottom"
    subtitle_center_y_percent: Optional[float] = 50.0
    # Background Music
    bgm_enabled: Optional[bool] = False
    bgm_file_path: Optional[str] = None
    bgm_volume: Optional[float] = 25.0
    bgm_start_offset: Optional[float] = 0.0
    # Hook SFX
    hook_sfx_enabled: Optional[bool] = False
    hook_sfx_file_path: Optional[str] = None
    hook_sfx_volume: Optional[float] = 100.0
    # Raw Audio / Voice Boost
    original_audio_volume: Optional[float] = 100.0
    # Watermark
    watermark_enabled: Optional[bool] = False
    watermark_type: Optional[str] = "image"
    watermark_file_path: Optional[str] = None
    watermark_text: Optional[str] = None
    watermark_size: Optional[float] = 20.0
    watermark_opacity: Optional[float] = 80.0
    watermark_x: Optional[float] = 90.0
    watermark_y: Optional[float] = 8.0
    hardware_accel: Optional[str] = "auto"
    # Platform UI safe zone for titles/captions: "off" | "tiktok" | "reels" | "shorts" | "universal"
    safe_zone: Optional[str] = "off"
    # Multi-Segment Merged Highlight Video
    render_mode: Optional[str] = "separate"  # "separate" | "merged"
    compilation_title: Optional[str] = None

    # Editing options (2026 clipper analysis). All off by default, so existing clients behave as before.
    remove_pauses: bool = False        # shorten dead air between words (jump cuts)
    remove_fillers: bool = False       # cut hesitation sounds (eh, um, anu, ...)
    punch_zoom: bool = False           # alternating punch-in zoom at cuts / emphasis words
    zoom_strength: float = 1.12        # 1.02 - 1.40
    audio_cleanup: str = "off"         # off | light | strong
    gameplay_cams_top: bool = True     # gameplay_speakers layout: webcams on the top half (False = bottom)
    speaker_badge_side: str = "left"     # "left" | "right"
    speaker_badge_y: float = 15.5       # top of the badge, % of the canvas height
    speaker_badges: bool = False       # optional round face photo + name of whoever is on screen
    speaker_profiles: Optional[List[Dict[str, Any]]] = None  # [{"name", "sig"}] people the user named
    speaker_colors: bool = True        # each identified speaker gets their own caption highlight colour
    auto_split: bool = True            # two people trading lines in one camera shot -> stacked split-screen (9:16)
    smart_split: bool = False          # 9:16: tiles by head count per shot (1 -> crop, 2/3 -> stacked, 4 -> 2x2 grid)
    smart_trim: bool = True            # tidy clip edges: first/last complete word, no shot flash at the edges

    # Hook intro: big text card at 0:00 (text is computed per clip by the client: clip["hook_intro_text"])
    hook_intro_style: str = "off"      # off | quote | title | teaser | custom
    hook_intro_seconds: float = 2.5
    # Text handle (@account), independent from the image/text watermark
    handle_enabled: bool = False
    handle_text: Optional[str] = None
    handle_size: int = 44              # font px on the 1080-wide canvas
    handle_opacity: float = 60.0       # %
    handle_x: float = 50.0             # centre, % of width
    handle_y: float = 55.0             # centre, % of height
    # Caption text
    lyrics_text: Optional[str] = None  # official song lyrics: replace misheard sung words (music videos)
    censor_profanity: bool = False     # mask swear words in captions and bleep them in the audio
    translate_captions: Optional[str] = None  # second caption line in this language ("en", "id", ...)
    # Audio
    normalize_loudness: bool = True    # -14 LUFS like TikTok / Reels / Shorts
    duck_music: bool = True            # background music dips while someone talks
    # Finishing
    progress_bar: bool = False         # thin bar at the top filling over the clip
    hook_video_mode: str = "off"       # off | pick | random: a hook video from the project's library in front of the clip
    hook_video_project: Optional[str] = None
    hook_video_file: Optional[str] = None
    hook_video_max_sec: float = 4.0
    hook_max_pct: Optional[float] = None    # campaign rule: hook (video + cold open) at most N % of the clip
    outro_video_project: Optional[str] = None   # closing bumper from the library (e.g. a film's release-date bumper)
    outro_video_file: Optional[str] = None
    brand_account: Optional[str] = None   # brand preset account id (e.g. secuil.pop): wordmark + brand captions/cards
    narrative_seconds: float = 0.0     # story-headline card: 0 = whole clip, else only the first N seconds
    banned_phrases: List[str] = []     # campaign: words AI-written text must never use
    blur_bystanders: bool = False      # blur faces much smaller than the speakers' (audience, passers-by)
    end_question: bool = False         # a question in the last seconds that invites comments
    loop_ending: bool = False          # last 0.4 s cross-fades into the first frame: seamless replay
    first_frame_cover: bool = False    # frame 0 shows readable text (hook card without pop, or the title)
    end_teaser: bool = False           # "Follow buat part 2 👉" card in the last seconds (series: "PART n+1")
    auto_cover: bool = False           # cover JPG per clip (expressive frame + title)
    transition_whoosh: bool = False    # whoosh on every join of a merged highlight / compilation
    word_fixes: Optional[Dict[str, str]] = None  # user corrections of misheard words {"bang goib": "bank gaib"}
    # AI moments (one LLM call per clip, see backend/video/moments.py); server render only
    ai_keywords: bool = False          # big pop-up keyword + colour emoji
    ai_punch_zoom: bool = False        # dramatic zoom + shake on the punchline
    broll_source: str = "library"      # "library" (your own files) | "ai" (local ComfyUI) | "both" (library first)
    ai_broll: bool = False             # AI image (local ComfyUI) while a concrete thing is mentioned
    ai_sfx: bool = False               # ding / boom / whoosh on those moments and speaker switches
    ai_engine: Optional[Dict[str, Any]] = None  # analyze-request provider fields (api_provider, custom_model, ...)
    # Cold open: play the AI hook moment first, then the clip from its start
    cold_open: bool = False
    cold_open_seconds: float = 2.5

    # Campaign rules: call-to-action shown at the end of every clip (logo uses the normal watermark settings)
    cta_text: Optional[str] = None
    cta_seconds: float = 3.0

    @model_validator(mode="after")
    def _force_portrait_for_full_bleed_layouts(self):
        # The new podcast / screen-bubble layouts have their own geometry and ignore the aspect-ratio selector.
        if self.streamer_preset in FULL_BLEED_LAYOUT_PRESETS:
            self.aspect_ratio = "9:16"
            self.extra_aspect_ratios = []
        extras: List[str] = []
        for r in self.extra_aspect_ratios or []:
            if r in EXTRA_ASPECT_RATIOS and r != self.aspect_ratio and r not in extras:
                extras.append(r)
        self.extra_aspect_ratios = extras[:MAX_EXTRA_ASPECT_RATIOS]
        return self

class RenderBatchRequest(BaseModel):
    video_url: str
    video_id: str
    source_title: Optional[str] = None   # title of the analysed video: renders are filed per source folder
    clips: List[Dict[str, Any]]
    settings: RenderSettingsModel
    transcript: Optional[List[Dict[str, Any]]] = None
    cookies: Optional[str] = None

class RetryBatchRequest(BaseModel):
    clip_indices: Optional[List[int]] = None
    cookies: Optional[str] = None
