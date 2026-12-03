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
  // Marketplace rules (Clippo / Konten.com / Content Rewards briefs). All optional for older presets.
  marketplace?: Marketplace;
  platforms?: PostPlatformId[];      // where clips may be posted
  cpm?: number | null;               // pay per 1,000 views
  currency?: 'IDR' | 'USD';
  feePct?: number;                   // platform fee taken from earnings
  minViews?: number | null;          // views a clip needs before it pays
  maxViewsPerClip?: number | null;   // paid-view cap per clip
  disclosure?: string;               // '#Iklan', '#Ad', 'Paid partnership'...
  competitors?: string;              // brands that must not appear (free text)
  startDate?: string;                // YYYY-MM-DD: clips posted before this do not count
  aiAllowed?: boolean;               // false: no AI-generated visuals (AI B-roll / effects)
  requireLogo?: boolean;             // logo campaigns: the brand logo must be in the clip
  requireSound?: boolean;            // sound campaigns: the campaign song must be in the clip
  claimWindowMin?: number | null;    // submit the post link within N minutes of posting
  retentionDays?: number | null;     // keep the post public at least N days
  tagAccountsByPlatform?: Partial<Record<PostPlatformId, string>>;   // '@a' on TikTok, '@b' on Instagram...
  hookMaxPct?: number | null;        // hook (hook video + cold open) at most N % of the clip
  bannedPhrases?: string;            // words / claims that must not appear (captions, AI text, the clip itself)
  serverId?: string;                 // presets shipped by the server keep their id here
  requireOutro?: boolean;            // a closing bumper / outro video must end every clip
}

export type Marketplace = 'clippo' | 'konten' | 'contentrewards' | 'other';
export type PostPlatformId = 'tiktok' | 'reels' | 'shorts' | 'threads' | 'x';
export const POST_PLATFORM_IDS: PostPlatformId[] = ['tiktok', 'reels', 'shorts', 'threads', 'x'];

/** Defaults taken from each marketplace's public terms (Dec 2026); the brief can override them. */
export const MARKETPLACE_DEFAULTS: Record<Marketplace, Partial<CampaignPreset>> = {
  clippo: { platforms: ['tiktok', 'reels'], currency: 'IDR', feePct: 13, minViews: 1000, claimWindowMin: null, retentionDays: 180 },
  konten: { platforms: ['tiktok', 'reels', 'shorts', 'threads'], currency: 'IDR', feePct: 20, minViews: 10000, claimWindowMin: 24 * 60, retentionDays: 5 },
  contentrewards: { platforms: ['tiktok', 'reels', 'shorts', 'x'], currency: 'USD', feePct: 10, minViews: null, claimWindowMin: 30, retentionDays: 30 },
  other: { platforms: ['tiktok', 'reels', 'shorts'], currency: 'IDR', feePct: 0 },
};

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
  marketplace: 'other',
  ...MARKETPLACE_DEFAULTS.other,
  aiAllowed: true,
  disclosure: '',
  competitors: '',
  startDate: '',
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

/** Banned words / phrases, one per comma or line ("pasti cuan, dijamin untung"). */
export function bannedList(p: CampaignPreset | null): string[] {
  return (p?.bannedPhrases || '').split(/[,\n;]+/).map((x) => x.trim().replace(/^["“”']|["“”']$/g, '')).filter((x) => x.length > 1);
}

/** Banned phrases found in a text (case-insensitive, whole words). */
export function findBanned(text: string, p: CampaignPreset | null): string[] {
  const t = ` ${(text || '').toLowerCase()} `;
  return bannedList(p).filter((b) => new RegExp(`(^|[^\\p{L}\\p{N}])${b.toLowerCase().replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}([^\\p{L}\\p{N}]|$)`, 'u').test(t));
}

/** Payload for POST /api/analyze (`campaign` field). */
export function toAnalyzeCampaign(p: CampaignPreset | null) {
  if (!p) return undefined;
  return {
    name: p.name || undefined,
    brief: p.brief.trim() || undefined,
    min_duration: p.minDuration ?? undefined,
    max_duration: p.maxDuration ?? undefined,
    hashtags: splitList(p.hashtags),
    tag_accounts: accountsFor(p, 'all'),
    banned_phrases: bannedList(p),
    hook_max_pct: p.hookMaxPct ?? undefined,
    competitors: (p.competitors || '').split(',').map((x) => x.trim()).filter(Boolean),
  };
}

export function durationWarning(durationSec: number, p: CampaignPreset | null): '' | 'too_short' | 'too_long' {
  if (!p) return '';
  if (p.minDuration && durationSec < p.minDuration - 0.5) return 'too_short';
  if (p.maxDuration && durationSec > p.maxDuration + 0.5) return 'too_long';
  return '';
}

/** Uploads the preset logo (if any) via the existing watermark endpoint; returns server file path or null. */
/** Presets kept on this computer by the server (backend/data/campaign_presets.json), added once to this browser. */
export async function mergeServerPresets(): Promise<number> {
  try {
    const r = await fetch('/api/campaign-presets');
    if (!r.ok) return 0;
    const incoming: CampaignPreset[] = (await r.json()).presets || [];
    const list = loadPresets();
    const known = new Set(list.map((p) => p.serverId || p.id));
    const fresh = incoming.filter((p) => p && p.id && !known.has(p.id)).map((p) => ({ ...newPreset(), ...p, serverId: p.id }));
    if (fresh.length) savePresets([...list, ...fresh]);
    return fresh.length;
  } catch {
    return 0;
  }
}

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


/** Accounts to tag on one platform: the platform's own list when the brief gives one, else the general list. */
export function accountsFor(p: CampaignPreset | null, platform?: PostPlatformId | 'all'): string[] {
  if (!p) return [];
  const by = p.tagAccountsByPlatform || {};
  const own = platform && platform !== 'all' ? by[platform] : undefined;
  const raw = own !== undefined && own.trim() ? own
    : platform === 'all' || !platform ? [p.tagAccounts, ...Object.values(by)].filter(Boolean).join(' ') : p.tagAccounts;
  return [...new Set(splitList(raw || '').map((a) => (a.startsWith('@') ? a : '@' + a)))];
}

/** Hashtags, @mentions and the disclosure label every caption of this campaign must contain. */
export function mandatoryTags(p: CampaignPreset | null, platform?: PostPlatformId | 'all'): string[] {
  if (!p) return [];
  const tags = splitList(p.hashtags).map((h) => (h.startsWith('#') ? h : '#' + h));
  const mentions = accountsFor(p, platform);
  const disclosure = (p.disclosure || '').trim();
  return [...(disclosure ? [disclosure] : []), ...tags, ...mentions];
}

export interface Earnings { payableViews: number; gross: number; fee: number; net: number; belowMin: boolean }

/** views x CPM / 1000, capped at the paid-view limit, minus the platform fee; 0 below the minimum. */
export function estimateEarnings(views: number, p: CampaignPreset | null): Earnings | null {
  if (!p || !p.cpm) return null;
  const v = Math.max(0, views);
  const belowMin = Boolean(p.minViews && v < p.minViews);
  const payableViews = belowMin ? 0 : (p.maxViewsPerClip ? Math.min(v, p.maxViewsPerClip) : v);
  const gross = (payableViews / 1000) * p.cpm;
  const fee = gross * ((p.feePct || 0) / 100);
  return { payableViews, gross, fee, net: gross - fee, belowMin };
}

export function formatMoney(n: number, currency: 'IDR' | 'USD' = 'IDR'): string {
  return currency === 'USD' ? '$' + n.toFixed(2) : 'Rp' + Math.round(n).toLocaleString('id-ID');
}

export interface CampaignIssue { level: 'error' | 'warn'; code: string; detail?: string }

/** Rules a render would break, checked before rendering (durations, logo, sound, AI, start date). */
export function checkRenderAgainstCampaign(
  p: CampaignPreset | null,
  clips: { start_time: number; end_time: number; title?: string; text?: string }[],
  opts: { aiVisuals: boolean; hasBgm: boolean; hasOutro?: boolean; hookSeconds?: number },
): CampaignIssue[] {
  if (!p) return [];
  const out: CampaignIssue[] = [];
  for (const c of clips) {
    const w = durationWarning(c.end_time - c.start_time, p);
    if (w) out.push({ level: 'error', code: w, detail: (c.title || '').slice(0, 40) + ' (' + Math.round(c.end_time - c.start_time) + 's)' });
  }
  if (p.requireLogo && !p.logoDataUrl) out.push({ level: 'error', code: 'no_logo' });
  if (p.requireOutro && !opts.hasOutro) out.push({ level: 'error', code: 'no_outro' });
  if (p.hookMaxPct && opts.hookSeconds) {
    const shortest = Math.min(...clips.map((c) => c.end_time - c.start_time));
    const allowed = (shortest * p.hookMaxPct) / 100;
    if (opts.hookSeconds > allowed + 0.05) out.push({ level: 'warn', code: 'hook_too_long', detail: `${opts.hookSeconds}s > ${allowed.toFixed(1)}s (${p.hookMaxPct}%)` });
  }
  for (const c of clips) {
    const hits = findBanned(`${c.title || ''} ${c.text || ''}`, p);
    if (hits.length) out.push({ level: 'warn', code: 'banned_words', detail: `${(c.title || '').slice(0, 30)}: ${hits.join(', ')}` });
  }
  if (p.requireSound && !opts.hasBgm) out.push({ level: 'error', code: 'no_sound' });
  if (p.aiAllowed === false && opts.aiVisuals) out.push({ level: 'warn', code: 'ai_disabled' });
  if (!mandatoryTags(p).length) out.push({ level: 'warn', code: 'no_tags' });
  if (p.startDate && new Date(p.startDate + 'T00:00:00').getTime() > Date.now()) out.push({ level: 'warn', code: 'not_started', detail: p.startDate });
  return out;
}
