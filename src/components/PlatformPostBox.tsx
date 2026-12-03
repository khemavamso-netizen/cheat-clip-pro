import { useState } from 'react';
import { Copy } from 'lucide-react';
import type { ViralClip } from '../types';
import { buildPlatformPost, POST_PLATFORMS, type PostPlatform } from '../utils/platformPost';

interface Props {
  clip: ViralClip;
  uiLang: 'id' | 'en';
  labels: { caption: string; copy: string; copyTooltip: string; platforms: Record<PostPlatform, string> };
  onCopy: (text: string, label: string) => void;
}

/** Caption + hashtags with one tab per platform (TikTok / Reels / Shorts) and a copy button. */
export default function PlatformPostBox({ clip, uiLang, labels, onCopy }: Props) {
  const [platform, setPlatform] = useState<PostPlatform>('all');
  const text = buildPlatformPost(clip, platform, uiLang);
  return (
    <div className="suggestion-item platform-post" onClick={(e) => e.stopPropagation()}>
      <div className="platform-post-head">
        <span className="suggestion-label">{labels.caption}</span>
        <div className="platform-post-tabs" role="tablist">
          {POST_PLATFORMS.map((p) => (
            <button key={p} type="button" role="tab" aria-selected={platform === p}
              className={platform === p ? 'is-active' : ''} onClick={() => setPlatform(p)}>
              {labels.platforms[p]}
            </button>
          ))}
        </div>
      </div>
      <div className="platform-post-body">
        <span className="suggestion-value" style={{ whiteSpace: 'pre-line', flex: 1 }}>{text}</span>
        <button type="button" className="copy-mini-btn" title={labels.copyTooltip}
          onClick={() => onCopy(text, `Caption (${labels.platforms[platform]})`)}
          style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: '0.25rem', whiteSpace: 'nowrap' }}>
          <Copy size={12} /> {labels.copy}
        </button>
      </div>
    </div>
  );
}
