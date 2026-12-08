import { useSyncExternalStore } from 'react';

/** All AI engines the analyzer can use. */
export type AiProvider = 'gemini' | 'openrouter' | 'openai_compatible' | 'ninerouter' | 'cli' | 'local';

export const AI_PROVIDERS: AiProvider[] = ['ninerouter', 'cli', 'gemini', 'openrouter', 'openai_compatible', 'local'];

export function isAiProvider(value: unknown): value is AiProvider {
  return typeof value === 'string' && (AI_PROVIDERS as string[]).includes(value);
}

export type CliTool = 'claude' | 'codex' | 'gemini';

export interface ExtraProviderSettings {
  ninerouterBaseUrl: string;
  ninerouterApiKey: string;
  ninerouterModel: string;
  cliTool: CliTool;
  cliModel: string;
}

const STORAGE_KEY = 'cheat_clip_extra_providers';

export const NINEROUTER_DEFAULT_URL = 'http://localhost:20128/v1';

const DEFAULTS: ExtraProviderSettings = {
  ninerouterBaseUrl: NINEROUTER_DEFAULT_URL,
  ninerouterApiKey: '',
  ninerouterModel: '',
  cliTool: 'claude',
  cliModel: '',
};

function load(): ExtraProviderSettings {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) return { ...DEFAULTS, ...JSON.parse(raw) };
  } catch {
    /* storage unavailable or corrupt: fall back to defaults */
  }
  return { ...DEFAULTS };
}

let state: ExtraProviderSettings = load();
const listeners = new Set<() => void>();

export function getExtraProviderSettings(): ExtraProviderSettings {
  return state;
}

export function updateExtraProviderSettings(patch: Partial<ExtraProviderSettings>) {
  state = { ...state, ...patch };
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    /* ignore */
  }
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useExtraProviderSettings() {
  return useSyncExternalStore(subscribe, getExtraProviderSettings, getExtraProviderSettings);
}

/** Request fields for the 9router / CLI providers (undefined for the others). */
export function extraProviderPayload(provider: AiProvider) {
  const s = state;
  if (provider === 'ninerouter') {
    return {
      custom_base_url: s.ninerouterBaseUrl.trim() || NINEROUTER_DEFAULT_URL,
      custom_api_key: s.ninerouterApiKey.trim() || undefined,
      custom_model: s.ninerouterModel.trim(),
    };
  }
  if (provider === 'cli') {
    return { cli_tool: s.cliTool, cli_model: s.cliModel.trim() || undefined };
  }
  return {};
}

/** Model label used for cache keys and display. */
export function extraProviderModelLabel(provider: AiProvider): string | null {
  if (provider === 'ninerouter') return `9router:${state.ninerouterModel}`;
  if (provider === 'cli') return `${state.cliTool}:${state.cliModel || 'default'}`;
  if (provider === 'local') return 'local-scorer';
  return null;
}

const ENGINE_LABELS: Record<AiProvider, string> = {
  ninerouter: '9router',
  cli: 'CLI Lokal',
  gemini: 'Gemini API',
  openrouter: 'OpenRouter',
  openai_compatible: 'Custom',
  local: 'Tanpa AI',
};

export function providerEngineLabel(p: AiProvider): string {
  return ENGINE_LABELS[p] ?? p;
}


/**
 * The AI engine used by the last analysis (request fields), reused at render time for AI moments
 * (keywords, punchline zoom, B-roll). Only the local engines (9router / CLI) are remembered across reloads;
 * API-key engines stay in memory for this session.
 */
const ENGINE_KEY = 'cheat_clip_last_ai_engine';
let lastEngine: Record<string, unknown> | null = (() => {
  try {
    const raw = localStorage.getItem(ENGINE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
})();

export function rememberAiEngine(fields: Record<string, unknown>) {
  lastEngine = Object.fromEntries(Object.entries(fields).filter(([, v]) => v !== undefined && v !== ''));
  try {
    if (fields.api_provider === 'ninerouter' || fields.api_provider === 'cli') {
      localStorage.setItem(ENGINE_KEY, JSON.stringify(lastEngine));
    }
  } catch {
    /* ignore */
  }
}

export function getAiEngine(): Record<string, unknown> | null {
  return lastEngine;
}
