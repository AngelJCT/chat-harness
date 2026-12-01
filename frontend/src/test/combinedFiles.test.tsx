import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { CombinedFiles } from '../components/CombinedFiles';
import { PreviewPanel } from '../components/PreviewPanel';
import { fileHints, filesUrl, repeatedBoundary, revisionUrl, sourceBlocks, type CombinedFile } from '../combinedFiles';
import conversation from '../fixtures/conversation.json';
import allowed from '../../../src/chat_harness/preview_allowed.json';
import type { Conversation } from '../types';
import { captureSaves, deferred, json, mockFetch, refusal } from './mock';

const example: Conversation = { ...conversation, id: 'synthetic-files', archived_at: null, turns: [
  { ...conversation.turns[0], id: 't1', seq: 1, answer_message_id: 'a1', answer_finish_reason: 'length',
    answer_text: 'Intro\r\n```html\r\n<html><body>\r\n<script>\r\n/* unfinished', check: null, citations: [], sentences: [] },
  { ...conversation.turns[0], id: 't2', seq: 2, answer_message_id: 'a2', answer_finish_reason: 'stop',
    answer_text: 'Continuation\n```js\n comment */\n</script></body></html>\n```\nProse excluded.', check: null, citations: [], sentences: [] },
] } as Conversation;
const sources = sourceBlocks(example);
const seed: CombinedFile = { id: 'file-1', conversation_id: example.id, name: 'pond.html', revision: 1,
  created_at: 'fixture', updated_at: 'fixture', body: sources.map(s => s.body).join('\n'),
  sources: { join: 'newline', blocks: sources.map(s => ({ ...s, language: 'html', body_sha256: 'fixture' })) } };
const staleError = { error: { code: 'file_refused', message: 'This file changed. Reopen its latest saved revision.' } };
const conflict = refusal(staleError, 409);
afterEach(() => vi.restoreAllMocks());

function setup(overrides: Record<string, unknown> = {}) {
  let saved = structuredClone(seed);
  const calls = mockFetch({
    [`GET ${filesUrl(example.id)}`]: { files: [saved] },
    [`POST ${filesUrl(example.id)}`]: (init: RequestInit) => {
      const data = JSON.parse(init.body as string);
      saved = { ...saved, name: data.name, body: data.sources.map((s: { answer_message_id: string }) => sources.find(x => x.answer_message_id === s.answer_message_id)!.body).join(data.join === 'newline' ? '\n' : ''),
        sources: { join: data.join, blocks: data.sources } };
      return json(saved, 201);
    },
    [`GET ${filesUrl(example.id)}/${seed.id}`]: () => json(saved),
    [`PUT ${filesUrl(example.id)}/${seed.id}`]: (init: RequestInit) => {
      const data = JSON.parse(init.body as string);
      saved = { ...saved, body: data.body, name: data.name, revision: saved.revision + 1 };
      return json(saved);
    },
    [`GET ${filesUrl(example.id)}/${seed.id}/revisions/*/download`]: () => new Response(saved.body),
    [`GET ${filesUrl(example.id)}/${seed.id}/revisions/*/preview/check`]: { cleaned: '<p>safe static text</p>', removed: { script: 1 }, allowed },
    ...overrides,
  });
  const view = render(<CombinedFiles conversation={example} previewOffered />);
  return { calls, ...view };
}

it('selects, orders and joins mixed-language code without Markdown or prose', async () => {
  const { calls } = setup();
  fireEvent.click(screen.getByRole('button', { name: 'Combine into file' }));
  await screen.findByRole('dialog', { name: 'Conversation files' });
  const create = screen.getByRole('button', { name: 'Create HTML file' }) as HTMLButtonElement;
  expect(create.disabled).toBe(true);
  fireEvent.click(screen.getByRole('checkbox', { name: sources[0].label }));
  expect(create.disabled).toBe(true);
  fireEvent.click(screen.getByRole('checkbox', { name: sources[1].label }));
  expect(screen.getByText('Join 1')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Move block 2 up' }));
  fireEvent.change(screen.getByRole('combobox', { name: 'Join method' }), { target: { value: 'exact' } });
  fireEvent.change(screen.getByLabelText('HTML filename'), { target: { value: 'pond.html' } });
  fireEvent.click(create);
  const editor = await screen.findByRole('textbox', { name: 'HTML source' }) as HTMLTextAreaElement;
  expect(editor.value).toBe(sources[1].body + sources[0].body);
  expect(editor.value).not.toMatch(/Intro|Prose excluded|```/);
  expect(calls.find(c => c.method === 'POST')?.body).toEqual({ name: 'pond.html', join: 'exact', sources: [
    { turn_id: 't2', answer_message_id: 'a2', block_index: 0 }, { turn_id: 't1', answer_message_id: 'a1', block_index: 0 },
  ] });
});

it('edits, saves, reopens, downloads and previews only the saved revision', async () => {
  const { calls } = setup({
    'POST /api/interactive-preview/sessions': { allowed: true, token: 'filetok', url: 'http://127.0.0.1:9999/s/filetok/index.html', mappings: [] },
    'DELETE /api/interactive-preview/sessions/*': { stopped: true },
  });
  const saves = captureSaves();
  fireEvent.click(screen.getByRole('button', { name: 'Files' }));
  fireEvent.click(await screen.findByRole('button', { name: 'pond.html' }));
  const editor = await screen.findByRole('textbox', { name: 'HTML source' });
  const text = '<!doctype html><html><body><p>Edited pond 🪷</p><script>neverExecuted()</script></body></html>';
  fireEvent.change(editor, { target: { value: text } });
  expect((screen.getByRole('button', { name: 'Download HTML' }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole('button', { name: 'Static preview' }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole('button', { name: 'Run interactive' }) as HTMLButtonElement).disabled).toBe(true);
  expect(document.querySelector('script')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await screen.findByText(/Saved revision 2/);
  fireEvent.click(screen.getByRole('button', { name: 'Run interactive' }));
  const interactiveFrame = await screen.findByTitle('Interactive HTML preview');
  expect(interactiveFrame.getAttribute('sandbox')).toBe('allow-scripts');
  expect(document.querySelector('.preview-panel')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Static preview' }));
  await screen.findByTitle('Static preview of saved HTML file');
  expect(screen.queryByTitle('Interactive HTML preview')).toBeNull();
  const frame = screen.getByTitle('Static preview of saved HTML file');
  expect(frame.getAttribute('sandbox')).toBe('');
  expect(frame.getAttribute('src')).toContain('/revisions/2/preview');
  expect(screen.getByText('Removed: 1 script')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Download HTML' }));
  await waitFor(() => expect(saves).toHaveLength(1));
  expect(saves[0].name).toBe('pond.html');
  fireEvent.click(screen.getByRole('button', { name: 'Close files' }));
  fireEvent.click(screen.getByRole('button', { name: 'Files' }));
  fireEvent.click(await screen.findByRole('button', { name: 'pond.html' }));
  expect((await screen.findByRole('textbox', { name: 'HTML source' }) as HTMLTextAreaElement).value).toBe(text);
  expect(calls.filter(c => c.method === 'PUT')).toHaveLength(1);
  expect(calls.every(c => !c.url.includes('/messages') && !c.url.includes('/retry'))).toBe(true);
});

it('preserves a rejected draft and asks before discarding unsaved changes', async () => {
  setup({ [`PUT ${filesUrl(example.id)}/${seed.id}`]: conflict });
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
  fireEvent.click(screen.getByRole('button', { name: 'Files' }));
  fireEvent.click(await screen.findByRole('button', { name: 'pond.html' }));
  const editor = await screen.findByRole('textbox', { name: 'HTML source' }) as HTMLTextAreaElement;
  fireEvent.change(editor, { target: { value: 'keep my draft' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await screen.findByRole('alert');
  expect(editor.value).toBe('keep my draft');
  const unload = new Event('beforeunload', { cancelable: true });
  window.dispatchEvent(unload);
  expect(unload.defaultPrevented).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Close files' }));
  expect(confirm).toHaveBeenCalledWith('Discard unsaved file edits?');
  expect(screen.getByRole('dialog')).toBeTruthy();
  confirm.mockReturnValue(true);
  fireEvent.click(screen.getByRole('button', { name: 'Reload saved file' }));
  await waitFor(() => expect(editor.value).toBe(seed.body));
});

it('retains source selection after a stale-answer refusal', async () => {
  setup({ [`POST ${filesUrl(example.id)}`]: conflict });
  fireEvent.click(screen.getByRole('button', { name: 'Combine into file' }));
  for (const source of sources) fireEvent.click(screen.getByRole('checkbox', { name: source.label }));
  fireEvent.click(screen.getByRole('button', { name: 'Create HTML file' }));
  await screen.findByRole('alert');
  expect(screen.queryByRole('textbox', { name: 'HTML source' })).toBeNull();
  expect(screen.getAllByRole('checkbox').every(e => (e as HTMLInputElement).checked)).toBe(true);
});

it('rejects path names and offers only read actions when archived', async () => {
  const { rerender } = setup();
  fireEvent.click(screen.getByRole('button', { name: 'Combine into file' }));
  for (const s of sources) fireEvent.click(screen.getByRole('checkbox', { name: s.label }));
  fireEvent.change(screen.getByLabelText('HTML filename'), { target: { value: '../x.html' } });
  expect((screen.getByRole('button', { name: 'Create HTML file' }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Close files' }));
  rerender(<CombinedFiles conversation={{ ...example, archived_at: 'fixture' }} previewOffered={false} />);
  expect((screen.getByRole('button', { name: 'Combine into file' }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Files' }));
  fireEvent.click(await screen.findByRole('button', { name: 'pond.html' }));
  expect((await screen.findByRole('textbox', { name: 'HTML source' }) as HTMLTextAreaElement).disabled).toBe(true);
  expect(screen.queryByRole('button', { name: 'Static preview' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Run interactive' })).toBeNull();
});

it('does not let a delayed initial listing hide a just-created file', async () => {
  const listing = deferred<Response>();
  setup({ [`GET ${filesUrl(example.id)}`]: () => listing.promise });
  fireEvent.click(screen.getByRole('button', { name: 'Combine into file' }));
  for (const s of sources) fireEvent.click(screen.getByRole('checkbox', { name: s.label }));
  fireEvent.click(screen.getByRole('button', { name: 'Create HTML file' }));
  await screen.findByRole('textbox', { name: 'HTML source' });
  await act(async () => listing.resolve(json({ files: [] })));
  fireEvent.click(screen.getByRole('button', { name: 'All files' }));
  expect(screen.getByRole('button', { name: 'combined.html' })).toBeTruthy();
});

it('clears the editor and ignores stale reads when the conversation changes', async () => {
  const pending = deferred<Response>();
  const { rerender } = setup({ [`GET ${filesUrl(example.id)}/${seed.id}`]: () => pending.promise });
  fireEvent.click(screen.getByRole('button', { name: 'Files' }));
  fireEvent.click(await screen.findByRole('button', { name: 'pond.html' }));
  rerender(<CombinedFiles key="other" conversation={{ ...example, id: 'other' }} previewOffered />);
  await act(async () => pending.resolve(json(seed)));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(screen.queryByText(seed.body)).toBeNull();
});

it('checks every saved revision before pointing a frame at it', async () => {
  const later = deferred<Response>();
  const url = revisionUrl(seed) + '/preview';
  mockFetch({ [`GET ${url}/check`]: { cleaned: '<p>safe</p>', removed: {}, allowed },
    [`GET ${url}-next/check`]: () => later.promise });
  const { rerender } = render(<PreviewPanel url={url} onClose={() => {}} />);
  await screen.findByTitle('Static preview of saved HTML file');
  rerender(<PreviewPanel url={url + '-next'} onClose={() => {}} />);
  expect(screen.queryByTitle('Static preview of saved HTML file')).toBeNull();
  await act(async () => later.resolve(json({ cleaned: '<script>unsafe()</script>', removed: {}, allowed })));
  await screen.findByText(/Preview withheld/);
  expect(screen.queryByTitle('Static preview of saved HTML file')).toBeNull();
});

it('warns about repeated joins and incomplete structure without repairing text', () => {
  expect(repeatedBoundary('head\nrepeat();', 'repeat();\ntail')).toBe(1);
  expect(repeatedBoundary('head\n', '\ntail')).toBe(0);
  expect(fileHints('<html><script>')).toHaveLength(2);
  expect(fileHints('<html><body></body></html>')).toEqual([]);
});
