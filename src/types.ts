export interface HistoryEntry {
  video_id: string;
  title: string;
  duration_pref: string;
  clip_count: number;
  analyzed_at: string;
  thumbnail: string;
  url: string;
  source_type?: 'youtube' | 'upload' | 'gdrive' | 'twitch' | 'tiktok' | 'instagram';
  video_url?: string;
  range_suffix?: string;
  summary?: string;
  clip_titles?: string[];
  key_quotes?: string[];
}

export interface HeatmapPoint {
  start_time: number;
  end_time: number;
  value: number;
}

export interface TranscriptLine {
  start: number;
  end: number;
  text: string;
  engagement?: number;
}

export interface ViralClip {
  /** text-based editing: absolute [start, end] ranges of struck-out words, cut from the render */
  cut_ranges?: [number, number][];
  title: string;
  start_time: number;
  end_time: number;
  hook_time?: number;
  virality_score: number;
  key_quotes: string[];
  transcript: string;
  title_suggestion?: string;
  caption_suggestion?: string;
  hashtag_suggestion?: string;
  /** How the clip opens in its first ~2 s (AI label, English enum code). */
  hook_type?: HookType | '';
  /** What kind of clip it is (AI label, English enum code). */
  clip_format?: ClipFormat | '';
  /** Montage (gap) clips only: 2-4 non-consecutive ranges in absolute source seconds. */
  segments?: { start: number; end: number }[];
}

export type HookType = 'outcome_first' | 'expert_explainer' | 'contrarian' | 'specific_number' | 'imperative' | 'other';
export type ClipFormat = 'hot_take' | 'reaction_moment' | 'micro_lesson' | 'story_moment' | 'highlight' | 'montage';
export type AudioCleanupLevel = 'off' | 'light' | 'strong';
export type DurationPref = '15s' | '30s' | '60s' | '90s' | 'auto';

export interface AnalyzeResponse {
  video_id: string;
  title: string;
  duration: number;
  heatmap: HeatmapPoint[];
  summary: string;
  clips: ViralClip[];
  transcript?: TranscriptLine[];
  model?: string;
  video_url?: string;
  source_type?: 'youtube' | 'upload' | 'gdrive' | 'twitch' | 'tiktok' | 'instagram';
}

export type AspectRatioOption = '9:16' | '1:1' | '4:3' | '16:9' | '16:9_landscape';
export type BackgroundStyle = 'black' | 'blurred';
export type CaptionStyle = 
  | 'viral_pop' 
  | 'beast_punch' 
  | 'cyber_violet' 
  | 'fire_red' 
  | 'electric_cyan' 
  | 'golden_aura' 
  | 'clean_minimal' 
  | 'dynamic_minimal'
  | 'pill_box'
  | 'typewriter'
  | 'quiet_lowercase'
  | 'none';
export type CaptionFont = 
  | 'Outfit' 
  | 'Montserrat' 
  | 'Inter' 
  | 'Impact' 
  | 'Bebas Neue' 
  | 'Anton' 
  | 'Poppins' 
  | 'Arial Black'
  | (string & {});
export type TitlePosition = 'auto' | 'safe_zone' | 'middle' | 'none';
export type TitleDurationOption = 'entire' | '5s' | '10s';
export type SubtitlePositionMode = 'bottom' | 'center';
export type StreamerPreset =
  | 'none'
  | 'split_top_cam'
  | 'pip_corner'
  | 'two_speaker'
  | 'three_speaker'
  | 'four_speaker'
  | 'screen_bubble'
  | 'gameplay_speakers';
export type SafeZoneOption = 'off' | 'tiktok' | 'reels' | 'shorts' | 'universal';
export type FacecamPosition = 'auto' | 'bottom_right' | 'top_right' | 'bottom_left' | 'top_left' | 'center' | 'left' | 'right';
export type FontSizeOption = 'small' | 'medium' | 'big' | 'custom';
export type TextCaseOption = 'uppercase' | 'capitalize' | 'lowercase';
export type HardwareAccelOption = 'auto' | 'nvenc' | 'amf' | 'qsv' | 'videotoolbox' | 'cpu' | 'browser_wasm' | 'client_gpu';

export interface FontItem {
  name: string;
  is_custom: boolean;
  filename?: string | null;
  url?: string | null;
}

export interface HardwareAccelInfo {
  status: string;
  active_default: string;
  recommended: string;
  gpu_name?: string | null;
  support: {
    nvenc: boolean;
    amf: boolean;
    qsv: boolean;
    videotoolbox?: boolean;
    cpu: boolean;
    recommended: string;
    gpu_name?: string | null;
  };
  options: Array<{
    id: HardwareAccelOption;
    label: string;
    sub: string;
    available: boolean;
  }>;
}

export interface RenderSettings {
  renderEngine?: 'server' | 'client';
  aspectRatio: AspectRatioOption;
  backgroundStyle: BackgroundStyle;
  enableFaceTracking: boolean;
  streamerPreset: StreamerPreset;
  facecamPosition?: FacecamPosition;
  faceBox?: { found?: boolean; cx: number; cy: number; w?: number; h?: number; type?: string };
  titleText?: string;
  titlePrefix?: string;
  titleSuffix?: string;
  fileNamePrefix?: string;
  fileNameSuffix?: string;
  titlePosition: TitlePosition;
  titleDuration?: TitleDurationOption;
  titleFont?: CaptionFont;
  titleFontSize?: FontSizeOption;
  titleFontSizePx?: number;
  titleTextCase?: TextCaseOption;
  subtitlesEnabled?: boolean;
  captionStyle: CaptionStyle;
  captionFont: CaptionFont;
  fontSize: FontSizeOption;
  fontSizePx?: number;
  textCase: TextCaseOption;
  titleYPercent?: number;
  titleXPercent?: number;
  cropXPercent?: number;
  subtitleYPercent?: number;
  subtitleOffsetSeconds?: number;
  /** Word timings for subtitles: Whisper per clip (default) or the video's captions (faster). */
  subtitleSource?: 'whisper' | 'captions';
  subtitlePositionMode?: SubtitlePositionMode;
  subtitleCenterYPercent?: number;
  /** Keeps titles / captions out of the TikTok / Reels / Shorts UI bands (vertical margins only). */
  safeZone?: SafeZoneOption;
  /** Editing options below are applied by the server (FFmpeg) renderer only. */
  removePauses?: boolean;
  removeFillers?: boolean;
  punchZoom?: boolean;
  zoomStrength?: number;
  audioCleanup?: AudioCleanupLevel;
  /** Hook intro card style (text is computed per clip as `hook_intro_text`) and cold open; server renderer. */
  hookIntroStyle?: 'off' | 'quote' | 'title' | 'teaser' | 'headline' | 'narrative' | 'custom';
  blurBystanders?: boolean;
  endQuestion?: boolean;
  hookVideoMode?: 'off' | 'random' | 'pick';
  hookVideoProject?: string;
  hookVideoFile?: string;
  hookVideoMaxSec?: number;
  outroVideoProject?: string;
  outroVideoFile?: string;
  narrativeSeconds?: number;
  brandAccount?: string;
  hookIntroSeconds?: number;
  coldOpen?: boolean;
  coldOpenSeconds?: number;
  /** Multi-ratio export: also render every clip in these ratios (server renderer). */
  extraAspectRatios?: AspectRatioOption[];
  /** Tidy clip edges (first/last complete word, no shot flash); server renderer, default on. */
  smartTrim?: boolean;
  autoSplit?: boolean;
  /** 9:16: tiles by head count per camera shot (1 -> crop, 2/3 -> stacked, 4 -> 2x2 grid). */
  smartSplit?: boolean;
  speakerColors?: boolean;
  speakerBadges?: boolean;
  speakerBadgeSide?: 'left' | 'right';
  speakerBadgeY?: number;
  gameplayCamsTop?: boolean;
  lyricsText?: string;
  censorProfanity?: boolean;
  translateCaptions?: string;
  normalizeLoudness?: boolean;
  duckMusic?: boolean;
  handleEnabled?: boolean;
  handleText?: string;
  handleSize?: number;
  handleOpacity?: number;
  handleX?: number;
  handleY?: number;
  progressBar?: boolean;
  loopEnding?: boolean;
  firstFrameCover?: boolean;
  endTeaser?: boolean;
  seriesMode?: boolean;
  autoCover?: boolean;
  abVariants?: boolean;
  transitionWhoosh?: boolean;
  brollSource?: 'library' | 'ai' | 'both';
  aiKeywords?: boolean;
  aiPunchZoom?: boolean;
  aiBroll?: boolean;
  aiSfx?: boolean;
  selectedClips: ViralClip[];
  // Background Music
  bgmEnabled?: boolean;
  bgmFilePath?: string;
  bgmFileName?: string;
  bgmVolume?: number; // 0 to 100%
  bgmStartOffset?: number; // seconds from start of audio track
  // Hook SFX
  hookSfxEnabled?: boolean;
  hookSfxFilePath?: string;
  hookSfxFileName?: string;
  hookSfxVolume?: number; // 0 to 150%
  // Raw Audio / Voice Boost
  originalAudioVolume?: number; // 0 to 200%
  // Watermark
  watermarkEnabled?: boolean;
  watermarkType?: 'image' | 'text';
  watermarkFilePath?: string;
  watermarkUrl?: string;
  watermarkText?: string;
  watermarkSize?: number; // 5 to 50%
  watermarkOpacity?: number; // 10 to 100%
  watermarkX?: number; // 0 to 100%
  watermarkY?: number; // 0 to 100%
  // Hardware Acceleration / Video Encoder
  hardwareAccel?: HardwareAccelOption;
  // Multi-Segment Merged Highlight Video
  renderMode?: 'separate' | 'merged';
  compilationTitle?: string;
}

export type RenderStepKey = 'fetch_source' | 'slice_clip' | 'prep_assets' | 'rendering_gpu' | 'finalizing';

export interface SourcePrepProgress {
  status: 'idle' | 'checking' | 'downloading' | 'ready' | 'error';
  video_id?: string;
  progress_percent: number;
  downloaded?: string;
  total?: string;
  speed?: string;
  eta?: string;
  detail?: string;
  error_message?: string;
}

export interface RenderClipStatus {
  clip_index: number;
  title: string;
  base_title?: string;
  status: 'pending' | 'downloading' | 'transcribing' | 'tracking' | 'rendering' | 'completed' | 'error' | 'cancelled';
  progress_percent: number;
  // Step-by-step pipeline tracking
  current_step?: number;         // 1, 2, 3, or 4
  total_steps?: number;          // Default: 4
  step_key?: RenderStepKey;
  step_name?: string;
  step_progress?: number;        // Sub-progress 0 - 100%
  step_detail?: string;          // Informative live ticker message
  elapsed_sec?: number;
  eta_sec?: number;
  download_url?: string;
  cover_url?: string;
  proof_url?: string;
  /** Earlier render that looks the same (marketplaces reject near-identical clips). */
  similar_to?: { title?: string; file?: string; created?: number; score: number; same_batch?: boolean };
  error_message?: string;
  error?: string;
}

export interface BatchRenderProgress {
  batch_id: string;
  total_clips: number;
  current_clip_index: number;
  overall_status: 'running' | 'completed' | 'error' | 'cancelled' | 'cancelling';
  zip_url?: string;
  error_message?: string;
  warning_message?: string;
  source_prep?: SourcePrepProgress;
  clips: RenderClipStatus[];
}
