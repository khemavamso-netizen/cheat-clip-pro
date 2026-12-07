/**
 * Names the user gave to people in their videos. Each name is stored with the person's appearance
 * signature (clothing/face colour histogram from the backend), so the same person is recognised again in
 * other clips of the recording and gets the same name on their speaker badge.
 */
export interface SpeakerProfile {
  name: string;
  sig: number[];
  /** SFace face embedding (128 floats, L2-normalised) when the face was visible enough. */
  emb?: number[] | null;
}

export interface DetectedSpeaker {
  id: number;
  seconds: number;
  sig: number[] | null;
  emb?: number[] | null;
  name: string;
  photo: string | null;
}

const KEY = 'cheatclip_speaker_profiles_v1';
const SAME_PERSON = 0.38; // Bhattacharyya distance, matches SIG_MATCH in shot_framing.py
const SAME_FACE = 0.4;    // cosine similarity, matches FACE_SAME in shot_framing.py

function cosine(a?: number[] | null, b?: number[] | null): number | null {
  if (!a?.length || !b?.length || a.length !== b.length) return null;
  let d = 0;
  for (let i = 0; i < a.length; i++) d += a[i] * b[i];
  return d;
}

/** Same person? Faces decide when both have one, otherwise clothes colours. */
function samePerson(sig: number[] | null, emb: number[] | null | undefined, p: SpeakerProfile): number | null {
  const c = cosine(emb, p.emb);
  if (c !== null) return c >= SAME_FACE ? 2 - c : null;      // lower = better, faces rank first
  if (!sig) return null;
  const d = sigDistance(sig, p.sig);
  return d < SAME_PERSON ? 3 + d : null;
}

export function getSpeakerProfiles(): SpeakerProfile[] {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '[]');
    return Array.isArray(raw) ? raw.filter((p) => p && typeof p.name === 'string' && Array.isArray(p.sig)) : [];
  } catch {
    return [];
  }
}

function save(list: SpeakerProfile[]) {
  try {
    localStorage.setItem(KEY, JSON.stringify(list.slice(-40)));
  } catch {
    // storage unavailable: names last for this session only
  }
}

/** Bhattacharyya distance between two normalised histograms (same formula as OpenCV for sum-1 inputs). */
export function sigDistance(a: number[], b: number[]): number {
  if (!a?.length || a.length !== b?.length) return 1;
  let bc = 0;
  for (let i = 0; i < a.length; i++) bc += Math.sqrt(Math.max(0, a[i]) * Math.max(0, b[i]));
  return Math.sqrt(Math.max(0, 1 - bc));
}

export function findProfileName(sig: number[] | null, emb?: number[] | null): string {
  let best = '';
  let score = Infinity;
  for (const p of getSpeakerProfiles()) {
    const s = samePerson(sig, emb, p);
    if (s !== null && s < score) { score = s; best = p.name; }
  }
  return best;
}

/** Saves (or renames / clears) the name of the person with this signature. */
export function setProfileName(sig: number[] | null, name: string, emb?: number[] | null) {
  if (!sig && !emb) return;
  const clean = name.trim().slice(0, 32);
  const list = getSpeakerProfiles().filter((p) => samePerson(sig, emb, p) === null);
  if (clean) list.push({ name: clean, sig: sig || [], emb: emb || null });
  save(list);
}
