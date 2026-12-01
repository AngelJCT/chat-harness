// T27: a file attached to the next message. The page shows what the server holds, never what was last clicked.

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { path, upload } from "../api";
import { App } from "../App";
import { Composer } from "../components/Chrome";
import { attachedText } from "../components/Log";
import bindings from "../fixtures/bindings.json";
import candidates from "../fixtures/candidates.json";
import conversations from "../fixtures/conversations.json";
import maintenance from "../fixtures/maintenance.json";
import memory from "../fixtures/memory.json";
import memoryOff from "../fixtures/memory_off.json";
import completed from "../fixtures/stream_completed.json";
import type { PendingAttachment } from "../types";
import { type Call, controlledStream, deferred, json, mockFetch, type Route } from "./mock";

afterEach(() => vi.unstubAllGlobals());

const waiting: PendingAttachment = { name: "notes.md", bytes: 153, sha256: "ab".repeat(32), passages: 2, waits_s: 600 };
const noop = () => {};
const file = () => new File(["# Harbor notes\n\nThe ferry has 42 berths.\n"], "résumé notes.md", { type: "text/markdown" });

describe("the composer", () => {
  it("offers a file picker for the kinds the harness reads and hands the chosen file on", () => {
    const onAttach = vi.fn();
    render(<Composer busy={false} onSend={noop} onStop={noop} onRetry={noop} onAttach={onAttach} onDetach={noop} />);
    const picker = screen.getByLabelText("File to attach") as HTMLInputElement;
    expect(picker.accept).toBe(".md,.txt,.html,.htm,.pdf");
    const chosen = file();
    fireEvent.change(picker, { target: { files: [chosen] } });
    expect(onAttach).toHaveBeenCalledWith(chosen);
    expect(screen.queryByRole("status")).toBeNull(); // nothing shown until the server holds it
  });

  it("shows the waiting file, where its text may go, and removes it", () => {
    const onDetach = vi.fn();
    render(<Composer busy={false} onSend={noop} onStop={noop} onRetry={noop} attachment={waiting}
      onAttach={noop} onDetach={onDetach} />);
    expect(screen.getByRole("status").textContent).toContain("notes.md");
    expect(screen.getByRole("status").textContent).toContain("2 passages · goes with your next message, to a local model only");
    fireEvent.click(screen.getByRole("button", { name: "Remove notes.md" }));
    expect(onDetach).toHaveBeenCalled();
  });

  it("does not offer a file while an answer is in progress", () => {
    render(<Composer busy onSend={noop} onStop={noop} onRetry={noop} onAttach={noop} onDetach={noop} />);
    expect((screen.getByRole("button", { name: "Attach file" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("the upload", () => {
  it("sends the bytes as the body and the name in a header, not in the URL", async () => {
    const seen: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      seen.push({ url, init });
      return json({ attachment: waiting });
    }));
    const chosen = file();
    const result = await upload<{ attachment: PendingAttachment }>(path.attachment("conv_1"), chosen);
    expect(result).toEqual({ ok: true, status: undefined, data: { attachment: waiting } } as unknown as typeof result);
    expect(seen[0].url).toBe("/api/conversations/conv_1/attachment");
    expect(seen[0].init?.method).toBe("PUT");
    expect(seen[0].init?.body).toBe(chosen);
    expect((seen[0].init?.headers as Record<string, string>)["X-Attachment-Name"]).toBe("r%C3%A9sum%C3%A9%20notes.md");
  });

  it("returns the server's refusal", async () => {
    vi.stubGlobal("fetch", vi.fn(async () =>
      json({ error: { code: "attachment_refused", message: "photo.png files ending in .png are not read" } }, 422)));
    const result = await upload(path.attachment("conv_1"), file());
    expect(result).toEqual({ ok: false, status: 422,
      error: { code: "attachment_refused", message: "photo.png files ending in .png are not read" } });
  });
});

describe("the line under a turn that had a file", () => {
  const base = { bytes: 5321, sha256: "cd".repeat(32), from_sources: true };

  it("says whether the file went whole", () => {
    expect(attachedText({ ...base, name: "notes.md", passages: 2, passages_sent: 2, whole: true }))
      .toBe("file attached: notes.md (5,321 bytes) · sent whole, 2 passages");
    expect(attachedText({ ...base, name: "atlas.pdf", passages: 61, passages_sent: 5, whole: false }))
      .toBe("file attached: atlas.pdf (5,321 bytes) · 5 of its 61 passages sent");
    expect(attachedText({ ...base, name: null, passages: 1, passages_sent: 1, whole: true }))
      .toBe("file attached: (name cleared) (5,321 bytes) · sent whole, 1 passage");
  });
});

describe("attaching in the app", () => {
  const reads: Record<string, Route> = {
    "GET /api/bindings": bindings,
    "GET /api/conversations": conversations,
    "GET /api/maintenance": maintenance,
    "GET /api/memory": memory,
    "GET /api/candidates": candidates,
  };

  it("starts a conversation when none is open, shows the file the server holds, and removes it", async () => {
    const calls = mockFetch({ ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "PUT /api/conversations/*/attachment": { attachment: waiting },
      "DELETE /api/conversations/*/attachment": { removed: true, attachment: null },
      "GET /api/conversations/*": memoryOff,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    expect(await screen.findByRole("button", { name: "Remove notes.md" })).toBeTruthy();
    expect(calls.some((c) => c.method === "POST" && c.url === "/api/conversations")).toBe(true);
    expect(calls.some((c) => c.method === "PUT" && c.url === `/api/conversations/${memoryOff.id}/attachment`)).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Remove notes.md" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Remove notes.md" })).toBeNull());
  });

  it("shows a refusal and no file", async () => {
    mockFetch({ ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "PUT /api/conversations/*/attachment": () =>
        json({ error: { code: "attachment_refused", message: "photo.png files ending in .png are not read" } }, 422),
      "GET /api/conversations/*": memoryOff,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    expect(await screen.findByText(/not attached: photo.png files ending in .png are not read/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Remove / })).toBeNull();
  });

  it("keeps the newer chip if removal of the previous file responds last", async () => {
    const removal = deferred<Response>();
    let puts = 0;
    const calls = mockFetch({ ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "PUT /api/conversations/*/attachment": () => json({ attachment: {
        ...waiting, name: ++puts === 1 ? "first.md" : "second.md",
      } }),
      "DELETE /api/conversations/*/attachment": () => removal.promise,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    const choose = () => fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    choose();
    fireEvent.click(await screen.findByRole("button", { name: "Remove first.md" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
    choose();
    await screen.findByRole("button", { name: "Remove second.md" });
    await act(async () => removal.resolve(json({ removed: true, attachment: null })));
    expect(screen.getByRole("button", { name: "Remove second.md" })).toBeTruthy();
  });
});

describe("a message that waits for a file", () => {
  const reads: Record<string, Route> = {
    "GET /api/bindings": bindings,
    "GET /api/conversations": conversations,
    "GET /api/maintenance": maintenance,
    "GET /api/memory": memory,
    "GET /api/candidates": candidates,
  };
  const refused = () => json({ error: { code: "attachment_refused", message: "scan.pdf has no text to read" } }, 422);
  const throughTurn = (sse: string) => sse.slice(0, sse.indexOf("\n\n", sse.indexOf("event: turn")) + 2);
  const box = () => screen.getByLabelText("Message") as HTMLTextAreaElement;
  const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
  const typeAndEnter = (text: string) => {
    fireEvent.change(box(), { target: { value: text } });
    fireEvent.keyDown(box(), { key: "Enter" });
  };
  const [a, b] = conversations.conversations.slice(0, 2);
  const convA = { ...memoryOff, id: a.id, title: a.title };
  const convB = { ...memoryOff, id: b.id, title: b.title };
  const openRow = (title: string) => [...document.querySelectorAll<HTMLButtonElement>(".conversations li button.open")]
    .find((x) => x.textContent?.startsWith(title))!;
  const openA = async (calls: { url: string }[]) => {
    await waitFor(() => expect(openRow(a.title)).toBeTruthy());
    fireEvent.click(openRow(a.title));
    await waitFor(() => expect(calls.some((c) => c.url === `/api/conversations/${a.id}`)).toBe(true));
    await screen.findByRole("button", { name: "Retry" });
  };

  it("takes no second Enter while the file is read, keeps its text, and leaves Stop on while the answer streams", async () => {
    const reading = deferred<Response>();
    const first = controlledStream();
    const calls = mockFetch({ ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "PUT /api/conversations/*/attachment": () => reading.promise,
      "POST /api/conversations/*/messages": () => first.response,
      "GET /api/conversations/*": memoryOff,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    typeAndEnter("first message");
    expect(box().value).toBe("");
    expect(button("Attach file").disabled).toBe(true);
    expect(button("Retry").disabled).toBe(true);
    typeAndEnter("second message");
    expect(box().value).toBe("second message");
    fireEvent.click(button("Send"));
    expect(box().value).toBe("second message");
    await act(async () => reading.resolve(json({ attachment: waiting })));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    await act(async () => first.push(throughTurn(completed.sse)));
    await act(async () => new Promise((r) => setTimeout(r, 30)));
    const posts = calls.filter((c) => c.method === "POST" && c.url.endsWith("/messages"));
    expect(posts.map((c) => c.body)).toEqual([expect.objectContaining({ text: "first message" })]);
    expect(button("Stop").disabled).toBe(false); // the first answer is still arriving
    expect(box().value).toBe("second message");
    await act(async () => first.close());
  });

  it("goes to the conversation it was typed in, though another is opened while the file is read", async () => {
    const reading = deferred<Response>();
    const calls = mockFetch({ ...reads,
      [`GET /api/conversations/${a.id}`]: convA,
      [`GET /api/conversations/${b.id}`]: convB,
      "PUT /api/conversations/*/attachment": () => reading.promise,
      "POST /api/conversations/*/messages": () => json({ error: { code: "fixture_end", message: "fixture end" } }, 400),
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    await openA(calls);
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    typeAndEnter("message typed in A");
    fireEvent.click(openRow(b.title));
    await waitFor(() => expect(calls.some((c) => c.url === `/api/conversations/${b.id}`)).toBe(true));
    await act(async () => reading.resolve(json({ attachment: waiting })));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    expect(calls.find((c) => c.method === "PUT")!.url).toBe(`/api/conversations/${a.id}/attachment`);
    const post = calls.find((c) => c.url.endsWith("/messages"))!;
    expect(post.url).toBe(`/api/conversations/${a.id}/messages`);
    expect(post.body).toEqual(expect.objectContaining({ text: "message typed in A" }));
  });

  it("is not sent when its file is refused: its text comes back, the page is free, and a notice says so", async () => {
    const reading = deferred<Response>();
    const calls = mockFetch({ ...reads,
      [`GET /api/conversations/${a.id}`]: convA,
      "PUT /api/conversations/*/attachment": () => reading.promise,
      "POST /api/conversations/*/messages": () => json({ error: { code: "fixture_end", message: "fixture end" } }, 400),
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    await openA(calls);
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    typeAndEnter("about the file");
    expect(box().value).toBe("");
    await act(async () => reading.resolve(refused()));
    expect(await screen.findByText(/not attached: scan.pdf has no text to read/)).toBeTruthy();
    expect(await screen.findByText(/message was not sent/)).toBeTruthy();
    await waitFor(() => expect(box().value).toBe("about the file"));
    expect(button("Send").disabled).toBe(false);
    expect(button("Stop").disabled).toBe(true);
    expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(false);
    expect(calls.some((c) => c.method === "DELETE")).toBe(false); // it was open before the file
  });
});

describe("a refused file", () => {
  const reads: Record<string, Route> = {
    "GET /api/bindings": bindings,
    "GET /api/maintenance": maintenance,
    "GET /api/memory": memory,
    "GET /api/candidates": candidates,
  };
  const refused = () => json({ error: { code: "attachment_refused", message: "scan.pdf has no text to read" } }, 422);
  const fresh = { ...memoryOff, id: "conv_00000000000000000000000000f7e5a1", title: null, turns: [], grants: [],
    project: "garden" };
  const freshRow = { id: fresh.id, title: null, updated_at: fresh.updated_at, project: "garden", memory_enabled: false,
    web_mode: "off", turns: 0, answered: 0, archived_at: null };
  const rows = () => [...document.querySelectorAll(".conversations li")].map((li) => li.textContent ?? "");
  const sheet = () => screen.queryByLabelText("New conversation sheet");

  it.each(["success", "refusal"])("keeps the replacement when its predecessor returns a late %s", async (outcome) => {
    const first = deferred<Response>();
    let puts = 0;
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": conversations,
      "POST /api/conversations": () => json(fresh, 201),
      "PUT /api/conversations/*/attachment": () => ++puts === 1 ? first.promise
        : json({ attachment: { ...waiting, name: "second.md" } }),
      [`GET /api/conversations/${fresh.id}`]: fresh,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    const choose = (name: string) => fireEvent.change(screen.getByLabelText("File to attach"), {
      target: { files: [new File(["synthetic"], name)] },
    });
    choose("first.md");
    await waitFor(() => expect(puts).toBe(1));
    choose("second.md");
    await screen.findByRole("button", { name: "Remove second.md" });
    await act(async () => first.resolve(outcome === "refusal" ? refused() : json({ attachment: { ...waiting, name: "first.md" } })));
    expect(screen.getByRole("button", { name: "Remove second.md" })).toBeTruthy();
    expect(calls.filter((c) => c.method === "DELETE")).toEqual([]);
  });

  it("from the empty view takes away the conversation it started, and the options picked for it stay", async () => {
    let gone = false;
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": () =>
        json({ ...conversations, conversations: [...(gone ? [] : [freshRow]), ...conversations.conversations] }),
      "POST /api/conversations": () => json(fresh, 201),
      "PUT /api/conversations/*/attachment": refused,
      [`DELETE /api/conversations/${fresh.id}`]: () => {
        gone = true;
        return json({ deleted: true });
      },
      [`GET /api/conversations/${fresh.id}`]: fresh,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("Project"), { target: { value: "garden" } });
    fireEvent.change(screen.getByLabelText("Web for the new conversation"), { target: { value: "on" } });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    expect(await screen.findByText(/not attached: scan.pdf has no text to read/)).toBeTruthy();
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
    const del = calls.find((c) => c.method === "DELETE")!;
    expect(del.url).toBe(`/api/conversations/${fresh.id}`);
    expect(del.body).toEqual({ failed_upload: (calls.find((c) => c.method === "POST")!.body as { attachment_upload: string }).attachment_upload });
    expect(calls.find((c) => c.method === "POST")!.body).toEqual(expect.objectContaining({ project: "garden", web_mode: "on" }));
    await waitFor(() => expect(sheet()).toBeTruthy());
    await waitFor(() => expect(rows().some((t) => t.startsWith("(untitled)"))).toBe(false));
    expect(rows().length).toBe(conversations.conversations.length);
    expect((screen.getByLabelText("Project") as HTMLInputElement).value).toBe("garden");
    expect((screen.getByLabelText("Web for the new conversation") as HTMLSelectElement).value).toBe("on");
  });

  it("from the empty view with a message waiting: the message comes back to the empty view's box", async () => {
    const reading = deferred<Response>();
    let gone = false;
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": () =>
        json({ ...conversations, conversations: [...(gone ? [] : [freshRow]), ...conversations.conversations] }),
      "POST /api/conversations": () => json(fresh, 201),
      "PUT /api/conversations/*/attachment": () => reading.promise,
      [`DELETE /api/conversations/${fresh.id}`]: () => {
        gone = true;
        return json({ deleted: true });
      },
      [`GET /api/conversations/${fresh.id}`]: fresh,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const box = screen.getByLabelText("Message") as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "about the scan" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(box.value).toBe("");
    await act(async () => reading.resolve(refused()));
    await waitFor(() => expect(sheet()).toBeTruthy());
    await waitFor(() => expect((screen.getByLabelText("Message") as HTMLTextAreaElement).value).toBe("about the scan"));
    expect(await screen.findByText(/message was not sent/)).toBeTruthy();
    expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(false);
    expect(localStorage.getItem("chat-harness.draft.new")).toBe("about the scan");
    expect(localStorage.getItem(`chat-harness.draft.${fresh.id}`)).toBeNull();
  });

  it("from the empty view with text typed and not sent: the text comes back to the empty view's box", async () => {
    const reading = deferred<Response>();
    let gone = false;
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": () =>
        json({ ...conversations, conversations: [...(gone ? [] : [freshRow]), ...conversations.conversations] }),
      "POST /api/conversations": () => json(fresh, 201),
      "PUT /api/conversations/*/attachment": () => reading.promise,
      [`DELETE /api/conversations/${fresh.id}`]: () => {
        gone = true;
        return json({ deleted: true });
      },
      [`GET /api/conversations/${fresh.id}`]: fresh,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    const box = () => screen.getByLabelText("Message") as HTMLTextAreaElement;
    fireEvent.change(box(), { target: { value: "not sent yet" } });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    await waitFor(() => expect(sheet()).toBeNull()); // its conversation is open, the text in its box
    expect(box().value).toBe("not sent yet");
    await act(async () => reading.resolve(refused()));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
    await waitFor(() => expect(sheet()).toBeTruthy());
    await waitFor(() => expect(box().value).toBe("not sent yet"));
    expect(localStorage.getItem("chat-harness.draft.new")).toBe("not sent yet");
    expect(localStorage.getItem(`chat-harness.draft.${fresh.id}`) ?? "").toBe("");
  });

  it("from the empty view with a message waiting and text typed since: both come back, the message first", async () => {
    const reading = deferred<Response>();
    let gone = false;
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": () =>
        json({ ...conversations, conversations: [...(gone ? [] : [freshRow]), ...conversations.conversations] }),
      "POST /api/conversations": () => json(fresh, 201),
      "PUT /api/conversations/*/attachment": () => reading.promise,
      [`DELETE /api/conversations/${fresh.id}`]: () => {
        gone = true;
        return json({ deleted: true });
      },
      [`GET /api/conversations/${fresh.id}`]: fresh,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    const box = () => screen.getByLabelText("Message") as HTMLTextAreaElement;
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    fireEvent.change(box(), { target: { value: "about the scan" } });
    fireEvent.keyDown(box(), { key: "Enter" });
    expect(box().value).toBe("");
    fireEvent.change(box(), { target: { value: "typed since" } });
    await act(async () => reading.resolve(refused()));
    await waitFor(() => expect(sheet()).toBeTruthy());
    await waitFor(() => expect(box().value).toBe("about the scan\ntyped since"));
    await act(async () => new Promise((r) => setTimeout(r, 30)));
    expect(box().value).toBe("about the scan\ntyped since");
    expect(screen.getAllByText(/your message was not sent: .* was not attached/).length).toBe(1);
    expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(false);
  });

  it("in a conversation that was already open deletes nothing", async () => {
    const [a] = conversations.conversations;
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": conversations,
      [`GET /api/conversations/${a.id}`]: { ...fresh, id: a.id, title: a.title },
      "PUT /api/conversations/*/attachment": refused,
      "DELETE /api/conversations/*": () => json({ deleted: true }),
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    const row = () => [...document.querySelectorAll<HTMLButtonElement>(".conversations li button.open")]
      .find((x) => x.textContent?.startsWith(a.title))!;
    await waitFor(() => expect(row()).toBeTruthy());
    fireEvent.click(row());
    await waitFor(() => expect(sheet()).toBeNull());
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    expect(await screen.findByText(/not attached: scan.pdf has no text to read/)).toBeTruthy();
    await act(async () => new Promise((r) => setTimeout(r, 30)));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    expect(sheet()).toBeNull();
  });

  it("leaves the conversation as it was when the delete is refused, with no further notice", async () => {
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": () => json({ ...conversations, conversations: [freshRow, ...conversations.conversations] }),
      "POST /api/conversations": () => json(fresh, 201),
      "PUT /api/conversations/*/attachment": refused,
      [`DELETE /api/conversations/${fresh.id}`]: () => json({ error: { code: "store_error", message: "store is busy" } }, 500),
      [`GET /api/conversations/${fresh.id}`]: fresh,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    expect(await screen.findByText(/not attached: scan.pdf has no text to read/)).toBeTruthy();
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
    await act(async () => new Promise((r) => setTimeout(r, 30)));
    expect(sheet()).toBeNull(); // the conversation is still open
    expect(rows().some((t) => t.startsWith("(untitled)"))).toBe(true);
    expect(screen.getByText("Notices (1)")).toBeTruthy();
    expect(screen.queryByText(/store is busy/)).toBeNull();
  });
});

describe("a message stopped while it waits", () => {
  const reads: Record<string, Route> = {
    "GET /api/bindings": bindings,
    "GET /api/maintenance": maintenance,
    "GET /api/memory": memory,
    "GET /api/candidates": candidates,
  };
  const stoppedNotice = "your message was not sent: you stopped it while it waited; its text is back in the box";
  const refused = () => json({ error: { code: "attachment_refused", message: "scan.pdf has no text to read" } }, 422);
  const fixtureEnd = () => json({ error: { code: "fixture_end", message: "fixture end" } }, 400);
  const box = () => screen.getByLabelText("Message") as HTMLTextAreaElement;
  const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
  const typeAndEnter = (text: string) => {
    fireEvent.change(box(), { target: { value: text } });
    fireEvent.keyDown(box(), { key: "Enter" });
  };
  const posts = (calls: Call[]) => calls.filter((c) => c.method === "POST" && c.url.endsWith("/messages"));
  const settle = () => act(async () => new Promise((r) => setTimeout(r, 30)));
  const [a] = conversations.conversations;
  const convA = { ...memoryOff, id: a.id, title: a.title };
  const openA = async (calls: { url: string }[]) => {
    const row = () => [...document.querySelectorAll<HTMLButtonElement>(".conversations li button.open")]
      .find((x) => x.textContent?.startsWith(a.title))!;
    await waitFor(() => expect(row()).toBeTruthy());
    fireEvent.click(row());
    await waitFor(() => expect(calls.some((c) => c.url === `/api/conversations/${a.id}`)).toBe(true));
    await screen.findByRole("button", { name: "Retry" });
  };

  it("is not sent, then or when its file arrives; its text is back at once, the page is free, and the file stays", async () => {
    const reading = deferred<Response>();
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": conversations,
      [`GET /api/conversations/${a.id}`]: convA,
      "PUT /api/conversations/*/attachment": () => reading.promise,
      "POST /api/conversations/*/messages": fixtureEnd,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    await openA(calls);
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    typeAndEnter("about the file");
    expect(box().value).toBe("");
    expect(button("Stop").disabled).toBe(false);
    fireEvent.click(button("Stop"));
    await waitFor(() => expect(box().value).toBe("about the file"));
    expect(button("Send").disabled).toBe(false);
    expect(screen.getAllByText(stoppedNotice).length).toBe(1);
    expect(screen.getByText(/reading the file/)).toBeTruthy(); // the file is still being read
    await act(async () => reading.resolve(json({ attachment: waiting })));
    expect(await screen.findByRole("button", { name: "Remove notes.md" })).toBeTruthy();
    await settle();
    expect(posts(calls)).toEqual([]);
    expect(calls.some((c) => c.url.includes("/cancel"))).toBe(false);
    expect(screen.getAllByText(/message was not sent/).length).toBe(1);
  });

  it("sent again before its file arrives waits for it again, and goes with it", async () => {
    const reading = deferred<Response>();
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": conversations,
      [`GET /api/conversations/${a.id}`]: convA,
      "PUT /api/conversations/*/attachment": () => reading.promise,
      "POST /api/conversations/*/messages": fixtureEnd,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    await openA(calls);
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    typeAndEnter("about the file");
    fireEvent.click(button("Stop"));
    await waitFor(() => expect(box().value).toBe("about the file"));
    fireEvent.keyDown(box(), { key: "Enter" });
    expect(box().value).toBe("");
    await settle();
    expect(posts(calls)).toEqual([]);
    await act(async () => reading.resolve(json({ attachment: waiting })));
    await waitFor(() => expect(posts(calls).length).toBe(1));
    expect(posts(calls)[0].url).toBe(`/api/conversations/${a.id}/messages`);
    expect(posts(calls)[0].body).toEqual(expect.objectContaining({ text: "about the file" }));
  });

  it("before its conversation is known goes back to the box on screen, and is not sent once it starts", async () => {
    const starting = deferred<Response>();
    const reading = deferred<Response>();
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": conversations,
      "POST /api/conversations": () => starting.promise,
      "PUT /api/conversations/*/attachment": () => reading.promise,
      "GET /api/conversations/*": memoryOff,
      "POST /api/conversations/*/messages": fixtureEnd,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/conversations")).toBe(true));
    typeAndEnter("before it starts");
    expect(box().value).toBe("");
    fireEvent.click(button("Stop"));
    await waitFor(() => expect(box().value).toBe("before it starts"));
    expect(button("Send").disabled).toBe(false);
    expect(screen.getAllByText(stoppedNotice).length).toBe(1);
    await act(async () => starting.resolve(json(memoryOff, 201)));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    await act(async () => reading.resolve(json({ attachment: waiting })));
    expect(await screen.findByRole("button", { name: "Remove notes.md" })).toBeTruthy();
    await settle();
    expect(posts(calls)).toEqual([]);
  });

  it("does nothing while nothing waits and no attempt exists yet, and cancels the attempt once one runs", async () => {
    const reading = deferred<Response>();
    const answering = deferred<Response>();
    const stream = controlledStream();
    const [turnBlock] = completed.sse.split("\n\n").filter((b) => b.startsWith("event: turn"));
    const attemptId = JSON.parse(turnBlock.split("data: ")[1]).attempt_id as string;
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": conversations,
      [`GET /api/conversations/${a.id}`]: convA,
      "PUT /api/conversations/*/attachment": () => reading.promise,
      "POST /api/conversations/*/messages": () => answering.promise,
      "POST /api/attempts/*/cancel": { cancelled: attemptId },
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    await openA(calls);
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    typeAndEnter("about the file");
    await act(async () => reading.resolve(json({ attachment: waiting })));
    await waitFor(() => expect(posts(calls).length).toBe(1));
    fireEvent.click(button("Stop")); // the message is posted; its attempt is not known yet
    await settle();
    expect(calls.some((c) => c.url.includes("/cancel"))).toBe(false);
    expect(screen.queryByText(/message was not sent/)).toBeNull();
    expect(box().value).toBe("");
    await act(async () => answering.resolve(stream.response));
    await act(async () => stream.push(turnBlock + "\n\n"));
    fireEvent.click(button("Stop"));
    expect(calls.at(-1)).toMatchObject({ method: "POST", url: `/api/attempts/${attemptId}/cancel` });
    expect(screen.queryByText(/message was not sent/)).toBeNull();
    await act(async () => stream.close());
  });

  it("whose file is then refused: only the refusal's notice, and its text is given back once", async () => {
    const reading = deferred<Response>();
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": conversations,
      [`GET /api/conversations/${a.id}`]: convA,
      "PUT /api/conversations/*/attachment": () => reading.promise,
      "POST /api/conversations/*/messages": fixtureEnd,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    await openA(calls);
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    typeAndEnter("about the file");
    fireEvent.click(button("Stop"));
    await waitFor(() => expect(box().value).toBe("about the file"));
    await act(async () => reading.resolve(refused()));
    expect(await screen.findByText(/not attached: scan.pdf has no text to read/)).toBeTruthy();
    await settle();
    expect(screen.queryByText(/was not attached; its text is back/)).toBeNull();
    expect(screen.getAllByText(/message was not sent/).length).toBe(1);
    expect(box().value).toBe("about the file");
    expect(posts(calls)).toEqual([]);
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
  });

  it("from the empty view whose file is then refused: the conversation goes as it did, with only the refusal's notice", async () => {
    const reading = deferred<Response>();
    const fresh = { ...memoryOff, id: "conv_00000000000000000000000000f7e5a1", title: null, turns: [], grants: [] };
    const calls = mockFetch({ ...reads,
      "GET /api/conversations": conversations,
      "POST /api/conversations": () => json(fresh, 201),
      "PUT /api/conversations/*/attachment": () => reading.promise,
      [`DELETE /api/conversations/${fresh.id}`]: () => json({ deleted: true }),
      [`GET /api/conversations/${fresh.id}`]: fresh,
      "POST /api/conversations/*/messages": fixtureEnd,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    typeAndEnter("about the scan");
    fireEvent.click(button("Stop"));
    await waitFor(() => expect(box().value).toBe("about the scan"));
    await act(async () => reading.resolve(refused()));
    expect(await screen.findByText(/not attached: scan.pdf has no text to read/)).toBeTruthy();
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url === `/api/conversations/${fresh.id}`)).toBe(true));
    await settle();
    expect(screen.queryByText(/was not attached; its text is back/)).toBeNull();
    expect(screen.getAllByText(/message was not sent/).length).toBe(1);
    expect(posts(calls)).toEqual([]);
    await waitFor(() => expect(box().value).toBe("about the scan")); // moved with the view, once
  });
});

describe("a file being read is its conversation's", () => {
  const reads: Record<string, Route> = {
    "GET /api/bindings": bindings,
    "GET /api/conversations": conversations,
    "GET /api/maintenance": maintenance,
    "GET /api/memory": memory,
    "GET /api/candidates": candidates,
  };
  const refused = () => json({ error: { code: "attachment_refused", message: "scan.pdf has no text to read" } }, 422);
  const fixtureEnd = () => json({ error: { code: "fixture_end", message: "fixture end" } }, 400);
  const box = () => screen.getByLabelText("Message") as HTMLTextAreaElement;
  const typeAndEnter = (text: string) => {
    fireEvent.change(box(), { target: { value: text } });
    fireEvent.keyDown(box(), { key: "Enter" });
  };
  const line = () => document.querySelector(".attached.pending .attached-name")?.textContent ?? null;
  const posts = (calls: Call[]) => calls.filter((c) => c.method === "POST" && c.url.endsWith("/messages"));
  const settle = () => act(async () => new Promise((r) => setTimeout(r, 30)));
  const named = (name: string) => new File(["# notes\n"], name, { type: "text/markdown" });
  const [a, b] = conversations.conversations.slice(0, 2);
  const convA = { ...memoryOff, id: a.id, title: a.title };
  const convB = { ...memoryOff, id: b.id, title: b.title };
  const row = (title: string) => [...document.querySelectorAll<HTMLButtonElement>(".conversations li button.open")]
    .find((x) => x.textContent?.startsWith(title))!;
  const openConv = async (calls: { url: string }[], title: string, id: string) => {
    await waitFor(() => expect(row(title)).toBeTruthy());
    const before = calls.filter((c) => c.url === `/api/conversations/${id}`).length;
    fireEvent.click(row(title));
    await waitFor(() => expect(calls.filter((c) => c.url === `/api/conversations/${id}`).length).toBe(before + 1));
    await waitFor(() => expect(document.querySelector(".composer")).toBeTruthy());
    await settle();
  };

  it("shows its line only in its own conversation; another shows its own file, and a message there goes at once", async () => {
    const reading = deferred<Response>();
    const heldInB: PendingAttachment = { ...waiting, name: "plan.txt" };
    const calls = mockFetch({ ...reads,
      [`GET /api/conversations/${a.id}`]: convA,
      [`GET /api/conversations/${b.id}`]: { ...convB, attachment: heldInB },
      [`PUT /api/conversations/${a.id}/attachment`]: () => reading.promise,
      "POST /api/conversations/*/messages": fixtureEnd,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    await openConv(calls, a.title, a.id);
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [named("for-a.md")] } });
    await waitFor(() => expect(line()).toBe("for-a.md"));
    await openConv(calls, b.title, b.id);
    expect(line()).toBeNull();
    expect(screen.getByRole("button", { name: "Remove plan.txt" })).toBeTruthy();
    typeAndEnter("message typed in B");
    await waitFor(() => expect(posts(calls).length).toBe(1));
    expect(posts(calls)[0].url).toBe(`/api/conversations/${b.id}/messages`);
    await settle();
    await openConv(calls, a.title, a.id);
    expect(line()).toBe("for-a.md");
    await act(async () => reading.resolve(refused()));
    expect(await screen.findByText(/not attached: scan.pdf has no text to read/)).toBeTruthy();
    await settle();
    expect(screen.queryByText(/message was not sent/)).toBeNull();
    expect(posts(calls).length).toBe(1);
  });

  it("two files for two conversations: each shows its own name, and a message waits only for its own", async () => {
    const readingA = deferred<Response>();
    const readingB = deferred<Response>();
    const calls = mockFetch({ ...reads,
      [`GET /api/conversations/${a.id}`]: convA,
      [`GET /api/conversations/${b.id}`]: convB,
      [`PUT /api/conversations/${a.id}/attachment`]: () => readingA.promise,
      [`PUT /api/conversations/${b.id}/attachment`]: () => readingB.promise,
      "POST /api/conversations/*/messages": fixtureEnd,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    await openConv(calls, a.title, a.id);
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [named("for-a.md")] } });
    await waitFor(() => expect(line()).toBe("for-a.md"));
    await openConv(calls, b.title, b.id);
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [named("for-b.md")] } });
    await waitFor(() => expect(line()).toBe("for-b.md"));
    await openConv(calls, a.title, a.id);
    expect(line()).toBe("for-a.md");
    typeAndEnter("message typed in A");
    await act(async () => readingB.resolve(json({ attachment: { ...waiting, name: "for-b.md" } })));
    await settle();
    expect(line()).toBe("for-a.md");
    expect(posts(calls)).toEqual([]);
    await act(async () => readingA.resolve(json({ attachment: { ...waiting, name: "for-a.md" } })));
    await waitFor(() => expect(posts(calls).length).toBe(1));
    expect(posts(calls)[0].url).toBe(`/api/conversations/${a.id}/messages`);
    expect(line()).toBeNull();
  });

  it("a message stopped from another conversation goes back to its own conversation's box", async () => {
    const reading = deferred<Response>();
    const calls = mockFetch({ ...reads,
      [`GET /api/conversations/${a.id}`]: convA,
      [`GET /api/conversations/${b.id}`]: convB,
      [`PUT /api/conversations/${a.id}/attachment`]: () => reading.promise,
      "POST /api/conversations/*/messages": fixtureEnd,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    await openConv(calls, a.title, a.id);
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [named("for-a.md")] } });
    await waitFor(() => expect(line()).toBe("for-a.md"));
    typeAndEnter("message typed in A");
    expect(box().value).toBe("");
    await openConv(calls, b.title, b.id);
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(await screen.findByText(/you stopped it while it waited/)).toBeTruthy();
    await settle();
    expect(box().value).toBe("");
    expect(screen.getAllByText(/message was not sent/).length).toBe(1);
    expect(posts(calls)).toEqual([]);
    await openConv(calls, a.title, a.id);
    await waitFor(() => expect(box().value).toBe("message typed in A"));
    await act(async () => reading.resolve(json({ attachment: { ...waiting, name: "for-a.md" } })));
    await settle();
    expect(posts(calls)).toEqual([]);
  });

  it("a message sent before the attach knows its conversation still waits for the file", async () => {
    const starting = deferred<Response>();
    const reading = deferred<Response>();
    const calls = mockFetch({ ...reads,
      "POST /api/conversations": () => starting.promise,
      "PUT /api/conversations/*/attachment": () => reading.promise,
      "GET /api/conversations/*": memoryOff,
      "POST /api/conversations/*/messages": fixtureEnd,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [named("early.md")] } });
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/conversations")).toBe(true));
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
    typeAndEnter("sent while it starts");
    await act(async () => starting.resolve(json(memoryOff, 201)));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    await settle();
    expect(posts(calls)).toEqual([]);
    await act(async () => reading.resolve(json({ attachment: { ...waiting, name: "early.md" } })));
    await waitFor(() => expect(posts(calls).length).toBe(1));
    await settle();
    expect(posts(calls).map((c) => c.url)).toEqual([`/api/conversations/${memoryOff.id}/messages`]);
  });

  it("a second file for the same conversation that arrives first: the message goes then, and the line is gone", async () => {
    const first = deferred<Response>();
    const second = deferred<Response>();
    let puts = 0;
    const calls = mockFetch({ ...reads,
      [`GET /api/conversations/${a.id}`]: convA,
      [`PUT /api/conversations/${a.id}/attachment`]: () => (++puts === 1 ? first.promise : second.promise),
      "POST /api/conversations/*/messages": fixtureEnd,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    await openConv(calls, a.title, a.id);
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [named("first.md")] } });
    await waitFor(() => expect(line()).toBe("first.md"));
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [named("second.md")] } });
    await waitFor(() => expect(line()).toBe("second.md"));
    typeAndEnter("about the second");
    await act(async () => second.resolve(json({ attachment: { ...waiting, name: "second.md" } })));
    await waitFor(() => expect(posts(calls).length).toBe(1));
    await settle();
    expect(posts(calls).length).toBe(1);
    expect(line()).toBeNull(); // the first is still being read, but is no longer the one shown
    await act(async () => first.resolve(json({ attachment: { ...waiting, name: "first.md" } })));
    await settle();
    expect(posts(calls).length).toBe(1);
  });

  it("a second file for the same conversation while the first is read: the latest is shown and waited for", async () => {
    const first = deferred<Response>();
    const second = deferred<Response>();
    let puts = 0;
    const calls = mockFetch({ ...reads,
      [`GET /api/conversations/${a.id}`]: convA,
      [`PUT /api/conversations/${a.id}/attachment`]: () => (++puts === 1 ? first.promise : second.promise),
      "POST /api/conversations/*/messages": fixtureEnd,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    await openConv(calls, a.title, a.id);
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [named("first.md")] } });
    await waitFor(() => expect(line()).toBe("first.md"));
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [named("second.md")] } });
    await waitFor(() => expect(line()).toBe("second.md"));
    typeAndEnter("about the second");
    await act(async () => first.resolve(json({ attachment: { ...waiting, name: "first.md" } })));
    await settle();
    expect(line()).toBe("second.md");
    expect(posts(calls)).toEqual([]);
    await act(async () => second.resolve(json({ attachment: { ...waiting, name: "second.md" } })));
    await waitFor(() => expect(posts(calls).length).toBe(1));
    expect(line()).toBeNull();
  });
});
