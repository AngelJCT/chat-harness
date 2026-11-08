// Correct and Mark good (T12a): offered only where the API would take them; a write is reported from its reply.

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { savedText } from "../components/Feedback";
import { Log } from "../components/Log";
import { MemoryPanel } from "../components/MemoryPanel";
import { TurnPanel } from "../components/TurnPanel";
import conversation from "../fixtures/conversation.json";
import withExample from "../fixtures/conversation_with_example.json";
import memoryOff from "../fixtures/conversation_memory_off.json";
import feedbackExample from "../fixtures/feedback_example.json";
import feedbackNote from "../fixtures/feedback_note.json";
import feedbackRefused from "../fixtures/feedback_refused.json";
import memory from "../fixtures/memory.json";
import memoryExemplars from "../fixtures/memory_exemplars.json";
import type { Conversation, MemoryItem } from "../types";
import { deferred, json, mockFetch, refusal } from "./mock";

const garden = conversation as unknown as Conversation;
const quiet = memoryOff as unknown as Conversation;
const later = withExample as unknown as Conversation;
const noop = () => {};
const turn = (seq: number) => screen.getByRole("region", { name: `turn ${seq}` });

describe("which feedback a stored answer offers", () => {
  it("offers Correct on a flagged answer, but not Mark good, and says why from the API", () => {
    render(<Log conversation={garden} live={null} ended={new Map()} />);
    const first = within(turn(1));
    expect(first.getByRole("button", { name: "Correct" })).toBeTruthy();
    expect(first.queryByRole("button", { name: "Mark good" })).toBeNull();
    expect(first.getByText(`Mark good is not offered: ${garden.turns[0].feedback!.mark_good_refused}`)).toBeTruthy();
  });

  it("offers both on an unflagged answer, and says an answer already marked good is not marked twice", () => {
    render(<Log conversation={garden} live={null} ended={new Map()} />);
    expect(within(turn(4)).getByRole("button", { name: "Mark good" })).toBeTruthy();
    expect(within(turn(2)).queryByRole("button", { name: "Mark good" })).toBeNull();
    expect(within(turn(2)).getByText(/already marked good/)).toBeTruthy();
    expect(within(turn(2)).getByText("feedback given: marked good")).toBeTruthy();
  });

  it("offers neither with Remember across chats off", () => {
    render(<Log conversation={quiet} live={null} ended={new Map()} />);
    expect(screen.queryByRole("button", { name: "Correct" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Mark good" })).toBeNull();
  });
});

describe("the Correct form", () => {
  it("asks note or example each time, prefills the request, and confirms only after the server saved it", async () => {
    const reply = deferred<Response>();
    const calls = mockFetch({ "POST /api/feedback": () => reply.promise });
    const changed = vi.fn();
    render(<Log conversation={garden} live={null} ended={new Map()} onFeedback={changed} />);
    const third = within(turn(3));
    fireEvent.click(third.getByRole("button", { name: "Correct" }));
    fireEvent.change(third.getByLabelText("Your correction"), { target: { value: "You live in Ponce." } });
    const save = third.getByRole("button", { name: "Save correction" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true); // no choice is made for the user

    fireEvent.click(third.getByLabelText(/an example/));
    expect((third.getByLabelText("Request") as HTMLInputElement).value).toBe(garden.turns[2].user_text);
    fireEvent.change(third.getByLabelText("Applies to requests containing"), { target: { value: "Ponce" } });
    fireEvent.click(save);

    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].body).toEqual({
      message_id: garden.turns[2].answer_message_id, type: "correction", save_as: "exemplar", text: "You live in Ponce.",
      request: garden.turns[2].user_text, applicability: "Ponce", project: "garden",
    });
    expect(screen.queryByRole("status")).toBeNull();
    expect(changed).not.toHaveBeenCalled();

    await act(async () => reply.resolve(json(feedbackExample, 201)));
    const status = await third.findByRole("status");
    expect(status.textContent).toBe(savedText("saved your correction", feedbackExample.memory as MemoryItem));
    expect(status.textContent).toContain(`example ${feedbackExample.memory.short_id}`);
    expect(status.textContent).toContain("used for requests containing: Ponce");
    expect(changed).toHaveBeenCalledTimes(1);
  });

  it("saves a note with its kind and no request or phrase, in General when chosen", async () => {
    const calls = mockFetch({ "POST /api/feedback": () => json(feedbackNote, 201) });
    render(<Log conversation={garden} live={null} ended={new Map()} />);
    const fourth = within(turn(4));
    fireEvent.click(fourth.getByRole("button", { name: "Correct" }));
    fireEvent.change(fourth.getByLabelText("Your correction"), { target: { value: "The greenhouse faces east" } });
    fireEvent.click(fourth.getByLabelText(/a note/));
    expect(fourth.queryByLabelText("Applies to requests containing")).toBeNull();
    fireEvent.change(fourth.getByLabelText("Note kind"), { target: { value: "environment_fact" } });
    fireEvent.change(fourth.getByLabelText("Save in"), { target: { value: "" } });
    fireEvent.click(fourth.getByRole("button", { name: "Save correction" }));

    const status = await fourth.findByRole("status");
    expect(calls[0].body).toEqual({
      message_id: garden.turns[3].answer_message_id, type: "correction", save_as: "note",
      text: "The greenhouse faces east", kind: "environment_fact", project: null,
    });
    expect(status.textContent).toBe(savedText("saved your correction", feedbackNote.memory as MemoryItem));
  });
});

describe("the Mark good form", () => {
  it("shows the API's refusal and no confirmation", async () => {
    const calls = mockFetch({ "POST /api/feedback": refusal(feedbackRefused, 409) });
    const changed = vi.fn();
    render(<Log conversation={garden} live={null} ended={new Map()} onFeedback={changed} />);
    const fourth = within(turn(4));
    fireEvent.click(fourth.getByRole("button", { name: "Mark good" }));
    expect((fourth.getByLabelText("Applies to requests containing") as HTMLInputElement).value).toBe(garden.turns[3].user_text);
    fireEvent.click(fourth.getByRole("button", { name: "Save as example" }));

    const status = await fourth.findByRole("status");
    expect(status.textContent).toBe(feedbackRefused.error.message);
    expect(status.className).toContain("bad");
    expect(calls[0].body).toMatchObject({ message_id: garden.turns[3].answer_message_id, type: "approval" });
    expect(calls[0].body).not.toHaveProperty("text");
    expect(changed).not.toHaveBeenCalled();
  });
});

describe("exemplars", () => {
  it("lists a turn's sent examples apart from its notes, in the Turn tab", () => {
    mockFetch({});
    render(<TurnPanel conversation={later} focused={later.turns[0].id} live={null} ended={new Map()} bindings={[]}
      reloadKey={0} hover={null} target={null} />);
    const [sent] = later.turns[0].memory_used;
    expect(screen.getByLabelText("turn 1 in focus").textContent).toContain(`memory sent: none · examples sent: ${sent.label}`);
  });

  it("shows each exemplar's request, answer, phrase, and outcome, and filters by kind", async () => {
    mockFetch({ "GET /api/memory": memory });
    render(<MemoryPanel project="garden" conversationId={null} reloadKey={0} onChanged={noop} />);
    const corrected = memory.memory.find((m) => m.outcome === "corrected")!;
    expect(await screen.findByText(`Used for requests containing: ${corrected.applicability}`)).toBeTruthy();
    expect(screen.getByText(`Request: ${corrected.request_text}`)).toBeTruthy();
    expect(screen.getByText(`Answer (your correction): ${corrected.original_text}`)).toBeTruthy();
    expect(screen.getByText(/example \(approved\)/)).toBeTruthy();

    const exemplars = memory.memory.filter((m) => m.kind === "exemplar").length;
    fireEvent.change(screen.getByLabelText("Show kind"), { target: { value: "examples" } });
    expect(document.querySelectorAll(".items > li")).toHaveLength(exemplars);
    fireEvent.change(screen.getByLabelText("Show kind"), { target: { value: "notes" } });
    expect(document.querySelectorAll(".items > li")).toHaveLength(memory.memory.length - exemplars);
    expect(screen.queryByText(/Used for requests containing/)).toBeNull();
  });

  it("links an exemplar to the answer it came from", async () => {
    mockFetch({ "GET /api/memory": memoryExemplars });
    const openAnswer = vi.fn();
    render(<MemoryPanel project={null} conversationId={null} reloadKey={0} onChanged={noop} onOpenAnswer={openAnswer} />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Open the source answer" }))[0]);
    const [first] = memoryExemplars.memory;
    expect(openAnswer).toHaveBeenCalledWith(first.source_conversation_id, first.source_message_id);
  });

  it("keeps an approved answer's text: an edit sends the request and phrase only", async () => {
    const approved = memoryExemplars.memory.find((m) => m.outcome === "approved")!;
    const calls = mockFetch({ "GET /api/memory": { ...memoryExemplars, memory: [approved] }, "PATCH /api/memory/*": approved });
    render(<MemoryPanel project={null} conversationId={null} reloadKey={0} onChanged={noop} />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    expect(screen.queryByLabelText("Example answer")).toBeNull();
    fireEvent.change(screen.getByLabelText("Example phrase"), { target: { value: "short" } });
    fireEvent.click(screen.getByRole("button", { name: "Save correction" }));

    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({
      revision: approved.revision, request: approved.request_text, applicability: "short" });
  });
});
