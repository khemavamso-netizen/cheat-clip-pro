import { useEffect, useMemo, useState } from 'react';
import { CalendarDays, Bell, Download, Check, X } from 'lucide-react';
import type { PostPlatformId } from '../utils/campaignPresets';
import { getSchedule, removeScheduled, scheduleClips, toIcs, updateScheduled, type ScheduledPost } from '../utils/postSchedule';
import { getAutopilot } from '../utils/autopilot';

export interface PostingCalendarLabels {
  title: string;
  hint: string;
  times: string;
  platforms: string;
  planAll: (n: number) => string;
  planned: (n: number) => string;
  nothingNew: string;
  empty: string;
  due: string;
  done: string;
  remove: string;
  ics: string;
  notify: string;
  notifyOn: string;
  notifyTitle: string;
}

const PLATFORMS: PostPlatformId[] = ['tiktok', 'reels', 'shorts'];
const HOURS_KEY = 'cheatclip_post_hours';

/**
 * Spreads the rendered clips over the coming days (posting stays manual). Reminds while the app is open
 * (browser notification when allowed) and exports a calendar file with alarms.
 */
export default function PostingCalendar({ clips, labels, lang, onPosted }: {
  clips: { title: string; file?: string }[];
  labels: PostingCalendarLabels;
  lang: 'id' | 'en';
  onPosted: (p: ScheduledPost) => void;
}) {
  const [items, setItems] = useState<ScheduledPost[]>(() => getSchedule());
  const [hoursText, setHoursText] = useState(() => {
    try { return localStorage.getItem(HOURS_KEY) || '12, 19'; } catch { return '12, 19'; }
  });
  const [platforms, setPlatforms] = useState<PostPlatformId[]>(['tiktok', 'reels', 'shorts']);
  const [note, setNote] = useState('');
  const [now, setNow] = useState(() => Date.now());
  const [perm, setPerm] = useState(() => (typeof Notification !== 'undefined' ? Notification.permission : 'denied'));

  useEffect(() => {
    const reload = () => setItems(getSchedule());
    window.addEventListener('cheatclip-schedule-changed', reload);
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => { window.removeEventListener('cheatclip-schedule-changed', reload); window.clearInterval(timer); };
  }, []);

  // reminders while the app is open
  useEffect(() => {
    for (const p of items) {
      if (!p.done && !p.notified && p.at <= now) {
        if (perm === 'granted') {
          try { new Notification(labels.notifyTitle, { body: `${p.title} · ${p.platforms.join(', ')}` }); } catch { /* ignore */ }
        }
        updateScheduled(p.id, { notified: true });
      }
    }
  }, [now, items, perm, labels.notifyTitle]);

  const hours = useMemo(() => hoursText.split(/[,\s]+/).map((h) => {
    const [hh, mm] = h.split(/[:.]/);
    return Number(hh) + (Number(mm || 0) / 60);
  }).filter((h) => Number.isFinite(h) && h >= 0 && h < 24), [hoursText]);

  // autopilot: finished clips go straight into the plan
  const clipKey = clips.map((c) => c.title).join('|');
  useEffect(() => {
    if (!getAutopilot() || !clips.length || !hours.length) return;
    const added = scheduleClips(clips, platforms, { hours });
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (added.length) setNote(labels.planned(added.length));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clipKey]);

  const plan = () => {
    try { localStorage.setItem(HOURS_KEY, hoursText); } catch { /* ignore */ }
    const added = scheduleClips(clips, platforms, { hours });
    setNote(added.length ? labels.planned(added.length) : labels.nothingNew);
  };

  const downloadIcs = () => {
    const blob = new Blob([toIcs(items)], { type: 'text/calendar' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'posting-plan.ics';
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  };

  const pending = items.filter((p) => !p.done);
  const fmt = (ms: number) => new Date(ms).toLocaleString(lang === 'id' ? 'id-ID' : 'en-US', { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

  return (
    <div className="posting-calendar">
      <div className="posting-calendar-head"><CalendarDays size={15} /> <b>{labels.title}</b></div>
      <p className="link-queue-hint">{labels.hint}</p>
      <div className="posting-calendar-controls">
        <label>{labels.times} <input value={hoursText} onChange={(e) => setHoursText(e.target.value)} placeholder="12, 19" /></label>
        <span className="posting-calendar-plats">
          {labels.platforms}
          {PLATFORMS.map((pl) => (
            <button key={pl} type="button" className={`pill-btn ${platforms.includes(pl) ? 'active' : ''}`}
              onClick={() => setPlatforms((cur) => cur.includes(pl) ? cur.filter((x) => x !== pl) : [...cur, pl])}>{pl}</button>
          ))}
        </span>
      </div>
      <div className="posting-calendar-actions">
        <button type="button" className="ai-btn" disabled={!clips.length || !hours.length || !platforms.length} onClick={plan}>
          {labels.planAll(clips.length)}
        </button>
        {pending.length > 0 && <button type="button" className="ai-ghost-btn" onClick={downloadIcs}><Download size={13} /> {labels.ics}</button>}
        {typeof Notification !== 'undefined' && perm !== 'granted' && pending.length > 0 && (
          <button type="button" className="ai-ghost-btn" onClick={() => Notification.requestPermission().then(setPerm)}><Bell size={13} /> {labels.notify}</button>
        )}
        {perm === 'granted' && pending.length > 0 && <small className="posting-calendar-on"><Bell size={12} /> {labels.notifyOn}</small>}
      </div>
      {note && <span className="link-queue-note">{note}</span>}
      {pending.length === 0 ? <p className="post-tracker-empty">{labels.empty}</p> : (
        <ul className="posting-calendar-list">
          {pending.slice(0, 40).map((p) => (
            <li key={p.id} className={p.at <= now ? 'is-due' : ''}>
              <span className="posting-when">{fmt(p.at)}</span>
              <span className="posting-title" title={p.title}>{p.title}</span>
              <small>{p.platforms.join(' · ')}</small>
              {p.at <= now && <span className="post-chip is-warn">{labels.due}</span>}
              <button type="button" className="ai-ghost-btn" title={labels.done} onClick={() => { updateScheduled(p.id, { done: true }); onPosted(p); }}><Check size={13} /></button>
              <button type="button" className="ai-ghost-btn" title={labels.remove} onClick={() => removeScheduled(p.id)}><X size={13} /></button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
