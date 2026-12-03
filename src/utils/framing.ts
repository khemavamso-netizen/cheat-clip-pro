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
export function tileSourceRect(vw: number, vh: number, face: { cx: number; cy: number }, k: number) {
  const h = vh * (TILE_CROP_H[k] ?? 0.72);
  const w = Math.min(vw, h * (TILE_ASPECT[k] ?? 9 / 8));
  const x = Math.max(0, Math.min(vw - w, vw * face.cx - w / 2));
  const y = Math.max(0, Math.min(vh - h, vh * face.cy - h * 0.38));
  return { x, y, w, h };
}
