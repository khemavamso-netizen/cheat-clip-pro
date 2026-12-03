from typing import List, Optional, Dict, Any
from pydantic import BaseModel, model_validator

# Layout presets that always render on the 9:16 canvas (two/three/four speakers, screen + speaker bubble)
FULL_BLEED_LAYOUT_PRESETS = ("two_speaker", "three_speaker", "four_speaker", "screen_bubble")

class RenderSettingsModel(BaseModel):
    aspect_ratio: str = "9:16"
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

    # Campaign rules: call-to-action shown at the end of every clip (logo uses the normal watermark settings)
    cta_text: Optional[str] = None
    cta_seconds: float = 3.0

    @model_validator(mode="after")
    def _force_portrait_for_full_bleed_layouts(self):
        # The new podcast / screen-bubble layouts have their own geometry and ignore the aspect-ratio selector.
        if self.streamer_preset in FULL_BLEED_LAYOUT_PRESETS:
            self.aspect_ratio = "9:16"
        return self

class RenderBatchRequest(BaseModel):
    video_url: str
    video_id: str
    clips: List[Dict[str, Any]]
    settings: RenderSettingsModel
    transcript: Optional[List[Dict[str, Any]]] = None
    cookies: Optional[str] = None

class RetryBatchRequest(BaseModel):
    clip_indices: Optional[List[int]] = None
    cookies: Optional[str] = None
