import { useMemo, useState } from 'react';
import { Film, Layers, Sparkles } from 'lucide-react';
import type { AnalyzeResponse, HistoryEntry, ViralClip } from '../types';
import { getAiEngine } from '../services/providerSettings';
import { detectClipLanguage } from '../utils/hookIntro';

/** Clip handed to the Studio for a merged render (may come from another video). */
export type CompileClip = ViralClip & { source_url?: string; source_video_id?: string };

export interface CompileLabels {
  title: string;
  highlightBtn: string;
  highlightHint: string;
  crossTitle: string;
  crossHint: string;
  find: string;
  finding: string;
  noGroups: string;
  render: string;
  needTwo: string;
  bySource: { ai: string; heuristic: string };
}

interface Props {
  result: AnalyzeResponse;
  history: HistoryEntry[];
  disabled?: boolean;
  uiLang: 'id' | 'en';
  labels: CompileLabels;
  onRender: (clips: CompileClip[], title: string) => void;
}

interface Group {
  title: string;
  theme: string;
  items: { id: string; video: number; clip: number }[];
}

const HIGHLIGHT_COUNT = 4;
const HIGHLIGHT_SEC = 7.5;

function loadAnalysis(entry: HistoryEntry): AnalyzeResponse | null {
  try {
    const raw = localStorage.getItem(`cheat_clip_cache_${entry.video_id}_${entry.duration_pref}${entry.range_suffix || ''}`);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function sourceUrlOf(entry: HistoryEntry, data: AnalyzeResponse | null): string {
  if (entry.source_type === 'youtube' || !entry.source_type) return `https://www.youtube.com/watch?v=${entry.video_id}`;
  return data?.video_url || entry.video_url || entry.url;
}

/** The strongest ~7 s around a clip's hook (or its start). */
function hookWindow(c: ViralClip): { start_time: number; end_time: number } {
  const hook = typeof c.hook_time === 'number' && c.hook_time >= c.start_time && c.hook_time < c.end_time ? c.hook_time : c.start_time;
  const start = Math.max(c.start_time, hook - 1.0);
  const end = Math.min(c.end_time, start + HIGHLIGHT_SEC);
  return { start_time: Math.round(start * 100) / 100, end_time: Math.round(end * 100) / 100 };
}

/**
 * Highlight reel (the best moments of THIS video in one short) and cross-video compilations (related
 * moments from several analysed videos, grouped by the AI). Both render as one merged video.
 */
export default function CompilePanel({ result, history, disabled, uiLang, labels, onRender }: Props) {
  const [picked, setPicked] = useState<Record<string, boolean>>({ [result.video_id]: true });
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [source, setSource] = useState<'ai' | 'heuristic'>('heuristic');
  const [busy, setBusy] = useState(false);
  const [loadedVideos, setLoadedVideos] = useState<{ entry: HistoryEntry; data: AnalyzeResponse | null }[]>([]);
  const entries = useMemo(() => history.filter((h) => h.clip_count > 0).slice(0, 20), [history]);
  const chosen = entries.filter((e) => picked[e.video_id]);

  const highlight = () => {
    const top = [...(result.clips || [])].sort((a, b) => (b.virality_score || 0) - (a.virality_score || 0)).slice(0, HIGHLIGHT_COUNT);
    const clips = top.map((c) => ({ ...c, ...hookWindow(c), segments: undefined }))
      .sort((a, b) => a.start_time - b.start_time);
    onRender(clips, `Highlight: ${result.title || result.video_id}`);
  };

  const find = async () => {
    setBusy(true);
    setGroups(null);
    const loaded = chosen.map((e) => ({ entry: e, data: loadAnalysis(e) })).filter((x) => x.data?.clips?.length);
    const videos = loaded.map(({ entry, data }) => ({
      title: entry.title,
      clips: (data!.clips || []).slice(0, 15).map((c) => ({
        title: c.title_suggestion || c.title, summary: (c.transcript || '').slice(0, 160), quotes: (c.key_quotes || []).slice(0, 1),
      })),
    }));
    const lang = loaded[0]?.data?.clips?.[0] ? detectClipLanguage(loaded[0].data!.clips[0], uiLang) : uiLang;
    try {
      const r = await fetch('/api/compile-topics', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ videos, engine: getAiEngine(), lang }),
      });
      const d = r.ok ? await r.json() : { groups: [] };
      setGroups(d.groups || []);
      setSource(d.source === 'ai' ? 'ai' : 'heuristic');
      setLoadedVideos(loaded);
    } catch {
      setGroups([]);
    }
    setBusy(false);
  };

  const renderGroup = (g: Group) => {
    const clips: CompileClip[] = g.items.map((it) => {
      const { entry, data } = loadedVideos[it.video];
      const c = data!.clips[it.clip];
      return {
        ...c,
        ...hookWindow({ ...c, hook_time: c.hook_time }),
        end_time: Math.min(c.end_time, Math.max(c.start_time + 12, hookWindow(c).end_time)),
        segments: undefined,
        source_url: sourceUrlOf(entry, data),
        source_video_id: entry.video_id,
      } as CompileClip;
    });
    onRender(clips, g.title);
  };

  return (
    <div className="compile-panel">
      <div className="compile-row">
        <div>
          <div className="compile-title"><Film size={14} /> {labels.title}</div>
          <p className="compile-hint">{labels.highlightHint}</p>
        </div>
        <button type="button" className="pill-btn active" disabled={disabled || !(result.clips || []).length} onClick={highlight}>
          <Sparkles size={12} /> {labels.highlightBtn}
        </button>
      </div>

      <div className="compile-cross">
        <div className="compile-title"><Layers size={14} /> {labels.crossTitle}</div>
        <p className="compile-hint">{labels.crossHint}</p>
        <div className="compile-videos">
          {entries.map((e) => (
            <label key={e.video_id + e.duration_pref + (e.range_suffix || '')} className={`compile-video ${picked[e.video_id] ? 'is-on' : ''}`}>
              <input type="checkbox" checked={!!picked[e.video_id]} onChange={() => setPicked((p) => ({ ...p, [e.video_id]: !p[e.video_id] }))} />
              {e.thumbnail && <img src={e.thumbnail} alt="" />}
              <span>{e.title}</span>
            </label>
          ))}
        </div>
        <button type="button" className="pill-btn" disabled={busy || chosen.length < 2} onClick={find}>
          {busy ? labels.finding : chosen.length < 2 ? labels.needTwo : labels.find}
        </button>
        {groups && (groups.length === 0 ? (
          <p className="compile-hint">{labels.noGroups}</p>
        ) : (
          <div className="compile-groups">
            <span className="compile-hint">{labels.bySource[source]}</span>
            {groups.map((g, gi) => (
              <div key={gi} className="compile-group">
                <div>
                  <b>{g.title}</b>
                  <p>{g.theme}</p>
                  <small>{g.items.map((it) => {
                    const x = loadedVideos[it.video];
                    const c = x?.data?.clips?.[it.clip];
                    return c ? `${x.entry.title.slice(0, 18)}… · ${c.title_suggestion || c.title}` : it.id;
                  }).join('  →  ')}</small>
                </div>
                <button type="button" className="pill-btn active" disabled={disabled} onClick={() => renderGroup(g)}>{labels.render}</button>
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
