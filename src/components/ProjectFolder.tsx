import { useCallback, useEffect, useRef, useState } from 'react';
import { FolderOpen } from 'lucide-react';

interface ProjectFile { name: string; size: number; mtime: number; kind: 'video' | 'cover' | 'proof'; url: string }
interface Project { folder: string; video_id: string | null; files: ProjectFile[]; videos: number }

export interface ProjectFolderLabels {
  button: (n: number) => string;
  title: string;
  empty: string;
  kinds: { video: string; cover: string; proof: string };
}

/**
 * The active project's folder: everything rendered from this source video (exports/by_video/<title> [<id>]/),
 * so clips of different sources never mix.
 */
export default function ProjectFolder({ videoId, labels, refreshKey }: { videoId: string; labels: ProjectFolderLabels; refreshKey?: unknown }) {
  const [project, setProject] = useState<Project | null>(null);
  const [open, setOpen] = useState(false);
  const boxRef = useRef<HTMLDivElement | null>(null);

  const load = useCallback(() => {
    fetch('/api/projects')
      .then((r) => (r.ok ? r.json() : { projects: [] }))
      .then((d) => setProject((d.projects as Project[]).find((p) => p.video_id && videoId.endsWith(p.video_id)) || null))
      .catch(() => {});
  }, [videoId]);
  useEffect(() => { load(); }, [load, refreshKey]);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [open]);

  const n = project?.videos || 0;
  return (
    <div className="project-folder" ref={boxRef}>
      <button type="button" className="project-folder-btn" onClick={() => { setOpen((v) => !v); load(); }}>
        <FolderOpen size={14} /> {labels.button(n)}
      </button>
      {open && (
        <div className="project-folder-pop">
          <b>{labels.title}</b>
          {project && <small className="project-folder-path">exports/by_video/{project.folder}</small>}
          {!project || !project.files.length ? (
            <p>{labels.empty}</p>
          ) : (
            <ul>
              {project.files.map((f) => (
                <li key={f.name}>
                  <span className={`pf-kind pf-${f.kind}`}>{labels.kinds[f.kind]}</span>
                  <a href={f.url} download={f.name} title={f.name}>{f.name}</a>
                  <small>{(f.size / 1_048_576).toFixed(1)} MB</small>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
