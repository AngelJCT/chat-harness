import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { Composer } from '../components/Chrome';
import { Log } from '../components/Log';
import { CombinedFiles } from '../components/CombinedFiles';
import { activeFileUrl, fileRestoreUrl, fileRevisionsUrl, filesUrl, fileUrl, type CombinedFile } from '../combinedFiles';
import fixture from '../fixtures/conversation.json';
import type { Conversation } from '../types';
import { json, mockFetch } from './mock';

afterEach(() => vi.restoreAllMocks());
const noop = () => {};
const conversation = fixture as unknown as Conversation;
const file = { id: 'file-water', name: 'water-drop.html', revision: 1, updated_at: 'fixture' };

it('the composer renders the active-file chip and its actions', () => {
  const open = vi.fn(); const clear = vi.fn();
  render(<Composer busy={false} onSend={noop} onStop={noop} onRetry={noop} activeFile={file}
    onOpenActiveFile={open} onClearActiveFile={clear} />);
  expect(screen.getByText('Editing: water-drop.html · rev 1')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Open' }));
  fireEvent.click(screen.getByRole('button', { name: 'Pause file editing' }));
  expect(open).toHaveBeenCalledTimes(1);
  expect(clear).toHaveBeenCalledTimes(1);
});

it('the log renders applied, created and failed workspace notices with actions', () => {
  const open = vi.fn(); const undo = vi.fn();
  const settings = { preview: { offered: true } } as never;
  const applied = { status: 'applied' as const, mode: 'patch' as const, file: { ...file, revision: 2 },
    previous_revision: 1, blocks_applied: 2, lines_added: 14, lines_removed: 6, diff: '--- before\n+++ after\n-old\n+new' };
  const { rerender } = render(<Log conversation={conversation} live={null} ended={new Map()} settings={settings}
    workspaceNotice={applied} onOpenWorkspaceFile={open} onUndoWorkspaceFile={undo} />);
  expect(screen.getByText(/Updated water-drop.html → rev 2/)).toBeTruthy();
  expect(screen.getByText(/\+14 \/ -6 lines/)).toBeTruthy();
  expect(screen.getByText('View diff')).toBeTruthy();
  expect(screen.getByText(/\+new/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Run interactive' }));
  fireEvent.click(screen.getByRole('button', { name: 'Undo (rev 1)' }));
  expect(open).toHaveBeenCalledWith('file-water', true);
  expect(undo).toHaveBeenCalledWith('file-water', 1);

  rerender(<Log conversation={conversation} live={null} ended={new Map()} settings={settings}
    workspaceNotice={{ status: 'created', file }} />);
  expect(screen.getByText(/Active file saved: water-drop.html \(rev 1\)/)).toBeTruthy();

  rerender(<Log conversation={conversation} live={null} ended={new Map()} settings={settings}
    workspaceNotice={{ status: 'failed', name: 'water-drop.html', revision: 2, error: 'patch did not match' }} onPrefillComposer={open} />);
  expect(screen.getByText(/Could not apply edit to water-drop.html: patch did not match/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Retry as full file' }));
  expect(open.mock.calls.at(-1)?.[0]).toContain('one complete ```html code block');
});

it('the log renders persistent file-revision badges with file actions', () => {
  const open = vi.fn();
  const turn = { ...conversation.turns[0], file_revision: {
    file_id: file.id, name: file.name, revision: 2, edit_kind: 'ai_patch',
  } };
  const settings = { preview: { offered: true } } as never;
  render(<Log conversation={{ ...conversation, turns: [turn] }} live={null} ended={new Map()} settings={settings}
    onOpenWorkspaceFile={open} />);
  expect(screen.getByText('Patched file: water-drop.html → rev 2')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Open in File tab' }));
  fireEvent.click(screen.getByRole('button', { name: 'Run interactive' }));
  expect(open).toHaveBeenNthCalledWith(1, file.id, false);
  expect(open).toHaveBeenNthCalledWith(2, file.id, true);
});

it('shows Continue code only on the last answered cutoff turn and dispatches it', () => {
  const continuing = vi.fn();
  const truncated = ['```html', '<!doctype html>', '<html><body>'].join('\n');
  const older = { ...conversation.turns[0], id: 'turn-older', answer_text: truncated, answer_finish_reason: 'length',
    answer_message_id: 'answer-older', can_continue: false };
  const latest = { ...older, id: 'turn-latest', answer_message_id: 'answer-latest' };
  const state = { ...conversation, turns: [older, latest] } as Conversation;
  const settings = { preview: { offered: true } } as never;
  const { rerender } = render(<Log conversation={state} live={null} ended={new Map()} settings={settings}
    onContinueCode={continuing} />);
  const buttons = screen.getAllByRole('button', { name: 'Continue code' });
  expect(buttons).toHaveLength(1);
  fireEvent.click(buttons[0]);
  expect(continuing).toHaveBeenCalledWith(expect.objectContaining({ id: 'turn-latest' }));

  rerender(<Log conversation={{ ...state, archived_at: 'archived' }} live={null} ended={new Map()} settings={settings}
    onContinueCode={continuing} />);
  expect(screen.queryByRole('button', { name: 'Continue code' })).toBeNull();
  rerender(<Log conversation={{ ...state, turns: [{ ...latest, can_continue: true }] }} live={null} ended={new Map()}
    settings={settings} onContinueCode={continuing} />);
  expect(screen.queryByRole('button', { name: 'Continue code' })).toBeNull();
});

it('renders complete and incomplete continuation workspace banners', () => {
  const settings = { preview: { offered: true } } as never;
  const { rerender } = render(<Log conversation={conversation} live={null} ended={new Map()} settings={settings}
    workspaceNotice={{ status: 'created', mode: 'continue', complete: false, file, lines_added: 12 }} />);
  expect(screen.getByText(/Continued water-drop.html \(rev 1\) — still incomplete/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Run interactive' })).toBeNull();

  rerender(<Log conversation={conversation} live={null} ended={new Map()} settings={settings}
    workspaceNotice={{ status: 'applied', mode: 'continue', complete: true, file: { ...file, revision: 2 },
      previous_revision: 1, blocks_applied: 1, lines_added: 8, lines_removed: 0, diff: '+x' }} />);
  expect(screen.getByText(/Completed water-drop.html → rev 2 \(\+8 lines\)/)).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Run interactive' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Undo (rev 1)' })).toBeTruthy();
});

it('the file editor toggles chat editing, lists revisions and restores one', async () => {
  const cid = conversation.id;
  let saved: CombinedFile = { id: file.id, conversation_id: cid, name: file.name, revision: 2,
    created_at: 'fixture', updated_at: 'fixture', body: '<p>new</p>',
    sources: { join: 'single', blocks: [{ turn_id: 't1', answer_message_id: 'a1', block_index: 0, language: 'html', body_sha256: 'x' }] } };
  const revisions = [
    { revision: 2, name: file.name, edit_kind: 'ai_patch', turn_id: 'turn2', created_at: 'fixture' },
    { revision: 1, name: file.name, edit_kind: 'created', turn_id: 'turn1', created_at: 'fixture' },
  ];
  const calls = mockFetch({
    [`GET ${filesUrl(cid)}`]: () => json({ files: [saved] }),
    [`GET ${fileUrl(cid, file.id)}`]: () => json(saved),
    [`GET ${fileRevisionsUrl(cid, file.id)}`]: () => json({ revisions }),
    [`PUT ${activeFileUrl(cid)}`]: () => json({ active_file: null }),
    [`POST ${fileRestoreUrl(cid, file.id)}`]: (init?: RequestInit) => {
      const body = JSON.parse(init?.body as string);
      expect(body).toEqual({ revision: 1 });
      saved = { ...saved, revision: 3, body: '<p>old</p>' };
      return json(saved);
    },
  });
  const changed = vi.fn();
  render(<CombinedFiles conversation={conversation} previewOffered={false} activeFileId={file.id} onActiveFileChange={changed} />);
  fireEvent.click(screen.getByRole('button', { name: 'Files' }));
  fireEvent.click(await screen.findByRole('button', { name: file.name }));
  const toggle = await screen.findByRole('button', { name: 'Active for chat (Pause)' });
  fireEvent.click(toggle);
  await waitFor(() => expect(calls.some(c => c.method === 'PUT' && c.url.endsWith('/active-file'))).toBe(true));
  expect(changed).toHaveBeenCalled();

  expect(await screen.findByText('Revision history (2)')).toBeTruthy();
  expect(screen.getByText(/rev 2 · ai patch/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Restore rev 1' }));
  await screen.findByText(/Saved revision 3/);
  expect(calls.some(c => c.method === 'POST' && c.url.endsWith('/restore'))).toBe(true);
});


it('an open request opens the files dialog directly on the requested file', async () => {
  const cid = conversation.id;
  const saved: CombinedFile = { id: file.id, conversation_id: cid, name: file.name, revision: 1,
    created_at: 'fixture', updated_at: 'fixture', body: '<p>water</p>',
    sources: { join: 'single', blocks: [{ turn_id: 't1', answer_message_id: 'a1', block_index: 0, language: 'html', body_sha256: 'x' }] } };
  mockFetch({
    [`GET ${filesUrl(cid)}`]: { files: [saved] },
    [`GET ${fileUrl(cid, file.id)}`]: saved,
    [`GET ${fileRevisionsUrl(cid, file.id)}`]: { revisions: [] },
  });
  const handled = vi.fn();
  render(<CombinedFiles conversation={conversation} previewOffered={false}
    openRequest={{ fileId: file.id, seq: 1 }} onOpenRequestHandled={handled} />);
  expect((await screen.findByRole('textbox', { name: 'HTML source' })) as HTMLTextAreaElement).toBeTruthy();
  await waitFor(() => expect(handled).toHaveBeenCalledTimes(1));
});

it('the workspace panel loads, switches modes, restores and pauses edits', async () => {
  const { WorkspacePanel } = await import('../components/WorkspacePanel');
  const cid = conversation.id;
  const saved: CombinedFile = { id: file.id, conversation_id: cid, name: file.name, revision: 2,
    created_at: 'fixture', updated_at: 'fixture', body: '<p>water</p>',
    sources: { join: 'single', blocks: [{ turn_id: 't1', answer_message_id: 'a1', block_index: 0, language: 'html', body_sha256: 'x' }] } };
  const revisions = [
    { revision: 2, name: file.name, edit_kind: 'ai_patch', turn_id: 't2', created_at: 'fixture' },
    { revision: 1, name: file.name, edit_kind: 'created', turn_id: 't1', created_at: 'fixture' },
  ];
  const calls = mockFetch({
    [`GET ${fileUrl(cid, file.id)}`]: () => json(saved),
    [`GET ${fileRevisionsUrl(cid, file.id)}`]: { revisions },
    [`POST ${fileRestoreUrl(cid, file.id)}`]: () => json({ ...saved, revision: 3 }),
    [`PUT ${activeFileUrl(cid)}`]: { active_file: null },
  });
  const changed = vi.fn(); const all = vi.fn();
  render(<WorkspacePanel conversation={conversation} activeFile={{ ...file, revision: 2 }} previewOffered={false}
    streaming={false} initialMode="code" onActiveFileChange={changed} onOpenAllFiles={all} />);
  expect(await screen.findByDisplayValue('<p>water</p>')).toBeTruthy();
  expect(screen.getByText('rev 2')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'History' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Restore rev 1' }));
  await waitFor(() => expect(calls.some(c => c.method === 'POST' && c.url.endsWith('/restore'))).toBe(true));
  expect(changed).toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Pause edits' }));
  await waitFor(() => expect(calls.some(c => c.method === 'PUT' && c.url.endsWith('/active-file'))).toBe(true));
});

it('workspace preserves unsaved edits across revision updates and All files opens the list', async () => {
  const { WorkspacePanel } = await import('../components/WorkspacePanel');
  const cid = conversation.id;
  const rev1: CombinedFile = { id: file.id, conversation_id: cid, name: file.name, revision: 1,
    created_at: 'fixture', updated_at: 'fixture', body: '<p>v1</p>',
    sources: { join: 'single', blocks: [{ turn_id: 't1', answer_message_id: 'a1', block_index: 0, language: 'html', body_sha256: 'x' }] } };
  const rev2: CombinedFile = { ...rev1, revision: 2, body: '<p>v2</p>' };
  mockFetch({
    [`GET ${fileUrl(cid, file.id)}`]: () => json(rev2),
    [`GET ${fileRevisionsUrl(cid, file.id)}`]: { revisions: [] },
    [`GET ${filesUrl(cid)}`]: { files: [rev2] },
  });
  mockFetch({
    [`GET ${fileUrl(cid, file.id)}`]: () => json(rev1),
    [`GET ${fileRevisionsUrl(cid, file.id)}`]: { revisions: [] },
  });
  const view = render(<WorkspacePanel conversation={conversation} activeFile={{ ...file, revision: 1 }} previewOffered={false}
    streaming={false} initialMode="code" onActiveFileChange={() => {}} onOpenAllFiles={() => {}} />);
  const editor = await screen.findByRole('textbox', { name: 'Workspace HTML source' }) as HTMLTextAreaElement;
  fireEvent.change(editor, { target: { value: '<p>local draft</p>' } });
  mockFetch({
    [`GET ${fileUrl(cid, file.id)}`]: () => json(rev2),
    [`GET ${fileRevisionsUrl(cid, file.id)}`]: { revisions: [] },
  });
  view.rerender(<WorkspacePanel conversation={conversation} activeFile={{ ...file, revision: 2 }} previewOffered={false}
    streaming={false} initialMode="code" onActiveFileChange={() => {}} onOpenAllFiles={() => {}} />);
  expect(await screen.findByText(/Updated in chat to rev 2 while you have unsaved edits/)).toBeTruthy();
  expect(editor.value).toBe('<p>local draft</p>');
  fireEvent.click(screen.getByRole('button', { name: 'Reload latest' }));
  await waitFor(() => expect((screen.getByRole('textbox', { name: 'Workspace HTML source' }) as HTMLTextAreaElement).value).toBe('<p>v2</p>'));
  view.unmount();

  mockFetch({ [`GET ${filesUrl(cid)}`]: { files: [rev2] } });
  const handled = vi.fn();
  render(<CombinedFiles conversation={conversation} previewOffered={false} openRequest={{ fileId: null, seq: 2 }} onOpenRequestHandled={handled} />);
  expect(await screen.findByRole('heading', { name: 'Conversation files' })).toBeTruthy();
  expect(handled).toHaveBeenCalledTimes(1);
});
