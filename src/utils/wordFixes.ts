/**
 * Corrections for words the transcription mishears ("Bang Goib" -> "bank gaib"). Stored once and applied
 * everywhere: Studio preview captions, the browser renderer and (sent as `word_fixes`) the server render.
 * Keys are single words or short phrases, matched case- and punctuation-insensitively.
 */
const KEY = 'cheatclip_word_fixes_v1';

const norm = (s: string) => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');

export function getWordFixes(): Record<string, string> {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '{}');
    return raw && typeof raw === 'object' ? raw : {};
  } catch {
    return {};
  }
}

export function getWordFixCount(): number {
  return Object.keys(getWordFixes()).length;
}

export function setWordFix(from: string, to: string) {
  const fixes = getWordFixes();
  const key = from.trim().toLowerCase();
  if (!key) return;
  if (!to.trim() || norm(to) === norm(from)) delete fixes[key];
  else fixes[key] = to.trim();
  try {
    localStorage.setItem(KEY, JSON.stringify(fixes));
  } catch {
    /* storage unavailable */
  }
}

export function removeWordFix(from: string) {
  setWordFix(from, '');
}

/** Applies the fixes to timed words ({word|text, start, end}); phrase fixes merge the words they cover. */
export function applyWordFixes<T extends { start: number; end: number; word?: string; text?: string }>(words: T[], fixes = getWordFixes()): T[] {
  const table = new Map<string, string>();
  let maxN = 1;
  for (const [k, v] of Object.entries(fixes)) {
    const toks = k.split(/\s+/).map(norm).filter(Boolean);
    if (toks.length && v.trim()) {
      table.set(toks.join(' '), v.trim());
      maxN = Math.max(maxN, toks.length);
    }
  }
  if (!table.size || !words.length) return words;
  const keyOf = (w: T) => norm(String(w.word ?? w.text ?? ''));
  const out: T[] = [];
  for (let i = 0; i < words.length;) {
    let hit: [number, string] | null = null;
    for (let n = Math.min(maxN, words.length - i); n >= 1; n--) {
      const rep = table.get(words.slice(i, i + n).map(keyOf).join(' '));
      if (rep !== undefined) { hit = [n, rep]; break; }
    }
    if (hit) {
      const [n, rep] = hit;
      const last = words[i + n - 1];
      const trail = String(last.word ?? last.text ?? '').match(/[.,!?;:]+$/)?.[0] ?? '';
      const field = words[i].word !== undefined ? 'word' : 'text';
      out.push({ ...words[i], [field]: rep + trail, end: last.end });
      i += n;
    } else {
      out.push(words[i]);
      i += 1;
    }
  }
  return out;
}
