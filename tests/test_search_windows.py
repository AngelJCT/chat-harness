"""Section neighbors, provenance and complete admission (E13).

The generation compatibility path is synthetic on fixture transports and is
also runnable with --binding=local --harness-config=config.local.toml.
"""

import datetime as dt
import json
from dataclasses import replace

import pytest

from chat_harness.context import pack_context
from chat_harness.controller import Controller
from chat_harness.counting import utf8_bytes_estimate
from chat_harness.evaluation.minimal_controls import controls
from chat_harness.evaluation.minimal_gate import minimal_item
from chat_harness.evaluation.verdict_protocol import REVIEW
from chat_harness.search.passages import Passage, Source
from chat_harness.search.pipeline import WebTurn
from chat_harness.search.routing import Route, WebMode
from chat_harness.search.windows import section_windows
from chat_harness.storage.store import ConversationStore, WebRecord
from support import make_binding, transport
from test_completion_control import binding_for_fixture, live_binding, server_for
from test_minimal_gate import controller_for
from test_web_api import ALLOWANCES


def source(*texts, url="https://fixture.example/page", snippet=False):
    return Source(url, tuple(Passage(url, "Rivers", text, snippet,
                                    None if snippet else "2026-10-20T08:00:00+00:00", None, None)
                             for text in texts))


def flatten(windows):
    return tuple(p for w in windows for p in w.passages)


def test_context_keeps_subject_and_following_correction_without_query_filtering():
    page = source("History\nThis section concerns Arlen in the Velin region.",
                  "History\nAn early survey ranked it longest.",
                  "History\nThat ranking was withdrawn; it excluded the eastern channel.",
                  "Tourism\nBoat tours run daily.")
    [window] = section_windows([page], [page.passages[1]])
    assert window.passages == page.passages[:3]
    assert all(a is b for a, b in zip(window.passages, page.passages))
    assert window.focuses == (page.passages[1],)


@pytest.mark.parametrize("changed", [
    {"title": "A different edition"}, {"fetched_at": "2026-10-21T08:00:00+00:00"},
    {"published": "2024-01-01"}, {"modified": "2025-01-01"}, {"stale": True},
    {"supplied": True}, {"truncated": True}, {"snippet": True},
])
def test_context_does_not_cross_snapshot_metadata_boundaries(changed):
    page = source("History\nEarlier statement.", "History\nSelected statement.")
    page = replace(page, passages=(replace(page.passages[0], **changed), page.passages[1]))
    assert flatten(section_windows([page], [page.passages[1]])) == (page.passages[1],)


def test_equal_headings_do_not_jump_over_another_section_or_snapshot():
    page = source("History\nEarlier statement.", "Tourism\nBoundary.", "History\nSelected statement.")
    other_snapshot = source("History\nAnother snapshot at the same URL.")
    assert flatten(section_windows([page, other_snapshot], [page.passages[2]])) == (page.passages[2],)


def test_snippets_keep_all_lines_but_do_not_expand_into_adjacent_items():
    snippets = source("Rivers\nFirst result.", "Rivers\nSelected result.", "Rivers\nLast result.", snippet=True)
    assert flatten(section_windows([snippets], [snippets.passages[1]])) == (snippets.passages[1],)


def test_overlapping_windows_merge_in_document_order_and_keep_first_focus_priority():
    page = source(*(f"History\nParagraph {n}." for n in range(6)))
    other = source("Other source.", url="https://other.example/page")
    focuses = [page.passages[3], other.passages[0], page.passages[1]]
    windows = section_windows([page, other], focuses)
    assert windows[0].passages == page.passages[:5]
    assert windows[0].focuses == (page.passages[3], page.passages[1])
    assert windows[1].passages == other.passages
    assert len({id(p) for p in flatten(windows)}) == 6
    assert all(any(p is q for q in flatten(windows)) for p in focuses)


def test_disjoint_windows_keep_the_original_focus_order():
    page = source(*(f"Section {n}\nStatement." for n in range(4)))
    assert flatten(section_windows([page], [page.passages[3], page.passages[0]])) == (
        page.passages[3], page.passages[0])


def test_window_ownership_rejects_copies_duplicates_and_ambiguous_source_objects():
    page = source("History\nSelected statement.")
    focus = page.passages[0]
    with pytest.raises(ValueError, match="original source object"):
        section_windows([page], [replace(focus)])
    with pytest.raises(ValueError, match="more than once"):
        section_windows([page], [focus, focus])
    with pytest.raises(ValueError, match="ambiguous"):
        section_windows([page, page], [focus])
    with pytest.raises(ValueError, match="URL"):
        section_windows([replace(page, url="https://wrong.example")], [focus])
    assert section_windows([page], []) == ()


@pytest.mark.anyio
async def test_complete_context_and_unselected_source_text_survive_storage_and_replay(tmp_path):
    page = source("History\nThe project began in 1997.", "History\nApproval came later.",
                  "History\nIt opened in 1999, after approval.", "Tourism\nUnselected section.")
    prepared = flatten(section_windows([page], [page.passages[1]]))
    web = WebTurn(Route(WebMode.ON, True, "synthetic fixture", "when did it open?"),
                  dt.datetime(2026, 10, 27, tzinfo=dt.timezone.utc), "UTC", candidates=prepared, sources=(page,),
                  provider_host="search.fixture.invalid", search_status="ok", results=1)
    binding = make_binding("local", execution=ALLOWANCES)
    async def count(messages):
        return utf8_bytes_estimate(messages)
    pack = await pack_context(count, binding.context_policy(), system=None, history=(), current="when did it open?", web=web)
    assert pack.evidence == prepared
    path = tmp_path / "chat.db"
    with ConversationStore.open(path) as store:
        record = store.admit_turn(store.create_conversation(memory_enabled=False).id, "when did it open?", binding,
                                  context=binding.context_policy(), web=WebRecord.of(pack), evidence=pack)
    with ConversationStore.open(path) as store:
        restored = Controller(store, {"local": binding})._retried_web(store.get_turn(record.id))
        assert restored.candidates == prepared and restored.block(prepared) == web.block(prepared)
        assert [r[0] for r in store._conn.execute("SELECT text FROM evidence_passages ORDER BY ordinal")] == [
            p.text for p in page.passages]


@pytest.mark.anyio
async def test_live_compatible_window_delivery_and_counted_generation(tmp_path, llama_provider):
    page = source("Rivers\nThis section concerns the Velin region.",
                  "Rivers\nArlen is the longest river in the Velin region.",
                  "Rivers\nThe ranking includes all channels in that region.")
    case = replace(controls()[0].case, passages=flatten(section_windows([page], [page.passages[1]])))
    binding = live_binding(llama_provider)
    def reply(body):
        return "SUPPORTED" if body["messages"][0]["content"] == REVIEW else '{"answer":"Arlen","sources":["S2"]}'
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=reply))
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding, t, "minimal")
        try:
            item = await minimal_item(controller, binding.name, case)
            assert item["status"] == "completed", item
            assert t.count == item["study"]["attempts_used"] <= 2
            assert store.get_turn(item["study"]["turn_id"]).budget.max_attempts == 2
            for stage, body in zip(item["study"]["stages"], t.bodies, strict=True):
                assert stage["sent_evidence_sha256"] == case.evidence_hash
                assert stage["input_count"]["exactness"] == "estimate"
                assert all(json.dumps(p.text, ensure_ascii=False) in body["messages"][-1]["content"] for p in case.passages)
        finally:
            await controller.shutdown()


@pytest.mark.anyio
async def test_proposal_refuses_instead_of_clipping_a_following_qualifier(tmp_path):
    page = source("Rivers\nAn old ranking puts Arlen first.",
                  "Rivers\nThis ranking is invalid; it omitted the eastern channel.")
    case = replace(controls()[0].case, passages=flatten(section_windows([page], [page.passages[0]])))
    t = transport(server_for())
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t, "minimal")
        count = controller.adapter("local").count_input
        async def limited(messages):
            result = await count(messages)
            if json.dumps(page.passages[1].text, ensure_ascii=False) in messages[-1].content:
                return replace(result, value=50000)  # Synthetic overflow, not a measurement.
            return result
        controller.adapter("local").count_input = limited
        try:
            item = await minimal_item(controller, "local", case)
            assert item["status"] == "failed" and "all frozen passages" in item["error"]["message"]
            assert t.count == item["study"]["attempts_used"] == 0
        finally:
            await controller.shutdown()
