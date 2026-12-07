import { useMemo, useState } from 'react';
import { Scissors } from 'lucide-react';
import type { TranscriptLine, ViralClip } from '../types';
import { clipWords } from '../utils/clipWords';

export interface TextCutLabels {
  open: string;
  hint: string;
  length: (from: string, to: string) => string;
  save: string;
  clear: string;
  cuts: (n: number) => string;
}

const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;

/**
 * Text-based editing: strike out words (click, Shift+click for a run) and the render cuts them from the
 * video. Cut edges are snapped to the real word timings when rendering.
 */
export default function TextCutEditor({ clip, transcript, labels, onSave }: {
  clip: ViralClip;
  transcript: TranscriptLine[];
  labels: TextCutLabels;
  onSave: (cuts: [number, number][]) => void;
}) {
  const words = useMemo(() => clipWords(transcript, clip.start_time, clip.end_time), [transcript, clip.start_time, clip.end_time]);
  const initial = useMemo(() => new Set(words.map((w, i) => ((clip.cut_ranges || []).some(([a, b]) => (w.start + w.end) / 2 >= a && (w.start + w.end) / 2 <= b) ? i : -1)).filter((i) => i >= 0)), [words, clip.cut_ranges]);
  const [open, setOpen] = useState(false);
  const [struck, setStruck] = useState<Set<number>>(initial);
  const [anchor, setAnchor] = useState<number | null>(null);

  const ranges = useMemo(() => {
    const out: [number, number][] = [];
    [...struck].sort((a, b) => a - b).forEach((i) => {
      const w = words[i];
      const last = out[out.length - 1];
      if (last && Math.abs(last[1] - w.start) < 0.05) last[1] = w.end;
      else out.push([w.start, w.end]);
    });
    return out.map(([a, b]) => [Math.round(a * 100) / 100, Math.round(b * 100) / 100] as [number, number]);
  }, [struck, words]);
  const cutSec = ranges.reduce((a, [s, e]) => a + (e - s), 0);
  const dur = clip.end_time - clip.start_time;

  const toggle = (i: number, shift: boolean) => {
    setStruck((cur) => {
      const next = new Set(cur);
      if (shift && anchor !== null) {
        const on = !cur.has(i);
        for (let k = Math.min(anchor, i); k <= Math.max(anchor, i); k++) { if (on) next.add(k); else next.delete(k); }
      } else if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });
    setAnchor(i);
  };

  if (!words.length) return null;
  return (
    <div className="text-cut" onClick={(e) => e.stopPropagation()}>
      <button type="button" className="ai-ghost-btn text-cut-toggle" onClick={() => setOpen((v) => !v)}>
        <Scissors size={13} /> {labels.open}{(clip.cut_ranges || []).length ? ` · ${labels.cuts(clip.cut_ranges!.length)}` : ''}
      </button>
      {open && (
        <>
          <p className="text-cut-hint">{labels.hint}</p>
          <div className="text-cut-words">
            {words.map((w, i) => (
              <span key={i} className={struck.has(i) ? 'is-cut' : ''} onClick={(e) => toggle(i, e.shiftKey)} title={fmt(w.start)}>{w.text}</span>
            ))}
          </div>
          <div className="text-cut-foot">
            <small>{labels.length(fmt(dur), fmt(Math.max(0, dur - cutSec)))}</small>
            <button type="button" className="ai-ghost-btn" onClick={() => { setStruck(new Set()); onSave([]); }}>{labels.clear}</button>
            <button type="button" className="ai-btn" onClick={() => onSave(ranges)}>{labels.save}</button>
          </div>
        </>
      )}
    </div>
  );
}
