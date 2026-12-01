// Continue acts on the displayed saved answer. Only suffix characters belong to the live dispatch.
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { Log, type Live } from "../components/Log";
import fixture from "../fixtures/conversation.json";
import type { Conversation, Turn } from "../types";

const conversation = fixture as unknown as Conversation;
const cutoff: Turn = { ...conversation.turns[0], sources: [], citations: [], sentences: [], check: null,
  answer_text: "First line.", answer_message_id: "msg-cutoff", answer_attempt_id: "att-cutoff",
  answer_finish_reason: "length", can_continue: true, continued: 0 };
const view = { ...conversation, turns: [cutoff] };

it("offers the action only on the last qualified cutoff and sends the displayed target", () => {
  const onContinue = vi.fn();
  const log = (turns: Turn[]) => <Log conversation={{ ...view, turns }} live={null} ended={new Map()} onContinue={onContinue} />;
  const { rerender } = render(log([cutoff]));
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(onContinue).toHaveBeenCalledWith(cutoff);
  rerender(log([cutoff, { ...cutoff, id: "next", seq: 2, answer_message_id: "other", can_continue: false }]));
  expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();
  rerender(log([{ ...cutoff, can_continue: undefined }]));
  expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();
});

it("shows a single joined answer while streaming, restores the parent on interruption, and marks successful joins", () => {
  const live: Live = { conversationId: view.id, continuing: cutoff, userText: cutoff.user_text, turn: null,
    text: " Second line.", end: null, usage: null, errors: [] };
  const { rerender, container } = render(<Log conversation={view} live={live} streaming ended={new Map()} />);
  const answers = () => [...container.querySelectorAll(".msg.assistant")].map(el => el.textContent);
  expect(answers()).toEqual(["First line. Second line."]);
  rerender(<Log conversation={view} live={{ ...live, interrupted: true }} ended={new Map()} />);
  expect(answers()).toEqual(["First line."]);
  rerender(<Log conversation={{ ...view, turns: [{ ...cutoff, answer_text: "First line. Second line.", continued: 1,
    can_continue: false, answer_finish_reason: "stop" }] }} live={null} ended={new Map()} />);
  expect(answers()).toEqual(["First line. Second line."]);
  expect(screen.getByText("Continued 1 time")).toBeTruthy();
});
