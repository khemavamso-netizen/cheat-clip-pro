import { useEffect, useState } from 'react';
import { Keyboard, X } from 'lucide-react';

export interface ShortcutHelpLabels {
  title: string;
  open: string;
  groups: { title: string; keys: [string, string][] }[];
}

/** "?" opens the list of keyboard shortcuts (also a small button in the corner). */
export default function ShortcutHelp({ labels }: { labels: ShortcutHelpLabels }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable)) return;
      if (e.key === '?') { e.preventDefault(); setOpen((v) => !v); }
      else if (e.key === 'Escape') setOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  return (
    <>
      <button type="button" className="shortcut-help-fab" onClick={() => setOpen(true)} title={labels.open} aria-label={labels.open}>
        <Keyboard size={16} />
      </button>
      {open && (
        <div className="shortcut-help-backdrop" onClick={() => setOpen(false)}>
          <div className="shortcut-help" role="dialog" aria-label={labels.title} onClick={(e) => e.stopPropagation()}>
            <div className="shortcut-help-head">
              <b>{labels.title}</b>
              <button type="button" className="ai-ghost-btn" onClick={() => setOpen(false)} aria-label="Close"><X size={15} /></button>
            </div>
            {labels.groups.map((g) => (
              <div key={g.title} className="shortcut-help-group">
                <span>{g.title}</span>
                {g.keys.map(([k, d]) => (
                  <div key={k} className="shortcut-help-row"><kbd>{k}</kbd><small>{d}</small></div>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}
    </>
  );
}
