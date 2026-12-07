import { MARKETPLACE_DEFAULTS, newPreset, type CampaignPreset, type PostPlatformId } from './campaignPresets';

/**
 * Fills a campaign preset from the text of a clipping brief (copy the whole konten.com / Clippo campaign page
 * and its "Brief & Materi" page and paste them). Recognises durations, platforms, per-platform account tags,
 * hashtags, CTA, CPM and view limits, hook limits, logo / bumper requirements and banned words.
 */
const num = (s: string) => Number(s.replace(/[.\s]/g, '').replace(',', '.'));

const PLATFORM_WORDS: [RegExp, PostPlatformId][] = [
  [/\btiktok\b/i, 'tiktok'], [/\binstagram\b|\breels?\b/i, 'reels'], [/\byoutube\b|\bshorts\b/i, 'shorts'], [/\bthreads\b/i, 'threads'], [/(^|\s)(x|twitter)(\s|$)/i, 'x'],
];

export function parseBrief(text: string, base: CampaignPreset = newPreset()): CampaignPreset {
  const t = text.replace(/\r/g, '');
  const lines = t.split('\n').map((l) => l.trim()).filter(Boolean);
  const p: CampaignPreset = { ...base };

  if (/konten\.com|clipper-campaigns|Brief & Materi/i.test(t)) Object.assign(p, { marketplace: 'konten', ...MARKETPLACE_DEFAULTS.konten });
  else if (/clippo/i.test(t)) Object.assign(p, { marketplace: 'clippo', ...MARKETPLACE_DEFAULTS.clippo });

  // name: the line after "Materi Clipping Campaigns:" or after the CLIPPING / ACTIVE badges
  const nameIdx = lines.findIndex((l) => /^Materi Clipping Campaigns:?$/i.test(l));
  const badgeIdx = lines.findIndex((l) => /^ACTIVE$/i.test(l));
  const name = nameIdx >= 0 ? lines[nameIdx + 1] : badgeIdx >= 0 ? lines[badgeIdx + 1] : '';
  if (name && !p.name) p.name = name.slice(0, 80);

  const dur = t.match(/Durasi video\s*(\d+)\s*[–-]\s*(\d+)\s*detik/i) || t.match(/(\d+)\s*[–-]\s*(\d+)\s*(?:detik|seconds|sec)/i);
  if (dur) { p.minDuration = Number(dur[1]); p.maxDuration = Number(dur[2]); }

  const cpm = t.match(/CPM[^\n]*\n?\s*Rp\s?([\d.]+)/i) || t.match(/Rp\s?([\d.]+)\s*\n?\s*\/\s*1K views/i);
  if (cpm) { p.cpm = num(cpm[1]); p.currency = 'IDR'; }
  const fullCpm = t.match(/Min\.? Views[^\n]*CPM Penuh\s*\n?\s*([\d.]+)\s*Views/i) || t.match(/Min\.? Views Campaign\s*\n?\s*([\d.]+)\s*Views/i);
  if (fullCpm) p.minViews = num(fullCpm[1]);
  const startPaid = t.match(/Mulai Dibayar\s*\n?\s*([\d.]+)\s*Views/i);
  if (startPaid) p.minViews = num(startPaid[1]);            // paid from here (lower CPM until the full-CPM level)
  const maxV = t.match(/Max Views per Video\s*\n?\s*([\d.]+)\s*Views/i);
  if (maxV) p.maxViewsPerClip = num(maxV[1]);

  // platforms: the lines after "Platform yang diperbolehkan" until the next heading
  const platIdx = lines.findIndex((l) => /Platform yang diperbolehkan|Allowed platforms/i.test(l));
  if (platIdx >= 0) {
    const found: PostPlatformId[] = [];
    for (const l of lines.slice(platIdx + 1, platIdx + 7)) {
      const hit = PLATFORM_WORDS.find(([rx]) => rx.test(l) && l.length < 20);
      if (!hit) break;
      if (!found.includes(hit[1])) found.push(hit[1]);
    }
    if (found.length) p.platforms = found;
  }

  // "Tag @x di TikTok" / "Tag @y di Instagram"
  const by: Partial<Record<PostPlatformId, string>> = {};
  const general: string[] = [];
  for (const m of t.matchAll(/Tag\s+(@[\w.]+)(?:\s+di\s+(\w+))?/gi)) {
    const plat = m[2] ? PLATFORM_WORDS.find(([rx]) => rx.test(m[2]))?.[1] : undefined;
    if (plat) by[plat] = [by[plat], m[1]].filter(Boolean).join(' ');
    else general.push(m[1]);
  }
  if (Object.keys(by).length) p.tagAccountsByPlatform = by;
  if (general.length) p.tagAccounts = general.join(' ');

  // hashtags: lines that are a single #tag (the brief's hashtag list)
  const tags = lines.filter((l) => /^#[\p{L}\p{N}_]+$/u.test(l));
  const banned: string[] = [];
  if (/dilarang[^\n]*(tag|hashtag|hastag)\s+(\w+)/i.test(t)) {
    const m = t.match(/dilarang[^\n]*(?:tag|hashtag|hastag)\s+(\w+)/i);
    if (m) banned.push(m[1], `#${m[1]}`, `@${m[1]}`);
  }
  if (tags.length) p.hashtags = tags.filter((x) => !banned.includes(x.toLowerCase())).join(' ');

  const cta = t.match(/CTA di akhir video:?\s*[“"]?([^”"\n+]+)[”"]?/i);
  if (cta) p.ctaText = cta[1].trim().slice(0, 80);

  const hook = t.match(/hook[^\n%]*?(?:maksimal|maximal|maksimum|maximum|maks|max)\.?\s*(\d+)\s*%/i) || t.match(/(?:maks|max)\w*\.?\s*(\d+)\s*%[^\n]*hook/i);
  if (hook) p.hookMaxPct = Number(hook[1]);

  if (/logo/i.test(t) && /(wajib|munculkan|must)[^\n]*logo|logo[^\n]*(wajib)/i.test(t)) p.requireLogo = true;
  if (/bumper/i.test(t) && /(wajib|WAJIB)/.test(t.slice(Math.max(0, t.search(/bumper/i) - 120), t.search(/bumper/i) + 160))) p.requireOutro = true;

  // quoted banned words: Dilarang ... "pasti cuan", "dijamin untung"
  for (const l of lines.filter((x) => /^dilarang|^DILARANG/i.test(x))) {
    for (const m of l.matchAll(/[“"]([^”"]{2,40})[”"]/g)) banned.push(m[1]);
  }
  if (banned.length) p.bannedPhrases = [...new Set([...(p.bannedPhrases || '').split(',').map((x) => x.trim()).filter(Boolean), ...banned])].join(', ');

  // the rules themselves go into the brief the AI reads (dos & don'ts, narration, about)
  const keep = lines.filter((l) => /wajib|dilarang|boleh|fokus|narasi|highlight|konten diambil|tidak ada|footage|hook|caption/i.test(l) && l.length > 12);
  const about = (() => { const i = lines.findIndex((l) => /^Tentang Campaign$/i.test(l)); return i >= 0 ? lines[i + 1] : ''; })();
  const brief = [about, ...keep].filter(Boolean).join('\n');
  if (brief) p.brief = brief.slice(0, 3000);
  return p;
}
