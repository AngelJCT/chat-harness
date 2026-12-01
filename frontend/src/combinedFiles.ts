// File assembly is deterministic and independent of model context. Nothing here executes HTML.
import { fencedBlocks } from './markdown';
import type { Conversation } from './types';
import { path } from './api';

export interface FileSource { turn_id: string; answer_message_id: string; block_index: number }
export interface SourceBlock extends FileSource { key: string; label: string; body: string }
export interface FileSummary { id: string; name: string; revision: number; created_at: string; updated_at: string }
export interface CombinedFile extends FileSummary {
  conversation_id: string;
  body: string;
  sources: { join: 'newline' | 'exact' | 'single'; blocks: (FileSource & { language: string | null; body_sha256: string })[] };
}
export const filesUrl = (cid: string) => `${path.conversation(cid)}/files`;
export const fileUrl = (cid: string, fid: string) => `${filesUrl(cid)}/${encodeURIComponent(fid)}`;
export const revisionUrl = (file: CombinedFile) => `${fileUrl(file.conversation_id, file.id)}/revisions/${file.revision}`;
export const activeFileUrl = (cid: string) => `${path.conversation(cid)}/active-file`;
export const fileFromBlockUrl = (cid: string) => `${filesUrl(cid)}/from-block`;
export const fileRevisionsUrl = (cid: string, fid: string) => `${fileUrl(cid, fid)}/revisions`;
export const fileRestoreUrl = (cid: string, fid: string) => `${fileUrl(cid, fid)}/restore`;

export function sourceBlocks(conversation: Conversation): SourceBlock[] {
  return conversation.turns.flatMap(turn => turn.answer_message_id && turn.answer_text !== null
    ? fencedBlocks(turn.answer_text).map((block, i) => ({
      turn_id: turn.id, answer_message_id: turn.answer_message_id!, block_index: i,
      key: `${turn.answer_message_id}:${i}`, body: block.body,
      label: `Turn ${turn.seq} · Block ${i + 1} (${block.lang ?? 'code'})${turn.answer_finish_reason === 'length' ? ' · answer cut off' : ''}`,
    })) : []);
}

export const validFilename = (name: string) => name.length >= 6 && name.length <= 160 && name === name.trim()
  && !name.startsWith('.') && /\.html$/i.test(name) && !/[<>:"/\\|?*\p{C}]/u.test(name);

/** A bounded, exact whole-line overlap hint, never automatic deletion. */
export function repeatedBoundary(before: string, after: string): number {
  const a = before.slice(-4096).split('\n').slice(-40);
  const b = after.slice(0, 4096).split('\n').slice(0, 40);
  for (let n = Math.min(a.length, b.length); n > 0; n--) {
    const suffix = a.slice(-n).join('\n');
    if (suffix.trim() && suffix === b.slice(0, n).join('\n')) return n;
  }
  return 0;
}

/** Text hints only: do not parse raw markup in a DOM, run JavaScript, or claim syntax validation. */
export function fileHints(body: string): string[] {
  const hints: string[] = [];
  if (!/<html(?:\s|>)/i.test(body) || !/<\/html\s*>/i.test(body)) hints.push('An opening or closing HTML tag was not found. Review whether the file is complete.');
  for (const tag of ['script', 'style']) {
    const opens = body.match(new RegExp(`<${tag}(?:\\s|>)`, 'gi'))?.length ?? 0;
    const closes = body.match(new RegExp(`</${tag}\\s*>`, 'gi'))?.length ?? 0;
    if (opens !== closes) hints.push(`The ${tag} opening and closing tag counts differ. Review the joins.`);
  }
  if (/^\s*(`{3,}|~{3,})/m.test(body)) hints.push('The file may still contain a Markdown fence.');
  return hints;
}
