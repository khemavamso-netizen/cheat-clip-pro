import type { PostPlatformId } from './campaignPresets';

/**
 * Posting plan: rendered clips spread over the coming days at fixed times, so a batch is not dumped in one
 * go (platforms test each upload on a small audience first; several at once compete with each other).
 * Posting itself stays manual. Stored in this browser only.
 */
export interface ScheduledPost {
  id: string;
  title: string;
  file?: string;
  platforms: PostPlatformId[];
  at: number;              // epoch ms
  done: boolean;
  notified?: boolean;
}

export interface PlanOptions {
  hours: number[];          // posting times of day, e.g. [12, 19] -> at most 2 clips a day
  start?: number;           // plan from (default now)
  minGapH?: number;         // never closer than this to an earlier scheduled post (default 3 h)
}

const KEY = 'cheatclip_post_schedule_v1';

export function getSchedule(): ScheduledPost[] {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '[]');
    return Array.isArray(raw) ? raw : [];
  } catch {
    return [];
  }
}

function save(list: ScheduledPost[]) {
  try {
    localStorage.setItem(KEY, JSON.stringify(list.slice(-300)));
  } catch {
    /* storage unavailable */
  }
  window.dispatchEvent(new Event('cheatclip-schedule-changed'));
}

export function updateScheduled(id: string, patch: Partial<ScheduledPost>) {
  save(getSchedule().map((p) => (p.id === id ? { ...p, ...patch } : p)));
}

export function removeScheduled(id: string) {
  save(getSchedule().filter((p) => p.id !== id));
}

/** Next free slots after `start`, skipping times already taken and keeping `minGapH` between posts. */
export function planSlots(count: number, taken: number[], opts: PlanOptions): number[] {
  const hours = [...new Set(opts.hours.filter((h) => h >= 0 && h < 24))].sort((a, b) => a - b);
  if (!hours.length || count <= 0) return [];
  const gap = (opts.minGapH ?? 3) * 3_600_000;
  const start = opts.start ?? Date.now();
  const used = [...taken];
  const out: number[] = [];
  const day = new Date(start);
  day.setHours(0, 0, 0, 0);
  for (let d = 0; d < 120 && out.length < count; d++) {
    for (const h of hours) {
      const t = new Date(day);
      t.setDate(day.getDate() + d);
      t.setHours(Math.floor(h), Math.round((h % 1) * 60), 0, 0);
      const at = t.getTime();
      if (at < start + 15 * 60_000) continue;
      if (used.some((u) => Math.abs(u - at) < gap)) continue;
      out.push(at);
      used.push(at);
      if (out.length >= count) break;
    }
  }
  return out;
}

export function scheduleClips(clips: { title: string; file?: string }[], platforms: PostPlatformId[], opts: PlanOptions): ScheduledPost[] {
  const existing = getSchedule();
  const fresh = clips.filter((c) => !existing.some((e) => !e.done && e.title === c.title));
  const slots = planSlots(fresh.length, existing.filter((e) => !e.done).map((e) => e.at), opts);
  const added = fresh.slice(0, slots.length).map((c, i) => ({
    id: `sch_${slots[i].toString(36)}${Math.random().toString(36).slice(2, 6)}`,
    title: c.title,
    file: c.file,
    platforms,
    at: slots[i],
    done: false,
  }));
  save([...existing, ...added].sort((a, b) => a.at - b.at));
  return added;
}

function icsDate(ms: number): string {
  return new Date(ms).toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
}

function icsEscape(s: string): string {
  return s.replace(/\\/g, '\\\\').replace(/[,;]/g, (m) => `\\${m}`).replace(/\n/g, '\\n');
}

/** Calendar file (one 15-minute event per post, with a reminder at the time). */
export function toIcs(list: ScheduledPost[]): string {
  const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Cheat Clip Pro//Posting plan//EN', 'CALSCALE:GREGORIAN'];
  for (const p of list.filter((x) => !x.done)) {
    lines.push(
      'BEGIN:VEVENT',
      `UID:${p.id}@cheatclip`,
      `DTSTAMP:${icsDate(Date.now())}`,
      `DTSTART:${icsDate(p.at)}`,
      `DTEND:${icsDate(p.at + 15 * 60_000)}`,
      `SUMMARY:${icsEscape(`Post: ${p.title}`)}`,
      `DESCRIPTION:${icsEscape(`${p.platforms.join(', ')}${p.file ? `\n${p.file}` : ''}`)}`,
      'BEGIN:VALARM', 'ACTION:DISPLAY', 'TRIGGER:PT0M', `DESCRIPTION:${icsEscape(p.title)}`, 'END:VALARM',
      'END:VEVENT',
    );
  }
  lines.push('END:VCALENDAR');
  return lines.join('\r\n');
}
