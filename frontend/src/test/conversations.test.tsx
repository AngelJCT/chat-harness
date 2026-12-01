// Archive and delete (T16): the row menu, Select mode, the confirmation's numbers, refusals, and the Archived list.

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { NEXT_DEFAULTS, Sidebar, deletionText } from "../components/Chrome";
import { MemoryPanel } from "../components/MemoryPanel";
import archive from "../fixtures/archive.json";
import bindings from "../fixtures/bindings.json";
import candidates from "../fixtures/candidates.json";
import garden from "../fixtures/conversation.json";
import conversations from "../fixtures/conversations.json";
import archivedList from "../fixtures/conversations_archived.json";
import deleted from "../fixtures/delete.json";
import deleteRefused from "../fixtures/delete_refused.json";
import preview from "../fixtures/deletion_preview.json";
import maintenance from "../fixtures/maintenance.json";
import memory from "../fixtures/memory.json";
import memoryAfterDelete from "../fixtures/memory_after_delete.json";
import type { ConversationSummary } from "../types";
import { deferred, json, mockFetch, refusal, type Route } from "./mock";

const list = conversations.conversations as ConversationSummary[];
const EMPTY = "Open a conversation, or send a message to start one.";

const reads: Record<string, Route> = {
  "GET /api/bindings": bindings,
  "GET /api/conversations": conversations,
  "GET /api/maintenance": maintenance,
  "GET /api/memory": memory,
  "GET /api/candidates": candidates,
};

function sidebar() {
  const props = { onChanged: vi.fn(), onDeleted: vi.fn(), notify: vi.fn() };
  render(<Sidebar conversations={list} current={null} options={NEXT_DEFAULTS} onOptions={() => {}} onOpen={() => {}}
    onCreate={() => {}} {...props} />);
  return props;
}

/** A sidebar row, by the title its open button starts with. */
function rowOf(title: string): HTMLElement {
  const row = [...document.querySelectorAll<HTMLElement>(".conversations li")]
    .find((li) => li.querySelector("button.open")?.textContent?.startsWith(title));
  if (!row) throw new Error(`no row for ${title}`);
  return row;
}

function openMenu(title: string): HTMLElement {
  fireEvent.click(within(rowOf(title)).getByRole("button", { name: "More actions" }));
  return within(rowOf(title)).getByRole("menu");
}

describe("the row menu", () => {
  it("archives a conversation and says so only after the server did", async () => {
    const reply = deferred<Response>();
    const calls = mockFetch({ "PATCH /api/conversations/*": () => reply.promise });
    const { onChanged } = sidebar();
    const menu = openMenu(archive.title);
    expect(within(menu).getAllByRole("menuitem").map((b) => b.textContent)).toEqual(["Archive", "Delete"]);
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Archive" }));

    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]).toEqual({ method: "PATCH", url: `/api/conversations/${archive.id}`, body: { archived: true } });
    expect(screen.queryByRole("status")).toBeNull();
    await act(async () => reply.resolve(json(archive)));
    expect((await screen.findByRole("status")).textContent).toBe(`archived "${archive.title}"`);
    expect(onChanged).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).toBeNull();
  });
});

describe("the delete confirmation", () => {
  it("shows the store's numbers, and sends forget_memory only when it is ticked", async () => {
    const calls = mockFetch({ "GET /api/conversations/*/deletion": preview, "DELETE /api/conversations/*": deleted });
    const { onDeleted, notify } = sidebar();
    fireEvent.click(within(openMenu(garden.title)).getByRole("menuitem", { name: "Delete" }));

    const dialog = await screen.findByRole("dialog");
    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual([`GET /api/conversations/${garden.id}/deletion`]);
    expect(within(dialog).getByRole("heading").textContent).toBe(`Delete "${garden.title}"?`);
    expect(dialog.textContent).toContain(
      "Its messages, answers, combined files, search queries and sources are removed from this app's database and cannot be restored.");
    expect(dialog.textContent).toContain(
      `${preview.notes} notes and ${preview.examples} examples learned from it stay in memory. ` +
        "Each example keeps a copy of one answer.");
    expect(dialog.textContent).toContain(
      `Copies outside the app (backups, exports, a hosted model that received a turn: ${preview.hosts[0]}) are not affected.`);

    fireEvent.click(within(dialog).getByLabelText(/Forget them too/));
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(onDeleted).toHaveBeenCalledWith([deleted.deleted]));
    expect(calls.find((c) => c.method === "DELETE")).toEqual(
      { method: "DELETE", url: `/api/conversations/${garden.id}`, body: { forget_memory: true } });
    expect(screen.getByRole("status").textContent).toBe(`deleted "${garden.title}"`);
    expect(notify.mock.calls.map((c) => c[0])).toEqual(deleted.lines);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("leaves out the memory line and the hosted clause when they do not apply", async () => {
    const calls = mockFetch({
      "GET /api/conversations/*/deletion": { ...preview, notes: 0, examples: 0, hosts: [] },
      "DELETE /api/conversations/*": deleted,
    });
    sidebar();
    fireEvent.click(within(openMenu(garden.title)).getByRole("menuitem", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).not.toContain("in memory");
    expect(within(dialog).queryByLabelText(/Forget them too/)).toBeNull();
    expect(dialog.textContent).toContain("Copies outside the app (backups, exports) are not affected.");
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
    expect(calls.find((c) => c.method === "DELETE")!.body).toBeUndefined();
  });

  it("adds the example sentence only when an example stays", () => {
    const one = [{ id: "conv_x", title: "x" }];
    expect(deletionText(one, [{ ...preview, notes: 1, examples: 0 }]).kept).toBe("1 note learned from it stays in memory.");
    expect(deletionText(one, [{ ...preview, notes: 0, examples: 1 }]).kept).toBe(
      "1 example learned from it stays in memory. Each example keeps a copy of one answer.");
  });

  it("counts combined files when the preview has them", () => {
    const one = [{ id: "conv_x", title: "x" }];
    expect(deletionText(one, [{ ...preview, combined_files: 2 }]).gone).toBe(
      "Its messages, answers, 2 combined files, search queries and sources are removed from this app's database and cannot be restored.");
    expect(deletionText(one, [{ ...preview, combined_files: 0 }]).gone).toContain("answers, combined files, search queries");
  });

  it("deletes nothing when cancelled", async () => {
    const calls = mockFetch({ "GET /api/conversations/*/deletion": preview });
    const { onDeleted } = sidebar();
    fireEvent.click(within(openMenu(garden.title)).getByRole("menuitem", { name: "Delete" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(calls.every((c) => c.method === "GET")).toBe(true);
    expect(onDeleted).not.toHaveBeenCalled();
  });
});

describe("Select mode", () => {
  it("deletes a selection after one confirmation, one call at a time, and names the refusal", async () => {
    const first = deferred<Response>();
    let deletes = 0;
    const calls = mockFetch({
      "GET /api/conversations/*/deletion": preview,
      "DELETE /api/conversations/*": () => (deletes++ === 0 ? first.promise : refusal(deleteRefused, 409)()),
    });
    const { onDeleted } = sidebar();
    fireEvent.click(screen.getByRole("button", { name: "Select" }));
    expect(screen.queryAllByRole("button", { name: "More actions" })).toHaveLength(0);
    const [a, b] = list;
    fireEvent.click(screen.getByLabelText(`Select ${a.title}`));
    fireEvent.click(screen.getByLabelText(`Select ${b.title}`));
    expect(screen.getByText("2 selected")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Delete selected" }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading").textContent).toBe("Delete 2 conversations?");
    expect(within(dialog).getAllByRole("listitem").map((li) => li.textContent)).toEqual([a.title, b.title]);
    expect(dialog.textContent).toContain(
      `${2 * preview.notes} notes and ${2 * preview.examples} examples learned from them stay in memory.`);
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete 2" }));

    await waitFor(() => expect(deletes).toBe(1));
    await act(async () => {}); // the second call waits for the first answer
    expect(deletes).toBe(1);
    await act(async () => first.resolve(json({ ...deleted, deleted: a.id })));
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe(
      `deleted 1 of 2\n"${b.title}": ${deleteRefused.error.message}`));
    expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url)).toEqual(
      [`/api/conversations/${a.id}`, `/api/conversations/${b.id}`]);
    expect(onDeleted).toHaveBeenCalledWith([a.id]);
    expect(screen.getByText("1 selected")).toBeTruthy(); // the refused one stays selected
  });

  it("names a single refusal as it came from the server", async () => {
    mockFetch({ "GET /api/conversations/*/deletion": preview, "DELETE /api/conversations/*": refusal(deleteRefused, 409) });
    const { onDeleted } = sidebar();
    fireEvent.click(within(openMenu(garden.title)).getByRole("menuitem", { name: "Delete" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete" }));
    const status = await screen.findByRole("status");
    expect(status.textContent).toBe(`"${garden.title}": ${deleteRefused.error.message}`);
    expect(status.className).toContain("bad");
    expect(onDeleted).not.toHaveBeenCalled();
  });
});

describe("in the app", () => {
  it("switches to the archived list, whose menu offers Unarchive", async () => {
    const calls = mockFetch({ ...reads, "GET /api/conversations?archived=true": archivedList });
    render(<App />);
    await screen.findByRole("button", { name: /^Which model answers\?/ });
    fireEvent.click(screen.getByRole("button", { name: "Archived" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: /^Which model answers\?/ })).toBeNull());
    expect(calls.some((c) => c.url === "/api/conversations?archived=true")).toBe(true);
    const [only] = archivedList.conversations;
    expect(within(openMenu(only.title)).getAllByRole("menuitem").map((b) => b.textContent)).toEqual(["Unarchive", "Delete"]);
  });

  it("says so when nothing is archived", async () => {
    mockFetch({ ...reads, "GET /api/conversations?archived=true": { conversations: [] } });
    render(<App />);
    await screen.findByRole("button", { name: /^Which model answers\?/ });
    fireEvent.click(screen.getByRole("button", { name: "Archived" }));
    expect(await screen.findByText("No archived conversations")).toBeTruthy();
  });

  it("returns to the empty view when the open conversation is deleted", async () => {
    mockFetch({
      ...reads,
      "GET /api/conversations/*": garden,
      "GET /api/conversations/*/deletion": preview,
      "DELETE /api/conversations/*": deleted,
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /^What did the b11669 release add\?/ }));
    await waitFor(() => expect(screen.queryByText(EMPTY)).toBeNull());
    fireEvent.click(within(openMenu(garden.title)).getByRole("menuitem", { name: "Delete" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText(EMPTY)).toBeTruthy();
    expect(screen.getByText(deleted.lines.at(-1)!)).toBeTruthy(); // the server's lines go to Notices
  });
});

describe("the Memory panel", () => {
  it("labels an item whose source conversation was deleted instead of linking to it", async () => {
    mockFetch({ "GET /api/memory": memoryAfterDelete });
    render(<MemoryPanel project="garden" conversationId={null} reloadKey={0} onChanged={() => {}} />);
    const gone = memoryAfterDelete.memory.filter((m) => m.source_deleted);
    expect(await screen.findAllByText("from a deleted conversation")).toHaveLength(gone.length);
    expect(screen.queryByRole("button", { name: "Open the source answer" })).toBeNull();
  });
});
