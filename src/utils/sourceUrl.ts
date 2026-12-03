import type { AnalyzeResponse } from '../types';

/**
 * Where to download an analysed video from when rendering. Always derived from the analysis result itself,
 * never from the Source tab's input box: that box may hold another link (link queue, a new paste) or a
 * link without https://, which sent renders to the wrong (or a broken) source.
 */
export function sourceUrlFor(result: Pick<AnalyzeResponse, 'video_id' | 'video_url' | 'source_type'>): string {
  const url = (result.video_url || '').trim();
  if (url && !url.startsWith('blob:')) return url;
  const id = result.video_id || '';
  if (id.startsWith('upload_') || /^(gdrive|tiktok|ig)_/.test(id)) return `/api/video/${id}`;
  if (id.startsWith('twitch_clip_')) return `https://clips.twitch.tv/${id.slice('twitch_clip_'.length)}`;
  if (id.startsWith('twitch_')) return `https://www.twitch.tv/videos/${id.slice('twitch_'.length)}`;
  return `https://www.youtube.com/watch?v=${id}`;
}
