"""Any local model (T13a): a detecting llama-server binding, on a fixture server that swaps models.

Covered on fixtures: the configuration rules; limits cut to the loaded model, never raised, and the refusal;
the model read before each turn, so a swap is noticed before the next dispatch; a turn retried on another
model, and refused when its frozen limit no longer fits; Verify counting (pass, mismatch, contradiction) and
the local pool; maintenance ending a job on a swap; the v10 -> v12 migrations; notices kept with their turn;
readable model names on record while requests send the server's own; the API and CLI views.

Verify counting also runs live with `pytest --binding=<name>` (opt-in), on a detecting copy of that
llama-server binding and a temporary store. Paths, contexts, and builds here are synthetic.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
from contextlib import closing

import httpx
import pytest

from chat_harness import cli
from chat_harness.api import create_app
from chat_harness.config import Binding, MaintenanceSettings, load_config
from chat_harness.controller import Controller, RetryRefused
from chat_harness.domain import AttemptStatus, ConfigError, Exactness
from chat_harness.maintenance import SYSTEM, MaintenanceRefused
from chat_harness.pool import Busy
from chat_harness.providers import make_adapter
from chat_harness.storage import migrations
from chat_harness.storage.store import ConversationStore
from support import (
    Served, _pieces, adapter_for, chunk, drain, events, fake_llama_server, make_binding, respond, sse, transport,
)

pytestmark = pytest.mark.anyio

LOCAL = {"connection": {"base_url": "http://127.0.0.1:8080/v1"}, "llama_server": {"base_url": "http://127.0.0.1:8080"}}
DETECT = {"model_id": None, "context_limit_tokens": None, "context_limit_source": None, "detect": True}
A, B, C = "/models/fixture/A-Q4_K_M.gguf", "/models/other/B-Q8_0.gguf", "/models/other/C-Q2_K.gguf"
PORT = 8765


def detecting(**execution) -> Binding:
    # Fixture policy values, not measurements of any model.
    return make_binding("local", model=DETECT, execution={"soft_limit_tokens": 3000, **execution}, **LOCAL)


@pytest.fixture
def store(tmp_path):
    with ConversationStore.open(tmp_path / "chat.db") as s:
        yield s


def controller_for(store, served: Served, handler=None, **kwargs):
    t = transport(handler or fake_llama_server(served=served))
    controller = Controller(store, {"local": detecting()}, make=lambda b: adapter_for(b, t), **kwargs)
    return controller, t


async def answer(controller: Controller, conversation_id: str, text: str = "hello there"):
    turn = await controller.new_turn(conversation_id, text, "local")
    try:
        await drain(turn.dispatch())
    finally:
        controller.release(turn)
    return turn


def chats(t) -> list[dict]:
    return t.bodies


# --- configuration -------------------------------------------------------------------------------


@pytest.mark.parametrize("model, native, error", [
    ({**DETECT, "model_id": "m"}, {}, "remove model_id"),
    ({**DETECT, "context_limit_tokens": 4096, "context_limit_source": "x"}, {}, "remove context_limit_tokens"),
    (DETECT, {"input_counting": "exact", "input_counting_source": "measurements/x.md"}, "Verify counting"),
    ({**DETECT, "model_id": None, "detect": False}, {}, "needs model_id, or detect"),
])
def test_detect_takes_the_model_capacity_and_exactness_from_the_server_not_config(model, native, error):
    with pytest.raises(ValueError, match=error):
        make_binding("local", model=model, connection=LOCAL["connection"],
                     llama_server={**LOCAL["llama_server"], **native})


def test_detect_needs_a_llama_server_section():
    with pytest.raises(ValueError, match=r"needs a \[llama_server\] section"):
        make_binding("local", model=DETECT)


# --- limits cut to the loaded model ---------------------------------------------------------------


async def test_limits_are_cut_to_the_slot_context_and_never_raised(store):
    served = Served(n_ctx=2048)
    controller, _ = controller_for(store, served)
    conversation = store.create_conversation().id

    turn = await answer(controller, conversation)
    small = store.get_turn(turn.turn_id).context
    assert (small.working_limit_tokens, small.soft_limit_tokens) == (2048, 2048)
    assert (small.reserve_tokens, small.safety_margin_tokens) == (64, 32)  # reserve and margin unchanged
    assert controller.adapter("local").capabilities().context_limit_tokens == 2048

    served.swap(B, n_ctx=16384)
    turn = await answer(controller, conversation)
    large = store.get_turn(turn.turn_id).context
    assert (large.working_limit_tokens, large.soft_limit_tokens) == (4096, 3000)  # the profile's, not raised


async def test_a_model_whose_context_cannot_hold_the_reserve_and_margin_is_refused(store):
    controller, t = controller_for(store, Served(n_ctx=96))
    conversation = store.create_conversation().id

    with pytest.raises(ConfigError, match=r"working_limit_tokens 96, cut to the slot context 96, leaves no input "
                                          r"room after max_output_tokens \+ safety_margin_tokens \(96\)"):
        await controller.new_turn(conversation, "hello", "local")

    assert store.turns(conversation) == [] and t.count == 0
    assert controller.pool.answer is None


# --- the model read before each turn ---------------------------------------------------------------


async def test_a_swap_is_noticed_before_the_next_dispatch_and_each_turn_records_its_model(store):
    served = Served()
    controller, t = controller_for(store, served)
    conversation = store.create_conversation().id

    first = await answer(controller, conversation)
    served.swap(B, build="b0001-fixture", alias="b-model")
    second = await answer(controller, conversation, "and again")

    assert first.notices == [] and second.notices == ["llama-server now serves B-Q8_0.gguf (was A-Q4_K_M.gguf)"]
    # Requests send the server's own name for the model (its path, without --alias); records keep a readable one.
    assert [b["model"] for b in chats(t)] == [A, "b-model"]
    props = [i for i, r in enumerate(t.requests) if r == ("GET", "/props")]
    second_chat = [i for i, r in enumerate(t.requests) if r[1].endswith("/chat/completions")][1]
    assert any(i < second_chat for i in props[-1:]), "the model was not read before the second dispatch"
    records = [store.get_turn(x.turn_id) for x in (first, second)]
    assert [(r.model_id, r.model.file, r.model.build) for r in records] == [
        ("A-Q4_K_M.gguf", "A-Q4_K_M.gguf", "b0000-fixture"), ("b-model", "B-Q8_0.gguf", "b0001-fixture")]
    assert [a.model.file for r in records for a in store.attempts(r.id)] == ["A-Q4_K_M.gguf", "B-Q8_0.gguf"]
    assert {x.context.input_count.exactness for x in (first, second)} == {Exactness.ESTIMATE}  # neither verified
    assert [r.notices for r in records] == [(), ("llama-server now serves B-Q8_0.gguf (was A-Q4_K_M.gguf)",)]  # kept past the stream
    for statement in ("UPDATE turn_notices SET text = 'x'", "DELETE FROM turn_notices"):
        with pytest.raises(sqlite3.IntegrityError, match="turn notices are"):
            store._conn.execute(statement)


async def test_a_file_replaced_at_the_same_path_is_a_new_model(store, tmp_path):
    model = tmp_path / "same.gguf"
    model.write_bytes(b"synthetic weights v1")
    served = Served(str(model))
    controller, _ = controller_for(store, served)
    await controller.prepare("local")
    assert controller.identity("local").file_size == len(b"synthetic weights v1")

    model.write_bytes(b"synthetic weights, version 2")
    turn = await answer(controller, store.create_conversation().id)

    assert turn.notices == ["llama-server serves same.gguf again, with a changed file"]


async def test_a_turn_admitted_on_one_model_is_retried_on_the_other_within_its_frozen_limits(store):
    served = Served()
    native = fake_llama_server(served=served)
    fail = {"next": True}

    async def handler(request):
        if request.url.path.endswith("/chat/completions") and fail["next"]:
            fail["next"] = False
            return httpx.Response(503, json={"error": {"message": "fixture: busy"}})
        return await native(request)

    controller, t = controller_for(store, served, handler)
    conversation = store.create_conversation().id
    failed = await answer(controller, conversation)
    assert failed.results()[0].status is AttemptStatus.FAILED

    served.swap(B)  # same slot context: the frozen working limit still fits
    retry = await controller.retry_turn(conversation)
    try:
        assert retry.notices == ["llama-server now serves B-Q8_0.gguf (was A-Q4_K_M.gguf)"]
        await drain(retry.dispatch())
    finally:
        controller.release(retry)

    record = store.get_turn(failed.turn_id)
    assert record.model.file == "A-Q4_K_M.gguf"  # admitted on A
    assert [a.model.file for a in store.attempts(record.id)] == ["A-Q4_K_M.gguf", "B-Q8_0.gguf"]
    assert record.answer_text is not None
    assert record.notices == ("llama-server now serves B-Q8_0.gguf (was A-Q4_K_M.gguf)",)
    assert [tuple(r) for r in store._conn.execute("SELECT attempt FROM turn_notices WHERE turn_id = ?",
                                                    (record.id,))] == [(2,)]  # the attempt it came before

    fail["next"] = True
    second = await answer(controller, conversation, "one more")
    assert second.results()[0].status is AttemptStatus.FAILED
    served.swap(C, n_ctx=1024)
    with pytest.raises(RetryRefused, match="working limit of 4096 tokens, but llama-server now serves C-Q2_K.gguf "
                                           "with a slot context of 1024"):
        await controller.retry_turn(conversation)
    assert len(store.attempts(second.turn_id)) == 1 and controller.pool.answer is None


# --- Verify counting ----------------------------------------------------------------------------


async def test_a_passing_check_makes_counts_exact_for_that_model_only(store):
    served = Served()
    controller, t = controller_for(store, served)
    conversation = store.create_conversation().id

    record = await controller.verify_counting("local")

    assert (record.outcome, record.dispatches, record.model_file) == ("exact", 2, "A-Q4_K_M.gguf")
    assert all(p.native == p.prompt_n + p.cache_n for p in record.probes)
    assert record.probes[1].cache_n > 0  # the follow-up reused the first probe's prefix
    assert [m["content"] for m in chats(t)[1]["messages"]] == [
        "You answer in one short sentence.", "Name a color.", "Blue.", "Name another one."]
    assert store.turns(conversation) == []  # the probes are not a conversation
    assert (await answer(controller, conversation)).context.input_count.exactness is Exactness.EXACT

    served.swap(B)
    turn = await answer(controller, conversation, "on B")
    assert turn.context.input_count.exactness is Exactness.ESTIMATE
    assert controller.adapter("local").counting_basis == "not verified"

    served.swap(A)
    turn = await answer(controller, conversation, "back on A")
    assert turn.context.input_count.exactness is Exactness.EXACT
    assert controller.adapter("local").counting_basis == f"verified {record.verified_at[:10]}"


async def test_a_mismatch_is_recorded_with_its_numbers_and_counts_stay_estimate(store):
    controller, _ = controller_for(store, Served(offset=2))

    record = await controller.verify_counting("local")

    assert record.outcome == "mismatch"
    assert [p.prompt_n + p.cache_n - p.native for p in record.probes] == [2, 2]
    assert controller.adapter("local")._exactness() is Exactness.ESTIMATE
    assert controller.adapter("local").counting_basis.startswith("not verified: the check on")


async def test_a_contradiction_during_use_marks_the_record_so_the_model_needs_verifying_again(store):
    served = Served()
    controller, _ = controller_for(store, served)
    conversation = store.create_conversation().id
    passed = await controller.verify_counting("local")

    served.offset = 3  # the same file now reports processing more than it counts
    turn = await answer(controller, conversation)

    assert turn.context.input_count.exactness is Exactness.EXACT
    assert any("server reported" in w for w in turn.results()[0].diagnostics.warnings)
    marked = controller.verifications.get(passed.id)
    assert (marked.outcome, marked.contradicted_turn_id) == ("contradicted", turn.turn_id)
    assert marked.contradicted_attempt_id == turn.results()[0].attempt_id
    later = await answer(controller, conversation, "next")
    assert later.context.input_count.exactness is Exactness.ESTIMATE
    assert "verify again" in controller.adapter("local").counting_basis

    served.offset = 0
    again = await controller.verify_counting("local")
    assert again.outcome == "exact" and again.id != passed.id
    assert (await answer(controller, conversation, "after")).context.input_count.exactness is Exactness.EXACT


def counting_note(notes: list[str]) -> str:
    [line] = [n for n in notes if n.startswith("input counting: ")]
    return line


async def test_after_a_passing_check_every_place_the_notes_show_says_exact(store):
    async with serving(store, Served()) as (client, controller):
        [local] = [b for b in (await client.get("/api/bindings")).json()["bindings"] if b["name"] == "local"]
        assert counting_note(local["notes"]) == "input counting: llama_server_tokenize (estimate, not verified)"
        verified = await client.post("/api/bindings/local/verify-counting")
        assert verified.status_code == 200, verified.text
        basis = verified.json()["verification"]["basis"]
        assert basis == controller.adapter("local").counting_basis and basis.startswith("verified ")
        expected = f"input counting: llama_server_tokenize (exact, {basis})"

        [local] = [b for b in (await client.get("/api/bindings")).json()["bindings"] if b["name"] == "local"]
        conversation = (await client.post("/api/conversations", json={})).json()["id"]
        sent = events(await client.post(f"/api/conversations/{conversation}/messages",
                                        json={"text": "hello", "binding": "local"}))
        for notes in (controller.notes("local"), local["notes"], sent[0][1]["notes"]):
            assert counting_note(notes) == expected
            assert not any("not verified" in n for n in notes)


async def test_after_a_mismatch_the_note_says_estimate_with_the_mismatch(store):
    controller, _ = controller_for(store, Served(offset=2))
    assert (await controller.verify_counting("local")).outcome == "mismatch"
    basis = controller.adapter("local").counting_basis
    assert basis.startswith("not verified: the check on")
    assert counting_note(controller.notes("local")) == f"input counting: llama_server_tokenize (estimate, {basis})"


async def test_after_a_contradiction_the_next_prepare_notes_estimate(store):
    served = Served()
    controller, _ = controller_for(store, served)
    await controller.verify_counting("local")
    assert counting_note(controller.notes("local")).startswith("input counting: llama_server_tokenize (exact, ")
    served.offset = 3
    await answer(controller, store.create_conversation().id)  # its report contradicts the exact count
    notes = await controller.prepare("local")
    basis = controller.adapter("local").counting_basis
    assert "verify again" in basis
    assert counting_note(notes) == f"input counting: llama_server_tokenize (estimate, {basis})"


async def test_a_check_another_controller_stored_is_noted_from_the_next_prepare(store):
    served = Served()
    controller, _ = controller_for(store, served)
    await controller.prepare("local")
    record = await controller_for(store, served)[0].verify_counting("local")
    notes = await controller.prepare("local")
    assert counting_note(notes) == f"input counting: llama_server_tokenize (exact, {record.basis})"


async def test_a_same_model_refresh_changes_only_the_counting_line_and_asks_only_for_props(store):
    controller, t = controller_for(store, Served())
    first = list(await controller.prepare("local"))
    await controller.verify_counting("local")
    seen = len(t.requests)
    notes = await controller.prepare("local")
    assert t.requests[seen:] == [("GET", "/props")]
    changed = [i for i, (a, b) in enumerate(zip(first, notes)) if a != b]
    assert len(notes) == len(first) and [notes[i] for i in changed] == [counting_note(notes)]
    assert counting_note(first) != counting_note(notes)


async def test_a_binding_that_names_its_model_keeps_its_notes_across_turns(store):
    # Out of scope for the counting line: its notes are the first prepare's, unchanged.
    t = transport(fake_llama_server(served=Served()))
    controller = Controller(store, {"local": make_binding("local", **LOCAL)}, make=lambda b: adapter_for(b, t))
    first = await controller.prepare("local")
    kept = list(first)
    conversation = store.create_conversation().id
    await answer(controller, conversation)
    await answer(controller, conversation, "next")
    assert controller.notes("local") is first and first == kept


def named(input_counting: str = "exact") -> Binding:
    """A llama-server binding that names its model in config. Fixture qualification, not a measurement."""
    native = {**LOCAL["llama_server"], "input_counting": input_counting}
    if input_counting == "exact":
        native["input_counting_source"] = "measurements/fixture.md"
    return make_binding("named", connection=LOCAL["connection"], llama_server=native)


async def test_a_named_exact_binding_notes_estimate_once_a_report_contradicts_it(store):
    served = Served()
    t = transport(fake_llama_server(served=served))
    controller = Controller(store, {"named": named()}, make=lambda b: adapter_for(b, t))
    app = create_app(controller, port=PORT)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://127.0.0.1:{PORT}") as c:
        first = list(await controller.prepare("named"))
        assert counting_note(first) == "input counting: llama_server_tokenize (exact)"
        conversation = (await c.post("/api/conversations", json={})).json()["id"]

        async def send(text):
            return events(await c.post(f"/api/conversations/{conversation}/messages",
                                       json={"text": text, "binding": "named"}))

        matched = await send("hello")
        assert counting_note(matched[0][1]["notes"]) == "input counting: llama_server_tokenize (exact)"
        served.offset = 3  # the server now reports processing more than it counted
        await send("next")
        served.offset = 0

        seen = len(t.requests)
        await controller.prepare("named")
        assert t.requests[seen:] == []  # a binding that names its model is not asked again

        [listed] = (await c.get("/api/bindings")).json()["bindings"]
        after = await send("after")
        expected = "input counting: llama_server_tokenize (estimate, contradicted this session)"
        for notes in (controller.notes("named"), listed["notes"], after[0][1]["notes"]):
            assert counting_note(notes) == expected
            assert [n for n in notes if n != expected] == [n for n in first if not n.startswith("input counting: ")]
            assert not any("(exact" in n for n in notes)
    await controller.shutdown()


async def test_a_named_estimate_binding_that_undercounted_keeps_its_estimate_note(store):
    t = transport(fake_llama_server(served=Served(offset=3)))
    controller = Controller(store, {"named": named("estimate")}, make=lambda b: adapter_for(b, t))
    first = list(await controller.prepare("named"))
    turn = await controller.new_turn(store.create_conversation().id, "hello there", "named")
    try:
        await drain(turn.dispatch())
    finally:
        controller.release(turn)
    assert any("was below the" in w for w in turn.results()[0].diagnostics.warnings)  # it did undercount
    assert counting_note(first) == "input counting: llama_server_tokenize (estimate)"
    assert await controller.prepare("named") == first


async def test_verification_holds_the_local_pool_and_is_refused_while_anything_else_does(store):
    served = Served()
    native = fake_llama_server(served=served)
    gate, entered = asyncio.Event(), asyncio.Event()

    async def handler(request):
        if request.url.path.endswith("/chat/completions") and json.loads(request.content)["messages"][-1][
                "content"] == "Name a color.":
            entered.set()
            await gate.wait()
        return await native(request)

    controller, _ = controller_for(store, served, handler)
    conversation = store.create_conversation().id

    held = await controller.new_turn(conversation, "an answer holds the pool", "local")
    with pytest.raises(Busy, match="busy with conversation"):
        await controller.verify_counting("local")
    controller.release(held)

    assert controller.pool.try_maintenance()
    with pytest.raises(Busy, match="maintenance call"):
        await controller.verify_counting("local")
    controller.pool.release_maintenance()

    verifying = asyncio.create_task(controller.verify_counting("local"))
    await entered.wait()
    with pytest.raises(Busy, match="verifying counting on local"):
        await controller.new_turn(conversation, "refused at once", "local")
    assert not controller.pool.try_maintenance()
    with pytest.raises(Busy, match="verifying counting"):
        await controller.verify_counting("local")
    gate.set()
    assert (await verifying).outcome == "exact"
    assert controller.pool.verifying is None and len(store.turns(conversation)) == 1  # only the held turn


async def test_a_pinned_binding_is_not_verified_in_the_app(store):
    pinned = make_binding("local", connection=LOCAL["connection"], llama_server={
        **LOCAL["llama_server"], "input_counting": "exact", "input_counting_source": "measurements/fixture.md"})
    t = transport(fake_llama_server())
    controller = Controller(store, {"local": pinned}, make=lambda b: adapter_for(b, t))

    with pytest.raises(ConfigError, match=r"names its model in config \(counting qualified by measurements/fixture.md\)"):
        await controller.verify_counting("local")
    assert t.count == 0


# --- maintenance --------------------------------------------------------------------------------------


def maintenance_server(served: Served, gates: dict[str, asyncio.Event] | None = None, entered=None):
    """Maintenance replies on the fixture llama-server; a gate whose key is in the note holds its reply."""

    def reply(body: dict) -> str:
        if body["messages"][0]["content"] != SYSTEM:
            return "fixture answer"
        note = body["messages"][-1]["content"].split("\n", 1)[1]
        return f"Language: es\nEnglish: in English, {note}\nAliases: {note.split()[0]} alias"

    native = fake_llama_server(served=served, reply=reply)

    async def handler(request):
        if request.url.path.endswith("/chat/completions"):
            user = json.loads(request.content)["messages"][-1]["content"]
            for key, gate in (gates or {}).items():
                if key in user:
                    entered.set()
                    await gate.wait()
        return await native(request)

    return handler


def settings(**overrides) -> MaintenanceSettings:
    # Fixture policy values, not measurements.
    values = dict(binding="local", max_input_tokens=1024, max_output_tokens=64, attempt_deadline_s=5,
                  max_attempts_per_note=2, max_notes_per_job=10, poll_s=0.02)
    return MaintenanceSettings(**{**values, **overrides})


async def test_a_swap_between_maintenance_calls_ends_the_job_with_nothing_applied(store):
    served = Served()
    gate, entered = asyncio.Event(), asyncio.Event()
    controller, t = controller_for(store, served, maintenance_server(served, {"primera": gate}, entered),
                                   maintenance=settings())
    first = controller.remember("primera nota del jardín")
    second = controller.remember("segunda nota del jardín")

    running = asyncio.create_task(controller.maintenance.run_pass())
    await entered.wait()
    served.swap(B)
    gate.set()
    [report] = await running

    assert report.job.status == "cancelled"
    assert report.job.error == ("llama-server now serves B-Q8_0.gguf (was A-Q4_K_M.gguf); nothing from this job "
                                "was applied")
    assert controller.memory.get(first.id).canonical_text_en is None
    assert controller.memory.get(second.id).canonical_text_en is None
    sent_on = store._conn.execute("SELECT model_file FROM maintenance_attempts").fetchall()
    assert [r[0] for r in sent_on] == ["A-Q4_K_M.gguf"]  # the second call was never sent

    [report] = await controller.maintenance.run_pass()  # the next pass runs on the new model
    assert report.job.status == "committed"
    assert controller.memory.get(second.id).canonical_text_en == "in English, segunda nota del jardín"
    files = [r[0] for r in store._conn.execute("SELECT model_file FROM maintenance_attempts ORDER BY started_at")]
    assert files == ["A-Q4_K_M.gguf", "B-Q8_0.gguf", "B-Q8_0.gguf"]
    jobs = store._conn.execute("SELECT model_id FROM maintenance_jobs ORDER BY started_at").fetchall()
    assert [r[0] for r in jobs] == ["A-Q4_K_M.gguf", "B-Q8_0.gguf"]


async def test_the_maintenance_bound_is_checked_when_the_capacity_is_read(store):
    controller, t = controller_for(store, Served(n_ctx=512), maintenance_server(Served(n_ctx=512)),
                                   maintenance=settings())  # accepted at load: the capacity is not known yet
    controller.remember("una nota")

    with pytest.raises(MaintenanceRefused, match=r"max_input_tokens \+ max_output_tokens \(1088\) exceed local's "
                                                 r"context_limit_tokens 512"):
        await controller.maintenance.run_pass()
    assert t.count == 0


# --- records ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("feedback_type", ["approval", "correction"])
@pytest.mark.parametrize("alias", [None, "retry-model-alias"])
async def test_feedback_names_the_answering_model_after_a_retry_swap(store, feedback_type, alias):
    served = Served()
    controller, _ = controller_for(store, served)
    cid = store.create_conversation(web_mode="off").id
    first = await answer(controller, cid, "Synthetic packing list")
    served.swap(B, alias=alias)
    retry = await controller.retry_turn(cid)
    try:
        await drain(retry.dispatch())
    finally:
        controller.release(retry)
    record = store.get_turn(first.turn_id)
    if feedback_type == "approval":
        feedback, _ = controller.approve(record.answer_message_id, applicability="packing list")
    else:
        feedback, _ = controller.correct(record.answer_message_id, "Synthetic correction", saved_as="note")
    assert record.model_id == "A-Q4_K_M.gguf"
    assert feedback.model_id == (alias or "B-Q8_0.gguf")
    assert feedback.attempt_id == record.answer_attempt_id
    assert controller.feedback.for_message(record.answer_message_id) == [feedback]
    with pytest.raises(sqlite3.IntegrityError, match="feedback names a stored answer"):
        store._conn.execute("INSERT INTO feedback SELECT id || '_wrong', feedback_type, saved_as, memory_id, "
                            "message_id, turn_id, attempt_id, conversation_id, binding_name, ?, created_at "
                            "FROM feedback WHERE id = ?", (record.model_id, feedback.id))


@pytest.mark.parametrize("swapped", [False, True])
def test_v13_repairs_legacy_feedback_without_reviving_forgotten_memory(tmp_path, monkeypatch, swapped):
    from chat_harness.storage.feedback import FeedbackStore
    from chat_harness.storage.memory import MemoryStore

    path = tmp_path / "v12.db"
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "LATEST", 12)
        with ConversationStore.open(path, synthetic=True) as old:
            # Seed the v12 column layout directly. Current turn admission writes v24 runtime provenance.
            cid, turn_id = "conv_old", "turn_old"
            model_file = "B-Q8_0.gguf" if swapped else "A-Q4_K_M.gguf"
            with old._tx() as tx:
                tx.execute("INSERT INTO conversations (id, created_at, updated_at, web_mode) "
                           "VALUES (?, 'fixture', 'fixture', 'off')", (cid,))
                tx.execute("INSERT INTO turns (id, conversation_id, seq, binding_name, model_id, max_attempts, "
                           "max_output_tokens, attempt_deadline_s, destination, created_at, model_file) "
                           "VALUES (?, ?, 1, 'local', 'admission-alias', 2, 128, 30, 'local', 'fixture', ?)",
                           (turn_id, cid, "A-Q4_K_M.gguf"))
                tx.execute("INSERT INTO messages (id, conversation_id, turn_id, role, content, created_at) "
                           "VALUES ('msg_ask', ?, ?, 'user', 'Synthetic request', 'fixture')", (cid, turn_id))
                tx.execute("INSERT INTO attempts (id, turn_id, seq, status, started_at, owner_host, owner_pid, model_file) "
                           "VALUES ('att_old', ?, 1, 'dispatched', 'fixture', 'fixture-host', 1, ?)",
                           (turn_id, model_file))
                tx.execute("UPDATE attempts SET status = 'completed' WHERE id = 'att_old'")
                tx.execute("INSERT INTO messages (id, conversation_id, turn_id, role, content, attempt_id, created_at) "
                           "VALUES ('msg_old', ?, ?, 'assistant', 'Synthetic answer', 'att_old', 'fixture')",
                           (cid, turn_id))
                tx.execute("UPDATE turns SET answer_message_id = 'msg_old' WHERE id = ?", (turn_id,))
            memory = MemoryStore(old)
            note = memory.remember("Synthetic forgotten correction", source_conversation_id=cid)
            with old._tx() as tx:
                tx.execute("INSERT INTO feedback VALUES ('fb_old', 'correction', 'note', ?, 'msg_old', ?, "
                           "'att_old', ?, 'local', 'admission-alias', 'fixture')", (note.id, turn_id, cid))
            memory.forget(note.id)

    with ConversationStore.open(path) as upgraded:
        [feedback] = FeedbackStore(upgraded).for_message("msg_old")
        assert feedback.model_id == ("B-Q8_0.gguf" if swapped else "admission-alias")
        assert FeedbackStore(upgraded).answer("msg_old").model_id == model_file
        assert MemoryStore(upgraded).get(note.id).original_text is None
        assert upgraded._conn.execute("SELECT model_id FROM attempts WHERE id = 'att_old'").fetchone()[0] is None
        assert upgraded._conn.execute("PRAGMA foreign_key_check").fetchall() == []
        with pytest.raises(sqlite3.IntegrityError, match="feedback rows are written once"):
            upgraded._conn.execute("UPDATE feedback SET model_id = 'wrong'")
        with pytest.raises(sqlite3.IntegrityError, match="attempt"):
            upgraded._conn.execute("UPDATE attempts SET model_id = 'wrong' WHERE id = 'att_old'")


def test_v11_and_v12_add_model_columns_verification_tables_and_turn_notices(tmp_path):
    from test_exemplars import _make_v9_database

    path = tmp_path / "v10.db"
    _make_v9_database(path)
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        record = "\nINSERT INTO schema_migrations (version, applied_at) VALUES (10, 'then');\n"
        migrations._rebuild(conn, 10, migrations.V10 + record)
        before = conn.execute("SELECT id, model_id FROM turns").fetchall()

    with ConversationStore.open(path) as store:
        conn = store._conn
        assert conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == migrations.LATEST
        assert [tuple(r) for r in conn.execute("SELECT id, model_id FROM turns")] == before
        turn = store.get_turn("turn_9")
        assert turn.model is None and store.attempts("turn_9")[0].model is None and turn.notices == ()
        for table in ("turns", "attempts", "maintenance_attempts", "extraction_attempts"):
            columns = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            assert {"model_file", "model_build", "model_template_sha256"} <= columns, table
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


async def test_a_verification_record_only_changes_from_exact_to_contradicted_and_is_kept(store):
    controller, _ = controller_for(store, Served(offset=1))
    record = await controller.verify_counting("local")
    conn = store._conn

    for statement in (
        f"UPDATE count_verifications SET outcome = 'exact' WHERE id = '{record.id}'",
        f"UPDATE count_verifications SET outcome = 'contradicted', contradicted_at = 't', contradicted_turn_id = 't', "
        f"contradicted_attempt_id = 'a' WHERE id = '{record.id}'",  # a mismatch was never exact
        f"DELETE FROM count_verifications WHERE id = '{record.id}'",
        f"UPDATE count_verification_probes SET native_tokens = 0 WHERE verification_id = '{record.id}'",
    ):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(statement)
    with pytest.raises(sqlite3.IntegrityError, match="only use can contradict it"):
        conn.execute("INSERT INTO count_verifications (id, binding_name, model_path, model_file, outcome, dispatches, "
                     "verified_at, contradicted_at, contradicted_turn_id, contradicted_attempt_id) "
                     "VALUES ('v', 'local', '/m', 'm', 'contradicted', 2, 't', 't', 't', 'a')")


# --- API and CLI ------------------------------------------------------------------------------------


@contextlib.asynccontextmanager
async def serving(store, served: Served, handler=None):
    t = transport(handler or fake_llama_server(served=served))
    bindings = {"local": detecting(), "pinned": make_binding("pinned")}
    controller = Controller(store, bindings, make=lambda b: adapter_for(b, t))
    app = create_app(controller, port=PORT)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://127.0.0.1:{PORT}") as c:
        yield c, controller
    await controller.shutdown()


async def test_the_api_shows_the_loaded_model_its_cut_limits_and_how_counts_are_labeled(store):
    served = Served(n_ctx=2048)
    async with serving(store, served) as (client, controller):
        [local] = [b for b in (await client.get("/api/bindings")).json()["bindings"] if b["name"] == "local"]
        assert (local["ready"], local["detects"], local["model_id"]) == (True, True, "A-Q4_K_M.gguf")
        assert (local["model"]["file"], local["model"]["build"], local["model"]["capacity"]) == (
            "A-Q4_K_M.gguf", "b0000-fixture", 2048)
        context = local["context"]
        assert (context["capacity"], context["working"], context["profile_working"], context["cut"]) == (
            2048, 2048, 4096, True)
        assert context["capacity_read_at"] == local["model"]["read_at"]
        assert (local["input_counting"], local["counting_basis"]) == ("estimate", "not verified")

        verified = await client.post("/api/bindings/local/verify-counting")
        assert verified.status_code == 200, verified.text
        body = verified.json()
        assert body["verification"]["outcome"] == "exact"
        assert [p["matches"] for p in body["verification"]["probes"]] == [True, True]
        assert body["binding"]["input_counting"] == "exact"
        assert body["binding"]["counting_basis"] == body["verification"]["basis"]

        refused = await client.post("/api/bindings/pinned/verify-counting")
        assert (refused.status_code, refused.json()["error"]["code"]) == (400, "binding_not_ready")

        conversation = (await client.post("/api/conversations", json={})).json()["id"]
        sent = events(await client.post(f"/api/conversations/{conversation}/messages",
                                        json={"text": "hello", "binding": "local"}))
        turn = sent[0][1]
        assert (turn["model"]["file"], turn["notices"], turn["input"]["exactness"]) == ("A-Q4_K_M.gguf", [], "exact")

        served.swap(B, n_ctx=1024)
        [local] = [b for b in (await client.get("/api/bindings")).json()["bindings"] if b["name"] == "local"]
        assert (local["model"]["file"], local["context"]["working"], local["counting_basis"]) == (
            "B-Q8_0.gguf", 1024, "not verified")
        sent = events(await client.post(f"/api/conversations/{conversation}/messages",
                                        json={"text": "again", "binding": "local"}))
        assert sent[0][1]["notices"] == ["llama-server now serves B-Q8_0.gguf (was A-Q4_K_M.gguf)"]
        diagnostics = (await client.get(f"/api/turns/{sent[0][1]['turn_id']}/diagnostics")).json()
        assert diagnostics["model"]["file"] == diagnostics["attempts"][0]["model"]["file"] == "B-Q8_0.gguf"
        assert diagnostics["notices"] == ["llama-server now serves B-Q8_0.gguf (was A-Q4_K_M.gguf)"]
        stored = (await client.get(f"/api/conversations/{conversation}")).json()["turns"]
        assert [(t["model_id"], t["notices"]) for t in stored] == [
            ("A-Q4_K_M.gguf", []), ("B-Q8_0.gguf", ["llama-server now serves B-Q8_0.gguf (was A-Q4_K_M.gguf)"])]  # readable names; the notice outlives the stream


async def test_the_api_reports_an_unfit_model_and_a_busy_pool(store):
    served = Served(n_ctx=96)
    async with serving(store, served) as (client, controller):
        [local] = [b for b in (await client.get("/api/bindings")).json()["bindings"] if b["name"] == "local"]
        assert local["ready"] is False and "leaves no input room" in local["problem"]
        assert local["model"]["file"] == "A-Q4_K_M.gguf"

        served.swap(A, n_ctx=8192)
        controller.pool.claim_verification("local")
        busy = await client.post("/api/bindings/local/verify-counting")
        assert (busy.status_code, busy.json()["error"]["code"]) == (409, "busy")


def test_the_cli_header_names_the_loaded_model_and_the_chat_prints_a_swap(store):
    served = Served()
    adapter = adapter_for(detecting(), transport(fake_llama_server(served=served)))
    lines = iter(["first", "/swap", "second"])

    def read_line(prompt):
        line = next(lines, None)
        if line == "/swap":
            served.swap(B)
            return ""
        return line

    out: list[str] = []
    cli.run_chat(adapter, store, store.create_conversation().id, read_line=read_line, write=out.append,
                 handle_sigint=False)
    text = "".join(out)

    assert "model: A-Q4_K_M.gguf" in text and "model file: A-Q4_K_M.gguf · capacity 8192, read from llama-server" in text
    assert "input counting: estimate (not verified)" in text
    assert "[llama-server now serves B-Q8_0.gguf (was A-Q4_K_M.gguf)]" in text
    assert text.index("[llama-server now serves") < text.rindex("fixture reply 2")


def test_the_cli_refuses_a_turn_while_the_server_cannot_be_read_and_stays_open(store):
    served = Served()
    sent = transport(fake_llama_server(served=served))
    adapter = adapter_for(detecting(), sent)
    lines = iter(["first", "/down", "second", "/up", "third"])

    def read_line(prompt):
        line = next(lines, None)
        if line in ("/down", "/up"):
            served.up = line == "/up"
            return ""
        return line

    out: list[str] = []
    conversation = store.create_conversation().id
    code = cli.run_chat(adapter, store, conversation, read_line=read_line, write=out.append, handle_sigint=False)

    assert code == 0  # the session ended at end of input, not at the unreadable server
    assert "[not sent: cannot use llama-server at http://127.0.0.1:8080" in "".join(out)
    assert [t.user_text for t in store.turns(conversation)] == ["first", "third"]  # "second" was never stored
    assert sent.count == 2


def test_the_cli_refuses_a_turn_on_a_model_too_small_for_the_binding_and_stays_open(store):
    served = Served()
    sent = transport(fake_llama_server(served=served))
    adapter = adapter_for(detecting(), sent)
    lines = iter(["first", "/small", "second", "/back", "third"])

    def read_line(prompt):
        line = next(lines, None)
        if line == "/small":
            served.swap(C, n_ctx=96)  # the reserve and margin (64 + 32) leave no input room
            return ""
        if line == "/back":
            served.swap(A, n_ctx=8192)
            return ""
        return line

    out: list[str] = []
    conversation = store.create_conversation().id
    code = cli.run_chat(adapter, store, conversation, read_line=read_line, write=out.append, handle_sigint=False)
    text = "".join(out)

    assert code == 0
    assert "[not sent: binding 'local': working_limit_tokens 96, cut to the slot context 96, leaves no input room" in text
    assert [t.user_text for t in store.turns(conversation)] == ["first", "third"]  # "second" was never stored
    assert sent.count == 2
    assert "[llama-server now serves A-Q4_K_M.gguf (was C-Q2_K.gguf)]" in text  # the swap back is still announced


async def test_the_cli_prints_each_probes_numbers(store):
    controller, _ = controller_for(store, Served(offset=2))
    record = await controller.verify_counting("local")

    lines = cli.verification_lines("local", record)

    assert lines[0].startswith("verify counting on local: A-Q4_K_M.gguf · build b0000-fixture · chat template sha256 ")
    p = record.probes[0]
    assert lines[1] == (f"  probe 1: native {p.native} · prompt_n {p.prompt_n} + cache_n {p.cache_n} = "
                        f"{p.prompt_n + p.cache_n} · MISMATCH")
    assert lines[-1].startswith("outcome: mismatch (2 dispatches)") and lines[-1].endswith("stay estimate")


# --- live (opt-in) ------------------------------------------------------------------------------------


async def test_verify_counting_runs_on_the_loaded_model(request, tmp_path):
    """Fixture by default. With --binding=<name>, a detecting copy of that llama-server binding runs both
    probes on whatever the server has loaded, against a temporary store."""
    name = request.config.getoption("--binding")
    if name is None:
        served = Served()
        t = transport(fake_llama_server(served=served))
        binding, make = detecting(), (lambda b: adapter_for(b, t))
    else:
        live = load_config(request.config.getoption("--harness-config")).binding(name)
        if live.llama_server is None:
            pytest.skip(f"binding {name!r} has no [llama_server] section")
        data = live.model_dump()
        data["model"].update(DETECT)
        data["llama_server"].update(input_counting="estimate", input_counting_source=None)
        binding = Binding.model_validate(data)
        inner = httpx.AsyncHTTPTransport(retries=0)
        make = lambda b: make_adapter(b, transport=inner)  # noqa: E731
    with ConversationStore.open(tmp_path / "verify.db") as store:
        controller = Controller(store, {binding.name: binding}, make=make)
        record = await controller.verify_counting(binding.name)
        print("\n".join(cli.verification_lines(binding.name, record)))

        assert record.outcome in ("exact", "mismatch") and record.dispatches == 2 and len(record.probes) == 2
        assert controller.verifications.latest(controller.identity(binding.name)).id == record.id
