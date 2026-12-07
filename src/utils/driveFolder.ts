const FOLDER_RE = /drive\.google\.com\/(?:drive\/(?:u\/\d+\/)?folders\/|folderview\?|embeddedfolderview\?)/i;

export const isDriveFolder = (url: string) => FOLDER_RE.test(url);

/**
 * Replaces Google Drive folder links (one per line, optional "| prompt") with the video files inside them.
 * Returns the new text and how many folders could not be read (private / empty).
 */
export async function expandDriveFolders(text: string): Promise<{ text: string; folders: number; files: number; failed: number }> {
  const out: string[] = [];
  let folders = 0, files = 0, failed = 0;
  for (const raw of text.split(/\r?\n/)) {
    const [link, ...rest] = raw.split('|');
    if (!isDriveFolder(link.trim())) { out.push(raw); continue; }
    folders++;
    const prompt = rest.join('|').trim();
    try {
      const r = await fetch('/api/gdrive-folder', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url: link.trim() }) });
      const d = r.ok ? await r.json() : { files: [] };
      const list: { url: string }[] = d.files || [];
      if (!list.length) failed++;
      files += list.length;
      for (const f of list) out.push(prompt ? `${f.url} | ${prompt}` : f.url);
    } catch {
      failed++;
    }
  }
  return { text: out.join('\n'), folders, files, failed };
}
