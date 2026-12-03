export const formatSeconds = (secs: number): string => {
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  const s = Math.floor(secs % 60);
  if (h > 0) {
    return `${h}:${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  }
  return `${m}:${s.toString().padStart(2, '0')}`;
};

export const extractHashtagsAndText = (summary: string): { text: string; hashtags: string[] } => {
  if (!summary) return { text: '', hashtags: [] };
  const hashtagRegex = /#\w+/g;
  const hashtags = (summary.match(hashtagRegex) || []).map(tag => tag.toLowerCase());
  const text = summary.replace(hashtagRegex, '').replace(/\s+/g, ' ').trim();
  return { text, hashtags };
};

/**
 * Ready-to-post text: caption, blank line, then unique hashtags (original casing kept,
 * so mandatory campaign tags such as #BrandName stay exactly as written).
 */
export const buildPostText = (caption?: string, hashtagSuggestion?: string): string => {
  const rawCaption = (caption || '').trim();
  const seen = new Set<string>();
  const tags: string[] = [];
  const collect = (src: string) => {
    for (const m of src.match(/#[\p{L}\p{N}_]+/gu) || []) {
      const k = m.toLowerCase();
      if (!seen.has(k)) { seen.add(k); tags.push(m); }
    }
  };
  // Tags already inside the caption count as present; they are pulled out and re-listed once at the end.
  collect(rawCaption);
  collect(hashtagSuggestion || '');
  const body = rawCaption.replace(/#[\p{L}\p{N}_]+/gu, '').replace(/[ \t]+/g, ' ').replace(/ *\n */g, '\n').trim();
  return [body, tags.join(' ')].filter(Boolean).join('\n\n');
};

export interface RelativeTimeTranslations {
  justNow: string;
  minsAgo: (mins: number) => string;
  hrsAgo: (hrs: number) => string;
  daysAgo: (days: number) => string;
}

export const formatRelativeTime = (iso: string, relativeTime: RelativeTimeTranslations): string => {
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return relativeTime.justNow;
  if (mins < 60) return relativeTime.minsAgo(mins);
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return relativeTime.hrsAgo(hrs);
  const days = Math.floor(hrs / 24);
  return relativeTime.daysAgo(days);
};
