import { getAiEngine } from '../services/providerSettings';

/** AI moment choices for one clip (see backend/video/moments.py). Times are clip-local seconds. */
export interface MomentsPlan {
  keywords: { start: number; end: number; text: string; emoji: string }[];
  punch: [number, number][];
  broll: { start: number; end: number; prompt: string; tag?: string; file?: string; kind?: 'image' | 'video' }[];
}
export interface ClipMoments {
  data: Record<string, unknown>;
  plan: MomentsPlan;
  source: 'ai' | 'heuristic';
}

/** Cache per clip window, shared by the preview and the render (so both use the same choices). */
const cache = new Map<string, ClipMoments>();
const inflight = new Map<string, Promise<ClipMoments | null>>();

let brollSource = 'library';
/** B-roll source changes what the AI may pick, so it is part of the cache key. */
export function setMomentsBrollSource(src: string) { brollSource = src; }
export const momentsKey = (start: number, end: number) => `${Number(start).toFixed(2)}_${Number(end).toFixed(2)}_${brollSource}`;

export function getCachedMoments(start: number, end: number): ClipMoments | undefined {
  return cache.get(momentsKey(start, end));
}

export function fetchClipMoments(
  start: number, end: number,
  words: { word: string; start: number; end: number }[],
  opts: { title?: string; lang?: string; hookPhrase?: string; avoidUntil?: number },
): Promise<ClipMoments | null> {
  const key = momentsKey(start, end);
  const hit = cache.get(key);
  if (hit) return Promise.resolve(hit);
  const running = inflight.get(key);
  if (running) return running;
  const p = fetch('/api/clip-moments', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      words, title: opts.title, lang: opts.lang, hook_phrase: opts.hookPhrase,
      avoid_until: opts.avoidUntil ?? 0.3, engine: getAiEngine(), broll_source: brollSource,
    }),
  })
    .then((r) => (r.ok ? r.json() : null))
    .then((d) => {
      if (d && d.plan) cache.set(key, d as ClipMoments);
      return d && d.plan ? (d as ClipMoments) : null;
    })
    .catch(() => null)
    .finally(() => inflight.delete(key));
  inflight.set(key, p);
  return p;
}
