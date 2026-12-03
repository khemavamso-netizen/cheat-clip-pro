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
