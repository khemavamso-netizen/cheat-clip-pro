import { getPosted, type PostedClip } from './postTracker';

/**
 * Learns from the user's own results: posted clips carry the style they were made with and the views they
 * got. Averages per style choice show what works on this account, and a short summary is passed to the
 * clip-picking AI on the next analysis.
 */
export interface ClipFeatures {
  captionStyle?: string;
  hookIntro?: string;
  layout?: string;
  durationSec?: number;
  aiEffects?: boolean;
  hashtags?: string[];
}

export interface Insight { label: string; value: string; avgViews: number; vsAll: number; samples: number }

const MIN_SAMPLES = 3;

function bucket(sec?: number): string | undefined {
  if (!sec) return undefined;
  if (sec < 20) return '<20s';
  if (sec < 40) return '20-40s';
  if (sec < 60) return '40-60s';
  return '60s+';
}

export function insights(list: PostedClip[] = getPosted()): { overall: number; samples: number; best: Insight[] } {
  const rated = list.filter((p) => typeof p.views === 'number' && p.views >= 0 && p.features);
  if (rated.length < MIN_SAMPLES) return { overall: 0, samples: rated.length, best: [] };
  const overall = rated.reduce((a, p) => a + (p.views || 0), 0) / rated.length;
  const dims: [string, (p: PostedClip) => string | undefined][] = [
    ['duration', (p) => bucket(p.features?.durationSec)],
    ['captionStyle', (p) => p.features?.captionStyle],
    ['hookIntro', (p) => p.features?.hookIntro],
    ['layout', (p) => p.features?.layout],
    ['platform', (p) => p.platform],
    ['aiEffects', (p) => (p.features?.aiEffects === undefined ? undefined : p.features.aiEffects ? 'on' : 'off')],
  ];
  const best: Insight[] = [];
  for (const [label, get] of dims) {
    const groups = new Map<string, number[]>();
    for (const p of rated) {
      const v = get(p);
      if (v) groups.set(v, [...(groups.get(v) || []), p.views || 0]);
    }
    if (groups.size < 2) continue;      // nothing to compare
    let top: Insight | null = null;
    for (const [value, views] of groups) {
      if (views.length < 2) continue;
      const avg = views.reduce((a, b) => a + b, 0) / views.length;
      if (!top || avg > top.avgViews) top = { label, value, avgViews: avg, vsAll: overall ? avg / overall : 1, samples: views.length };
    }
    if (top && top.vsAll >= 1.15) best.push(top);
  }
  best.sort((a, b) => b.vsAll - a.vsAll);
  return { overall, samples: rated.length, best };
}

/** Hashtags that did better than average on this account (used in at least 2 posts with views). */
export function topHashtags(list: PostedClip[] = getPosted(), max = 6): { tag: string; vsAll: number; samples: number }[] {
  const rated = list.filter((p) => typeof p.views === 'number' && (p.features?.hashtags || []).length);
  if (rated.length < MIN_SAMPLES) return [];
  const overall = rated.reduce((a, p) => a + (p.views || 0), 0) / rated.length || 1;
  const by = new Map<string, number[]>();
  for (const p of rated) for (const tag of new Set((p.features!.hashtags || []).map((t) => t.toLowerCase()))) by.set(tag, [...(by.get(tag) || []), p.views || 0]);
  return [...by.entries()].filter(([, v]) => v.length >= 2)
    .map(([tag, v]) => ({ tag, vsAll: v.reduce((a, b) => a + b, 0) / v.length / overall, samples: v.length }))
    .filter((x) => x.vsAll >= 1.15).sort((a, b) => b.vsAll - a.vsAll).slice(0, max);
}

export interface WeekSummary { posts: number; views: number; prevViews: number; rated: number; best?: PostedClip; bestPlatform?: string }

/** The last 7 days against the 7 before. */
export function weekSummary(list: PostedClip[] = getPosted(), now = Date.now()): WeekSummary {
  const wk = 7 * 86_400_000;
  const cur = list.filter((p) => p.postedAt > now - wk);
  const prev = list.filter((p) => p.postedAt <= now - wk && p.postedAt > now - 2 * wk);
  const sum = (xs: PostedClip[]) => xs.reduce((a, p) => a + (p.views || 0), 0);
  const rated = cur.filter((p) => typeof p.views === 'number');
  const best = [...rated].sort((a, b) => (b.views || 0) - (a.views || 0))[0];
  const plat = new Map<string, number[]>();
  for (const p of rated) plat.set(p.platform, [...(plat.get(p.platform) || []), p.views || 0]);
  const bestPlatform = [...plat.entries()].map(([k, v]) => [k, v.reduce((a, b) => a + b, 0) / v.length] as const).sort((a, b) => b[1] - a[1])[0]?.[0];
  return { posts: cur.length, views: sum(cur), prevViews: sum(prev), rated: rated.length, best, bestPlatform };
}

/** One paragraph for the analysis prompt ('' when there is not enough data). */
export function performancePromptHint(): string {
  const { best, samples } = insights();
  if (!best.length) return '';
  const parts = best.slice(0, 4).map((b) => {
    if (b.label === 'duration') return `clips of ${b.value} did ${b.vsAll.toFixed(1)}x better`;
    if (b.label === 'hookIntro') return `a "${b.value}" hook card did ${b.vsAll.toFixed(1)}x better`;
    return `${b.label} "${b.value}" did ${b.vsAll.toFixed(1)}x better`;
  });
  return `Results of this creator's ${samples} posted clips: ${parts.join('; ')}. Prefer moments that fit what worked (length, kind of hook).`;
}
