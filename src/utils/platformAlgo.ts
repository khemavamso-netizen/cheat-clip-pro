/**
 * What TikTok, Instagram Reels and YouTube Shorts reward, turned into checks on the current Studio settings.
 * Based on the platforms' own creator guidance (2024–2026):
 *  - the first 2–3 seconds decide whether a viewer skips (IG: share of viewers past 3 s; YT: "stayed to watch";
 *    TikTok: skip rate), then watch-through / completion, then shares and sends;
 *  - Reels: reach is reduced for watermarks of other apps, borders/letterboxing, low resolution and reposts;
 *    captions or borders alone do not make reposted content original;
 *  - YouTube: reused content needs meaningful commentary / edits; the same template mass-produced is
 *    "inauthentic content"; Shorts can be up to 3 minutes;
 *  - TikTok: duplicated content is not recommended; only videos over 1 minute count for Creator Rewards.
 */
import type { PostPlatformId } from './campaignPresets';

export type AlgoPlatform = 'tiktok' | 'reels' | 'shorts';

export interface AlgoInput {
  aspectRatio: string;
  backgroundStyle: string;
  streamerPreset: string;
  safeZone: string;
  captionStyle: string;
  hookIntroStyle: string;
  coldOpen: boolean;
  smartTrim: boolean;
  removePauses: boolean;
  aiKeywords: boolean;
  aiPunchZoom: boolean;
  aiBroll: boolean;
  aiSfx: boolean;
  punchZoom: boolean;
  speakerBadges: boolean;
  progressBar: boolean;
  varyTemplates: boolean;
  normalizeLoudness: boolean;
  originalAudioVolume: number;
  watermarkEnabled: boolean;
  loopEnding: boolean;
  firstFrameCover: boolean;
  durations: number[];
}

export type CheckId =
  | 'hook' | 'deadAir' | 'fullFrame' | 'captions' | 'safeZone' | 'length' | 'rewards'
  | 'original' | 'variety' | 'audio' | 'watermark' | 'loop' | 'firstFrame';

export interface AlgoCheck { id: CheckId; ok: boolean; weight: number; detail?: string }

export const ALGO_PLATFORMS: AlgoPlatform[] = ['tiktok', 'reels', 'shorts'];

export function toAlgoPlatform(p: PostPlatformId): AlgoPlatform {
  return p === 'reels' || p === 'shorts' ? p : 'tiktok';
}

/** Editing touches that make a clip more than a cut of someone else's video. */
export function transformCount(s: AlgoInput): number {
  return [
    s.hookIntroStyle !== 'off',
    s.aiKeywords,
    s.aiPunchZoom || s.punchZoom,
    s.aiBroll,
    s.aiSfx,
    s.speakerBadges,
    s.progressBar,
    s.coldOpen,
  ].filter(Boolean).length;
}

export function checkAlgorithm(platform: AlgoPlatform, s: AlgoInput): { score: number; checks: AlgoCheck[] } {
  const durs = s.durations.filter((d) => d > 0);
  const longest = durs.length ? Math.max(...durs) : 0;
  const fills = s.aspectRatio === '9:16' || s.streamerPreset !== 'none';
  const tf = transformCount(s);
  const checks: AlgoCheck[] = [
    { id: 'hook', ok: s.hookIntroStyle !== 'off' || s.coldOpen, weight: 3 },
    { id: 'deadAir', ok: s.smartTrim || s.removePauses, weight: 2 },
    { id: 'fullFrame', ok: fills, weight: platform === 'reels' ? 3 : 2 },
    { id: 'captions', ok: s.captionStyle !== 'none', weight: 2 },
    { id: 'safeZone', ok: s.safeZone === platform || s.safeZone === 'universal', weight: 1 },
    { id: 'length', ok: durs.length === 0 || longest <= 180, weight: 2, detail: longest ? `${Math.round(longest)}s` : undefined },
    { id: 'original', ok: tf >= (platform === 'tiktok' ? 2 : 3), weight: platform === 'tiktok' ? 2 : 3, detail: String(tf) },
    { id: 'variety', ok: durs.length <= 2 || s.varyTemplates, weight: platform === 'shorts' ? 2 : 1 },
    { id: 'audio', ok: s.originalAudioVolume > 0 && s.normalizeLoudness, weight: 1 },
    // short clips get replayed: a seamless loop turns replays into watch time
    { id: 'loop', ok: s.loopEnding || (durs.length > 0 && Math.min(...durs) > 45), weight: 1 },
    // Shorts and Reels feeds show the first frame before it plays
    { id: 'firstFrame', ok: s.firstFrameCover, weight: platform === 'tiktok' ? 0 : 1 },
  ];
  if (platform === 'tiktok') checks.push({ id: 'rewards', ok: durs.length > 0 && durs.every((d) => d > 61), weight: 0 });
  if (platform === 'reels') checks.push({ id: 'watermark', ok: !s.watermarkEnabled, weight: 0 });
  const total = checks.reduce((a, c) => a + c.weight, 0);
  const got = checks.reduce((a, c) => a + (c.ok ? c.weight : 0), 0);
  return { score: total ? Math.round((got / total) * 100) : 100, checks };
}

/**
 * Settings that fix the failed checks (written into the saved Studio preferences, then the Studio reloads).
 * Only switches things on; never turns off something the user chose, except letterboxing.
 */
export function recommendedPatch(platform: AlgoPlatform, s: AlgoInput): Record<string, unknown> {
  const patch: Record<string, unknown> = {};
  if (s.hookIntroStyle === 'off' && !s.coldOpen) patch.hookIntroStyle = 'quote';
  if (!s.smartTrim) patch.smartTrim = true;
  if (s.aspectRatio !== '9:16' && s.streamerPreset === 'none') patch.aspectRatio = '9:16';
  if (s.captionStyle === 'none') patch.captionStyle = 'viral_pop';
  if (s.safeZone !== platform && s.safeZone !== 'universal') patch.safeZone = platform;
  if (transformCount(s) < 3) { patch.aiKeywords = true; patch.aiPunchZoom = true; }
  if (s.durations.length > 2) patch.varyTemplates = true;
  if (!s.normalizeLoudness) patch.normalizeLoudness = true;
  if (!s.loopEnding && s.durations.some((d) => d <= 45)) patch.loopEnding = true;
  if (!s.firstFrameCover && platform !== 'tiktok') patch.firstFrameCover = true;
  return patch;
}
