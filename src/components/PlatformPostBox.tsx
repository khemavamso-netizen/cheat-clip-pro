import { useState } from 'react';
import { Copy, MessageCircleQuestion } from 'lucide-react';
import { topHashtags } from '../utils/performance';
import { rememberCaption } from '../utils/postTracker';
import { getAiEngine } from '../services/providerSettings';
import type { ViralClip } from '../types';
import { buildPlatformPost, POST_PLATFORMS, type PostPlatform } from '../utils/platformPost';
import { bannedList, findBanned, getActivePreset } from '../utils/campaignPresets';

interface Props {
  clip: ViralClip;
  uiLang: 'id' | 'en';
  labels: { caption: string; copy: string; copyTooltip: string; platforms: Record<PostPlatform, string>; campaignNote?: (name: string) => string;
    provenTags?: string; addQuestion?: string; addingQuestion?: string; bannedNote?: (words: string) => string };
  onCopy: (text: string, label: string) => void;
}

/** Caption + hashtags with one tab per platform (TikTok / Reels / Shorts) and a copy button. */
export default function PlatformPostBox({ clip, uiLang, labels, onCopy }: Props) {
  const [platform, setPlatform] = useState<PostPlatform>('all');
  const campaign = getActivePreset();
  // Only the platforms the active campaign allows (Threads / X use the general text)
  const allowed = campaign?.platforms?.length
    ? POST_PLATFORMS.filter((p) => p === 'all' || campaign.platforms!.includes(p === 'reels' ? 'reels' : p === 'shorts' ? 'shorts' : 'tiktok'))
    : POST_PLATFORMS;
  const current = allowed.includes(platform) ? platform : 'all';
  const [question, setQuestion] = useState('');
  const [busyQ, setBusyQ] = useState(false);
  const [extraTags, setExtraTags] = useState<string[]>([]);
  const proven = topHashtags();
  const base = buildPlatformPost(clip, current, uiLang, campaign);
  const have = new Set((base.match(/#[\p{L}\p{N}_]+/gu) || []).map((x) => x.toLowerCase()));
  const tagsToAdd = extraTags.filter((tg) => !have.has(tg));
  const text = [question ? `${question}` : '', base + (tagsToAdd.length ? ` ${tagsToAdd.join(' ')}` : '')].filter(Boolean).join('\n\n');
  const fetchQuestion = async () => {
    setBusyQ(true);
    try {
      const r = await fetch('/api/comment-question', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: clip.title_suggestion || clip.title, text: clip.transcript || '', lang: uiLang, engine: getAiEngine(), avoid: bannedList(campaign) }),
      });
      if (r.ok) setQuestion((await r.json()).question || '');
    } finally {
      setBusyQ(false);
    }
  };
  return (
    <div className="suggestion-item platform-post" onClick={(e) => e.stopPropagation()}>
      <div className="platform-post-head">
        <span className="suggestion-label">{labels.caption}</span>
        <div className="platform-post-tabs" role="tablist">
          {allowed.map((p) => (
            <button key={p} type="button" role="tab" aria-selected={platform === p}
              className={current === p ? 'is-active' : ''} onClick={() => setPlatform(p)}>
              {labels.platforms[p]}
            </button>
          ))}
        </div>
      </div>
      <div className="platform-post-body">
        <span className="suggestion-value" style={{ whiteSpace: 'pre-line', flex: 1 }}>{text}</span>
        <button type="button" className="copy-mini-btn" title={labels.copyTooltip}
          onClick={() => { rememberCaption(clip.title_suggestion || clip.title || '', text); onCopy(text, `Caption (${labels.platforms[current]})`); }}
          style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: '0.25rem', whiteSpace: 'nowrap' }}>
          <Copy size={12} /> {labels.copy}
        </button>
      </div>
      <div className="platform-post-extras">
        {labels.addQuestion && !question && (
          <button type="button" className="ai-ghost-btn" onClick={fetchQuestion} disabled={busyQ}>
            <MessageCircleQuestion size={12} /> {busyQ ? labels.addingQuestion : labels.addQuestion}
          </button>
        )}
        {labels.provenTags && proven.length > 0 && (
          <span className="platform-post-proven">
            {labels.provenTags}
            {proven.map((p) => (
              <button key={p.tag} type="button" className={extraTags.includes(p.tag) || have.has(p.tag) ? 'is-on' : ''}
                title={`${p.vsAll.toFixed(1)}x · ${p.samples}`}
                onClick={() => setExtraTags((cur) => cur.includes(p.tag) ? cur.filter((x) => x !== p.tag) : [...cur, p.tag])}>{p.tag}</button>
            ))}
          </span>
        )}
      </div>
      {campaign && findBanned(text, campaign).length > 0 && labels.bannedNote && (
        <p className="platform-post-note platform-post-banned">⚠ {labels.bannedNote(findBanned(text, campaign).join(', '))}</p>
      )}
      {campaign && labels.campaignNote && <p className="platform-post-note">{labels.campaignNote(campaign.name)}</p>}
    </div>
  );
}
