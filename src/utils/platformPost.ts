import type { ViralClip } from '../types';
import { buildPostText } from './formatUtils';
import { detectClipLanguage } from './hookIntro';

export type PostPlatform = 'all' | 'tiktok' | 'reels' | 'shorts';
export const POST_PLATFORMS: PostPlatform[] = ['all', 'tiktok', 'reels', 'shorts'];

const TAG_RE = /#[\p{L}\p{N}_]+/gu;

function uniqueTags(...sources: (string | undefined)[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const src of sources) {
    for (const m of (src || '').match(TAG_RE) || []) {
      const k = m.toLowerCase();
      if (!seen.has(k)) { seen.add(k); out.push(m); }
    }
  }
  return out;
}

function clip(text: string, max: number): string {
  const t = text.replace(/\s+/g, ' ').trim();
  if (t.length <= max) return t;
  const cut = t.slice(0, max - 1);
  return cut.slice(0, Math.max(cut.lastIndexOf(' '), Math.floor(max * 0.6))).replace(/[.,;:!?-]+$/, '') + '…';
}

const CTA = {
  id: { reels: 'Follow buat part selanjutnya 👉', tiktok: '' },
  en: { reels: 'Follow for part 2 👉', tiktok: '' },
};

/**
 * Ready-to-post text shaped for each platform from the AI caption + hashtags of a clip:
 * - TikTok: short caption, at most 5 hashtags
 * - Reels: caption, a follow call-to-action, at most 5 hashtags
 * - Shorts: a title line (<= 100 chars incl. #shorts), blank line, description with 3 tags (YouTube shows 3)
 */
export function buildPlatformPost(c: ViralClip, platform: PostPlatform, uiLang: 'id' | 'en' = 'id'): string {
  if (platform === 'all') return buildPostText(c.caption_suggestion, c.hashtag_suggestion);
  const lang = detectClipLanguage(c, uiLang);
  const body = (c.caption_suggestion || c.title_suggestion || c.title || '').replace(TAG_RE, '').replace(/[ \t]+/g, ' ').trim();
  const tags = uniqueTags(c.caption_suggestion, c.hashtag_suggestion);

  if (platform === 'tiktok') {
    return [clip(body, 300), tags.slice(0, 5).join(' ')].filter(Boolean).join('\n\n');
  }
  if (platform === 'reels') {
    return [clip(body, 600), CTA[lang].reels, tags.slice(0, 5).join(' ')].filter(Boolean).join('\n\n');
  }
  // shorts
  const title = clip(c.title_suggestion || c.title || body, 100 - ' #shorts'.length) + ' #shorts';
  const descTags = [...tags.filter((t) => t.toLowerCase() !== '#shorts').slice(0, 2), '#shorts'];
  return [title, clip(body, 900), descTags.join(' ')].filter(Boolean).join('\n\n');
}
