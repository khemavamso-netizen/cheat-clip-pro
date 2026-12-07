export interface Range { start: number; end: number; title: string; created: number }

const rangesCache = new Map<string, Promise<Range[]>>();
const rangesAt = new Map<string, number>();

/** Earlier renders of this source video (one request per video per minute, shared by all cards). */
export function renderedRanges(videoId: string): Promise<Range[]> {
  if (!rangesCache.has(videoId) || Date.now() - (rangesAt.get(videoId) || 0) > 60_000) {
    rangesAt.set(videoId, Date.now());
    rangesCache.set(videoId, fetch(`/api/rendered-ranges?video_id=${encodeURIComponent(videoId)}`)
      .then((r) => (r.ok ? r.json() : { ranges: [] })).then((d) => d.ranges || []).catch(() => []));
  }
  return rangesCache.get(videoId)!;
}
