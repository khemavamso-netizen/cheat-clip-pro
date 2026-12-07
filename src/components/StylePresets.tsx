import { useEffect, useRef, useState } from 'react';
import { Bookmark, Trash2 } from 'lucide-react';

/**
 * Named style presets: the whole Studio configuration ("Podcast", "Gaming", "Kampanye Milkow") saved under
 * a name and applied with one click. A preset is a copy of the saved Studio preferences; applying it writes
 * them back and asks the Studio to reload its state from them.
 */
const KEY = 'cheatclip_style_presets_v1';

export interface StylePresetLabels {
  button: string;
  title: string;
  namePlaceholder: string;
  save: string;
  empty: string;
  apply: string;
  saved: (name: string) => string;
  applied: (name: string) => string;
}

type Store = Record<string, { prefs: unknown; savedAt: number }>;

function load(): Store {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '{}');
    return raw && typeof raw === 'object' ? raw : {};
  } catch {
    return {};
  }
}

export default function StylePresets({ prefsKey, labels, onApplied }: { prefsKey: string; labels: StylePresetLabels; onApplied: () => void }) {
  const [open, setOpen] = useState(false);
  const [store, setStore] = useState<Store>(load);
  const [name, setName] = useState('');
  const [note, setNote] = useState('');
  const boxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [open]);

  const persist = (s: Store) => {
    setStore(s);
    try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* storage full */ }
  };

  const save = () => {
    const n = name.trim().slice(0, 40);
    if (!n) return;
    let prefs: unknown = {};
    try { prefs = JSON.parse(localStorage.getItem(prefsKey) || '{}'); } catch { /* ignore */ }
    persist({ ...store, [n]: { prefs, savedAt: Date.now() } });
    setName('');
    setNote(labels.saved(n));
  };

  const apply = (n: string) => {
    try { localStorage.setItem(prefsKey, JSON.stringify(store[n].prefs)); } catch { return; }
    setNote(labels.applied(n));
    setOpen(false);
    onApplied();
  };

  const remove = (n: string) => {
    const next = { ...store };
    delete next[n];
    persist(next);
  };

  const names = Object.keys(store).sort((a, b) => store[b].savedAt - store[a].savedAt);
  return (
    <div className="style-presets" ref={boxRef}>
      <button type="button" className="style-presets-btn" onClick={() => setOpen((v) => !v)}>
        <Bookmark size={13} /> {labels.button}{names.length ? ` (${names.length})` : ''} ▾
      </button>
      {open && (
        <div className="style-presets-pop">
          <b>{labels.title}</b>
          <div className="style-presets-save">
            <input value={name} maxLength={40} placeholder={labels.namePlaceholder} onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') save(); }} />
            <button type="button" className="pill-btn active" onClick={save} disabled={!name.trim()}>{labels.save}</button>
          </div>
          {names.length === 0 ? <p>{labels.empty}</p> : (
            <ul>
              {names.map((n) => (
                <li key={n}>
                  <button type="button" className="style-preset-apply" onClick={() => apply(n)} title={labels.apply}>{n}</button>
                  <button type="button" className="style-preset-del" onClick={() => remove(n)} aria-label="Delete"><Trash2 size={12} /></button>
                </li>
              ))}
            </ul>
          )}
          {note && <small>{note}</small>}
        </div>
      )}
    </div>
  );
}
