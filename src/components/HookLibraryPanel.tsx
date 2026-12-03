import { useCallback, useEffect, useRef, useState } from 'react';
import { Film, Link2, Pencil, Trash2, Upload } from 'lucide-react';
import HookEditModal, { type HookEditLabels } from './HookEditModal';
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
  fromLink: string;
  linkPlaceholder: string;
  linkStart: string;
  linkLength: string;
  linkAdd: string;
  linkAdding: string;
  linkFailed: string;
  linkAdded: string;
  edit: string;
  editor: HookEditLabels;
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
  const [link, setLink] = useState('');
  const [linkStart, setLinkStart] = useState('0:00');
  const [linkLen, setLinkLen] = useState(3);
  const [linkNote, setLinkNote] = useState('');
  const [editing, setEditing] = useState<string | null>(null);
  const [rev, setRev] = useState(0);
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
  const addFromLink = async () => {
    const target = (newName.trim() || project).trim();
    const parts = linkStart.trim().split(':').map(Number);
    const start = parts.some((n) => Number.isNaN(n)) ? 0 : parts.reduce((a, n) => a * 60 + n, 0);
    if (!link.trim() || !target) return;
    setBusy(true);
    setLinkNote('');
    try {
      const r = await fetch('/api/hook-library/from-source', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source_url: link.trim(), start, end: start + linkLen, project: target, name: `hook ${linkStart.replace(':', '.')}` }),
      });
      if (!r.ok) throw new Error();
      onChange({ project: target });
      setNewName('');
      setLink('');
      setLinkNote(labels.linkAdded);
      await reload();
    } catch {
      setLinkNote(labels.linkFailed);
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
      <div className="hook-library-row hook-library-link">
        <Link2 size={13} /> {labels.fromLink}
        <input value={link} onChange={(e) => setLink(e.target.value)} placeholder={labels.linkPlaceholder} />
        <label>{labels.linkStart} <input value={linkStart} onChange={(e) => setLinkStart(e.target.value)} style={{ width: 64 }} /></label>
        <label>{labels.linkLength}
          <select value={linkLen} onChange={(e) => setLinkLen(Number(e.target.value))}>
            {[2, 3, 4, 5, 6, 8].map((n) => <option key={n} value={n}>{n}s</option>)}
          </select>
        </label>
        <button type="button" className="ai-btn" disabled={busy || !link.trim() || !(newName.trim() || project)} onClick={addFromLink}>
          {busy ? labels.linkAdding : labels.linkAdd}
        </button>
        {linkNote && <small>{linkNote}</small>}
      </div>
      {project && (current?.items.length ? (
        <div className="hook-library-items">
          {current.items.map((it) => (
            <div key={it.name} className={`hook-library-item ${mode === 'pick' && file === it.name ? 'is-picked' : ''}`}
              onClick={() => onChange({ mode: 'pick', file: it.name })}>
              <video src={`/api/hook-library/file/${encodeURIComponent(project)}/${encodeURIComponent(it.name)}?v=${rev}`} muted preload="metadata"
                onMouseEnter={(e) => e.currentTarget.play().catch(() => {})} onMouseLeave={(e) => { e.currentTarget.pause(); e.currentTarget.currentTime = 0; }} />
              <small title={it.name}>{it.name} · {it.duration.toFixed(1)}s</small>
              <button type="button" className="ai-ghost-btn hook-item-edit" onClick={(e) => { e.stopPropagation(); setEditing(it.name); }} aria-label={labels.edit} title={labels.edit}><Pencil size={12} /></button>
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
      {editing && current?.items.find((x) => x.name === editing) && (
        <HookEditModal project={project} item={current.items.find((x) => x.name === editing)!} labels={labels.editor}
          onClose={() => setEditing(null)}
          onSaved={(newName) => {
            if (file === editing && newName !== editing) onChange({ file: newName });
            setEditing(null);
            setRev((n) => n + 1);
            reload();
          }} />
      )}
    </div>
  );
}
