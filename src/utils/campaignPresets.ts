// Campaign presets (e.g. Clippo briefs) kept in the browser's localStorage.
export interface CampaignPreset {
  id: string;
  name: string;
  brief: string;
  minDuration: number | null;
  maxDuration: number | null;
  hashtags: string;      // free text, "#a #b" or "a, b"
  tagAccounts: string;   // free text, "@a @b"
  ctaText: string;
  ctaSeconds: number;
  logoDataUrl?: string;  // small logo kept as data URL (uploaded to the server only at render time)
}

const LIST_KEY = 'cheat_clip_campaign_presets';
const ACTIVE_KEY = 'cheat_clip_campaign_active';

export const newPreset = (): CampaignPreset => ({
  id: `camp_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`,
  name: '',
  brief: '',
  minDuration: null,
  maxDuration: null,
  hashtags: '',
  tagAccounts: '',
  ctaText: '',
  ctaSeconds: 3,
});

export function loadPresets(): CampaignPreset[] {
  try {
    const raw = localStorage.getItem(LIST_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((p) => p && typeof p.id === 'string') : [];
  } catch {
    return [];
  }
}

export function savePresets(list: CampaignPreset[]): boolean {
  try {
    localStorage.setItem(LIST_KEY, JSON.stringify(list));
    return true;
  } catch {
    return false; // quota exceeded (e.g. very large logo)
  }
}

export function getActiveId(): string {
  try { return localStorage.getItem(ACTIVE_KEY) || ''; } catch { return ''; }
}

export function setActiveId(id: string) {
  try {
    if (id) localStorage.setItem(ACTIVE_KEY, id); else localStorage.removeItem(ACTIVE_KEY);
  } catch { /* ignore */ }
}

export function getActivePreset(): CampaignPreset | null {
  const id = getActiveId();
  if (!id) return null;
  return loadPresets().find((p) => p.id === id) || null;
}

const splitList = (s: string) => s.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean);

/** Payload for POST /api/analyze (`campaign` field). */
export function toAnalyzeCampaign(p: CampaignPreset | null) {
  if (!p) return undefined;
  return {
    name: p.name || undefined,
    brief: p.brief.trim() || undefined,
    min_duration: p.minDuration ?? undefined,
    max_duration: p.maxDuration ?? undefined,
    hashtags: splitList(p.hashtags),
    tag_accounts: splitList(p.tagAccounts),
  };
}

export function durationWarning(durationSec: number, p: CampaignPreset | null): '' | 'too_short' | 'too_long' {
  if (!p) return '';
  if (p.minDuration && durationSec < p.minDuration - 0.5) return 'too_short';
  if (p.maxDuration && durationSec > p.maxDuration + 0.5) return 'too_long';
  return '';
}

/** Uploads the preset logo (if any) via the existing watermark endpoint; returns server file path or null. */
export async function uploadPresetLogo(p: CampaignPreset): Promise<string | null> {
  if (!p.logoDataUrl) return null;
  try {
    const blob = await (await fetch(p.logoDataUrl)).blob();
    const fd = new FormData();
    fd.append('file', new File([blob], `${p.name || 'campaign'}-logo.png`, { type: blob.type || 'image/png' }));
    const res = await fetch('/api/upload-watermark', { method: 'POST', body: fd });
    if (!res.ok) return null;
    const data = await res.json();
    return data.file_path || null;
  } catch {
    return null;
  }
}
