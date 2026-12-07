export interface HookProject { project: string; items: { name: string; size: number; duration: number; focus?: number; muted?: boolean; fit?: 'cover' | 'portrait' | 'contain' }[] }

export async function loadHookProjects(): Promise<HookProject[]> {
  try {
    const r = await fetch('/api/hook-library');
    return r.ok ? (await r.json()).projects || [] : [];
  } catch {
    return [];
  }
}
