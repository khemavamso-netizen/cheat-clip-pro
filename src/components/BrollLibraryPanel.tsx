import { useEffect, useRef, useState } from 'react';
import { Trash2, Upload } from 'lucide-react';

export interface BrollLibraryLabels {
  title: string;
  hint: string;
  upload: string;
  empty: string;
  uploading: string;
  failed: string;
}

interface Item {
  file: string;
  kind: 'image' | 'video';
  tags: string[];
}

/** The user's own B-roll files. File names are the words matched against what is said in the clip. */
export default function BrollLibraryPanel({ labels }: { labels: BrollLibraryLabels }) {
  const [items, setItems] = useState<Item[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const inputRef = useRef<HTMLInputElement | null>(null);

  const load = () => fetch('/api/broll-library').then((r) => r.json()).then((d) => setItems(d.items || [])).catch(() => {});
  useEffect(() => { load(); }, []);

  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    setBusy(true);
    setError('');
    for (const f of Array.from(files)) {
      const fd = new FormData();
      fd.append('file', f);
      const r = await fetch('/api/broll-library', { method: 'POST', body: fd }).catch(() => null);
      if (!r || !r.ok) setError(`${labels.failed}: ${f.name}`);
    }
    setBusy(false);
    if (inputRef.current) inputRef.current.value = '';
    load();
  };

  const remove = async (file: string) => {
    await fetch(`/api/broll-library/${encodeURIComponent(file)}`, { method: 'DELETE' }).catch(() => {});
    load();
  };

  return (
    <div className="broll-library">
      <div className="broll-library-head">
        <span>{labels.title} ({items.length})</span>
        <button type="button" className="pill-btn" onClick={() => inputRef.current?.click()} disabled={busy}>
          <Upload size={12} /> {busy ? labels.uploading : labels.upload}
        </button>
        <input ref={inputRef} type="file" multiple accept="image/jpeg,image/png,image/webp,video/mp4,video/quicktime,video/webm"
          style={{ display: 'none' }} onChange={(e) => upload(e.target.files)} />
      </div>
      <p className="safe-zone-hint">{labels.hint}</p>
      {error && <p className="safe-zone-hint" style={{ color: 'var(--status-error)' }}>{error}</p>}
      {items.length === 0 ? (
        <p className="safe-zone-hint">{labels.empty}</p>
      ) : (
        <div className="broll-grid">
          {items.map((it) => {
            const src = `/api/broll-library/file/${encodeURIComponent(it.file)}`;
            return (
              <div key={it.file} className="broll-item" title={it.file}>
                {it.kind === 'video'
                  ? <video src={src} muted preload="metadata" />
                  : <img src={src} alt="" loading="lazy" />}
                <span>{it.tags.join(' ') || it.file}</span>
                <button type="button" aria-label="Delete" onClick={() => remove(it.file)}><Trash2 size={11} /></button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
