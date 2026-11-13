// Reading and waiting (2026-11-12): the thread follows an answer as it arrives, a citation shows its passage
// beside the text, answers and code blocks copy, and a file can be dropped or pasted on the message box.

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Answer } from "../components/Answer";
import { Composer } from "../components/Chrome";
import { Log, type Live } from "../components/Log";
import conversation from "../fixtures/conversation.json";
import sources from "../fixtures/sources.json";
import type { Conversation, TurnEvent } from "../types";
import { mockFetch } from "./mock";

afterEach(() => vi.unstubAllGlobals());

const garden = conversation as unknown as Conversation;
const noop = () => {};
const turn = { turn_id: "turn_live", answered_by: null, attempt: 1, max_attempts: 2, binding: "local", web: null } as unknown as TurnEvent;
const live = (text: string, sentAt = 1): Live =>
  ({ conversationId: garden.id, userText: "q", turn, text, usage: null, end: null, errors: [], sentAt });

/** jsdom lays nothing out: give the thread a height, a content height and a scroll position of its own. */
function sized(log: HTMLElement, content: () => number) {
  let top = 0;
  Object.defineProperty(log, "scrollHeight", { configurable: true, get: content });
  Object.defineProperty(log, "clientHeight", { configurable: true, get: () => 400 });
  Object.defineProperty(log, "scrollTop", { configurable: true, get: () => top, set: (v: number) => { top = v; } });
}

describe("following an answer", () => {
  it("stays at the end while text arrives, stops when the reader scrolls away, and returns on request", () => {
    let height = 1000;
    const { rerender } = render(<Log conversation={garden} live={live("One")} ended={new Map()} streaming />);
    const log = screen.getByLabelText("Thread");
    sized(log, () => height);

    height = 1200;
    rerender(<Log conversation={garden} live={live("One two")} ended={new Map()} streaming />);
    expect(log.scrollTop).toBe(1200); // followed
    expect(screen.queryByRole("button", { name: /Latest/ })).toBeNull();

    log.scrollTop = 300; // the reader scrolls up to read
    fireEvent.scroll(log);
    const back = screen.getByRole("button", { name: "↓ Latest · the answer is still arriving" });
    height = 1500;
    rerender(<Log conversation={garden} live={live("One two three")} ended={new Map()} streaming />);
    expect(log.scrollTop).toBe(300); // left where the reader put it

    fireEvent.click(back);
    expect(log.scrollTop).toBe(1500);
    expect(screen.queryByRole("button", { name: /Latest/ })).toBeNull();
    height = 1700;
    rerender(<Log conversation={garden} live={live("One two three four")} ended={new Map()} streaming />);
    expect(log.scrollTop).toBe(1700); // following again
  });

  it("starts from the end again when a new message is sent", () => {
    let height = 1000;
    const { rerender } = render(<Log conversation={garden} live={live("One")} ended={new Map()} streaming />);
    const log = screen.getByLabelText("Thread");
    sized(log, () => height);
    log.scrollTop = 0;
    fireEvent.scroll(log);
    expect(screen.getByRole("button", { name: /Latest/ })).toBeTruthy();
    height = 1300;
    rerender(<Log conversation={garden} live={live("", 2)} ended={new Map()} streaming />);
    expect(log.scrollTop).toBe(1300);
    expect(screen.queryByRole("button", { name: /Latest/ })).toBeNull();
  });
});

describe("a citation's preview", () => {
  it("shows the cited passage beside the text, read once, and goes when the pointer leaves", async () => {
    const calls = mockFetch({ "GET /api/turns/*/sources": sources });
    const onCite = vi.fn();
    const { container } = render(<Log conversation={garden} live={null} ended={new Map()} onCite={onCite} />);
    const cite = container.querySelector<HTMLAnchorElement>("a.cite")!;
    const alias = cite.getAttribute("href")!.split("-").pop()!;
    const passage = sources.sources.flatMap((s) => s.passages).find((p) => p.alias === alias)!;

    fireEvent.mouseOver(cite);
    const card = screen.getByRole("tooltip");
    expect(card.textContent).toContain(alias);
    expect(card.textContent).toContain("reading the passage…");
    await waitFor(() => expect(card.textContent).toContain(passage.text));
    fireEvent.mouseOut(cite);
    expect(screen.queryByRole("tooltip")).toBeNull();

    fireEvent.focus(cite); // the keyboard gets it too
    await waitFor(() => expect(screen.getByRole("tooltip").textContent).toContain(passage.text));
    fireEvent.blur(cite);
    expect(screen.queryByRole("tooltip")).toBeNull();
    expect(calls.filter((c) => c.url.endsWith("/sources"))).toHaveLength(1); // a turn's passages never change

    fireEvent.click(cite); // clicking still does what it did
    expect(onCite).toHaveBeenCalledWith({ seq: garden.turns[0].seq, alias });
  });
});

describe("copying", () => {
  const clipboard = (writeText: (text: string) => Promise<void>) =>
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });

  it("copies an answer as it was written and says so", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    clipboard(writeText);
    render(<Log conversation={garden} live={null} ended={new Map()} />);
    const button = screen.getAllByRole("button", { name: "Copy answer" })[0];
    await act(async () => fireEvent.click(button));
    expect(writeText).toHaveBeenCalledWith(garden.turns[0].answer_text);
    expect(button.textContent).toBe("Copied");
  });

  it("copies a code block's own lines, without its fence", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    clipboard(writeText);
    const { container } = render(<Answer text={"Run this:\n\n```sh\nuv run pytest -q\necho done\n```\n\nThen read the output."} />);
    expect(container.querySelector("pre.md-code")!.textContent).toBe("uv run pytest -q\necho done");
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Copy" })));
    expect(writeText).toHaveBeenCalledWith("uv run pytest -q\necho done");
  });

  it("says when the browser refuses", async () => {
    clipboard(vi.fn().mockRejectedValue(new Error("denied")));
    render(<Answer text={"```\nx = 1\n```"} />);
    const button = screen.getByRole("button", { name: "Copy" });
    await act(async () => fireEvent.click(button));
    expect(button.textContent).toBe("Copy failed");
  });
});

describe("a file dropped or pasted on the message box", () => {
  const file = (name: string) => new File(["synthetic"], name, { type: "text/plain" });
  const composer = (onAttach: (f: File, others?: number) => void, busy = false) =>
    render(<Composer busy={busy} onSend={noop} onStop={noop} onRetry={noop} onReset={noop} onAttach={onAttach} onDetach={noop} />);

  it("attaches the first dropped file and says how many were left out", () => {
    const onAttach = vi.fn();
    const { container } = composer(onAttach);
    const box = container.querySelector(".composer-box")!;
    const [a, b] = [file("a.txt"), file("b.txt")];
    fireEvent.dragOver(box, { dataTransfer: { types: ["Files"], files: [] } });
    expect(box.classList.contains("dropping")).toBe(true);
    fireEvent.drop(box, { dataTransfer: { types: ["Files"], files: [a, b] } });
    expect(box.classList.contains("dropping")).toBe(false);
    expect(onAttach).toHaveBeenCalledWith(a, 1);
  });

  it("leaves dragged text alone", () => {
    const onAttach = vi.fn();
    const { container } = composer(onAttach);
    const box = container.querySelector(".composer-box")!;
    fireEvent.dragOver(box, { dataTransfer: { types: ["text/plain"], files: [] } });
    expect(box.classList.contains("dropping")).toBe(false);
    fireEvent.drop(box, { dataTransfer: { types: ["text/plain"], files: [] } });
    expect(onAttach).not.toHaveBeenCalled();
  });

  it("attaches a pasted file, but a paste that has text is text", () => {
    const onAttach = vi.fn();
    composer(onAttach);
    const message = screen.getByLabelText("Message");
    const pasted = file("notes.txt");
    fireEvent.paste(message, { clipboardData: { files: [pasted], getData: () => "" } });
    expect(onAttach).toHaveBeenCalledWith(pasted, 0);
    fireEvent.paste(message, { clipboardData: { files: [file("picture-of-text.png")], getData: () => "copied text" } });
    expect(onAttach).toHaveBeenCalledTimes(1);
  });

  it("takes no file while an answer is in progress", () => {
    const onAttach = vi.fn();
    const { container } = composer(onAttach, true);
    fireEvent.drop(container.querySelector(".composer-box")!, { dataTransfer: { types: ["Files"], files: [file("a.txt")] } });
    expect(onAttach).not.toHaveBeenCalled();
  });
});
