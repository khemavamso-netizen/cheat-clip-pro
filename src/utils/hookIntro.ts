import type { ViralClip } from '../types';

export type HookIntroStyle = 'off' | 'quote' | 'title' | 'teaser' | 'headline' | 'narrative' | 'custom';
export const HOOK_INTRO_STYLES: HookIntroStyle[] = ['off', 'quote', 'title', 'teaser', 'headline', 'narrative', 'custom'];

/** Teaser lines keyed by the AI hook_type, per UI language. */
const TEASERS: Record<'id' | 'en', Record<string, string>> = {
  id: {
    outcome_first: 'Hasilnya bikin kaget',
    expert_explainer: 'Penjelasannya masuk akal banget',
    contrarian: 'Semua orang salah soal ini',
    specific_number: 'Angkanya nggak masuk akal',
    imperative: 'Dengar ini baik-baik',
    story_moment: 'Ceritanya nggak terduga',
    hot_take: 'Pendapat paling berani',
    default: 'Tonton sampai habis',
  },
  en: {
    outcome_first: 'The result is shocking',
    expert_explainer: 'This finally makes sense',
    contrarian: 'Everyone gets this wrong',
    specific_number: 'The numbers are unreal',
    imperative: 'Listen to this carefully',
    story_moment: 'You won\'t see this coming',
    hot_take: 'The boldest take',
    default: 'Watch till the end',
  },
};

const MAX_HOOK_CHARS = 60;

function trimTo(text: string, max = MAX_HOOK_CHARS): string {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (clean.length <= max) return clean;
  const cut = clean.slice(0, max);
  return cut.slice(0, Math.max(cut.lastIndexOf(' '), 20)).replace(/[.,;:]$/, '') + '…';
}

const ID_WORDS = new Set(['yang', 'dan', 'di', 'ini', 'itu', 'ke', 'dari', 'tidak', 'nggak', 'gak', 'aja', 'kalau', 'kalo', 'bisa', 'ada', 'untuk', 'dengan', 'jadi', 'soal', 'karena', 'tapi', 'sama', 'kita', 'mereka', 'ternyata', 'banget']);
const EN_WORDS = new Set(['the', 'and', 'is', 'this', 'that', 'of', 'to', 'you', 'why', 'how', 'what', 'with', 'for', 'are', 'it', 'was', 'about']);

/** Language of the clip's own words (title, quotes, transcript); falls back to the UI language. */
export function detectClipLanguage(clip: ViralClip, fallback: 'id' | 'en'): 'id' | 'en' {
  const text = [clip.title, clip.title_suggestion, ...(clip.key_quotes || []), clip.transcript].filter(Boolean).join(' ').toLowerCase();
  let idScore = 0;
  let enScore = 0;
  for (const w of text.match(/[a-z]+/g) || []) {
    if (ID_WORDS.has(w)) idScore++;
    if (EN_WORDS.has(w)) enScore++;
  }
  if (idScore === enScore) return fallback;
  return idScore > enScore ? 'id' : 'en';
}

/** Text of the hook card for one clip ('' = no card). Teasers follow the clip's language. */
export function buildHookText(clip: ViralClip, style: HookIntroStyle, customText: string, uiLang: 'id' | 'en' = 'id'): string {
  const lang = detectClipLanguage(clip, uiLang);
  switch (style) {
    case 'quote': {
      const quote = (clip.key_quotes || []).find((q) => q && q.trim().length > 6) || '';
      return quote ? `“${trimTo(quote, MAX_HOOK_CHARS - 2)}”` : trimTo(clip.title || '');
    }
    case 'title':
    case 'headline':   // the server writes the headline card (AI); the title stands in for previews
    case 'narrative':
      return trimTo(clip.title_suggestion || clip.title || '');
    case 'teaser': {
      const table = TEASERS[lang] || TEASERS.id;
      const key = (clip.hook_type && table[clip.hook_type]) ? clip.hook_type
        : (clip.clip_format && table[clip.clip_format]) ? clip.clip_format : 'default';
      return table[key as string];
    }
    case 'custom':
      return trimTo(customText || '');
    default:
      return '';
  }
}
