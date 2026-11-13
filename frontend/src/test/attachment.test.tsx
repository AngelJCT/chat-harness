// T27: a file attached to the next message. The page shows what the server holds, never what was last clicked.

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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
import type { PendingAttachment } from "../types";
import { json, mockFetch, type Route } from "./mock";

afterEach(() => vi.unstubAllGlobals());

const waiting: PendingAttachment = { name: "notes.md", bytes: 153, sha256: "ab".repeat(32), passages: 2, waits_s: 600 };
const noop = () => {};
const file = () => new File(["# Harbor notes\n\nThe ferry has 42 berths.\n"], "résumé notes.md", { type: "text/markdown" });

describe("the composer", () => {
  it("offers a file picker for the kinds the harness reads and hands the chosen file on", () => {
    const onAttach = vi.fn();
    render(<Composer busy={false} onSend={noop} onStop={noop} onRetry={noop} onReset={noop} onAttach={onAttach} onDetach={noop} />);
    const picker = screen.getByLabelText("File to attach") as HTMLInputElement;
    expect(picker.accept).toBe(".md,.txt,.html,.htm,.pdf");
    const chosen = file();
    fireEvent.change(picker, { target: { files: [chosen] } });
    expect(onAttach).toHaveBeenCalledWith(chosen);
    expect(screen.queryByRole("status")).toBeNull(); // nothing shown until the server holds it
  });

  it("shows the waiting file, where its text may go, and removes it", () => {
    const onDetach = vi.fn();
    render(<Composer busy={false} onSend={noop} onStop={noop} onRetry={noop} onReset={noop} attachment={waiting}
      onAttach={noop} onDetach={onDetach} />);
    expect(screen.getByRole("status").textContent).toContain("notes.md");
    expect(screen.getByRole("status").textContent).toContain("2 passages · goes with your next message, to a local model only");
    fireEvent.click(screen.getByRole("button", { name: "Remove notes.md" }));
    expect(onDetach).toHaveBeenCalled();
  });

  it("does not offer a file while an answer is in progress", () => {
    render(<Composer busy onSend={noop} onStop={noop} onRetry={noop} onReset={noop} onAttach={noop} onDetach={noop} />);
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
});
