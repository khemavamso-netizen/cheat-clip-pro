import { AUTO_FINISH_AFTER_KEY } from '../services/autoFinishSettings';

/**
 * Autopilot: new uploads of watched channels are queued and analysed, the auto-finish renders the best clips
 * with the Studio settings, and finished clips go into the posting plan. Posting stays manual.
 */
const KEY = 'cheatclip_autopilot';

export function getAutopilot(): boolean {
  try { return localStorage.getItem(KEY) === '1'; } catch { return false; }
}

export function setAutopilot(on: boolean) {
  try {
    localStorage.setItem(KEY, on ? '1' : '0');
    if (on) localStorage.setItem(AUTO_FINISH_AFTER_KEY, '1');   // render right after each analysis
  } catch { /* ignore */ }
  window.dispatchEvent(new Event('cheatclip-autopilot-changed'));
}
