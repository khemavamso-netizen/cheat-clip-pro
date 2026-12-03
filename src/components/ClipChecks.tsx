import { useEffect, useState } from 'react';
import { Music } from 'lucide-react';
import type { TranscriptLine, ViralClip } from '../types';
import { renderedRanges } from '../utils/renderedRanges';

export interface ClipChecksLabels {
  rendered: (when: string, pct: number) => string;
  musicCheck: string;
  musicChecking: string;
  musicYes: (pct: number) => string;
  musicNo: string;
  musicFailed: string;
}

function overlapShare(a0: number, a1: number, b0: number, b1: number): number {
  const ov = Math.max(0, Math.min(a1, b1) - Math.max(a0, b0));
  return ov / Math.max(1, a1 - a0);
}

/** "Already rendered" chip: this moment (≥50 % overlap) was rendered before. */
export function RenderedBefore({ videoId, clip, labels, lang }: { videoId: string; clip: ViralClip; labels: ClipChecksLabels; lang: 'id' | 'en' }) {
  const [hit, setHit] = useState<{ when: number; pct: number } | null>(null);
  useEffect(() => {
    let alive = true;
    if (!videoId) return;
    renderedRanges(videoId).then((list) => {
      const best = list.map((r) => ({ r, pct: overlapShare(clip.start_time, clip.end_time, r.start, r.end) }))
        .sort((x, y) => y.pct - x.pct)[0];
      if (alive) setHit(best && best.pct >= 0.5 ? { when: best.r.created, pct: Math.round(best.pct * 100) } : null);
    });
    return () => { alive = false; };
  }, [videoId, clip.start_time, clip.end_time]);
  if (!hit) return null;
  const when = new Date(hit.when * 1000).toLocaleDateString(lang === 'id' ? 'id-ID' : 'en-US', { day: 'numeric', month: 'short' });
  return <span className="clip-rendered-chip" title={labels.rendered(when, hit.pct)}>↻ {labels.rendered(when, hit.pct)}</span>;
}

/** Background music check for one clip (copyrighted music gets clips muted or blocked). */
export function MusicCheck({ source, clip, transcript, labels }: { source: string; clip: ViralClip; transcript: TranscriptLine[]; labels: ClipChecksLabels }) {
  const [state, setState] = useState<{ busy: boolean; res?: { likelihood: number; music: boolean } ; err?: boolean }>({ busy: false });
  const run = async () => {
    setState({ busy: true });
    try {
      const r = await fetch('/api/music-check', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source, start: clip.start_time, end: clip.end_time,
          transcript: transcript.filter((l) => l.end > clip.start_time && l.start < clip.end_time).map((l) => ({ start: l.start, end: l.end, text: l.text })),
        }),
      });
      if (!r.ok) throw new Error();
      setState({ busy: false, res: await r.json() });
    } catch {
      setState({ busy: false, err: true });
    }
  };
  return (
    <div className="music-check" onClick={(e) => e.stopPropagation()}>
      {!state.res ? (
        <button type="button" className="ai-ghost-btn" onClick={run} disabled={state.busy || !source}>
          <Music size={13} /> {state.busy ? labels.musicChecking : labels.musicCheck}
        </button>
      ) : state.res.music ? (
        <span className="music-check-warn">⚠ {labels.musicYes(Math.round(state.res.likelihood * 100))}</span>
      ) : (
        <span className="music-check-ok">✓ {labels.musicNo}</span>
      )}
      {state.err && <small>{labels.musicFailed}</small>}
    </div>
  );
}
