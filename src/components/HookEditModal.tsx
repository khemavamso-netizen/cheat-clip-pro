import { useEffect, useRef, useState } from 'react';
import { Pause, Play, X } from 'lucide-react';

export interface HookEditLabels {
  title: string;
  start: string;
  end: string;
  length: (s: string) => string;
  playPart: string;
  focus: string;
  focusHint: string;
  fit: string;
  fits: Record<'cover' | 'portrait' | 'contain', string>;
  mute: string;
  muted: string;
  rename: string;
  save: string;
  saving: string;
  cancel: string;
  failed: string;
}

interface Props {
  project: string;
  item: { name: string; duration: number; focus?: number; muted?: boolean; fit?: 'cover' | 'portrait' | 'contain' };
  labels: HookEditLabels;
  onClose: () => void;
  onSaved: (newName: string) => void;
}

const fmt = (s: number) => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, '0')}`;

/** Trim, crop focus, mute and rename one hook video (applied to the file on save). */
export default function HookEditModal({ project, item, labels, onClose, onSaved }: Props) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [dur, setDur] = useState(item.duration || 0);
  const [start, setStart] = useState(0);
  const [end, setEnd] = useState(item.duration || 0);
  const [focus, setFocus] = useState(item.focus ?? 0.5);
  const [fit, setFit] = useState<'cover' | 'portrait' | 'contain'>(item.fit || 'cover');
  const [mute, setMute] = useState(Boolean(item.muted));
  const [name, setName] = useState(item.name.replace(/\.[^.]+$/, ''));
  const [aspect, setAspect] = useState(16 / 9);
  const [playing, setPlaying] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const src = `/api/hook-library/file/${encodeURIComponent(project)}/${encodeURIComponent(item.name)}`;

  // loop the chosen part while previewing
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    const onTime = () => { if (v.currentTime >= end || v.currentTime < start - 0.05) v.currentTime = start; };
    v.addEventListener('timeupdate', onTime);
    return () => v.removeEventListener('timeupdate', onTime);
  }, [start, end]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const toggle = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) { if (v.currentTime < start || v.currentTime >= end) v.currentTime = start; v.play().catch(() => {}); setPlaying(true); }
    else { v.pause(); setPlaying(false); }
  };

  const save = async () => {
    setBusy(true);
    setErr('');
    try {
      const body: Record<string, unknown> = { focus, fit };
      if (start > 0.05 || end < dur - 0.05) { body.start = start; body.end = end; }
      if (mute && !item.muted) body.mute = true;
      if (name.trim() && name.trim() !== item.name.replace(/\.[^.]+$/, '')) body.rename = name.trim();
      const r = await fetch(`/api/hook-library/${encodeURIComponent(project)}/${encodeURIComponent(item.name)}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      if (!r.ok) throw new Error();
      const d = await r.json();
      onSaved(d.name || item.name);
    } catch {
      setErr(labels.failed);
    } finally {
      setBusy(false);
    }
  };

  // 9:16 frame over a wider video: its width share and left offset follow the focus slider
  const frameShare = fit === 'contain' ? 1 : aspect > (fit === 'portrait' ? 4 / 5 : 9 / 16) ? (fit === 'portrait' ? 4 / 5 : 9 / 16) / aspect : 1;
  const frameLeft = (1 - frameShare) * focus;

  return (
    <div className="shortcut-help-backdrop" onClick={onClose}>
      <div className="hook-edit" role="dialog" aria-label={labels.title} onClick={(e) => e.stopPropagation()}>
        <div className="shortcut-help-head">
          <b>{labels.title}</b>
          <button type="button" className="ai-ghost-btn" onClick={onClose} aria-label={labels.cancel}><X size={15} /></button>
        </div>
        <div className="hook-edit-stage">
          <div className="hook-edit-video" style={{ aspectRatio: String(aspect) }}>
            <video ref={videoRef} src={src} muted={mute} playsInline preload="auto"
              onLoadedMetadata={(e) => {
                const v = e.currentTarget;
                if (v.videoWidth && v.videoHeight) setAspect(v.videoWidth / v.videoHeight);
                if (v.duration && Number.isFinite(v.duration)) { setDur(v.duration); setEnd((x) => (x > 0 ? Math.min(x, v.duration) : v.duration)); }
              }}
              onPause={() => setPlaying(false)} onPlay={() => setPlaying(true)} />
            {frameShare < 1 && (
              <div className="hook-edit-frame" style={{ left: `${frameLeft * 100}%`, width: `${frameShare * 100}%` }} />
            )}
          </div>
        </div>
        <div className="hook-edit-row">
          <button type="button" className="ai-btn" onClick={toggle}>{playing ? <Pause size={13} /> : <Play size={13} />} {labels.playPart}</button>
          <small>{labels.length(fmt(Math.max(0, end - start)))}</small>
        </div>
        <label className="hook-edit-row">{labels.start}
          <input type="range" min={0} max={Math.max(0.1, dur)} step={0.05} value={start}
            onChange={(e) => { const v = Math.min(Number(e.target.value), end - 0.5); setStart(Math.max(0, v)); if (videoRef.current) videoRef.current.currentTime = Math.max(0, v); }} />
          <b>{fmt(start)}</b>
        </label>
        <label className="hook-edit-row">{labels.end}
          <input type="range" min={0} max={Math.max(0.1, dur)} step={0.05} value={end}
            onChange={(e) => { const v = Math.max(Number(e.target.value), start + 0.5); setEnd(Math.min(dur, v)); if (videoRef.current) videoRef.current.currentTime = Math.max(start, Math.min(dur, v) - 0.4); }} />
          <b>{fmt(end)}</b>
        </label>
        <div className="hook-edit-row">{labels.fit}
          {(['cover', 'portrait', 'contain'] as const).map((f) => (
            <button key={f} type="button" className={`pill-btn ${fit === f ? 'active' : ''}`} onClick={() => setFit(f)}>{labels.fits[f]}</button>
          ))}
        </div>
        {frameShare < 1 && (
          <label className="hook-edit-row" title={labels.focusHint}>{labels.focus}
            <input type="range" min={0} max={1} step={0.01} value={focus} onChange={(e) => setFocus(Number(e.target.value))} />
            <b>{Math.round(focus * 100)}%</b>
          </label>
        )}
        <label className="hook-edit-row">
          <input type="checkbox" checked={mute} disabled={Boolean(item.muted)} onChange={(e) => setMute(e.target.checked)} />
          {item.muted ? labels.muted : labels.mute}
        </label>
        <label className="hook-edit-row">{labels.rename}
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={70} />
        </label>
        <div className="hook-edit-row hook-edit-actions">
          {err && <small className="hook-edit-err">{err}</small>}
          <button type="button" className="ai-ghost-btn" onClick={onClose}>{labels.cancel}</button>
          <button type="button" className="glowing-btn" onClick={save} disabled={busy}>{busy ? labels.saving : labels.save}</button>
        </div>
      </div>
    </div>
  );
}
