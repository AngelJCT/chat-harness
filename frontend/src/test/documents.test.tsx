import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { DocumentPanel, NewDocument } from "../components/DocumentPanel";
import type { DocumentJob } from "../types";
import { captureSaves, deferred, json, mockFetch } from "./mock";
import { textOf, unzip } from "./zip";

const job: DocumentJob = {
  id: "synthetic-doc", task: "Planning marker", state: "outline", revision: 3,
  used: 1, ceiling: 6, draft: "Bad outline", position: 0, sections: [], pending: "Bad outline",
  running: false, actions: ["retry"], last_outcome: "length", problem: null, blocked: null, markdown: "",
};

it.each(["cancel", "close"])("does not open or begin a document after %s while creation is pending", async choice => {
  const pending = deferred<Response>();
  const onOpen = vi.fn();
  const onClose = vi.fn();
  const calls = mockFetch({ "POST /api/documents": () => pending.promise });
  const { unmount } = render(<NewDocument binding="local" onOpen={onOpen} onClose={onClose} />);
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Synthetic handbook" } });
  fireEvent.click(screen.getByRole("button", { name: "Create outline" }));
  await waitFor(() => expect(calls).toHaveLength(1));
  if (choice === "cancel") fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  else unmount();
  await act(async () => pending.resolve(json(job, 201)));
  expect(onOpen).not.toHaveBeenCalled();
  expect(onClose).toHaveBeenCalledTimes(choice === "cancel" ? 1 : 0);
  expect(calls.map(call => call.url)).toEqual(["/api/documents"]);
});

it("reopening an outline and saving edits sends only the revision-checked edit", async () => {
  const draft = "First | Receive\nSecond | Hand off";
  const calls = mockFetch({ "PUT /api/documents/*/outline": () => json({ ...job, revision: 4, draft }) });
  render(<DocumentPanel initial={job} begin={false} onStarted={() => {}} />);
  fireEvent.change(screen.getByRole("textbox"), {target:{value:draft}});
  fireEvent.click(screen.getByRole("button", { name: "Save outline" }));
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(calls[0].body).toEqual({revision:3, draft, approve:false});
  expect(screen.queryByRole("button",{name:"Save"})).toBeNull();
});

it("prints and saves only the assembled document bodies", async () => {
  const print = vi.fn();
  vi.stubGlobal("print", print);
  const saves = captureSaves();
  const markdown = "## Intake\n\nFirst body.\n\n## Record\n\nSecond body.\n\n## Handover\n\nThird body.";
  render(<div className="app"><DocumentPanel initial={{...job, state:"complete", actions:[], markdown}}
    begin={false} onStarted={() => {}} /></div>);
  fireEvent.click(screen.getByRole("button",{name:"Save"}));
  fireEvent.click(screen.getByRole("menuitem",{name:"Word (.docx)"}));
  await waitFor(() => expect(saves.length).toBe(1));
  const xml = textOf(unzip(new Uint8Array(await saves[0].blob.arrayBuffer())), "word/document.xml");
  for (const body of ["First body.","Second body.","Third body."]) expect(xml).toContain(body);
  expect(xml).not.toContain(job.task);
  fireEvent.click(screen.getByRole("button",{name:"Save"}));
  fireEvent.click(screen.getByRole("menuitem",{name:"PDF (print)"}));
  await waitFor(() => expect(print).toHaveBeenCalledOnce());
  const target = document.querySelector(".print-target")!;
  expect(target.textContent).toContain("Third body.");
  expect(target.textContent).not.toContain(job.task);
});

it.each(["stop", "close"])("does not dispatch when the reader chooses %s during outline approval", async choice => {
  const pending = deferred<Response>();
  const calls = mockFetch({ "PUT /api/documents/*/outline": () => pending.promise });
  const { unmount } = render(<DocumentPanel initial={job} begin={false} onStarted={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: "Approve and write" }));
  if (choice === "stop") fireEvent.click(screen.getByRole("button", { name: "Stop writing" }));
  else unmount();
  await act(async () => pending.resolve(json({...job, state: "writing", revision: 4, actions: ["resume"]})));
  expect(calls.map(call => call.method)).toEqual(["PUT"]);
});

it("keeps polling after a transient error, preserves outline draft at same revision, and surfaces stream errors", async () => {
  vi.useFakeTimers();
  try {
    let gets = 0;
    const running = { ...job, running: true, state: "writing" as const, actions: [] as DocumentJob["actions"] };
    mockFetch({
      "GET /api/documents/*": () => {
        gets += 1;
        if (gets === 1) return json({ error: { code: "busy", message: "temporary blip" } }, 503);
        return json({ ...running, running: false, state: "complete" as const, markdown: "## Done\n\nBody." });
      },
    });
    render(<DocumentPanel initial={running} begin={false} onStarted={() => {}} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(1100); });
    expect(screen.getByRole("alert").textContent).toBe("temporary blip");
    await act(async () => { await vi.advanceTimersByTimeAsync(1100); });
    expect(gets).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole("heading", { name: "Completed document" })).toBeTruthy();
  } finally {
    vi.useRealTimers();
  }

  mockFetch({ "GET /api/documents/*": () => json(job) });
  render(<DocumentPanel initial={job} begin={false} onStarted={() => {}} />);
  const outline = screen.getByLabelText<HTMLTextAreaElement>(/Outline/);
  fireEvent.change(outline, { target: { value: "Edited unsaved outline" } });
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await waitFor(() => expect(outline.value).toBe("Edited unsaved outline"));

  const encoder = new TextEncoder();
  const sseBody = new ReadableStream<Uint8Array>({
    start(c) {
      c.enqueue(encoder.encode('event: error\ndata: {"message":"section failed"}\n\n'));
      c.close();
    },
  });
  mockFetch({
    "POST /api/documents/*/step": () => new Response(sseBody, { headers: { "content-type": "text/event-stream" } }),
    "GET /api/documents/*": () => json(job),
  });
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "section failed");
});
