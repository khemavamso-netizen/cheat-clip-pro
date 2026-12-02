import type { SafeZoneOption } from '../types';

export interface SafeZoneMargins {
  top: number;
  bottom: number;
  left: number;
  right: number;
}

export const CANVAS_W = 1080;
export const CANVAS_H = 1920;

/**
 * Platform UI safe zones on a 1080x1920 canvas (pixels).
 * Source: adaptlypost.com "Social media safe zones 2026 complete guide" (secondary source - platforms mostly
 * publish safe-zone guidance for ads, and organic UI changes by app version / device).
 * 'universal' is the 900x1400 box that is safe on all three apps.
 * Mirrors backend/video/safe_zones.py - keep both in sync. Only top / bottom are enforced for now.
 */
export const SAFE_ZONES: Record<Exclude<SafeZoneOption, 'off'>, SafeZoneMargins> = {
  tiktok: { top: 108, bottom: 320, left: 60, right: 120 },
  reels: { top: 210, bottom: 310, left: 0, right: 84 },
  shorts: { top: 120, bottom: 300, left: 0, right: 96 },
  universal: { top: 260, bottom: 260, left: 90, right: 90 },
};

export const SAFE_ZONE_OPTIONS: SafeZoneOption[] = ['off', 'tiktok', 'reels', 'shorts', 'universal'];

const MARGIN = 12;

export function getSafeZone(name?: SafeZoneOption | string): SafeZoneMargins | null {
  const key = (name || 'off').toString().toLowerCase();
  return (SAFE_ZONES as Record<string, SafeZoneMargins>)[key] || null;
}

/** Title is top-anchored: keep its top edge out of the platform's top UI band. Values in canvas pixels. */
export function clampTitleTopPx(titleTopPx: number, name?: SafeZoneOption | string): number {
  const zone = getSafeZone(name);
  return zone ? Math.max(titleTopPx, zone.top + MARGIN) : titleTopPx;
}

/**
 * Subtitle clamp in canvas pixels.
 * bottom mode: `y` is the text's bottom edge; center mode: `y` is its vertical centre.
 */
export function clampSubtitleYPx(
  y: number,
  name: SafeZoneOption | string | undefined,
  centerAnchored: boolean,
  textHeightPx: number,
  canvasHeight: number = CANVAS_H
): number {
  const zone = getSafeZone(name);
  if (!zone) return y;
  const half = Math.round(textHeightPx / 2);
  const low = centerAnchored ? zone.top + MARGIN + half : zone.top + MARGIN + textHeightPx;
  const high = centerAnchored ? canvasHeight - zone.bottom - MARGIN - half : canvasHeight - zone.bottom - MARGIN;
  if (low > high) return y;
  return Math.max(low, Math.min(high, y));
}
