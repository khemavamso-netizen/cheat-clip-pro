import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { BarChart3, CheckCircle2, ChevronDown, Cpu, KeyRound, Network, RefreshCw, Search, Sparkles, Terminal, XCircle, Zap, Globe, Plug } from 'lucide-react';
import {
  type AiProvider,
  type CliTool,
  NINEROUTER_DEFAULT_URL,
  updateExtraProviderSettings,
  useExtraProviderSettings,
} from '../../services/providerSettings';

/* ───────────────────────── Provider picker ───────────────────────── */

const PROVIDER_CARDS: Array<{
  id: AiProvider;
  title: string;
  subtitle: string;
  icon: React.ReactNode;
  badge?: string;
}> = [
  { id: 'ninerouter', title: '9router', subtitle: 'OAuth Claude · Codex · Antigravity', icon: <Network size={18} />, badge: 'Rekomendasi' },
  { id: 'cli', title: 'CLI Lokal', subtitle: 'Claude Code · Codex · Gemini CLI', icon: <Terminal size={18} /> },
  { id: 'gemini', title: 'Gemini API', subtitle: 'API key Google AI Studio', icon: <Sparkles size={18} /> },
  { id: 'openrouter', title: 'OpenRouter', subtitle: 'Banyak model, 1 API key', icon: <Globe size={18} /> },
  { id: 'openai_compatible', title: 'Custom', subtitle: 'Endpoint OpenAI-compatible', icon: <Plug size={18} /> },
  { id: 'local', title: 'Tanpa AI', subtitle: 'Heatmap · hook · reaksi, offline', icon: <BarChart3 size={18} /> },
];

export const ProviderPicker: React.FC<{
  value: AiProvider;
  onChange: (provider: AiProvider) => void;
}> = ({ value, onChange }) => (
  <div className="ai-provider-grid" role="radiogroup" aria-label="AI engine">
    {PROVIDER_CARDS.map((card) => {
      const active = card.id === value;
      return (
        <button
          key={card.id}
          type="button"
          role="radio"
          aria-checked={active}
          className={`ai-provider-card${active ? ' is-active' : ''}`}
          onClick={() => onChange(card.id)}
        >
          <span className="ai-provider-icon">{card.icon}</span>
          <span className="ai-provider-text">
            <span className="ai-provider-title">
              {card.title}
              {card.badge && <span className="ai-badge">{card.badge}</span>}
            </span>
            <span className="ai-provider-sub">{card.subtitle}</span>
          </span>
        </button>
      );
    })}
  </div>
);

/* ───────────────────────── Shared bits ───────────────────────── */

type TestState = { status: 'idle' | 'testing' | 'ok' | 'error'; message: string };

const TestResult: React.FC<{ state: TestState }> = ({ state }) => {
  if (state.status === 'idle') return null;
  if (state.status === 'testing') {
    return <div className="ai-test-result is-testing"><RefreshCw size={14} className="ai-spin" /> Menguji koneksi…</div>;
  }
  const ok = state.status === 'ok';
  return (
    <div className={`ai-test-result ${ok ? 'is-ok' : 'is-error'}`}>
      {ok ? <CheckCircle2 size={14} /> : <XCircle size={14} />}
      <span>{state.message}</span>
    </div>
  );
};

/* ───────────────────────── 9router ───────────────────────── */

interface NineRouterStatus {
  base_url: string;
  reachable: boolean;
  key_detected: boolean;
  key_source: 'request' | 'auto' | 'none';
  groups: Array<{ prefix: string; label: string; models: string[] }>;
  connections: Array<{ provider: string; prefix: string; auth_type: string; accounts: number; active: number }>;
  error: string | null;
}

const CONNECTION_LABELS: Record<string, string> = {
  claude: 'Claude',
  codex: 'Codex',
  antigravity: 'Antigravity',
  'gemini-cli': 'Gemini CLI',
};

const QUICK_PICKS = [
  { prefix: 'cc', hint: 'sonnet' },
  { prefix: 'ag', hint: 'flash' },
  { prefix: 'cx', hint: '' },
];

export const NineRouterPanel: React.FC = () => {
  const settings = useExtraProviderSettings();
  const [status, setStatus] = useState<NineRouterStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [group, setGroup] = useState<string>('all');
  const [query, setQuery] = useState('');
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [test, setTest] = useState<TestState>({ status: 'idle', message: '' });

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({ base_url: settings.ninerouterBaseUrl || NINEROUTER_DEFAULT_URL });
      const headers: Record<string, string> = {};
      if (settings.ninerouterApiKey.trim()) headers['X-Custom-API-Key'] = settings.ninerouterApiKey.trim();
      const res = await fetch(`/api/providers/ninerouter?${params}`, { headers });
      setStatus(await res.json());
    } catch (err) {
      setStatus({
        base_url: settings.ninerouterBaseUrl, reachable: false, key_detected: false, key_source: 'none',
        groups: [], connections: [], error: err instanceof Error ? err.message : 'Gagal menghubungi backend',
      });
    } finally {
      setLoading(false);
    }
  }, [settings.ninerouterBaseUrl, settings.ninerouterApiKey]);

  useEffect(() => {
    const t = setTimeout(refresh, 300);
    return () => clearTimeout(t);
  }, [refresh]);

  // Pick a sensible default model once the list arrives.
  useEffect(() => {
    if (!status?.reachable || settings.ninerouterModel) return;
    const all = status.groups.flatMap((g) => g.models);
    for (const pick of QUICK_PICKS) {
      const m = all.find((id) => id.startsWith(`${pick.prefix}/`) && id.includes(pick.hint));
      if (m) { updateExtraProviderSettings({ ninerouterModel: m }); return; }
    }
    if (all[0]) updateExtraProviderSettings({ ninerouterModel: all[0] });
  }, [status, settings.ninerouterModel]);

  const visibleModels = useMemo(() => {
    if (!status) return [];
    const q = query.trim().toLowerCase();
    return status.groups
      .filter((g) => group === 'all' || g.prefix === group)
      .flatMap((g) => g.models.map((m) => ({ id: m, group: g })))
      .filter((m) => !q || m.id.toLowerCase().includes(q));
  }, [status, group, query]);

  const runTest = async () => {
    if (!settings.ninerouterModel) return;
    setTest({ status: 'testing', message: '' });
    const started = performance.now();
    try {
      const res = await fetch('/api/test-custom-model', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          base_url: settings.ninerouterBaseUrl || NINEROUTER_DEFAULT_URL,
          model: settings.ninerouterModel,
          ...(settings.ninerouterApiKey.trim() ? { api_key: settings.ninerouterApiKey.trim() } : {}),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data?.status === 'ok') {
        setTest({ status: 'ok', message: `${settings.ninerouterModel} siap dipakai (${data.latency_ms ?? Math.round(performance.now() - started)} ms)` });
      } else {
        setTest({ status: 'error', message: String(data?.detail || data?.message || `HTTP ${res.status}`) });
      }
    } catch (err) {
      setTest({ status: 'error', message: err instanceof Error ? err.message : 'Gagal' });
    }
  };

  const connected = status?.reachable;

  return (
    <div className="ai-panel">
      <div className={`ai-status-row ${connected ? 'is-ok' : status ? 'is-error' : ''}`}>
        <span className="ai-dot" />
        <span className="ai-status-text">
          {loading && !status ? 'Mengecek 9router…'
            : connected ? `Terhubung ke 9router · ${status!.groups.reduce((n, g) => n + g.models.length, 0)} model`
              : `9router tidak terjangkau${status?.error ? ` (${status.error})` : ''}`}
        </span>
        <button type="button" className="ai-ghost-btn" onClick={refresh} disabled={loading} title="Cek ulang">
          <RefreshCw size={14} className={loading ? 'ai-spin' : ''} />
        </button>
      </div>

      {!connected && status && (
        <div className="ai-hint">
          Jalankan 9router dulu di terminal: <code>9router</code> lalu hubungkan akun Claude / Codex / Antigravity lewat dashboard-nya
          (<a href="http://localhost:20128" target="_blank" rel="noreferrer">localhost:20128</a>).
        </div>
      )}

      {status && status.connections.length > 0 && (
        <div className="ai-chip-row" aria-label="Akun OAuth di 9router">
          {status.connections.map((c) => (
            <span key={c.provider} className={`ai-chip ${c.active ? 'is-ok' : 'is-off'}`}>
              {c.active ? <CheckCircle2 size={12} /> : <XCircle size={12} />}
              {CONNECTION_LABELS[c.provider] ?? c.provider}
              {c.active > 1 && <span className="ai-chip-count">×{c.active}</span>}
            </span>
          ))}
        </div>
      )}

      {connected && (
        <>
          <div className="ai-field">
            <label className="ai-label">Pilih model</label>
            <div className="ai-seg">
              <button type="button" className={group === 'all' ? 'is-active' : ''} onClick={() => setGroup('all')}>Semua</button>
              {status!.groups.map((g) => (
                <button key={g.prefix} type="button" className={group === g.prefix ? 'is-active' : ''} onClick={() => setGroup(g.prefix)}>
                  {g.label.replace(' (OAuth)', '')}
                </button>
              ))}
            </div>
            <div className="ai-search">
              <Search size={14} />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Cari model… (mis. sonnet, flash, gpt)" />
            </div>
            <div className="ai-model-list" role="listbox">
              {visibleModels.length === 0 && <div className="ai-empty">Tidak ada model yang cocok.</div>}
              {visibleModels.map((m) => {
                const active = m.id === settings.ninerouterModel;
                return (
                  <button
                    key={m.id}
                    type="button"
                    role="option"
                    aria-selected={active}
                    className={`ai-model-item${active ? ' is-active' : ''}`}
                    onClick={() => { updateExtraProviderSettings({ ninerouterModel: m.id }); setTest({ status: 'idle', message: '' }); }}
                  >
                    <span className="ai-model-name">{m.id.split('/').slice(1).join('/') || m.id}</span>
                    <span className="ai-model-tag">{m.group.label.replace(' (OAuth)', '')}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="ai-actions">
            <div className="ai-selected">
              <Cpu size={14} /> {settings.ninerouterModel || 'Belum ada model dipilih'}
            </div>
            <button type="button" className="ai-btn" onClick={runTest} disabled={!settings.ninerouterModel || test.status === 'testing'}>
              <Zap size={14} /> Tes model
            </button>
          </div>
          <TestResult state={test} />
        </>
      )}

      <button type="button" className="ai-advanced-toggle" onClick={() => setShowAdvanced((v) => !v)} aria-expanded={showAdvanced}>
        <ChevronDown size={14} style={{ transform: showAdvanced ? 'rotate(180deg)' : 'none', transition: 'transform .15s' }} />
        Pengaturan lanjutan
      </button>
      {showAdvanced && (
        <div className="ai-advanced">
          <div className="ai-field">
            <label className="ai-label">Alamat 9router</label>
            <input
              className="ai-input"
              value={settings.ninerouterBaseUrl}
              onChange={(e) => updateExtraProviderSettings({ ninerouterBaseUrl: e.target.value })}
              placeholder={NINEROUTER_DEFAULT_URL}
            />
          </div>
          <div className="ai-field">
            <label className="ai-label"><KeyRound size={13} /> API key 9router <span className="ai-optional">opsional</span></label>
            <input
              className="ai-input"
              type="password"
              autoComplete="off"
              value={settings.ninerouterApiKey}
              onChange={(e) => updateExtraProviderSettings({ ninerouterApiKey: e.target.value })}
              placeholder={status?.key_source === 'auto' ? 'Terdeteksi otomatis dari 9router lokal' : 'Tempel key dari dashboard 9router'}
            />
          </div>
        </div>
      )}
    </div>
  );
};

/* ───────────────────────── CLI ───────────────────────── */

interface CliToolInfo { id: CliTool; label: string; installed: boolean; login_hint: string; models: string[] }

export const CliPanel: React.FC = () => {
  const settings = useExtraProviderSettings();
  const [tools, setTools] = useState<CliToolInfo[] | null>(null);
  const [allowed, setAllowed] = useState(true);
  const [test, setTest] = useState<TestState>({ status: 'idle', message: '' });

  const load = useCallback(async () => {
    try {
      const res = await fetch('/api/providers/cli');
      const data = await res.json();
      setTools(data.tools);
      setAllowed(data.allowed !== false);
    } catch {
      setTools([]);
    }
  }, []);

  useEffect(() => {
    const t = setTimeout(load, 0);
    return () => clearTimeout(t);
  }, [load]);

  const current = tools?.find((t) => t.id === settings.cliTool);

  const runTest = async () => {
    setTest({ status: 'testing', message: '' });
    try {
      const res = await fetch('/api/providers/cli/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tool: settings.cliTool, model: settings.cliModel || undefined }),
      });
      const data = await res.json().catch(() => ({}));
      if (data?.status === 'ok') setTest({ status: 'ok', message: `${data.message} (${data.latency_ms} ms)` });
      else setTest({ status: 'error', message: String(data?.detail || data?.message || `HTTP ${res.status}`) });
    } catch (err) {
      setTest({ status: 'error', message: err instanceof Error ? err.message : 'Gagal' });
    }
  };

  return (
    <div className="ai-panel">
      {!allowed && (
        <div className="ai-hint is-warn">
          Mode CLI hanya bisa dipakai saat app dibuka dari komputer ini (localhost).
        </div>
      )}
      <div className="ai-field">
        <label className="ai-label">Pilih CLI</label>
        <div className="ai-cli-grid">
          {(tools ?? []).map((tool) => {
            const active = tool.id === settings.cliTool;
            return (
              <button
                key={tool.id}
                type="button"
                className={`ai-cli-card${active ? ' is-active' : ''}${tool.installed ? '' : ' is-missing'}`}
                onClick={() => { updateExtraProviderSettings({ cliTool: tool.id, cliModel: '' }); setTest({ status: 'idle', message: '' }); }}
              >
                <span className="ai-cli-name">{tool.label}</span>
                <span className={`ai-cli-state ${tool.installed ? 'is-ok' : 'is-off'}`}>
                  {tool.installed ? 'Terpasang' : 'Belum terpasang'}
                </span>
              </button>
            );
          })}
          {tools === null && <div className="ai-empty">Mendeteksi CLI…</div>}
        </div>
      </div>

      {current && (
        <div className="ai-hint">
          Pakai login resmi CLI. Kalau belum login, jalankan sekali di terminal: <code>{current.login_hint}</code>
        </div>
      )}

      <div className="ai-field">
        <label className="ai-label">Model <span className="ai-optional">opsional — kosong = default CLI</span></label>
        <input
          className="ai-input"
          value={settings.cliModel}
          onChange={(e) => updateExtraProviderSettings({ cliModel: e.target.value })}
          placeholder="default"
        />
        {current && (
          <div className="ai-chip-row">
            {current.models.map((m) => (
              <button key={m} type="button" className={`ai-chip is-button${settings.cliModel === m ? ' is-ok' : ''}`} onClick={() => updateExtraProviderSettings({ cliModel: m })}>
                {m}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="ai-actions">
        <div className="ai-selected"><Terminal size={14} /> {current?.label ?? settings.cliTool} · {settings.cliModel || 'default'}</div>
        <button type="button" className="ai-btn" onClick={runTest} disabled={!current?.installed || !allowed || test.status === 'testing'}>
          <Zap size={14} /> Tes CLI
        </button>
      </div>
      <TestResult state={test} />
    </div>
  );
};
