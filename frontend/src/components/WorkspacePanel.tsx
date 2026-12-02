import { useEffect, useRef, useState } from 'react';
import { fetchFile, get, post, request } from '../api';
import { activeFileUrl, fileRestoreUrl, fileRevisionsUrl, fileUrl, revisionUrl, validFilename, type CombinedFile } from '../combinedFiles';
import { saveBlob } from '../download';
import type { ActiveFileSummary, Conversation } from '../types';
import { InteractivePreviewPanel } from './InteractivePreviewPanel';
import { PreviewPanel } from './PreviewPanel';

type Mode = 'interactive' | 'code' | 'history';
type Revision = { revision: number; name: string; edit_kind: string; turn_id: string | null; created_at: string };

export function WorkspacePanel({ conversation, activeFile, previewOffered, streaming, initialMode, onActiveFileChange, onOpenAllFiles, onPrefillComposer }: {
  conversation: Conversation; activeFile: ActiveFileSummary; previewOffered: boolean; streaming: boolean;
  initialMode: Mode; onActiveFileChange: () => void; onOpenAllFiles: () => void; onPrefillComposer?: (text: string) => void;
}) {
  const cid = conversation.id;
  const [file, setFile] = useState<CombinedFile | null>(null);
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [mode, setMode] = useState<Mode>(initialMode);
  const [name, setName] = useState(activeFile.name);
  const [body, setBody] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  const [staleRevision, setStaleRevision] = useState<number | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [staticPreview, setStaticPreview] = useState(false);
  const writable = !conversation.archived_at;
  const dirty = !!file && (file.name !== name || file.body !== body);
  const mountedRef = useRef(true);
  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;
  const fileRef = useRef(file);
  fileRef.current = file;
  const cidRef = useRef(cid);
  cidRef.current = cid;
  const waitingRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);
  useEffect(() => { setMode(initialMode); }, [initialMode, activeFile.id]);
  useEffect(() => {
    let live = true;
    const reqCid = cid;
    setProblem(null);
    void Promise.all([
      get<CombinedFile>(fileUrl(reqCid, activeFile.id)),
      get<{ revisions: Revision[] }>(fileRevisionsUrl(reqCid, activeFile.id)),
    ]).then(([f, r]) => {
      if (!live || !mountedRef.current || cidRef.current !== reqCid) return;
      if (r.ok) setRevisions(r.data.revisions);
      if (dirtyRef.current && fileRef.current && fileRef.current.id === activeFile.id) {
        if (activeFile.revision !== fileRef.current.revision) setStaleRevision(activeFile.revision);
        return;
      }
      setStaleRevision(null);
      if (f.ok) { setFile(f.data); setName(f.data.name); setBody(f.data.body); setStaticPreview(false); }
      else setProblem(f.error.message);
    });
    return () => { live = false; };
  }, [cid, activeFile.id, activeFile.revision]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  const perform = async (work: () => Promise<void>) => {
    if (waitingRef.current) return;
    waitingRef.current = true;
    setWaiting(true); setProblem(null);
    try { await work(); } finally {
      waitingRef.current = false;
      if (mountedRef.current) setWaiting(false);
    }
  };
  const reloadLatest = () => perform(async () => {
    const reqCid = cid;
    const [f, r] = await Promise.all([
      get<CombinedFile>(fileUrl(reqCid, activeFile.id)),
      get<{ revisions: Revision[] }>(fileRevisionsUrl(reqCid, activeFile.id)),
    ]);
    if (!mountedRef.current || cidRef.current !== reqCid) return;
    if (r.ok) setRevisions(r.data.revisions);
    if (f.ok) { setFile(f.data); setName(f.data.name); setBody(f.data.body); setStaleRevision(null); setStaticPreview(false); }
    else setProblem(f.error.message);
  });
  const save = () => file && perform(async () => {
    const reqCid = cid;
    const r = await request<CombinedFile>('PUT', fileUrl(reqCid, file.id), { revision: file.revision, name, body });
    if (!mountedRef.current || cidRef.current !== reqCid) return;
    if (r.ok) { setFile(r.data); setName(r.data.name); setBody(r.data.body); setStaleRevision(null); onActiveFileChange(); }
    else setProblem(r.error.message);
  });
  const restore = (revision: number) => file && perform(async () => {
    const reqCid = cid;
    const r = await post<CombinedFile>(fileRestoreUrl(reqCid, file.id), { revision });
    if (!mountedRef.current || cidRef.current !== reqCid) return;
    if (r.ok) { setFile(r.data); setName(r.data.name); setBody(r.data.body); setStaleRevision(null); onActiveFileChange(); setMode('interactive'); }
    else setProblem(r.error.message);
  });
  const pause = () => perform(async () => {
    const reqCid = cid;
    const r = await request('PUT', activeFileUrl(reqCid), { file_id: null });
    if (!mountedRef.current || cidRef.current !== reqCid) return;
    if (!r.ok) setProblem(r.error.message);
    onActiveFileChange();
  });
  const download = () => file && perform(async () => {
    const reqCid = cid;
    const r = await fetchFile(`${revisionUrl(file)}/download`);
    if (!mountedRef.current || cidRef.current !== reqCid) return;
    if (r.ok) saveBlob(r.data, file.name); else setProblem(r.error.message);
  });

  if (!file) return <section className="workspace-panel">{problem ? <p className="meta warn">{problem}</p> : <p className="meta">Loading file…</p>}</section>;
  const canPreview = previewOffered && writable;
  const shownMode = mode === 'interactive' && !canPreview ? 'code' : mode;
  return <section className="workspace-panel" aria-label="Workspace file">
    <header className="workspace-head">
      <strong>{file.name}</strong><span className="workspace-rev">rev {file.revision}</span>
      <span className="workspace-modes">
        {canPreview && <button type="button" aria-pressed={shownMode === 'interactive'} onClick={() => setMode('interactive')}>Preview</button>}
        <button type="button" aria-pressed={shownMode === 'code'} onClick={() => setMode('code')}>Code</button>
        <button type="button" aria-pressed={shownMode === 'history'} onClick={() => setMode('history')}>History</button>
      </span>
      <span className="workspace-actions">
        <button type="button" disabled={waiting || dirty} onClick={() => void download()}>Download</button>
        <button type="button" onClick={onOpenAllFiles}>All files</button>
        {writable && <button type="button" disabled={waiting} onClick={() => void pause()}>Pause edits</button>}
      </span>
    </header>
    {staleRevision !== null && <p className="meta warn" role="status">Updated in chat to rev {staleRevision} while you have unsaved edits.{' '}
      <button type="button" disabled={waiting} onClick={() => void reloadLatest()}>Reload latest</button></p>}
    {problem && <p className="meta warn" role="alert">{problem}</p>}
    {shownMode === 'interactive' && <InteractivePreviewPanel key={`${file.id}:${file.revision}`}
      target={{ kind: 'file', conversationId: cid, fileId: file.id, revision: file.revision }} paused={streaming} onClose={() => setMode('code')} onFixError={onPrefillComposer} fileName={file.name} />}
    {shownMode === 'code' && <>
      <label className="file-field">Filename<input aria-label="Workspace filename" value={name} disabled={waiting || !writable}
        onChange={e => setName(e.target.value)} aria-invalid={!validFilename(name)} /></label>
      <textarea aria-label="Workspace HTML source" className="file-editor workspace-editor" spellCheck={false} wrap="off" value={body}
        disabled={waiting || !writable} onChange={e => { setBody(e.target.value); setStaticPreview(false); }} />
      <div className="file-actions">
        <button type="button" disabled={waiting || !writable || !dirty || !validFilename(name)} onClick={() => void save()}>Save changes</button>
        {previewOffered && <button type="button" disabled={waiting || dirty} onClick={() => setStaticPreview(v => !v)}>Static preview</button>}
      </div>
      {dirty && <p className="meta">Unsaved changes</p>}
      {staticPreview && !dirty && <PreviewPanel key={revisionUrl(file)} url={`${revisionUrl(file)}/preview`} onClose={() => setStaticPreview(false)} />}
    </>}
    {shownMode === 'history' && <ol className="workspace-history">{revisions.map(r => <li key={r.revision} className="meta">
      rev {r.revision} · {r.edit_kind.replace('_', ' ')} · {r.name}
      {r.revision !== file.revision && writable && !dirty && <button type="button" disabled={waiting} onClick={() => void restore(r.revision)}>Restore rev {r.revision}</button>}
    </li>)}</ol>}
  </section>;
}
