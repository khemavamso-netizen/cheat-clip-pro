import { useEffect, useState } from 'react';
import { Clapperboard } from 'lucide-react';
import { loadHookProjects, type HookProject } from '../utils/hookLibrary';

export interface OutroLabels { title: string; hint: string; project: string; file: string; none: string; required: string }

/** Closing bumper / outro from the video library (add files there with "Add videos" or "From a link"). */
export default function OutroPicker({ labels, project, file, required, onChange }: {
  labels: OutroLabels;
  project: string;
  file: string;
  required?: boolean;
  onChange: (patch: { project?: string; file?: string }) => void;
}) {
  const [projects, setProjects] = useState<HookProject[]>([]);
  useEffect(() => {
    const load = () => loadHookProjects().then(setProjects);
    load();
    window.addEventListener('cheatclip-hooks-changed', load);
    return () => window.removeEventListener('cheatclip-hooks-changed', load);
  }, []);
  const items = projects.find((p) => p.project === project)?.items || [];
  return (
    <div className="outro-picker">
      <div className="hook-library-head"><Clapperboard size={14} /> <b>{labels.title}</b>
        {required && !file && <span className="outro-required">{labels.required}</span>}
      </div>
      <p className="safe-zone-hint" style={{ margin: 0 }}>{labels.hint}</p>
      <div className="hook-library-row">
        <label>{labels.project}
          <select value={project} onChange={(e) => onChange({ project: e.target.value, file: '' })}>
            <option value="">{labels.none}</option>
            {projects.map((p) => <option key={p.project} value={p.project}>{p.project}</option>)}
          </select>
        </label>
        {project && (
          <label>{labels.file}
            <select value={file} onChange={(e) => onChange({ file: e.target.value })}>
              <option value="">{labels.none}</option>
              {items.map((it) => <option key={it.name} value={it.name}>{it.name} · {it.duration.toFixed(1)}s</option>)}
            </select>
          </label>
        )}
      </div>
    </div>
  );
}
