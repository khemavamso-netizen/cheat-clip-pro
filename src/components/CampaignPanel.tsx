import { useEffect, useState } from 'react';
import { parseBrief } from '../utils/briefParser';
import { useLanguage } from '../locales';
import type { CampaignPreset } from '../utils/campaignPresets';
import {
  loadPresets, savePresets, getActiveId, setActiveId, newPreset, MARKETPLACE_DEFAULTS, POST_PLATFORM_IDS,
  estimateEarnings, formatMoney, mergeServerPresets, type Marketplace,
} from '../utils/campaignPresets';

const MAX_LOGO_BYTES = 600 * 1024;

export function CampaignPanel({ disabled }: { disabled?: boolean }) {
  const { t } = useLanguage();
  const c = t.campaign;
  const [presets, setPresets] = useState<CampaignPreset[]>(() => loadPresets());
  const [activeId, setActive] = useState<string>(() => {
    const id = getActiveId();
    return loadPresets().some((p) => p.id === id) ? id : '';
  });
  const [draft, setDraft] = useState<CampaignPreset | null>(null);
  const [error, setError] = useState('');
  const [calcViews, setCalcViews] = useState(50000);
  const [pasteOpen, setPasteOpen] = useState(false);
  const [pasteText, setPasteText] = useState('');
  // presets prepared on this computer (backend/data/campaign_presets.json) show up in every browser
  useEffect(() => {
    mergeServerPresets().then((n) => { if (n) setPresets(loadPresets()); });
  }, []);
  const active = presets.find((p) => p.id === activeId) || null;
  const est = estimateEarnings(calcViews, active);

  const select = (id: string) => { setActive(id); setActiveId(id); };

  const persist = (list: CampaignPreset[]) => {
    if (!savePresets(list)) { setError(c.storageFull); return false; }
    setPresets(list); setError(''); return true;
  };

  const save = () => {
    if (!draft) return;
    const d = { ...draft, name: draft.name.trim() || c.untitled };
    const exists = presets.some((p) => p.id === d.id);
    const list = exists ? presets.map((p) => (p.id === d.id ? d : p)) : [...presets, d];
    if (persist(list)) { select(d.id); setDraft(null); }
  };

  const remove = () => {
    if (!draft) return;
    if (!window.confirm(c.confirmDelete)) return;
    if (persist(presets.filter((p) => p.id !== draft.id))) {
      if (activeId === draft.id) select('');
      setDraft(null);
    }
  };

  const onLogo = (file?: File) => {
    if (!file || !draft) return;
    if (file.size > MAX_LOGO_BYTES) { setError(c.logoTooBig); return; }
    const reader = new FileReader();
    reader.onload = () => { setError(''); setDraft((d) => (d ? { ...d, logoDataUrl: String(reader.result) } : d)); };
    reader.readAsDataURL(file);
  };

  const num = (v: string) => (v.trim() === '' ? null : Math.max(0, Number(v)) || null);
  const field = { display: 'flex', flexDirection: 'column' as const, gap: '0.35rem' };
  const lbl = { fontSize: '0.8rem', fontWeight: 600, color: 'var(--text-secondary)' };

  return (
    <div className="campaign-panel" style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
      <label style={{ fontSize: '0.875rem', fontWeight: 600, color: 'var(--text-secondary)' }}>
        {c.title} <span style={{ color: 'var(--text-muted)', fontSize: '0.75rem', fontWeight: 400 }}>{t.form.optional}</span>
      </label>
      <div style={{ display: 'flex', gap: '0.5rem' }}>
        <select className="form-input" style={{ height: '42px', flex: 1 }} value={activeId}
          onChange={(e) => select(e.target.value)} disabled={disabled}>
          <option value="">{c.none}</option>
          {presets.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <button type="button" className="pill-btn" disabled={disabled} onClick={() => setDraft(newPreset())}>{c.new}</button>
        <button type="button" className="pill-btn" disabled={disabled} onClick={() => setPasteOpen((v) => !v)}>{c.pasteBrief}</button>
        {activeId && (
          <button type="button" className="pill-btn" disabled={disabled}
            onClick={() => setDraft({ ...(presets.find((p) => p.id === activeId) as CampaignPreset) })}>{c.edit}</button>
        )}
      </div>
      {error && <span style={{ color: 'var(--danger, #f87171)', fontSize: '0.75rem' }}>{error}</span>}

      {active && !draft && active.cpm ? (
        <div className="campaign-calc">
          <span>{c.calcTitle}</span>
          <input className="form-input" type="number" min={0} step={1000} value={calcViews}
            onChange={(e) => setCalcViews(Math.max(0, Number(e.target.value) || 0))} />
          <span>{c.calcViews}</span>
          {est && (
            <b>
              {est.belowMin
                ? c.calcBelowMin(active.minViews || 0)
                : `≈ ${formatMoney(est.net, active.currency)} (${c.calcAfterFee(active.feePct || 0)})`}
            </b>
          )}
        </div>
      ) : null}

      {pasteOpen && !draft && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
          <small style={{ color: 'var(--text-secondary)' }}>{c.pasteBriefHint}</small>
          <textarea className="form-input" rows={6} value={pasteText} onChange={(e) => setPasteText(e.target.value)} placeholder={c.pasteBriefPlaceholder} />
          <div style={{ display: 'flex', gap: '0.4rem' }}>
            <button type="button" className="pill-btn active" disabled={!pasteText.trim()}
              onClick={() => { setDraft(parseBrief(pasteText)); setPasteOpen(false); setPasteText(''); }}>{c.pasteBriefGo}</button>
            <button type="button" className="pill-btn" onClick={() => { setPasteOpen(false); setPasteText(''); }}>{c.cancel}</button>
          </div>
        </div>
      )}
      {draft && (
        <div className="campaign-editor" style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem', padding: '0.75rem', border: '1px solid var(--border, #333)', borderRadius: 10 }}>
          <div style={field}><span style={lbl}>{c.marketplace}</span>
            <div className="toggle-pill-group" style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem' }}>
              {(['clippo', 'konten', 'contentrewards', 'other'] as Marketplace[]).map((m) => (
                <button key={m} type="button" className={`pill-btn ${draft.marketplace === m ? 'active' : ''}`}
                  onClick={() => setDraft({ ...draft, marketplace: m, ...MARKETPLACE_DEFAULTS[m] })}>{c.marketplaces[m]}</button>
              ))}
            </div>
            <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>{c.marketplaceHint}</span></div>
          <div style={field}><span style={lbl}>{c.name}</span>
            <input className="form-input" value={draft.name} placeholder={c.namePlaceholder}
              onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></div>
          <div style={field}><span style={lbl}>{c.brief}</span>
            <textarea className="form-input" rows={5} maxLength={3000} value={draft.brief} placeholder={c.briefPlaceholder}
              onChange={(e) => setDraft({ ...draft, brief: e.target.value })} /></div>
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <div style={{ ...field, flex: 1 }}><span style={lbl}>{c.minDuration}</span>
              <input className="form-input" type="number" min={0} max={600} value={draft.minDuration ?? ''}
                onChange={(e) => setDraft({ ...draft, minDuration: num(e.target.value) })} /></div>
            <div style={{ ...field, flex: 1 }}><span style={lbl}>{c.maxDuration}</span>
              <input className="form-input" type="number" min={0} max={600} value={draft.maxDuration ?? ''}
                onChange={(e) => setDraft({ ...draft, maxDuration: num(e.target.value) })} /></div>
          </div>
          <div style={field}><span style={lbl}>{c.platforms}</span>
            <div className="toggle-pill-group" style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem' }}>
              {POST_PLATFORM_IDS.map((pl) => {
                const on = (draft.platforms || []).includes(pl);
                return (
                  <button key={pl} type="button" className={`pill-btn ${on ? 'active' : ''}`}
                    onClick={() => setDraft({ ...draft, platforms: on ? (draft.platforms || []).filter((x) => x !== pl) : [...(draft.platforms || []), pl] })}>
                    {c.platformNames[pl]}
                  </button>
                );
              })}
            </div></div>
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
            <div style={{ ...field, flex: 1, minWidth: 110 }}><span style={lbl}>CPM ({draft.currency || 'IDR'} / 1K views)</span>
              <input className="form-input" type="number" min={0} step="any" value={draft.cpm ?? ''}
                onChange={(e) => setDraft({ ...draft, cpm: e.target.value === '' ? null : Math.max(0, Number(e.target.value)) })} /></div>
            <div style={{ ...field, flex: 1, minWidth: 90 }}><span style={lbl}>{c.currency}</span>
              <select className="form-input" value={draft.currency || 'IDR'} onChange={(e) => setDraft({ ...draft, currency: e.target.value as 'IDR' | 'USD' })}>
                <option value="IDR">IDR</option><option value="USD">USD</option>
              </select></div>
            <div style={{ ...field, flex: 1, minWidth: 90 }}><span style={lbl}>{c.feePct}</span>
              <input className="form-input" type="number" min={0} max={50} value={draft.feePct ?? 0}
                onChange={(e) => setDraft({ ...draft, feePct: Math.min(50, Math.max(0, Number(e.target.value) || 0)) })} /></div>
          </div>
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
            <div style={{ ...field, flex: 1, minWidth: 120 }}><span style={lbl}>{c.minViews}</span>
              <input className="form-input" type="number" min={0} value={draft.minViews ?? ''}
                onChange={(e) => setDraft({ ...draft, minViews: num(e.target.value) })} /></div>
            <div style={{ ...field, flex: 1, minWidth: 120 }}><span style={lbl}>{c.maxViews}</span>
              <input className="form-input" type="number" min={0} value={draft.maxViewsPerClip ?? ''}
                onChange={(e) => setDraft({ ...draft, maxViewsPerClip: num(e.target.value) })} /></div>
            <div style={{ ...field, flex: 1, minWidth: 120 }}><span style={lbl}>{c.startDate}</span>
              <input className="form-input" type="date" value={draft.startDate || ''}
                onChange={(e) => setDraft({ ...draft, startDate: e.target.value })} /></div>
          </div>
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
            <div style={{ ...field, flex: 1, minWidth: 140 }}><span style={lbl}>{c.claimWindow}</span>
              <input className="form-input" type="number" min={0} value={draft.claimWindowMin ?? ''}
                onChange={(e) => setDraft({ ...draft, claimWindowMin: num(e.target.value) })} /></div>
            <div style={{ ...field, flex: 1, minWidth: 140 }}><span style={lbl}>{c.retentionDays}</span>
              <input className="form-input" type="number" min={0} value={draft.retentionDays ?? ''}
                onChange={(e) => setDraft({ ...draft, retentionDays: num(e.target.value) })} /></div>
          </div>
          <div style={field}><span style={lbl}>{c.disclosure}</span>
            <div className="toggle-pill-group" style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem' }}>
              {['', '#Iklan', '#Ad', 'Paid partnership'].map((d) => (
                <button key={d || 'none'} type="button" className={`pill-btn ${(draft.disclosure || '') === d ? 'active' : ''}`}
                  onClick={() => setDraft({ ...draft, disclosure: d })}>{d || c.disclosureNone}</button>
              ))}
            </div></div>
          <div style={field}><span style={lbl}>{c.competitors}</span>
            <input className="form-input" value={draft.competitors || ''} placeholder={c.competitorsPlaceholder}
              onChange={(e) => setDraft({ ...draft, competitors: e.target.value })} /></div>
          <div className="campaign-checks">
            <label><input type="checkbox" checked={draft.aiAllowed !== false} onChange={(e) => setDraft({ ...draft, aiAllowed: e.target.checked })} /> {c.aiAllowed}</label>
            <label><input type="checkbox" checked={Boolean(draft.requireLogo)} onChange={(e) => setDraft({ ...draft, requireLogo: e.target.checked })} /> {c.requireLogo}</label>
            <label><input type="checkbox" checked={Boolean(draft.requireSound)} onChange={(e) => setDraft({ ...draft, requireSound: e.target.checked })} /> {c.requireSound}</label>
            <label><input type="checkbox" checked={Boolean(draft.requireOutro)} onChange={(e) => setDraft({ ...draft, requireOutro: e.target.checked })} /> {c.requireOutro}</label>
          </div>
          <div style={field}><span style={lbl}>{c.hashtags}</span>
            <input className="form-input" value={draft.hashtags} placeholder="#brand #campaign"
              onChange={(e) => setDraft({ ...draft, hashtags: e.target.value })} /></div>
          <div style={field}><span style={lbl}>{c.tagAccounts}</span>
            <input className="form-input" value={draft.tagAccounts} placeholder="@brand @clippo.id"
              onChange={(e) => setDraft({ ...draft, tagAccounts: e.target.value })} /></div>
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
            {(['tiktok', 'reels', 'shorts'] as const).map((pl) => (
              <div key={pl} style={{ ...field, flex: '1 1 150px' }}><span style={lbl}>{c.tagOn(c.tagPlatformNames[pl])}</span>
                <input className="form-input" value={draft.tagAccountsByPlatform?.[pl] || ''} placeholder="@akun"
                  onChange={(e) => setDraft({ ...draft, tagAccountsByPlatform: { ...(draft.tagAccountsByPlatform || {}), [pl]: e.target.value } })} /></div>
            ))}
          </div>
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
            <div style={{ ...field, flex: '0 0 140px' }}><span style={lbl}>{c.hookMaxPct}</span>
              <input className="form-input" type="number" min={0} max={100} value={draft.hookMaxPct ?? ''} placeholder="20"
                onChange={(e) => setDraft({ ...draft, hookMaxPct: num(e.target.value) })} /></div>
            <div style={{ ...field, flex: '1 1 240px' }}><span style={lbl}>{c.bannedPhrases}</span>
              <input className="form-input" value={draft.bannedPhrases || ''} placeholder={c.bannedPlaceholder}
                onChange={(e) => setDraft({ ...draft, bannedPhrases: e.target.value })} /></div>
          </div>
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <div style={{ ...field, flex: 3 }}><span style={lbl}>{c.ctaText}</span>
              <input className="form-input" value={draft.ctaText} maxLength={80} placeholder={c.ctaPlaceholder}
                onChange={(e) => setDraft({ ...draft, ctaText: e.target.value })} /></div>
            <div style={{ ...field, flex: 1 }}><span style={lbl}>{c.ctaSeconds}</span>
              <input className="form-input" type="number" min={1} max={10} step={0.5} value={draft.ctaSeconds}
                onChange={(e) => setDraft({ ...draft, ctaSeconds: Math.min(10, Math.max(1, Number(e.target.value) || 3)) })} /></div>
          </div>
          <div style={field}><span style={lbl}>{c.logo}</span>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              {draft.logoDataUrl && <img src={draft.logoDataUrl} alt="" style={{ height: 36, borderRadius: 6 }} />}
              <input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => onLogo(e.target.files?.[0])} />
              {draft.logoDataUrl && <button type="button" className="pill-btn" onClick={() => setDraft({ ...draft, logoDataUrl: undefined })}>{c.removeLogo}</button>}
            </div>
            <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>{c.logoHint}</span></div>
          <div style={{ display: 'flex', gap: '0.5rem', justifyContent: 'flex-end' }}>
            {presets.some((p) => p.id === draft.id) && <button type="button" className="pill-btn" onClick={remove}>{c.delete}</button>}
            <button type="button" className="pill-btn" onClick={() => { setDraft(null); setError(''); }}>{c.cancel}</button>
            <button type="button" className="pill-btn active" onClick={save}>{c.save}</button>
          </div>
        </div>
      )}
    </div>
  );
}
