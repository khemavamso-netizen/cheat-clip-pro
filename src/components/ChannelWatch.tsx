import { useCallback, useEffect, useState } from 'react';
import { Radio, RefreshCw, X } from 'lucide-react';

interface Channel { url: string; name: string; last_checked: number; seen_count: number }
interface NewVideo { id: string; title: string; url: string; channel: string }

export interface ChannelWatchLabels {
  title: string;
  hint: string;
  placeholder: string;
  add: string;
  check: string;
  checking: string;
  none: string;
  found: (n: number) => string;
  added: string;
  lastChecked: (when: string) => string;
}

const AUTO_KEY = 'cheatclip_channels_last_auto_check';
const AUTO_EVERY_MS = 6 * 3600_000;

/**
 * Watched YouTube channels: new uploads go straight into the link queue (analysed / rendered with the
 * current settings when the queue runs). Checked when the app opens (at most every 6 h) and on demand.
 */
export default function ChannelWatch({ labels, onNewVideos }: { labels: ChannelWatchLabels; onNewVideos: (urls: string[]) => void }) {
  const [channels, setChannels] = useState<Channel[]>([]);
  const [url, setUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');

  const load = useCallback(() => fetch('/api/channels').then((r) => r.json()).then((d) => setChannels(d.channels || [])).catch(() => {}), []);

  const check = useCallback(async (silent = false) => {
    setBusy(true);
    try {
      const r = await fetch('/api/channels/check', { method: 'POST' });
      const d = r.ok ? await r.json() : { new: [] };
      const fresh: NewVideo[] = d.new || [];
      if (fresh.length) onNewVideos(fresh.map((v) => v.url));
      if (!silent || fresh.length) setNote(fresh.length ? labels.found(fresh.length) : labels.none);
      try { localStorage.setItem(AUTO_KEY, String(Date.now())); } catch { /* ignore */ }
    } finally {
      setBusy(false);
      load();
    }
  }, [labels, load, onNewVideos]);

  useEffect(() => {
    load().then(() => {
      let last = 0;
      try { last = Number(localStorage.getItem(AUTO_KEY) || 0); } catch { /* ignore */ }
      if (Date.now() - last > AUTO_EVERY_MS) check(true);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const add = async () => {
    if (!url.trim()) return;
    setBusy(true);
    setNote('');
    try {
      const r = await fetch('/api/channels', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) setNote(d.detail || 'Error');
      else { setUrl(''); setNote(labels.added); }
    } finally {
      setBusy(false);
      load();
    }
  };

  const remove = async (u: string) => {
    await fetch(`/api/channels?url=${encodeURIComponent(u)}`, { method: 'DELETE' }).catch(() => {});
    load();
  };

  return (
    <div className="channel-watch">
      <div className="channel-watch-head"><Radio size={15} /> <b>{labels.title}</b></div>
      <p className="link-queue-hint">{labels.hint}</p>
      <div className="channel-watch-add">
        <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder={labels.placeholder}
          onKeyDown={(e) => { if (e.key === 'Enter') add(); }} />
        <button type="button" className="ai-btn" onClick={add} disabled={busy || !url.trim()}>{labels.add}</button>
      </div>
      {channels.length > 0 && (
        <>
          <ul className="channel-watch-list">
            {channels.map((c) => (
              <li key={c.url}>
                <span title={c.url}>{c.name}</span>
                <small>{labels.lastChecked(new Date(c.last_checked * 1000).toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' }))}</small>
                <button type="button" className="ai-ghost-btn" onClick={() => remove(c.url)} aria-label="Remove"><X size={13} /></button>
              </li>
            ))}
          </ul>
          <button type="button" className="ai-btn" onClick={() => check(false)} disabled={busy}>
            <RefreshCw size={13} /> {busy ? labels.checking : labels.check}
          </button>
        </>
      )}
      {note && <span className="link-queue-note">{note}</span>}
    </div>
  );
}
