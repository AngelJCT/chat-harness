// Page additions of 2026-11-11: live status (T17b), the sites marker (T22's record), the settings chips (T21, T25).

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SettingsChips } from "../components/Chrome";
import { LiveStatus, SitesLine, Where, liveStage, type Live } from "../components/Log";
import type { HarnessSettings, TurnEvent, WebPack } from "../types";

const base: Live = { conversationId: "c", userText: "q", turn: null, text: "", usage: null, end: null, errors: [] };
const turn = { answered_by: null } as unknown as TurnEvent;

describe("live status", () => {
  it("says what the turn is doing from the events received", () => {
    expect(liveStage(base)).toMatch(/^preparing: routing/);
    expect(liveStage({ ...base, turn })).toBe("waiting for the model's first text");
    expect(liveStage({ ...base, turn, reasoningChars: 2300 })).toBe("thinking: 2,300 characters of reasoning so far");
    expect(liveStage({ ...base, turn, reasoningChars: 2300, text: "The answer." }))
      .toBe("answering: 11 characters, after 2,300 characters of reasoning");
    expect(liveStage({ ...base, turn, text: "The answer." })).toBe("answering: 11 characters");
    expect(liveStage({ ...base, turn: { answered_by: "controller:arithmetic" } as unknown as TurnEvent })).toBe("computing");
  });

  it("labels the elapsed time as this browser's clock", () => {
    render(<LiveStatus live={{ ...base, turn, reasoningChars: 400, sentAt: Date.now() - 12_000 }} />);
    const status = screen.getByRole("status");
    expect(status.textContent).toContain("thinking: 400 characters of reasoning so far");
    expect(status.textContent).toMatch(/· 12 s \(this browser's clock\)/);
  });

  it("shows no time when the send time is unknown", () => {
    render(<LiveStatus live={{ ...base, turn }} />);
    expect(screen.getByRole("status").textContent).toBe("waiting for the model's first text");
  });
});

describe("the sites marker", () => {
  const web = (sites?: string[]) => ({ coverage: sites ? { passages: 3, terms: [], sites } : null }) as unknown as WebPack;

  it("counts separate sites and warns on one", () => {
    const { container, rerender } = render(<SitesLine web={web(["alpha.example", "beta.example", "gamma.example"])} />);
    expect(container.textContent).toBe("3 separate sites");
    rerender(<SitesLine web={web(["encyclo.example"])} />);
    expect(container.textContent).toBe("one source only: encyclo.example");
    expect(container.querySelector(".warn")).toBeTruthy();
    rerender(<SitesLine web={web(["mirror.example = herald.example"])} />);
    expect(container.textContent).toBe("one source only: mirror.example, herald.example");
  });

  it("shows nothing for a turn that sent no passages or recorded no sites", () => {
    const { container, rerender } = render(<SitesLine web={web([])} />);
    expect(container.textContent).toBe("");
    rerender(<SitesLine web={web()} />);
    expect(container.textContent).toBe("");
    rerender(<SitesLine web={null} />);
    expect(container.textContent).toBe("");
  });
});

describe("the settings chips", () => {
  const web = { online: true, library: null, coverage_trigger: "no_passages", corroboration: "off", query_form: "message",
    selection: "bm25", min_passage_words: 0, entity_check: false, pronoun_subject: false, release_model: false, library_cue: "factual", unread_page: "snippet", fresh_pages: "cached", result_dates: "off" };
  const rest = { context: { history_window: "fit", history_step: 4, history_digest: false, evidence_fit: "stop" }, changed: [] };

  it("shows nothing when nothing is on", () => {
    const { container } = render(<SettingsChips settings={{ web, computed: [], ...rest } as HarnessSettings} />);
    expect(container.textContent).toBe("");
  });

  it("shows offline, the library and computed kinds", () => {
    const settings: HarnessSettings = {
      web: { ...web, online: false,
        library: { roots: ["library"], indexed: true, built_at: "2026-11-10T22:00:00+00:00", files: 3, passages: 120,
          file_code: "flat", file_code_wanted: "flat" } },
      computed: ["arithmetic", "dates"], ...rest,
    };
    const { container } = render(<SettingsChips settings={settings} />);
    expect(container.textContent).toContain("offline: local documents only");
    expect(container.textContent).toContain("library: 3 files, indexed 2026-11-10");
    expect(container.textContent).toContain("computed: arithmetic, dates");
    expect(container.textContent).not.toContain("until reindexed"); // the index is in the form the config asks for
  });

  it("says when the index reads code blocks in another form than the config asks for (T35)", () => {
    const settings: HarnessSettings = {
      web: { ...web, library: { roots: ["library"], indexed: true, built_at: "2026-11-10T22:00:00+00:00", files: 3,
        passages: 120, file_code: "flat", file_code_wanted: "kept" } },
      computed: [], ...rest,
    };
    render(<SettingsChips settings={settings} />);
    const chip = screen.getByText("library: code blocks flat until reindexed");
    expect(chip.getAttribute("title")).toContain("python -m chat_harness library index");
  });

  it("says when the library has no index yet", () => {
    const settings = { web: { ...web, library: { roots: ["library"], indexed: false, built_at: null, files: 0, passages: 0,
      file_code: null, file_code_wanted: "flat" } },
      computed: [], ...rest } as HarnessSettings;
    render(<SettingsChips settings={settings} />);
    expect(screen.getByText("library: not indexed yet").getAttribute("title")).toContain("library index");
  });
});

describe("where a computed answer was generated", () => {
  it("is this machine, not the binding's host", () => {
    const { container, rerender } = render(<Where answer="openrouter.ai" web={null} by="controller:arithmetic" />);
    expect(container.textContent).toContain("Answer generated: on this machine, by the harness (no model called)");
    expect(container.textContent).not.toContain("openrouter.ai");
    rerender(<Where answer="openrouter.ai" web={null} by={null} />);
    expect(container.textContent).toContain("Answer generated: openrouter.ai");
  });
});
