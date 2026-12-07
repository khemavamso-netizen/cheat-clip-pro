import { useState } from 'react';
import { Gauge, Check, AlertTriangle, Info } from 'lucide-react';
import { ALGO_PLATFORMS, checkAlgorithm, recommendedPatch, type AlgoInput, type AlgoPlatform, type CheckId } from '../utils/platformAlgo';

export interface AlgoCheckLabels {
  title: string;
  hint: string;
  platforms: Record<AlgoPlatform, string>;
  score: (n: number) => string;
  checks: Record<CheckId, { ok: string; bad: (detail?: string) => string }>;
  apply: string;
  applied: string;
  allGood: string;
  tipsTitle: string;
  tips: Record<AlgoPlatform, string[]>;
}

/** Scores the current Studio settings against what TikTok / Reels / Shorts reward, with a one-click fix. */
export default function AlgoCheckPanel({ input, initialPlatform, labels, onApply }: {
  input: AlgoInput;
  initialPlatform: AlgoPlatform;
  labels: AlgoCheckLabels;
  onApply: (patch: Record<string, unknown>) => void;
}) {
  const [platform, setPlatform] = useState<AlgoPlatform>(initialPlatform);
  const { score, checks } = checkAlgorithm(platform, input);
  const patch = recommendedPatch(platform, input);
  const fixable = Object.keys(patch).length > 0;
  const tone = score >= 85 ? 'is-good' : score >= 60 ? 'is-mid' : 'is-low';
  // advisory checks (weight 0) last
  const sorted = [...checks].sort((a, b) => Number(a.ok) - Number(b.ok) || b.weight - a.weight);

  return (
    <div className="algo-check">
      <div className="algo-check-head">
        <span className="group-title"><Gauge size={14} /> {labels.title}</span>
        <div className="algo-check-platforms" role="tablist">
          {ALGO_PLATFORMS.map((p) => (
            <button key={p} type="button" role="tab" aria-selected={platform === p}
              className={`pill-btn ${platform === p ? 'active' : ''}`} onClick={() => setPlatform(p)}>
              {labels.platforms[p]}
            </button>
          ))}
        </div>
      </div>
      <p className="algo-check-hint">{labels.hint}</p>
      <div className={`algo-score ${tone}`}>
        <div className="algo-score-bar"><span style={{ width: `${score}%` }} /></div>
        <b>{labels.score(score)}</b>
      </div>
      <ul className="algo-check-list">
        {sorted.map((c) => (
          <li key={c.id} className={c.ok ? 'is-ok' : c.weight === 0 ? 'is-info' : 'is-bad'}>
            {c.ok ? <Check size={13} /> : c.weight === 0 ? <Info size={13} /> : <AlertTriangle size={13} />}
            <span>{c.ok ? labels.checks[c.id].ok : labels.checks[c.id].bad(c.detail)}</span>
          </li>
        ))}
      </ul>
      {fixable ? (
        <button type="button" className="glowing-btn algo-apply" onClick={() => onApply(patch)}>{labels.apply}</button>
      ) : (
        <small className="algo-all-good">{labels.allGood}</small>
      )}
      <details className="algo-tips">
        <summary>{labels.tipsTitle}</summary>
        <ul>{labels.tips[platform].map((tip) => <li key={tip}>{tip}</li>)}</ul>
      </details>
    </div>
  );
}
