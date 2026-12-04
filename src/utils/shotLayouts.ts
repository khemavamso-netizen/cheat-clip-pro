/**
 * The user's layout choice per camera shot of a clip (Studio → Layout → "Layout per shot"), kept per clip
 * (video + start/end) and sent with the clip when it is rendered. Times are clip-local seconds.
 */
export type ShotLayoutMode = 'auto' | 'single' | 'split';
export interface ShotLayout { start: number; end: number; mode: ShotLayoutMode; cx?: number }

const KEY = 'cheatclip_shot_layouts_v1';
const clipKey = (videoId: string, start: number, end: number) => `${videoId}|${start.toFixed(2)}|${end.toFixed(2)}`;

function load(): Record<string, ShotLayout[]> {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '{}');
    return raw && typeof raw === 'object' ? raw : {};
  } catch {
    return {};
  }
}

export function getShotLayouts(videoId: string, start: number, end: number): ShotLayout[] {
  return load()[clipKey(videoId, start, end)] || [];
}

export function setShotLayouts(videoId: string, start: number, end: number, list: ShotLayout[]) {
  const all = load();
  const k = clipKey(videoId, start, end);
  const kept = list.filter((l) => l.mode !== 'auto');
  if (kept.length) all[k] = kept; else delete all[k];
  const keys = Object.keys(all);
  if (keys.length > 300) delete all[keys[0]];
  try { localStorage.setItem(KEY, JSON.stringify(all)); } catch { /* storage full */ }
}
