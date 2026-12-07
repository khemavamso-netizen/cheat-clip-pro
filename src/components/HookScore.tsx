import { useState } from 'react';
import { Zap } from 'lucide-react';
import type { TranscriptLine, ViralClip } from '../types';
import { getAiEngine } from '../services/providerSettings';

interface Alt { start: number; opening: string; score: number; why: string }
interface Result { score: number; reason: string; alternatives: Alt[]; source: string }

export interface HookScoreLabels {
  rate: string;
  rating: string;
  score: (n: string) => string;
  better: string;
  use: string;
  none: string;
  failed: string;
}

const cache = new Map<string, Result>();
const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

/** Rates the clip's first seconds and offers stronger start points (moves the start, keeps the end). */
export default function HookScore({ clip, transcript, lang, labels, onUseStart }: {
  clip: ViralClip;
  transcript: TranscriptLine[];
  lang: 'id' | 'en';
  labels: HookScoreLabels;
  onUseStart: (start: number) => void;
}) {
  const key = `${clip.start_time}_${clip.end_time}`;
  const [res, setRes] = useState<Result | null>(() => cache.get(key) || null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const run = async () => {
    setBusy(true);
    setErr('');
    try {
      const window = transcript.filter((l) => l.end > clip.start_time - 30 && l.start < clip.start_time + 40)
        .map((l) => ({ start: l.start, end: l.end, text: l.text }));
      const r = await fetch('/api/hook-score', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ transcript: window, start: clip.start_time, end: clip.end_time, title: clip.title_suggestion || clip.title, lang, engine: getAiEngine() }),
      });
      if (!r.ok) throw new Error(String(r.status));
      const d: Result = await r.json();
      cache.set(key, d);
      setRes(d);
    } catch {
      setErr(labels.failed);
    } finally {
      setBusy(false);
    }
  };

  const tone = !res ? '' : res.score >= 7.5 ? 'is-good' : res.score >= 5 ? 'is-mid' : 'is-low';
  return (
    <div className="hook-score" onClick={(e) => e.stopPropagation()}>
      {!res ? (
        <button type="button" className="ai-btn" onClick={run} disabled={busy || !transcript.length}>
          <Zap size={13} /> {busy ? labels.rating : labels.rate}
        </button>
      ) : (
        <>
          <div className="hook-score-head">
            <span className={`hook-score-badge ${tone}`}>{labels.score(res.score.toFixed(1))}</span>
            {res.reason && <small>{res.reason}</small>}
          </div>
          {res.alternatives.length ? (
            <div className="hook-score-alts">
              <span>{labels.better}</span>
              {res.alternatives.map((a) => (
                <div key={a.start} className="hook-score-alt">
                  <b>{fmt(a.start)}</b>
                  <span className="hook-score-badge is-good">{a.score.toFixed(1)}</span>
                  <small title={a.why}>“{a.opening}”</small>
                  <button type="button" className="ai-ghost-btn" onClick={() => onUseStart(a.start)}>{labels.use}</button>
                </div>
              ))}
            </div>
          ) : <small className="hook-score-none">{labels.none}</small>}
        </>
      )}
      {err && <small className="hook-score-none">{err}</small>}
    </div>
  );
}
