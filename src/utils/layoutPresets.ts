import type { StreamerPreset } from '../types';

/**
 * Podcast / interview / screen-share layouts added after analysing clipper tools (Opus Clip, Quso, Vizard).
 * They always fill the 1080x1920 canvas, so the aspect-ratio selector is ignored for them.
 *
 *  - two_speaker   : two people side by side in the source -> stacked tiles (1080x960 each)
 *  - three_speaker : three people side by side in the source -> three stacked tiles (1080x640 each)
 *  - four_speaker  : 2x2 grid in the source (Zoom-style) -> 2x2 grid of portrait tiles (540x960 each)
 *  - screen_bubble : screen on top, speaker (facecam) in a circular bubble below
 *
 * Geometry mirrors backend/video/multi_layouts.py - keep both in sync.
 */
export const MULTI_SPEAKER_PRESETS: StreamerPreset[] = ['two_speaker', 'three_speaker', 'four_speaker'];
export const NEW_LAYOUT_PRESETS: StreamerPreset[] = [...MULTI_SPEAKER_PRESETS, 'screen_bubble', 'gameplay_speakers'];

/** Presets whose facecam defaults to the bottom-right corner. */
export const FACECAM_PRESETS: StreamerPreset[] = ['split_top_cam', 'pip_corner', 'screen_bubble'];

export const isNewLayout = (preset?: string): boolean => NEW_LAYOUT_PRESETS.includes((preset || 'none') as StreamerPreset);
export const isFacecamPreset = (preset?: string): boolean => FACECAM_PRESETS.includes((preset || 'none') as StreamerPreset);

/** Default title / subtitle positions (percent of canvas height) for the new layouts. */
export const LAYOUT_DEFAULT_POSITIONS: Record<string, { titleY: number; subtitleY: number }> = {
  two_speaker: { titleY: 4.5, subtitleY: 18.0 },
  three_speaker: { titleY: 4.5, subtitleY: 18.0 },
  four_speaker: { titleY: 4.5, subtitleY: 18.0 },
  screen_bubble: { titleY: 7.0, subtitleY: 14.0 },
  gameplay_speakers: { titleY: 4.5, subtitleY: 46.0 },
};

// screen_bubble geometry on the 1080x1920 canvas
export const SCREEN_BUBBLE = {
  screenY: 400,
  screenW: 1080,
  screenH: 608,
  bubbleD: 480,
  bubbleX: 300,
  bubbleY: 1060,
  ring: 8,
} as const;

/** Returns the aspect ratio that will actually be rendered for a preset (new layouts force 9:16). */
export function effectiveAspectRatio<T extends string>(aspectRatio: T, preset?: string): T | '9:16' {
  return isNewLayout(preset) ? '9:16' : aspectRatio;
}

const BG_BLUR_FILTER =
  'scale=360:640:force_original_aspect_ratio=increase,crop=360:640,boxblur=12:2,' +
  'scale=1080:1920:flags=lanczos,eq=saturation=1.2:contrast=1.05';

const tileFilter = (cw: string, ch: string, x: string, y: string, w: number, h: number, label: string) =>
  `crop='${cw}':'${ch}':'${x}':'${y}',scale=${w}:${h}:flags=lanczos[${label}]`;

/**
 * ffmpeg filtergraph for the new layouts (used by the ffmpeg.wasm renderer). Port of
 * backend/video/multi_layouts.py: keep both in sync. Input is `inLabel` (e.g. `[0:v]`), output label is `[v]`.
 * NOTE: screen_bubble relies on the `geq` filter, which has not been verified in the ffmpeg.wasm core build.
 */
export function buildNewLayoutFilter(
  preset: string,
  opts: { blurred: boolean; faceCx: number; faceCy: number; inLabel?: string }
): string | null {
  const inp = opts.inLabel ?? '[0:v]';
  if (preset === 'two_speaker') {
    const cw = 'min(iw/2,ih*9/8)';
    const ch = `${cw}*8/9`;
    const y = 'max(0,min(ih-oh,ih*0.42-oh/2))';
    return `${inp}split=2[sa][sb];` +
      `[sa]${tileFilter(cw, ch, 'iw*0.25-ow/2', y, 1080, 960, 'ta')};` +
      `[sb]${tileFilter(cw, ch, 'iw*0.75-ow/2', y, 1080, 960, 'tb')};` +
      `[ta][tb]vstack=inputs=2[v]`;
  }
  if (preset === 'three_speaker') {
    const cw = 'min(iw/3,ih*27/16)';
    const ch = `${cw}*16/27`;
    const y = 'max(0,min(ih-oh,ih*0.42-oh/2))';
    return `${inp}split=3[sa][sb][sc];` +
      `[sa]${tileFilter(cw, ch, 'iw/6-ow/2', y, 1080, 640, 'ta')};` +
      `[sb]${tileFilter(cw, ch, 'iw*3/6-ow/2', y, 1080, 640, 'tb')};` +
      `[sc]${tileFilter(cw, ch, 'iw*5/6-ow/2', y, 1080, 640, 'tc')};` +
      `[ta][tb][tc]vstack=inputs=3[v]`;
  }
  if (preset === 'four_speaker') {
    const ch = 'min(ih/2,iw/2*16/9)';
    const cw = `${ch}*9/16`;
    return `${inp}split=4[sa][sb][sc][sd];` +
      `[sa]${tileFilter(cw, ch, 'iw*0.25-ow/2', 'ih*0.25-oh/2', 540, 960, 'ta')};` +
      `[sb]${tileFilter(cw, ch, 'iw*0.75-ow/2', 'ih*0.25-oh/2', 540, 960, 'tb')};` +
      `[sc]${tileFilter(cw, ch, 'iw*0.25-ow/2', 'ih*0.75-oh/2', 540, 960, 'tc')};` +
      `[sd]${tileFilter(cw, ch, 'iw*0.75-ow/2', 'ih*0.75-oh/2', 540, 960, 'td')};` +
      `[ta][tb]hstack=inputs=2[row_top];[tc][td]hstack=inputs=2[row_bot];[row_top][row_bot]vstack=inputs=2[v]`;
  }
  if (preset === 'screen_bubble') {
    const { screenY, bubbleD, bubbleX, bubbleY, ring } = SCREEN_BUBBLE;
    const cx = Math.max(0.05, Math.min(0.95, opts.faceCx)).toFixed(3);
    const cy = Math.max(0.05, Math.min(0.95, opts.faceCy)).toFixed(3);
    const camSide = 'min(ih,min(iw,max(240,ih*0.45)))';
    const circle = 'if(lte(hypot(X-W/2+0.5,Y-H/2+0.5),W/2),255,0)';
    const ringD = bubbleD + 2 * ring;
    const bg = opts.blurred
      ? `[bg_raw]${BG_BLUR_FILTER}[bg_canvas]`
      : `[bg_raw]drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill,scale=1080:1920[bg_canvas]`;
    return `${inp}split=4[bg_raw][screen_raw][cam_raw][ring_raw];` + bg + ';' +
      `[screen_raw]crop='min(iw,ih*16/9)':'min(ih,iw*9/16)':'(iw-min(iw,ih*16/9))/2':'(ih-min(ih,iw*9/16))/2',scale=1080:608:flags=lanczos[screen_box];` +
      `[cam_raw]crop='${camSide}':'${camSide}':'max(0,min(iw-ow,iw*${cx}-ow/2))':'max(0,min(ih-oh,ih*${cy}-oh/2))',` +
      `scale=${bubbleD}:${bubbleD}:flags=lanczos,format=yuva420p,geq=lum='p(X,Y)':cb='p(X,Y)':cr='p(X,Y)':a='${circle}'[bubble];` +
      `[ring_raw]scale=${ringD}:${ringD},format=yuva420p,geq=lum=235:cb=128:cr=128:a='${circle}'[ring];` +
      `[bg_canvas][screen_box]overlay=0:${screenY}[with_screen];` +
      `[with_screen][ring]overlay=${bubbleX - ring}:${bubbleY - ring}[with_ring];` +
      `[with_ring][bubble]overlay=${bubbleX}:${bubbleY}[v]`;
  }
  return null;
}
