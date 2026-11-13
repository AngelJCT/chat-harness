// Unsent messages, kept in this browser only (Angel, 2026-11-12). One per conversation, and one for the message
// typed before any conversation exists. A draft is the user's text: it is removed when it is sent, when its box
// is emptied, and when its conversation is deleted from this page. Storage can be blocked; then nothing is kept.

const PREFIX = "chat-harness.draft.";
export const NEW_DRAFT = "new"; // the key of the message typed with no conversation open

export function readDraft(key: string): string {
  try {
    return localStorage.getItem(PREFIX + key) ?? "";
  } catch {
    return "";
  }
}

export function writeDraft(key: string, text: string): void {
  try {
    if (text) localStorage.setItem(PREFIX + key, text);
    else localStorage.removeItem(PREFIX + key);
  } catch {
    // storage blocked or full: the draft lives only in the box
  }
}

export const removeDraft = (key: string): void => writeDraft(key, "");
