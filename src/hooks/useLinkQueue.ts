import { useCallback, useEffect, useRef, useState } from 'react';
import type { AnalyzeOverrides } from './useVideoAnalysis';

export type QueueItemStatus = 'pending' | 'running' | 'rendering' | 'done' | 'error' | 'skipped';

export interface QueueItem {
  id: string;
  url: string;
  /** Focus prompt for this link only; empty = use the shared prompt from the form. */
  prompt: string;
  status: QueueItemStatus;
  message?: string;
  clips?: number;
  /** Local video file (the File itself lives in memory only; after a reload it has to be added again). */
  fileName?: string;
}

const STORAGE_KEY = 'cheat_clip_link_queue';
const URL_RE = /^https?:\/\/\S+$/i;

/**
 * Parses the queue textarea: one link per line, optional per-link prompt after " | ".
 * Blank lines and `#` comments are ignored; an identical link + prompt pair is kept once.
 */
export function parseQueueText(text: string): { items: Omit<QueueItem, 'id' | 'status'>[]; invalid: string[] } {
  const items: Omit<QueueItem, 'id' | 'status'>[] = [];
  const invalid: string[] = [];
  const seen = new Set<string>();
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const [linkPart, ...rest] = line.split('|');
    const url = linkPart.trim();
    if (!URL_RE.test(url)) { invalid.push(line); continue; }
    const prompt = rest.join('|').trim();
    const key = `${url}|${prompt}`;
    if (seen.has(key)) continue;
    seen.add(key);
    items.push({ url, prompt });
  }
  return { items, invalid };
}

function load(): QueueItem[] {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]');
    // A queue interrupted by a reload resumes from its unfinished items.
    // Local files do not survive a reload (the browser keeps no handle to them).
    return Array.isArray(parsed)
      ? parsed.map((it: QueueItem) => (it.fileName && it.status !== 'done'
        ? { ...it, status: 'error' as const, message: 'file-lost' }
        : it.status === 'running' || it.status === 'rendering' ? { ...it, status: 'pending' as const } : it))
      : [];
  } catch {
    return [];
  }
}

interface Options {
  analyze: (e?: undefined, overrides?: AnalyzeOverrides) => Promise<void>;
  lastAnalyzeOkRef: React.MutableRefObject<boolean>;
  /** Latest analysis error text (kept fresh by the caller). */
  errorRef: React.MutableRefObject<string | null>;
  clipCountRef: React.MutableRefObject<number>;
  /** Whether one-click videos are made after each analysis. */
  autoRenderEnabled: () => boolean;
  /** True while a render batch is launching / running. */
  renderBusyRef: React.MutableRefObject<boolean>;
  /** Aborts the analysis in progress (used by Stop). */
  cancel?: () => void;
  /** True while a prompt the user must answer before rendering (e.g. YouTube cookies warning) is open. */
  waitingForUserRef?: React.MutableRefObject<boolean>;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function useLinkQueue({ analyze, lastAnalyzeOkRef, errorRef, clipCountRef, autoRenderEnabled, renderBusyRef, cancel, waitingForUserRef }: Options) {
  // Always call the newest analyze/cancel (they close over the current form settings).
  const analyzeRef = useRef(analyze);
  const cancelRef = useRef(cancel);
  useEffect(() => {
    analyzeRef.current = analyze;
    cancelRef.current = cancel;
  });
  const [items, setItems] = useState<QueueItem[]>(load);
  const filesRef = useRef(new Map<string, File>());
  const [running, setRunning] = useState(false);
  const stopRef = useRef(false);
  const itemsRef = useRef(items);

  useEffect(() => {
    itemsRef.current = items;
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(items)); } catch { /* ignore */ }
  }, [items]);

  const patch = useCallback((id: string, p: Partial<QueueItem>) => {
    setItems((list) => list.map((it) => (it.id === id ? { ...it, ...p } : it)));
  }, []);

  const addFromText = useCallback((text: string) => {
    const { items: parsed, invalid } = parseQueueText(text);
    setItems((list) => {
      const known = new Set(list.map((i) => `${i.url}|${i.prompt}`));
      const fresh = parsed
        .filter((p) => !known.has(`${p.url}|${p.prompt}`))
        .map((p, n) => ({ ...p, id: `q_${Date.now().toString(36)}_${n}`, status: 'pending' as const }));
      return [...list, ...fresh];
    });
    return { added: parsed.length, invalid };
  }, []);

  /** Adds local video files (each analysed and rendered like a link). */
  const addFiles = useCallback((files: File[], prompt = '') => {
    const fresh = files.filter((f) => f.type.startsWith('video/') || /\.(mp4|mov|mkv|webm|avi|m4v)$/i.test(f.name))
      .map((f, n) => {
        const id = `qf_${Date.now().toString(36)}_${n}`;
        filesRef.current.set(id, f);
        return { id, url: `file://${f.name}`, fileName: f.name, prompt, status: 'pending' as const };
      });
    setItems((list) => [...list, ...fresh]);
    return fresh.length;
  }, []);

  const remove = useCallback((id: string) => { filesRef.current.delete(id); setItems((list) => list.filter((i) => i.id !== id)); }, []);
  const clearFinished = useCallback(() => setItems((list) => list.filter((i) => i.status === 'pending' || i.status === 'running')), []);
  const retry = useCallback((id: string) => patch(id, { status: 'pending', message: undefined }), [patch]);

  const waitForRender = useCallback(async () => {
    // Give the Studio a moment to launch. While a prompt is waiting for the user (cookies warning),
    // keep waiting for their answer instead of moving on; if nothing starts after that, continue.
    for (let i = 0; i < 20 && !renderBusyRef.current; i++) {
      await sleep(500);
      while (waitingForUserRef?.current && !renderBusyRef.current && !stopRef.current) await sleep(500);
    }
    if (!renderBusyRef.current) return false;
    while (renderBusyRef.current && !stopRef.current) await sleep(1000);
    return true;
  }, [renderBusyRef, waitingForUserRef]);

  const start = useCallback(async () => {
    if (running) return;
    stopRef.current = false;
    setRunning(true);
    try {
      for (;;) {
        if (stopRef.current) break;
        const next = itemsRef.current.find((i) => i.status === 'pending');
        if (!next) break;
        const file = next.fileName ? filesRef.current.get(next.id) : undefined;
        if (next.fileName && !file) {
          patch(next.id, { status: 'error', message: 'file-lost' });
          continue;
        }
        patch(next.id, { status: 'running', message: undefined });
        errorRef.current = null;
        await analyzeRef.current(undefined, {
          ...(file ? { uploadFile: file } : { url: next.url }),
          ...(next.prompt ? { customPrompt: next.prompt } : {}),
        });
        // let React flush the result/error state into the refs
        await sleep(300);
        if (!lastAnalyzeOkRef.current) {
          patch(next.id, { status: stopRef.current ? 'skipped' : 'error', message: errorRef.current || 'Analysis failed' });
          continue;
        }
        patch(next.id, { clips: clipCountRef.current });
        if (autoRenderEnabled()) {
          patch(next.id, { status: 'rendering' });
          const started = await waitForRender();
          patch(next.id, { status: 'done', message: started ? undefined : 'Render not started (check the Studio tab)' });
        } else {
          patch(next.id, { status: 'done' });
        }
      }
    } finally {
      setRunning(false);
    }
  }, [running, lastAnalyzeOkRef, errorRef, clipCountRef, autoRenderEnabled, patch, waitForRender]);

  const stop = useCallback(() => {
    stopRef.current = true;
    cancelRef.current?.();
  }, []);

  return { items, running, addFromText, addFiles, remove, clearFinished, retry, start, stop };
}
