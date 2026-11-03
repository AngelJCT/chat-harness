// A memory notification appears only after the server confirmed the write; a refusal is shown as one.

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MaintenancePanel, maintenanceLines } from "../components/MaintenancePanel";
import { MemoryPanel } from "../components/MemoryPanel";
import { SuggestionsPanel } from "../components/SuggestionsPanel";
import accept from "../fixtures/accept.json";
import candidates from "../fixtures/candidates.json";
import conflict from "../fixtures/conflict.json";
import forget from "../fixtures/forget.json";
import maintenance from "../fixtures/maintenance.json";
import maintenanceProblem from "../fixtures/maintenance_problem.json";
import memory from "../fixtures/memory.json";
import suggest from "../fixtures/suggest.json";
import type { Maintenance } from "../types";
import { deferred, json, mockFetch, refusal } from "./mock";

describe("suggested notes", () => {
  it("reports an accepted suggestion only once the server has saved it", async () => {
    const reply = deferred<Response>();
    const calls = mockFetch({ "GET /api/candidates": candidates, "POST /api/candidates/*/accept": () => reply.promise });
    render(<SuggestionsPanel conversationId="conv_x" extractionConfigured reloadKey={0} onChanged={() => {}} />);
    const box = await screen.findByLabelText("Suggested note (edit before accepting)");
    fireEvent.change(box, { target: { value: "Prefers short answers" } });
    fireEvent.click(screen.getByRole("button", { name: "Accept" }));

    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/accept"))).toBe(true));
    expect(screen.queryByRole("status")).toBeNull();
    expect(calls.find((c) => c.url.endsWith("/accept"))!.body).toEqual({ text: "Prefers short answers", kind: "preference", project: "garden" });

    await act(async () => reply.resolve(json(accept)));
    expect((await screen.findByRole("status")).textContent).toBe(
      `saved ${accept.memory.short_id} · ${accept.memory.scope} · revision ${accept.memory.revision}`);
  });

  it("shows the source message and who suggested it", async () => {
    mockFetch({ "GET /api/candidates": candidates });
    render(<SuggestionsPanel conversationId="conv_x" extractionConfigured reloadKey={0} onChanged={() => {}} />);
    const [c] = candidates.candidates;
    await screen.findByText(new RegExp(c.label));
    expect(document.querySelector(".source")!.textContent).toBe(c.source_text);
  });

  it("says queued messages are pending, not learned", async () => {
    mockFetch({ "GET /api/candidates": candidates, "POST /api/conversations/*/suggest": () => json(suggest, 202) });
    render(<SuggestionsPanel conversationId="conv_x" extractionConfigured reloadKey={0} onChanged={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Suggest notes" }));
    const status = await screen.findByRole("status");
    expect(status.textContent).toBe("1 message queued; they are pending until maintenance reads them");
  });
});

describe("notes", () => {
  it("shows a refused correction and the revision the note is at", async () => {
    const calls = mockFetch({ "GET /api/memory": memory, "PATCH /api/memory/*": refusal(conflict, 409) });
    render(<MemoryPanel project="garden" conversationId={null} reloadKey={0} onChanged={() => {}} />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Edit" }))[0]);
    fireEvent.change(screen.getByLabelText("Corrected note"), { target: { value: "changed" } });
    fireEvent.click(screen.getByRole("button", { name: "Save correction" }));

    const status = await screen.findByRole("status");
    expect(status.textContent).toBe(conflict.error.message);
    expect(status.className).toContain("bad");
    expect(status.textContent).not.toMatch(/is now revision/);
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ revision: memory.memory[0].revision, text: "changed" });
  });

  it("forgets only after confirmation, and reports what the server says it erased", async () => {
    const calls = mockFetch({ "GET /api/memory": memory, "DELETE /api/memory/*": forget });
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    render(<MemoryPanel project={null} conversationId={null} reloadKey={0} onChanged={() => {}} />);
    const forgetButton = (await screen.findAllByRole("button", { name: "Forget" }))[0];

    fireEvent.click(forgetButton);
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    fireEvent.click(forgetButton);
    expect((await screen.findByRole("status")).textContent).toBe(forget.lines.join("\n"));
    expect(confirm).toHaveBeenCalledTimes(2);
  });

  it("marks machine-derived fields as machine-made", async () => {
    mockFetch({ "GET /api/memory": memory });
    render(<MemoryPanel project={null} conversationId={null} reloadKey={0} onChanged={() => {}} />);
    expect(await screen.findByText(/English \(machine translation\): fixture English text/)).toBeTruthy();
    expect(screen.getByText(/Aliases \(machine-made\): fixture alias/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Undo maintenance" })).toBeTruthy();
  });
});

describe("maintenance", () => {
  it("shows queued suggestions as queued and unread, never as learned", () => {
    const lines = maintenanceLines(maintenance as unknown as Maintenance).join("\n");
    expect(lines).toContain("1 message queued, not read yet");
    expect(lines).toContain(`${maintenance.extraction.pending_candidates} to review`);
    expect(lines).not.toMatch(/learn/i);
  });

  it("shows why the data policy stops the worker, and does not offer Run now", () => {
    render(<MaintenancePanel status={maintenanceProblem as unknown as Maintenance} onChanged={() => {}} />);
    expect(screen.getByText(new RegExp(`problem: ${maintenanceProblem.problem}`))).toBeTruthy();
    expect((screen.getByRole("button", { name: "Run now" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
