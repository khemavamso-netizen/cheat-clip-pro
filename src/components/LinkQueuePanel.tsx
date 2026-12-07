import React, { useState } from 'react';
import { expandDriveFolders, isDriveFolder } from '../utils/driveFolder';
import { ChevronDown, FileVideo, ListPlus, Play, RotateCcw, Square, Trash2, X } from 'lucide-react';
import { useLanguage } from '../locales';
import type { QueueItem, QueueItemStatus } from '../hooks/useLinkQueue';
import { AutoFinishToggle } from './AutoFinishBar';

export interface LinkQueueApi {
  items: QueueItem[];
  running: boolean;
  addFromText: (text: string) => { added: number; invalid: string[] };
  addFiles: (files: File[], prompt?: string) => number;
  remove: (id: string) => void;
  clearFinished: () => void;
  retry: (id: string) => void;
  start: () => void;
  stop: () => void;
}

const STATUS_CLASS: Record<QueueItemStatus, string> = {
  pending: 'is-pending',
  running: 'is-running',
  rendering: 'is-running',
  done: 'is-done',
  error: 'is-error',
  skipped: 'is-pending',
};

function shortLink(url: string): string {
  try {
    const u = new URL(url);
    const host = u.hostname.replace(/^www\.|^m\./, '');
    const tail = (u.pathname + u.search).replace(/\/$/, '');
    return `${host}${tail.length > 38 ? tail.slice(0, 36) + '…' : tail}`;
  } catch {
    return url;
  }
}

/**
 * Multi-link queue: paste many links (YouTube, TikTok, Instagram, Drive, Twitch), optionally with a
 * per-link focus prompt after " | ". Every link is analysed with the current settings (AI engine,
 * duration, clip count, shared prompt, campaign), one after another.
 */
export const LinkQueuePanel: React.FC<{ queue: LinkQueueApi; busy: boolean }> = ({ queue, busy }) => {
  const { t } = useLanguage();
  const q = t.linkQueue;
  const [open, setOpen] = useState(queue.items.length > 0);
  const [text, setText] = useState('');
  const [note, setNote] = useState('');

  const pendingCount = queue.items.filter((i) => i.status === 'pending').length;
  const doneCount = queue.items.filter((i) => i.status === 'done').length;

  const add = async () => {
    let input = text;
    let folderNote = '';
    if (isDriveFolder(text)) {
      setNote(q.readingFolder);
      const ex = await expandDriveFolders(text);
      input = ex.text;
      folderNote = ex.failed ? q.folderFailed(ex.failed) : q.folderFound(ex.files, ex.folders);
    }
    const { added, invalid } = queue.addFromText(input);
    setNote([folderNote, invalid.length ? q.invalidLines(invalid.length) : added ? '' : q.nothingAdded].filter(Boolean).join(' '));
    if (added) setText('');
  };

  return (
    <div className="link-queue">
      <button type="button" className="link-queue-head" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        <ListPlus size={16} />
        <span className="link-queue-title">{q.title}</span>
        {queue.items.length > 0 && (
          <span className="link-queue-count">{q.progress(doneCount, queue.items.length)}</span>
        )}
        <ChevronDown size={15} style={{ marginLeft: 'auto', transform: open ? 'rotate(180deg)' : 'none', transition: 'transform .15s' }} />
      </button>

      {open && (
        <div className="link-queue-body">
          <p className="link-queue-hint">{q.hint}</p>
          <textarea
            className="link-queue-input"
            rows={4}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={q.placeholder}
            spellCheck={false}
          />
          <div className="link-queue-row">
            <button type="button" className="ai-btn" onClick={add} disabled={!text.trim()}>
              <ListPlus size={14} /> {q.add}
            </button>
            <label className="ai-btn lq-file-btn">
              <FileVideo size={14} /> {q.addFiles}
              <input type="file" multiple accept="video/*,.mp4,.mov,.mkv,.webm,.avi,.m4v" style={{ display: 'none' }}
                onChange={(e) => {
                  const n = queue.addFiles(Array.from(e.target.files || []));
                  setNote(n ? '' : q.nothingAdded);
                  e.target.value = '';
                }} />
            </label>
            {note && <span className="link-queue-note">{note}</span>}
          </div>

          {queue.items.length > 0 && (
            <>
              <ul className="link-queue-list">
                {queue.items.map((it) => (
                  <li key={it.id} className={`link-queue-item ${STATUS_CLASS[it.status]}`}>
                    <span className="lq-dot" />
                    <div className="lq-main">
                      <span className="lq-url" title={it.fileName || it.url}>{it.fileName ? `🎞️ ${it.fileName}` : shortLink(it.url)}</span>
                      {it.prompt && <span className="lq-prompt">“{it.prompt}”</span>}
                      {it.message && <span className="lq-msg">{it.message === 'file-lost' ? q.fileLost : it.message}</span>}
                    </div>
                    <span className="lq-status">
                      {q.status[it.status]}{it.status === 'done' && typeof it.clips === 'number' ? ` · ${q.clips(it.clips)}` : ''}
                    </span>
                    {(it.status === 'error' || it.status === 'skipped') && !queue.running && (
                      <button type="button" className="ai-ghost-btn" title={q.retry} onClick={() => queue.retry(it.id)}><RotateCcw size={13} /></button>
                    )}
                    {it.status !== 'running' && it.status !== 'rendering' && (
                      <button type="button" className="ai-ghost-btn" title={q.remove} onClick={() => queue.remove(it.id)}><X size={13} /></button>
                    )}
                  </li>
                ))}
              </ul>

              <AutoFinishToggle />

              <div className="link-queue-row">
                {queue.running ? (
                  <button type="button" className="ai-btn" onClick={queue.stop}><Square size={13} /> {q.stop}</button>
                ) : (
                  <button type="button" className="auto-finish-btn" onClick={queue.start} disabled={busy || pendingCount === 0}>
                    <Play size={14} /> {q.start(pendingCount)}
                  </button>
                )}
                {!queue.running && doneCount + queue.items.filter((i) => i.status === 'error').length > 0 && (
                  <button type="button" className="ai-ghost-btn lq-clear" onClick={queue.clearFinished}><Trash2 size={13} /> {q.clearFinished}</button>
                )}
              </div>
              <p className="link-queue-hint">{q.settingsNote}</p>
            </>
          )}
        </div>
      )}
    </div>
  );
};
