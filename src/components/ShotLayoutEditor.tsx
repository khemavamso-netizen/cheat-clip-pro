import { useMemo, useState } from 'react';
import { LayoutPanelTop } from 'lucide-react';
import type { FramingShot } from '../utils/framing';
import type { DetectedSpeaker } from '../utils/speakerProfiles';
import { getShotLayouts, setShotLayouts, type ShotLayout } from '../utils/shotLayouts';

export interface ShotLayoutLabels {
  title: string;
  hint: string;
  auto: string;
  split: string;
  person: (n: number) => string;
  left: string;
  center: string;
  right: string;
  detected: (what: string) => string;
  detectedSplit: string;
  detectedSingle: string;
  reset: string;
  empty: string;
}

const fmt = (s: number) => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, '0')}`;

/** One row per camera shot of the previewed clip: keep the detected layout, show one person, or split two. */
export default function ShotLayoutEditor({ videoId, start, end, shots, speakers, labels, onSeek, onChange }: {
  videoId: string;
  start: number;
  end: number;
  shots: FramingShot[];
  speakers: DetectedSpeaker[];
  labels: ShotLayoutLabels;
  onSeek?: (clipLocal: number) => void;
  /** Called after every change, so the preview can redraw with the new layouts. */
  onChange?: (list: ShotLayout[]) => void;
}) {
  const [list, setList] = useState<ShotLayout[]>(() => getShotLayouts(videoId, start, end));
  // the people of this clip: average position of each detected speaker (photo when the backend has one)
  const people = useMemo(() => {
    const by = new Map<number, { sum: number; n: number }>();
    for (const s of shots) {
      if (typeof s.speaker !== 'number' || s.split) continue;
      const cur = by.get(s.speaker) || { sum: 0, n: 0 };
      cur.sum += s.cx * (s.end - s.start); cur.n += s.end - s.start;
      by.set(s.speaker, cur);
    }
    return [...by.entries()].map(([id, v]) => ({ id, cx: v.sum / v.n, photo: speakers.find((sp) => sp.id === id)?.photo || null }))
      .sort((a, b) => a.cx - b.cx);
  }, [shots, speakers]);

  const choose = (shot: FramingShot, value: string) => {
    const rest = list.filter((l) => !(Math.abs(l.start - shot.start) < 0.05 && Math.abs(l.end - shot.end) < 0.05));
    let next = rest;
    if (value === 'split') next = [...rest, { start: shot.start, end: shot.end, mode: 'split' }];
    else if (value.startsWith('cx:')) next = [...rest, { start: shot.start, end: shot.end, mode: 'single', cx: Number(value.slice(3)) }];
    setList(next);
    setShotLayouts(videoId, start, end, next);
    onChange?.(next);
  };
  const current = (shot: FramingShot) => {
    const l = list.find((x) => Math.abs(x.start - shot.start) < 0.05 && Math.abs(x.end - shot.end) < 0.05);
    if (!l) return 'auto';
    return l.mode === 'split' ? 'split' : `cx:${(l.cx ?? shot.cx).toFixed(3)}`;
  };

  if (!shots.length) return <p className="safe-zone-hint" style={{ margin: 0 }}>{labels.empty}</p>;
  return (
    <div className="shot-layouts">
      <div className="hook-library-head"><LayoutPanelTop size={14} /> <b>{labels.title}</b>
        {list.length > 0 && <button type="button" className="ai-ghost-btn" style={{ marginLeft: 'auto' }}
          onClick={() => { setList([]); setShotLayouts(videoId, start, end, []); onChange?.([]); }}>{labels.reset}</button>}
      </div>
      <p className="safe-zone-hint" style={{ margin: 0 }}>{labels.hint}</p>
      <div className="shot-layout-rows">
        {shots.map((s) => {
          const val = current(s);
          return (
            <div key={`${s.start}-${s.end}`} className={`shot-layout-row ${val !== 'auto' ? 'is-set' : ''}`}>
              <button type="button" className="shot-layout-time" onClick={() => onSeek?.(s.start + 0.05)}>{fmt(s.start)}–{fmt(s.end)}</button>
              <small>{labels.detected(s.split || (s.tiles && s.tiles.length > 1) ? labels.detectedSplit : labels.detectedSingle)}</small>
              <select value={val} onChange={(e) => choose(s, e.target.value)}>
                <option value="auto">{labels.auto}</option>
                <option value="split">{labels.split}</option>
                {people.map((p, i) => <option key={p.id} value={`cx:${p.cx.toFixed(3)}`}>{labels.person(i + 1)} ({p.cx < 0.4 ? labels.left : p.cx > 0.6 ? labels.right : labels.center})</option>)}
                <option value="cx:0.250">{labels.left}</option>
                <option value="cx:0.500">{labels.center}</option>
                <option value="cx:0.750">{labels.right}</option>
              </select>
            </div>
          );
        })}
      </div>
    </div>
  );
}
