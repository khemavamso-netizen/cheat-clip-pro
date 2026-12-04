/** One entry of the server's framing timeline (clip-local seconds). */
export interface FramingShot {
  start: number;
  end: number;
  cx: number;
  cy?: number;
  /** Same camera, new speaker: glide to this position instead of jumping (camera cuts stay cuts). */
  ease?: boolean;
  /** Two people trading lines: left person on top, right person at the bottom (9:16 only). */
  split?: { top: { cx: number; cy: number }; bottom: { cx: number; cy: number } };
  /** Stacked tiles for 2-3 people in one shot (left-to-right in the source = top-to-bottom). */
  tiles?: { cx: number; cy: number }[];
  /** 4 tiles from a two-row video-call grid: each tile is cropped inside its own cell. */
  grid?: boolean;
  /** Same person across cameras, 0 = first seen. */
  speaker?: number;
}

/** Must match SPEAKER_COLORS in backend/video/shot_framing.py (speaker 0 keeps the style highlight). */
export const SPEAKER_COLORS = ['#38BDF8', '#F472B6', '#A3E635'];

/** Caption highlight override for whoever is framed at `sec`, or undefined for speaker 0 / unknown. */
export function speakerHighlightAt(shots: FramingShot[], sec: number): string | undefined {
  const ids = new Set(shots.map((s) => s.speaker).filter((v) => typeof v === 'number'));
  if (ids.size < 2) return undefined;
  const spk = framingShotAt(shots, sec)?.speaker;
  return spk ? SPEAKER_COLORS[(spk - 1) % SPEAKER_COLORS.length] : undefined;
}

/** Must match SPLIT_CROP_H in backend/video/shot_framing.py. */
export const SPLIT_CROP_H = 0.72;

export function framingShotAt(shots: FramingShot[], sec: number): FramingShot | null {
  if (!shots.length) return null;
  return shots.find((s) => sec < s.end) ?? shots[shots.length - 1];
}

/** Source rectangle (x, y, w, h in px) for one half of a split frame, same geometry as the ffmpeg graph. */
export function splitSourceRect(vw: number, vh: number, face: { cx: number; cy: number }) {
  const h = vh * SPLIT_CROP_H;
  const w = Math.min(vw, h * 9 / 8);
  const x = Math.max(0, Math.min(vw - w, vw * face.cx - w / 2));
  const y = Math.max(0, Math.min(vh - h, vh * face.cy - h * 0.38));
  return { x, y, w, h };
}

/** Must match PAN_SEC in backend/video/shot_framing.py. */
export const PAN_SEC = 0.4;

/** Horizontal face centre (0..1) at `sec`, with the same cosine glide the server renderer uses. */
export function framingCxAt(shots: FramingShot[], sec: number): number {
  if (!shots.length) return 0.5;
  const idx = shots.findIndex((s) => sec < s.end);
  const i = idx === -1 ? shots.length - 1 : idx;
  const shot = shots[i];
  if (shot.ease && i > 0) {
    const pan = Math.min(PAN_SEC, Math.max(0.05, shot.end - shot.start));
    const x = (sec - shot.start) / pan;
    if (x >= 0 && x < 1) {
      const from = shots[i - 1].cx;
      return from + (shot.cx - from) * (1 - Math.cos(Math.PI * x)) / 2;
    }
  }
  return shot.cx;
}

/** Must match TILE_CROP_H / TILE_ASPECT in backend/video/shot_framing.py. */
const TILE_CROP_H: Record<number, number> = { 2: 0.72, 3: 0.52, 4: 0.6 };
const TILE_ASPECT: Record<number, number> = { 2: 9 / 8, 3: 27 / 16, 4: 9 / 16 };

/** Source rectangle for tile i of a k-tile stack (same geometry as the ffmpeg graph). */
export function tileSourceRect(vw: number, vh: number, face: { cx: number; cy: number }, k: number, grid = false) {
  if (grid) {
    // video-call grid source (GRID_CROP_H): stay inside the face's own cell
    const inset = 0.012; // GRID_INSET
    const h = vh * (0.5 - 2 * inset);
    const w = Math.min(vw * (0.5 - 2 * inset), h * (TILE_ASPECT[4] ?? 9 / 16));
    const cellX = vw * ((face.cx >= 0.5 ? 0.5 : 0) + inset);
    const x = Math.max(cellX, Math.min(cellX + vw * (0.5 - 2 * inset) - w, vw * face.cx - w / 2));
    return { x, y: vh * ((face.cy >= 0.5 ? 0.5 : 0) + inset), w, h };
  }
  const h = vh * (TILE_CROP_H[k] ?? 0.72);
  const w = Math.min(vw, h * (TILE_ASPECT[k] ?? 9 / 8));
  const x = Math.max(0, Math.min(vw - w, vw * face.cx - w / 2));
  const y = Math.max(0, Math.min(vh - h, vh * face.cy - h * 0.38));
  return { x, y, w, h };
}

/** The user's per-shot layout choice (Studio → Layout), as stored by utils/shotLayouts. */
export interface LayoutOverride { start: number; end: number; mode: 'auto' | 'single' | 'split'; cx?: number; top?: number; bottom?: number }

/**
 * Mirrors apply_layout_overrides() in shot_framing.py, so the preview and the browser renderer show the
 * layouts the user picked exactly as the server render will. A shot changes when its middle falls inside an
 * override's range. Pure function.
 */
export function applyLayoutOverrides(shots: FramingShot[], overrides: LayoutOverride[]): FramingShot[] {
  if (!overrides.length) return shots;
  const knownPair = shots.find((s) => s.split)?.split ?? null;
  return shots.map((s) => {
    const mid = (s.start + s.end) / 2;
    const ov = overrides.find((o) => o.start <= mid && mid < o.end);
    if (!ov || ov.mode === 'auto') return s;
    const n: FramingShot = { ...s };
    if (ov.mode === 'single') {
      delete n.split; delete n.tiles; delete n.grid; delete n.ease;
      if (typeof ov.cx === 'number') n.cx = Math.round(Math.max(0, Math.min(1, ov.cx)) * 1000) / 1000;
      return n;
    }
    const cy = s.cy ?? 0.35;
    let pair: [number, number] | null = null;
    if (typeof ov.top === 'number' && typeof ov.bottom === 'number') pair = [ov.top, ov.bottom];
    else if (s.split) pair = [s.split.top.cx, s.split.bottom.cx];
    else if (knownPair) pair = [knownPair.top.cx, knownPair.bottom.cx];
    if (!pair) return s;
    const tiles = [...pair].sort((a, b) => a - b).map((cx) => ({ cx: Math.round(cx * 1000) / 1000, cy: Math.round(cy * 1000) / 1000 }));
    delete n.grid;
    return { ...n, cx: Math.round(((tiles[0].cx + tiles[1].cx) / 2) * 1000) / 1000, tiles, split: { top: tiles[0], bottom: tiles[1] } };
  });
}

/** Mirrors grid_stack() in shot_framing.py: cell-bound 4-tile crops only when every 4-tile shot is a grid. */
export function gridStack(shots: FramingShot[]): boolean {
  const four = shots.filter((s) => (s.tiles?.length ?? 0) === 4);
  return four.length > 0 && four.every((s) => s.grid);
}

/**
 * Draws one 9:16 frame of a shot-framed clip onto a W x H canvas (1080x1920 in the renderer, smaller in the
 * Studio preview), with the same geometry as the ffmpeg graph: 4 tiles -> 2x2 grid, 2-3 -> stacked tiles,
 * otherwise a full 9:16 crop centred on `cx`. Shared by the browser renderer and the preview, so both match.
 */
export function drawShotFrame(
  ctx: CanvasRenderingContext2D, video: CanvasImageSource & { videoWidth: number; videoHeight: number },
  shot: FramingShot | null, cx: number, grid: boolean, W = 1080, H = 1920,
) {
  const vw = video.videoWidth;
  const vh = video.videoHeight;
  if (!vw || !vh) return;
  const sx = W / 1080;
  const sy = H / 1920;
  const tiles = shot?.tiles?.length ? shot.tiles : shot?.split ? [shot.split.top, shot.split.bottom] : [];
  ctx.fillStyle = 'rgba(0,0,0,0.85)';
  if (tiles.length === 4) {
    tiles.forEach((f, i) => {
      const r = tileSourceRect(vw, vh, f, 4, grid);
      ctx.drawImage(video, r.x, r.y, r.w, r.h, (i % 2) * 540 * sx, Math.floor(i / 2) * 960 * sy, 540 * sx, 960 * sy);
    });
    ctx.fillRect(537 * sx, 0, 6 * sx, H);
    ctx.fillRect(0, 957 * sy, W, 6 * sy);
  } else if (tiles.length >= 2) {
    const th = 1920 / tiles.length;
    tiles.forEach((f, i) => {
      const r = tileSourceRect(vw, vh, f, tiles.length);
      ctx.drawImage(video, r.x, r.y, r.w, r.h, 0, i * th * sy, W, th * sy);
    });
    for (let j = 1; j < tiles.length; j++) ctx.fillRect(0, (j * th - 3) * sy, W, 6 * sy);
  } else {
    const cropW = Math.min(vw, vh * 9 / 16);
    const cropX = Math.max(0, Math.min(vw - cropW, vw * cx - cropW / 2));
    ctx.drawImage(video, cropX, 0, cropW, vh, 0, 0, W, H);
  }
}
