import type { TranscriptLine } from '../types';

export interface Word { text: string; start: number; end: number }

/** Words of the clip with estimated times (line timings spread over the words; lines never overlap). */
export function clipWords(transcript: TranscriptLine[], start: number, end: number): Word[] {
  const lines = transcript.filter((l) => l.end > start && l.start < end).sort((a, b) => a.start - b.start);
  const out: Word[] = [];
  lines.forEach((l, i) => {
    const ls = Math.max(l.start, start);
    const le = Math.min(i + 1 < lines.length ? Math.min(l.end, lines[i + 1].start) : l.end, end);
    const tokens = l.text.split(/\s+/).filter(Boolean);
    if (le <= ls || !tokens.length) return;
    const step = (le - ls) / tokens.length;
    tokens.forEach((tk, k) => out.push({ text: tk, start: ls + k * step, end: ls + (k + 1) * step }));
  });
  return out;
}
