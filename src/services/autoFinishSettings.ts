export const AUTO_FINISH_COUNT_OPTIONS = [1, 3, 5];

export const AUTO_FINISH_COUNT_KEY = 'cheat_clip_auto_finish_count';
export const AUTO_FINISH_AFTER_KEY = 'cheat_clip_auto_finish_after_analysis';

export function getSavedAutoFinishCount(): number {
  try {
    const n = Number(localStorage.getItem(AUTO_FINISH_COUNT_KEY));
    return AUTO_FINISH_COUNT_OPTIONS.includes(n) ? n : 3;
  } catch {
    return 3;
  }
}

export function getAutoFinishAfterAnalysis(): boolean {
  try { return localStorage.getItem(AUTO_FINISH_AFTER_KEY) === '1'; } catch { return false; }
}

/** Target platform for one-click videos; picks the matching UI safe zone. */
export type AutoFinishPlatform = 'tiktok' | 'instagram' | 'all';
export const AUTO_FINISH_PLATFORM_KEY = 'cheat_clip_auto_finish_platform';
export const PLATFORM_SAFE_ZONE: Record<AutoFinishPlatform, 'tiktok' | 'reels' | 'universal'> = {
  tiktok: 'tiktok',
  instagram: 'reels',
  all: 'universal',
};

export function getSavedAutoFinishPlatform(): AutoFinishPlatform {
  try {
    const v = localStorage.getItem(AUTO_FINISH_PLATFORM_KEY);
    return v === 'tiktok' || v === 'instagram' || v === 'all' ? v : 'all';
  } catch {
    return 'all';
  }
}
