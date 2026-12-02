import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { createPortal } from 'react-dom';
import { fetchFile, get, post, request } from '../api';
import { fileHints, filesUrl, fileUrl, repeatedBoundary, revisionUrl, sourceBlocks, validFilename,
  type CombinedFile, type FileSummary, type SourceBlock, activeFileUrl, fileRevisionsUrl, fileRestoreUrl } from '../combinedFiles';
import { saveBlob } from '../download';
import type { Conversation } from '../types';
import { PreviewPanel } from './PreviewPanel';
import { InteractivePreviewPanel } from './InteractivePreviewPanel';

export interface FileOpenRequest { fileId: string | null; runInteractive?: boolean; seq: number }

export function CombinedFiles({ conversation, previewOffered, paused = false, activeFileId = null, onActiveFileChange, openRequest = null, onOpenRequestHandled, onPrefillComposer }: {
  conversation: Conversation; previewOffered: boolean; paused?: boolean; activeFileId?: string | null;
  onActiveFileChange?: () => void; openRequest?: FileOpenRequest | null; onOpenRequestHandled?: () => void;
  onPrefillComposer?: (text: string) => void;
}) {
  const [open, setOpen] = useState<'list' | 'combine' | null>(null);
  const count = useMemo(() => sourceBlocks(conversation).length, [conversation.turns]);
  useEffect(() => {
    if (openRequest) setOpen('list');
  }, [openRequest?.seq]);
  return <div className="combined-toolbar">
    <button type="button" className="link" onClick={() => setOpen('list')}>Files</button>
    {count >= 2 && <button type="button" disabled={!!conversation.archived_at} onClick={() => setOpen('combine')}>Combine into file</button>}
    {open && <FileDialog conversation={conversation} initial={open} previewOffered={previewOffered} paused={paused}
      activeFileId={activeFileId} onActiveFileChange={onActiveFileChange} openRequest={openRequest} onOpenRequestHandled={onOpenRequestHandled}
      onPrefillComposer={onPrefillComposer}
      onClose={() => setOpen(null)} />}
  </div>;
}

function FileDialog({ conversation, initial, previewOffered, paused = false, activeFileId = null, onActiveFileChange, openRequest = null, onOpenRequestHandled, onPrefillComposer, onClose }: {
  conversation: Conversation; initial: 'list' | 'combine'; previewOffered: boolean; paused?: boolean; onClose: () => void;
  activeFileId?: string | null; onActiveFileChange?: () => void; openRequest?: FileOpenRequest | null; onOpenRequestHandled?: () => void;
  onPrefillComposer?: (text: string) => void;
}) {
  const cid = conversation.id;
  const candidates = useMemo(() => sourceBlocks(conversation), [conversation.turns]);
  const [view, setView] = useState<'list' | 'combine' | 'edit'>(initial);
  const [files, setFiles] = useState<FileSummary[]>([]);
  const [selected, setSelected] = useState<SourceBlock[]>([]);
  const [join, setJoin] = useState<'newline' | 'exact'>('newline');
  const [name, setName] = useState('combined.html');
  const [body, setBody] = useState('');
  const [file, setFile] = useState<CombinedFile | null>(null);
  const [preview, setPreview] = useState(false);
  const [interactive, setInteractive] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [revisions, setRevisions] = useState<{ revision: number; name: string; edit_kind: string; turn_id: string | null; created_at: string }[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const dialog = useRef<HTMLElement>(null);
  const mounted = useRef(true);
  const dirty = !!file && (file.name !== name || file.body !== body);
  const writable = !conversation.archived_at;
  const hints = useMemo(() => view === 'edit' ? fileHints(body) : [], [view, body]);

  useEffect(() => {
    mounted.current = true;
    const back = document.activeElement as HTMLElement | null;
    dialog.current?.focus();
    void get<{ files: FileSummary[] }>(filesUrl(cid)).then(result => {
      if (!mounted.current) return;
      if (result.ok) setFiles(items => {
        const latest = new Map(result.data.files.map(f => [f.id, f]));
        for (const f of items) if (!latest.has(f.id) || latest.get(f.id)!.revision < f.revision) latest.set(f.id, f);
        return [...latest.values()];
      }); else setProblem(result.error.message);
    });
    return () => { mounted.current = false; back?.focus?.(); };
  }, [cid]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  useEffect(() => {
    if (!file) { setRevisions([]); return; }
    let live = true;
    void get<{ revisions: typeof revisions }>(fileRevisionsUrl(cid, file.id)).then(result => {
      if (live && result.ok) setRevisions(result.data.revisions);
    });
    return () => { live = false; };
  }, [cid, file?.id, file?.revision]);
  useEffect(() => {
    if (!openRequest) return;
    if (openRequest.fileId === null) {
      setFile(null); setPreview(false); setInteractive(false); setView('list'); setProblem(null);
      onOpenRequestHandled?.();
      return;
    }
    void openFile(openRequest.fileId).then((opened) => {
      if (opened && openRequest.runInteractive && previewOffered && writable) setInteractive(true);
      onOpenRequestHandled?.();
    });
  }, [openRequest?.seq]);

  const leave = (action: () => void) => {
    if (!waiting && (!dirty || window.confirm('Discard unsaved file edits?'))) action();
  };
  const show = (saved: CombinedFile) => {
    setFile(saved); setName(saved.name); setBody(saved.body); setPreview(false); setInteractive(false); setView('edit');
    setFiles(items => [...items.filter(f => f.id !== saved.id), saved]);
  };
  const perform = async (operation: () => Promise<void>) => {
    setWaiting(true); setProblem(null);
    try { await operation(); } finally { if (mounted.current) setWaiting(false); }
  };
  const create = () => perform(async () => {
    const result = await post<CombinedFile>(filesUrl(cid), { name, join, sources: selected.map(s => ({
      turn_id: s.turn_id, answer_message_id: s.answer_message_id, block_index: s.block_index,
    })) });
    if (!mounted.current) return;
    if (result.ok) { show(result.data); onActiveFileChange?.(); } else setProblem(result.error.message);
  });
  const openFile = async (id: string): Promise<boolean> => {
    let opened = false;
    await perform(async () => {
      const result = await get<CombinedFile>(fileUrl(cid, id));
      if (!mounted.current) return;
      if (result.ok) { show(result.data); opened = true; } else setProblem(result.error.message);
    });
    return opened;
  };
  const save = () => file && perform(async () => {
    const result = await request<CombinedFile>('PUT', fileUrl(cid, file.id), { revision: file.revision, name, body });
    if (!mounted.current) return;
    if (result.ok) { show(result.data); onActiveFileChange?.(); } else setProblem(result.error.message); // keep the unsaved draft on conflict
  });
  const download = () => file && perform(async () => {
    const result = await fetchFile(`${revisionUrl(file)}/download`);
    if (!mounted.current) return;
    if (result.ok) saveBlob(result.data, file.name); else setProblem(result.error.message);
  });
  const toggleActive = () => file && perform(async () => {
    const result = await request<{ active_file: unknown }>('PUT', activeFileUrl(cid), { file_id: file.id === activeFileId ? null : file.id });
    if (!mounted.current) return;
    if (!result.ok) setProblem(result.error.message);
    onActiveFileChange?.();
  });
  const restore = (revision: number) => file && perform(async () => {
    const result = await post<CombinedFile>(fileRestoreUrl(cid, file.id), { revision });
    if (!mounted.current) return;
    if (result.ok) { show(result.data); onActiveFileChange?.(); } else setProblem(result.error.message);
  });
  const move = (at: number, delta: number) => setSelected(items => {
    const next = [...items];
    [next[at], next[at + delta]] = [next[at + delta], next[at]];
    return next;
  });
  const close = () => leave(onClose);
  const keydown = (e: KeyboardEvent<HTMLElement>) => {
    e.stopPropagation();
    if (e.key === 'Escape') { e.preventDefault(); close(); }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
      e.preventDefault(); if (file && dirty && writable && validFilename(name) && !waiting) void save();
    }
    if (e.key === 'Tab') {
      const nodes = [...dialog.current!.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),iframe')];
      const next = e.shiftKey ? nodes.at(-1) : nodes[0];
      if (document.activeElement === dialog.current || document.activeElement === (e.shiftKey ? nodes[0] : nodes.at(-1))) {
        e.preventDefault(); next?.focus();
      }
    }
  };
  return createPortal(<div className="dialog-scrim file-scrim" onMouseDown={e => e.target === e.currentTarget && close()}>
    <section ref={dialog} tabIndex={-1} className="file-dialog" role="dialog" aria-modal="true" aria-label="Conversation files" onKeyDown={keydown}>
      <header className="file-head"><h2>{view === 'combine' ? 'Combine into file' : view === 'edit' ? 'Edit HTML file' : 'Conversation files'}</h2>
        <button type="button" disabled={waiting} onClick={close}>Close files</button></header>
      <div className="file-actions">
        <button type="button" disabled={waiting || view === 'list'} onClick={() => leave(() => { setFile(null); setPreview(false); setInteractive(false); setView('list'); setProblem(null); })}>All files</button>
        <button type="button" disabled={waiting || !writable || candidates.length < 2 || view === 'combine'}
          onClick={() => leave(() => { setFile(null); setSelected([]); setName('combined.html'); setPreview(false); setInteractive(false); setView('combine'); setProblem(null); })}>Combine code blocks</button>
      </div>
      {problem && <p className="meta warn" role="alert">{problem}</p>}
      {waiting && <p role="status">Working…</p>}
      {view === 'list' && <><p className="meta">Files stay with this conversation. Deleting the conversation removes them from the app.</p>
        {files.length ? <ul>{files.map(f => <li key={f.id}><button type="button" disabled={waiting} onClick={() => void openFile(f.id)}>{f.name}</button> · revision {f.revision}</li>)}</ul>
          : <p>No combined files yet.</p>}</>}
      {view !== 'list' && <label className="file-field">Filename
        <input aria-label="HTML filename" value={name} disabled={waiting || !writable} onChange={e => setName(e.target.value)} aria-invalid={!validFilename(name)} />
        {!validFilename(name) && <span className="meta warn">Use a plain filename ending in .html, without a path.</span>}
      </label>}
      {view === 'combine' && <>
        <p>Select 2–32 blocks. Only code is combined; fences and surrounding explanations are left out.</p>
        <fieldset disabled={waiting || !writable} className="file-sources"><legend>Available code blocks</legend>
          {candidates.map(s => <label key={s.key} className="check"><input type="checkbox" checked={selected.some(x => x.key === s.key)}
            onChange={e => setSelected(items => e.target.checked ? [...items, s] : items.filter(x => x.key !== s.key))} />{s.label}</label>)}
        </fieldset>
        <ol className="file-order" aria-label="Selected block order">{selected.map((s, i) => <li key={s.key}>
          <span>{s.label}</span><button type="button" aria-label={`Move block ${i + 1} up`} disabled={waiting || i === 0} onClick={() => move(i, -1)}>↑</button>
          <button type="button" aria-label={`Move block ${i + 1} down`} disabled={waiting || i === selected.length - 1} onClick={() => move(i, 1)}>↓</button>
        </li>)}</ol>
        <label className="file-field">Join method<select aria-label="Join method" value={join} disabled={waiting} onChange={e => setJoin(e.target.value as typeof join)}>
          <option value="newline">New line between blocks</option><option value="exact">Exact join — no separator</option>
        </select></label>
        {selected.slice(1).map((s, i) => {
          const overlap = repeatedBoundary(selected[i].body, s.body);
          return <div className="file-seam" key={`${selected[i].key}-${s.key}`}><h3>Join {i + 1}</h3>
            <div className="meta">End of {selected[i].label}</div><pre>{selected[i].body.slice(-200)}</pre>
            <div className="meta">{join === 'newline' ? 'One newline will be inserted, then:' : 'Immediately followed by:'} {s.label}</div><pre>{s.body.slice(0, 200)}</pre>
            {!!overlap && <p className="meta warn">The join repeats {overlap} line(s). Nothing will be removed automatically.</p>}
          </div>;
        })}
        <p className="meta">Review comments, quotes and repeated code at each join. The editor lets you repair them after combining.</p>
        <button type="button" disabled={waiting || !writable || !validFilename(name) || selected.length < 2 || selected.length > 32} onClick={() => void create()}>Create HTML file</button>
      </>}
      {view === 'edit' && file && <>
        <p className="meta" role="status">{dirty ? 'Unsaved changes' : `Saved revision ${file.revision}`} · {file.sources.blocks.length} source blocks · {file.sources.join} join</p>
        {writable && <p className="meta"><button type="button" disabled={waiting} onClick={() => void toggleActive()}>
          {file.id === activeFileId ? 'Active for chat (Pause)' : 'Set active for chat'}
        </button></p>}
        <label className="file-field">HTML source<textarea aria-label="HTML source" className="file-editor" spellCheck={false} wrap="off" value={body}
          disabled={waiting || !writable} onChange={e => { setBody(e.target.value); setPreview(false); setInteractive(false); }} /></label>
        <p className="meta">Text checks only; code is not executed or syntax-validated. You can save incomplete work.</p>
        {hints.length > 0 && <ul className="meta warn">{hints.map(h => <li key={h}>{h}</li>)}</ul>}
        <div className="file-actions">
          <button type="button" disabled={waiting || !writable || !dirty || !validFilename(name)} onClick={() => void save()}>Save changes</button>
          <button type="button" disabled={waiting || dirty} onClick={() => void download()}>Download HTML</button>
          {previewOffered && <button type="button" disabled={waiting || dirty} onClick={() => { setInteractive(false); setPreview(p => !p); }}>Static preview</button>}
          {previewOffered && writable && <button type="button" disabled={waiting || dirty} onClick={() => { setPreview(false); setInteractive(true); }}>Run interactive</button>}
          <button type="button" disabled={waiting} onClick={() => leave(() => void openFile(file.id))}>Reload saved file</button>
        </div>
        {dirty && <p className="meta">Save changes before downloading or previewing this revision.</p>}
        <p className="meta">Static preview cannot run scripts. Interactive preview runs in an isolated sandbox with offline Three.js.</p>
        {preview && !dirty && <PreviewPanel key={revisionUrl(file)} url={`${revisionUrl(file)}/preview`} onClose={() => setPreview(false)} />}
        {writable && interactive && !dirty && <InteractivePreviewPanel key={`${file.id}:${file.revision}`} target={{ kind: 'file', conversationId: cid, fileId: file.id, revision: file.revision }} paused={paused} onClose={() => setInteractive(false)} onFixError={onPrefillComposer} fileName={file.name} />}
        <details className="file-revisions"><summary>Revision history ({revisions.length})</summary><ol>
          {revisions.map(r => <li key={r.revision} className="meta">rev {r.revision} · {r.edit_kind.replace('_', ' ')} · {r.name}
            {r.revision !== file.revision && writable && !dirty && <button type="button" disabled={waiting} onClick={() => void restore(r.revision)}>Restore rev {r.revision}</button>}
          </li>)}
        </ol></details>
        <details><summary>Original source references</summary><ol>{file.sources.blocks.map(s => <li key={`${s.answer_message_id}:${s.block_index}`} className="meta">
          {candidates.find(c => c.key === `${s.answer_message_id}:${s.block_index}`)?.label ?? `Earlier answer ${s.answer_message_id}, block ${s.block_index + 1}`}
        </li>)}</ol></details>
      </>}
    </section>
  </div>, document.body);
}
