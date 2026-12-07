import { useEffect, useState } from 'react';
import { Film } from 'lucide-react';
import type { ViralClip } from '../types';
import { loadHookProjects } from '../utils/hookLibrary';

export interface SaveAsHookLabels {
  open: string;
  project: string;
  seconds: string;
  save: string;
  saving: string;
  saved: (project: string) => string;
  failed: string;
}

const fmt = (s: number) => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, '0')}`;

/** Saves a few seconds of this clip (from its hook moment) into a project's hook library. */
export default function SaveAsHook({ clip, source, labels }: { clip: ViralClip; source: string; labels: SaveAsHookLabels }) {
  const [open, setOpen] = useState(false);
  const [projects, setProjects] = useState<string[]>([]);
  const [project, setProject] = useState('');
  const [start, setStart] = useState(() => Math.max(clip.start_time, (clip.hook_time ?? clip.start_time) - 0.3));
  const [len, setLen] = useState(3);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (open) loadHookProjects().then((ps) => { setProjects(ps.map((p) => p.project)); if (!project && ps[0]) setProject(ps[0].project); });
  }, [open, project]);

  const save = async () => {
    setBusy(true);
    setNote('');
    try {
      const r = await fetch('/api/hook-library/from-source', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source_url: source, start, end: Math.min(clip.end_time, start + len), project, name: (clip.title_suggestion || clip.title || 'hook').slice(0, 50) }),
      });
      if (!r.ok) throw new Error();
      setNote(labels.saved(project));
      window.dispatchEvent(new Event('cheatclip-hooks-changed'));
    } catch {
      setNote(labels.failed);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="save-hook" onClick={(e) => e.stopPropagation()}>
      <button type="button" className="ai-ghost-btn" onClick={() => setOpen((v) => !v)}><Film size={13} /> {labels.open}</button>
      {open && (
        <div className="save-hook-form">
          <label>{labels.project}
            <input list="hook-projects" value={project} onChange={(e) => setProject(e.target.value)} maxLength={60} />
            <datalist id="hook-projects">{projects.map((p) => <option key={p} value={p} />)}</datalist>
          </label>
          <label>{labels.seconds}
            <input type="range" min={clip.start_time} max={Math.max(clip.start_time, clip.end_time - 1)} step={0.1} value={start} onChange={(e) => setStart(Number(e.target.value))} />
            <b>{fmt(start)}</b>
            <select value={len} onChange={(e) => setLen(Number(e.target.value))}>
              {[2, 3, 4, 5, 6, 8].map((n) => <option key={n} value={n}>{n}s</option>)}
            </select>
          </label>
          <button type="button" className="ai-btn" disabled={busy || !project.trim() || !source} onClick={save}>{busy ? labels.saving : labels.save}</button>
          {note && <small>{note}</small>}
        </div>
      )}
    </div>
  );
}
