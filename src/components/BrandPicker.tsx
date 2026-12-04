import { useEffect, useState } from 'react';
import { Palette } from 'lucide-react';

export interface BrandAccount {
  id: string;
  display_name: string;
  brand: string;
  variant: string;
  background: string;
  foreground: string;
  accents: string[];
  content_focus: string;
  wordmark: string;
  highlight: string;
  username_verified?: boolean;
}

export interface BrandPickerLabels {
  title: string;
  hint: string;
  none: string;
  focus: string;
  unverified: string;
  empty: string;
}

let cache: Promise<BrandAccount[]> | null = null;
function loadBrands(): Promise<BrandAccount[]> {
  if (!cache) cache = fetch('/api/brands').then((r) => (r.ok ? r.json() : { accounts: [] })).then((d) => d.accounts || []).catch(() => []);
  return cache;
}

/** Brand account the clips are rendered for (wordmark watermark + brand captions and cards). */
export default function BrandPicker({ value, labels, onChange }: { value: string; labels: BrandPickerLabels; onChange: (id: string) => void }) {
  const [accounts, setAccounts] = useState<BrandAccount[]>([]);
  useEffect(() => { loadBrands().then(setAccounts); }, []);
  const groups = [...new Set(accounts.map((a) => a.brand))];
  const current = accounts.find((a) => a.id === value);
  if (!accounts.length) return <p className="safe-zone-hint" style={{ margin: 0 }}>{labels.empty}</p>;
  return (
    <div className="brand-picker">
      <div className="hook-library-head"><Palette size={14} /> <b>{labels.title}</b></div>
      <p className="safe-zone-hint" style={{ margin: 0 }}>{labels.hint}</p>
      <div className="brand-groups">
        <button type="button" className={`brand-chip ${!value ? 'is-on' : ''}`} onClick={() => onChange('')}>{labels.none}</button>
        {groups.map((g) => (
          <div key={g} className="brand-group">
            <small>{g.toUpperCase()}</small>
            <div className="brand-chips">
              {accounts.filter((a) => a.brand === g).map((a) => (
                <button key={a.id} type="button" title={a.content_focus}
                  className={`brand-chip ${value === a.id ? 'is-on' : ''}`}
                  style={{ background: a.background, color: a.foreground, borderColor: value === a.id ? a.highlight : 'transparent' }}
                  onClick={() => onChange(a.id)}>
                  {a.brand === 'sela' ? a.wordmark.split(' ')[0] : a.wordmark.split(' ').slice(1).join(' ') || a.wordmark}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
      {current && (
        <div className="brand-current">
          <img src={`/api/brands/wordmark/${encodeURIComponent(current.id)}`} alt={current.wordmark} />
          <small>{labels.focus}: {current.content_focus}{current.username_verified === false ? ` · ${labels.unverified}` : ''}</small>
        </div>
      )}
    </div>
  );
}
