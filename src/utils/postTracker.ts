import type { CampaignPreset, PostPlatformId } from './campaignPresets';
import type { ClipFeatures } from './performance';

/**
 * Posted clips and their marketplace deadlines: submit the link before `claimBy`, keep the post public
 * until `keepPublicUntil`. Stored in this browser only.
 */
export interface PostedClip {
  id: string;
  title: string;
  file?: string;
  platform: PostPlatformId;
  campaign?: string;
  postedAt: number;
  claimBy?: number;
  keepPublicUntil?: number;
  claimed: boolean;
  /** Views the clip got (entered by the user) and the style it was made with: used to learn what works. */
  views?: number;
  features?: ClipFeatures;
}

const KEY = 'cheatclip_posted_clips_v1';
const CAPTION_KEY = 'cheatclip_last_captions_v1';

/** The caption last copied for a clip (its hashtags are recorded when the clip is marked as posted). */
export function rememberCaption(title: string, text: string) {
  try {
    const all = JSON.parse(localStorage.getItem(CAPTION_KEY) || '{}');
    all[title.slice(0, 80)] = text;
    const keys = Object.keys(all);
    if (keys.length > 300) delete all[keys[0]];
    localStorage.setItem(CAPTION_KEY, JSON.stringify(all));
  } catch { /* ignore */ }
}

export function captionFor(title: string): string {
  try {
    const all: Record<string, string> = JSON.parse(localStorage.getItem(CAPTION_KEY) || '{}');
    const t = title.toLowerCase();
    const key = Object.keys(all).find((k) => t.includes(k.toLowerCase().slice(0, 30)) || k.toLowerCase().includes(t.slice(0, 30)));
    return key ? all[key] : '';
  } catch {
    return '';
  }
}

const tagsIn = (text: string) => [...new Set((text.match(/#[\p{L}\p{N}_]+/gu) || []).map((x) => x.toLowerCase()))];

export function getPosted(): PostedClip[] {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '[]');
    return Array.isArray(raw) ? raw : [];
  } catch {
    return [];
  }
}

function save(list: PostedClip[]) {
  try {
    localStorage.setItem(KEY, JSON.stringify(list.slice(-200)));
  } catch {
    /* storage unavailable */
  }
  window.dispatchEvent(new Event('cheatclip-posted-changed'));
}

export function markPosted(title: string, file: string | undefined, platform: PostPlatformId, campaign: CampaignPreset | null,
  features?: ClipFeatures, at = Date.now()): PostedClip {
  const entry: PostedClip = {
    id: `post_${at.toString(36)}${Math.random().toString(36).slice(2, 6)}`,
    title,
    file,
    platform,
    campaign: campaign?.name,
    postedAt: at,
    claimBy: campaign?.claimWindowMin ? at + campaign.claimWindowMin * 60_000 : undefined,
    keepPublicUntil: campaign?.retentionDays ? at + campaign.retentionDays * 86_400_000 : undefined,
    claimed: false,
    features: features ? { ...features, hashtags: features.hashtags || tagsIn(captionFor(title)) } : undefined,
  };
  save([...getPosted(), entry]);
  return entry;
}

export function updatePosted(id: string, patch: Partial<PostedClip>) {
  save(getPosted().map((p) => (p.id === id ? { ...p, ...patch } : p)));
}

export function removePosted(id: string) {
  save(getPosted().filter((p) => p.id !== id));
}

/** "2j 14m", "35m", "3h" style countdown; negative = passed. */
export function formatLeft(ms: number, lang: 'id' | 'en' = 'id'): string {
  const abs = Math.abs(ms);
  const d = Math.floor(abs / 86_400_000);
  const h = Math.floor((abs % 86_400_000) / 3_600_000);
  const m = Math.floor((abs % 3_600_000) / 60_000);
  const parts = d ? [`${d}${lang === 'id' ? 'h' : 'd'}`, `${h}${lang === 'id' ? 'j' : 'h'}`] : h ? [`${h}${lang === 'id' ? 'j' : 'h'}`, `${m}m`] : [`${m}m`];
  return parts.join(' ');
}
