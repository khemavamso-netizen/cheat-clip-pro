import { useEffect, useState } from 'react';
import { formatLeft, getPosted, removePosted, updatePosted, type PostedClip } from '../utils/postTracker';
import { insights, topHashtags, weekSummary } from '../utils/performance';

export interface PostTrackerLabels {
  title: string;
  empty: string;
  claimIn: (left: string) => string;
  claimLate: string;
  claimed: string;
  publicUntil: (left: string) => string;
  publicDone: string;
  remove: string;
  views: string;
  insightsTitle: string;
  insightsNeed: (n: number) => string;
  insightLine: (label: string, value: string, x: string, n: number) => string;
  insightsNone: string;
  weekTitle: string;
  weekLine: (posts: number, views: string, change: string) => string;
  weekBest: (title: string, views: string, platform: string) => string;
  weekNoViews: string;
  weekTags: (tags: string) => string;
  weekNext: (tip: string) => string;
}

/** Posted clips with their claim deadline and "keep public until" date (marketplace rules). */
export default function PostTracker({ labels, lang }: { labels: PostTrackerLabels; lang: 'id' | 'en' }) {
  const [items, setItems] = useState<PostedClip[]>(() => getPosted());
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const reload = () => setItems(getPosted());
    window.addEventListener('cheatclip-posted-changed', reload);
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => { window.removeEventListener('cheatclip-posted-changed', reload); window.clearInterval(timer); };
  }, []);

  if (!items.length) return <p className="post-tracker-empty">{labels.empty}</p>;
  const ins = insights(items);
  const wk = weekSummary(items, now);
  const tags = topHashtags(items, 4);
  const nf = (n: number) => n.toLocaleString(lang === 'id' ? 'id-ID' : 'en-US');
  const change = wk.prevViews ? `${wk.views >= wk.prevViews ? '+' : ''}${Math.round(((wk.views - wk.prevViews) / wk.prevViews) * 100)}%` : '—';
  return (
    <div className="post-tracker">
      <span className="recent-list-title">{labels.title}</span>
      {wk.posts > 0 && (
        <div className="post-insights post-week">
          <b>🗓 {labels.weekTitle}</b>
          <small>{labels.weekLine(wk.posts, nf(wk.views), change)}</small>
          {wk.best ? <small>{labels.weekBest(wk.best.title, nf(wk.best.views || 0), wk.bestPlatform || wk.best.platform)}</small> : <small>{labels.weekNoViews}</small>}
          {tags.length > 0 && <small>{labels.weekTags(tags.map((x) => x.tag).join(' '))}</small>}
          {ins.best[0] && <small>{labels.weekNext(labels.insightLine(ins.best[0].label, ins.best[0].value, ins.best[0].vsAll.toFixed(1), ins.best[0].samples))}</small>}
        </div>
      )}
      <div className="post-insights">
        <b>📈 {labels.insightsTitle}</b>
        {ins.samples < 3 ? <small>{labels.insightsNeed(3 - ins.samples)}</small>
          : ins.best.length === 0 ? <small>{labels.insightsNone}</small>
          : ins.best.slice(0, 4).map((b) => (
            <small key={b.label}>{labels.insightLine(b.label, b.value, b.vsAll.toFixed(1), b.samples)}</small>
          ))}
      </div>
      {[...items].reverse().slice(0, 30).map((p) => {
        const claimLeft = p.claimBy ? p.claimBy - now : null;
        const publicLeft = p.keepPublicUntil ? p.keepPublicUntil - now : null;
        return (
          <div key={p.id} className="post-row">
            <div className="post-row-main">
              <b title={p.title}>{p.title}</b>
              <small>{p.platform}{p.campaign ? ` · ${p.campaign}` : ''} · {new Date(p.postedAt).toLocaleString(lang === 'id' ? 'id-ID' : 'en-US', { dateStyle: 'short', timeStyle: 'short' })}</small>
            </div>
            <div className="post-row-tags">
              {claimLeft !== null && !p.claimed && (
                <span className={`post-chip ${claimLeft < 0 ? 'is-bad' : claimLeft < 15 * 60_000 ? 'is-warn' : ''}`}>
                  {claimLeft < 0 ? labels.claimLate : labels.claimIn(formatLeft(claimLeft, lang))}
                </span>
              )}
              <input className="post-views" type="number" min={0} placeholder={labels.views} value={p.views ?? ''}
                onChange={(e) => updatePosted(p.id, { views: e.target.value === '' ? undefined : Math.max(0, Number(e.target.value)) })} />
              <label className="post-claimed">
                <input type="checkbox" checked={p.claimed} onChange={(e) => updatePosted(p.id, { claimed: e.target.checked })} /> {labels.claimed}
              </label>
              {publicLeft !== null && (
                <span className={`post-chip ${publicLeft < 0 ? 'is-ok' : ''}`}>
                  {publicLeft < 0 ? labels.publicDone : labels.publicUntil(formatLeft(publicLeft, lang))}
                </span>
              )}
              <button type="button" className="post-remove" onClick={() => removePosted(p.id)} title={labels.remove}>×</button>
            </div>
          </div>
        );
      })}
    </div>
  );
}
