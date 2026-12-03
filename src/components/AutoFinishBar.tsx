import React, { useState } from 'react';
import { Wand2 } from 'lucide-react';
import { useLanguage } from '../locales';
import { AUTO_FINISH_AFTER_KEY, AUTO_FINISH_COUNT_KEY, AUTO_FINISH_COUNT_OPTIONS as COUNT_OPTIONS, AUTO_FINISH_PLATFORM_KEY, getAutoFinishAfterAnalysis, getSavedAutoFinishCount, getSavedAutoFinishPlatform, type AutoFinishPlatform } from '../services/autoFinishSettings';


/**
 * One-click "finished product": picks the best clips by virality score and renders them
 * as ready-to-post 9:16 videos with burned-in captions, using the current Studio settings.
 */
export const AutoFinishBar: React.FC<{
  totalClips: number;
  disabled?: boolean;
  onAutoFinish: (count: number) => void;
}> = ({ totalClips, disabled, onAutoFinish }) => {
  const { t } = useLanguage();
  const [count, setCount] = useState<number>(getSavedAutoFinishCount);
  const [platform, setPlatform] = useState<AutoFinishPlatform>(getSavedAutoFinishPlatform);
  const options = COUNT_OPTIONS.filter((n) => n <= Math.max(1, totalClips));
  const effective = Math.min(count, Math.max(1, totalClips));

  return (
    <div className="auto-finish-bar">
      <div className="auto-finish-text">
        <span className="auto-finish-title">{t.autoFinish.title}</span>
        <span className="auto-finish-sub">{t.autoFinish.subtitle}</span>
      </div>
      <div className="auto-finish-actions">
        <div className="auto-finish-count" role="radiogroup" aria-label={t.autoFinish.platformLabel}>
          {(['tiktok', 'instagram', 'all'] as AutoFinishPlatform[]).map((p) => (
            <button
              key={p}
              type="button"
              role="radio"
              aria-checked={platform === p}
              className={platform === p ? 'is-active' : ''}
              onClick={() => {
                setPlatform(p);
                try { localStorage.setItem(AUTO_FINISH_PLATFORM_KEY, p); } catch { /* ignore */ }
              }}
            >
              {t.autoFinish.platforms[p]}
            </button>
          ))}
        </div>
        <div className="auto-finish-count" role="radiogroup" aria-label={t.autoFinish.countLabel}>
          {options.map((n) => (
            <button
              key={n}
              type="button"
              role="radio"
              aria-checked={effective === n}
              className={effective === n ? 'is-active' : ''}
              onClick={() => {
                setCount(n);
                try { localStorage.setItem(AUTO_FINISH_COUNT_KEY, String(n)); } catch { /* ignore */ }
              }}
            >
              {n}
            </button>
          ))}
        </div>
        <button
          type="button"
          className="auto-finish-btn"
          disabled={disabled || totalClips === 0}
          onClick={() => onAutoFinish(effective)}
        >
          <Wand2 size={15} /> {t.autoFinish.button(effective)}
        </button>
      </div>
    </div>
  );
};


/** Source-tab switch: render the top clips as finished videos as soon as analysis completes. */
export const AutoFinishToggle: React.FC = () => {
  const { t } = useLanguage();
  const [on, setOn] = useState<boolean>(getAutoFinishAfterAnalysis);
  const count = getSavedAutoFinishCount();
  return (
    <label className="auto-finish-toggle">
      <input
        type="checkbox"
        checked={on}
        onChange={(e) => {
          setOn(e.target.checked);
          try { localStorage.setItem(AUTO_FINISH_AFTER_KEY, e.target.checked ? '1' : '0'); } catch { /* ignore */ }
        }}
      />
      <span className="auto-finish-toggle-text">
        <span className="auto-finish-toggle-label">{t.autoFinish.toggleLabel}</span>
        <span className="auto-finish-toggle-hint">{t.autoFinish.toggleHint(count)}</span>
      </span>
    </label>
  );
};
