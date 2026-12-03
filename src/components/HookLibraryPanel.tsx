import { useCallback, useEffect, useRef, useState } from 'react';
import { Film, Trash2, Upload } from 'lucide-react';
import { loadHookProjects, type HookProject } from '../utils/hookLibrary';

export interface HookLibraryLabels {
  title: string;
  hint: string;
  modes: Record<'off' | 'random' | 'pick', string>;
  project: string;
  newProject: string;
  upload: string;
  uploading: string;
  empty: string;
  maxSec: string;
  fromClipHint: string;
}

/** Hook videos per project, and which one (or a random one) goes in front of every clip. */
export default function HookLibraryPanel({ labels, mode, project, file, maxSec, onChange }: {
  labels: HookLibraryLabels;
  mode: 'off' | 'random' | 'pick';
  project: string;
  file: string;
  maxSec: number;
  onChange: (patch: Partial<{ mode: 'off' | 'random' | 'pick'; project: string; file: string; maxSec: number }>) => void;
}) {
  const [projects, setProjects] = useState<HookProject[]>([]);
  const [busy, setBusy] = useState(false);
  const [newName, setNewName] = useState('');
  const fileRef = useRef<HTMLInputElement | null>(null);

  const reload = useCallback(() => loadHookProjects().then(setProjects), []);
  useEffect(() => {
    reload();
    window.addEventListener('cheatclip-hooks-changed', reload);
    return () => window.removeEventListener('cheatclip-hooks-changed', reload);
  }, [reload]);

  const current = projects.find((p) => p.project === project);
  const upload = async (files: FileList | null) => {
    const target = (newName.trim() || project).trim();
    if (!files?.length || !target) return;
    setBusy(true);
    try {
      for (const f of Array.from(files)) {
        const fd = new FormData();
        fd.append('project', target);
        fd.append('file', f);
        await fetch('/api/hook-library', { method: 'POST', body: fd });
      }
      onChange({ project: target });
      setNewName('');
      await reload();
    } finally {
      setBusy(false);
    }
  };
  const remove = async (name: string) => {
    await fetch(`/api/hook-library/${encodeURIComponent(project)}/${encodeURIComponent(name)}`, { method: 'DELETE' });
    if (file === name) onChange({ file: '' });
    reload();
  };

  return (
    <div className="hook-library">
      <div className="hook-library-head"><Film size={14} /> <b>{labels.title}</b></div>
      <p className="safe-zone-hint" style={{ margin: 0 }}>{labels.hint}</p>
      <div className="toggle-pill-group" style={{ display: 'flex', gap: '0.35rem', flexWrap: 'wrap' }}>
        {(['off', 'random', 'pick'] as const).map((m) => (
          <button key={m} type="button" className={`pill-btn ${mode === m ? 'active' : ''}`} onClick={() => onChange({ mode: m })}>{labels.modes[m]}</button>
        ))}
      </div>
      <div className="hook-library-row">
        <label>{labels.project}
          <select value={project} onChange={(e) => onChange({ project: e.target.value, file: '' })}>
            <option value="">—</option>
            {projects.map((p) => <option key={p.project} value={p.project}>{p.project} ({p.items.length})</option>)}
          </select>
        </label>
        <input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder={labels.newProject} maxLength={60} />
        <button type="button" className="ai-btn" disabled={busy || !(newName.trim() || project)} onClick={() => fileRef.current?.click()}>
          <Upload size={13} /> {busy ? labels.uploading : labels.upload}
        </button>
        <input ref={fileRef} type="file" accept="video/*" multiple hidden onChange={(e) => { upload(e.target.files); e.target.value = ''; }} />
      </div>
      {project && (current?.items.length ? (
        <div className="hook-library-items">
          {current.items.map((it) => (
            <div key={it.name} className={`hook-library-item ${mode === 'pick' && file === it.name ? 'is-picked' : ''}`}
              onClick={() => onChange({ mode: 'pick', file: it.name })}>
              <video src={`/api/hook-library/file/${encodeURIComponent(project)}/${encodeURIComponent(it.name)}`} muted preload="metadata"
                onMouseEnter={(e) => e.currentTarget.play().catch(() => {})} onMouseLeave={(e) => { e.currentTarget.pause(); e.currentTarget.currentTime = 0; }} />
              <small title={it.name}>{it.name} · {it.duration.toFixed(1)}s</small>
              <button type="button" className="ai-ghost-btn" onClick={(e) => { e.stopPropagation(); remove(it.name); }} aria-label="Delete"><Trash2 size={12} /></button>
            </div>
          ))}
        </div>
      ) : <small className="hook-library-empty">{labels.empty}</small>)}
      {mode !== 'off' && (
        <label className="hook-library-row">{labels.maxSec}
          <input type="range" min={1} max={8} step={0.5} value={maxSec} onChange={(e) => onChange({ maxSec: Number(e.target.value) })} />
          <b>{maxSec}s</b>
        </label>
      )}
      <small className="hook-library-empty">{labels.fromClipHint}</small>
    </div>
  );
}
