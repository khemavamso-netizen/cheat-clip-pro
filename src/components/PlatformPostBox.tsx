import { useState } from 'react';
import { Copy } from 'lucide-react';
import type { ViralClip } from '../types';
import { buildPlatformPost, POST_PLATFORMS, type PostPlatform } from '../utils/platformPost';
import { getActivePreset } from '../utils/campaignPresets';

interface Props {
  clip: ViralClip;
  uiLang: 'id' | 'en';
  labels: { caption: string; copy: string; copyTooltip: string; platforms: Record<PostPlatform, string>; campaignNote?: (name: string) => string };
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
  const text = buildPlatformPost(clip, current, uiLang, campaign);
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
          onClick={() => onCopy(text, `Caption (${labels.platforms[current]})`)}
          style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: '0.25rem', whiteSpace: 'nowrap' }}>
          <Copy size={12} /> {labels.copy}
        </button>
      </div>
      {campaign && labels.campaignNote && <p className="platform-post-note">{labels.campaignNote(campaign.name)}</p>}
    </div>
  );
}
