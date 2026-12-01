"""T51c through the synthetic chat API, including competing SQLite writers."""

import asyncio
import sqlite3
from contextlib import closing
from unittest.mock import patch

import pytest
from support import events, respond
from test_continue import Chat
from test_store_backup import older_store, schema

from chat_harness import documents
from chat_harness.domain import HarnessError
from chat_harness.export import export_store
from chat_harness.storage.store import ConversationStore

pytestmark = pytest.mark.anyio
TASK = "Synthetic blue notebook handover."
PLAN = "Intake | Receive it\nRecord | Log it\nHandover | Pass it on"


def chat(root, budget=6, **kw):
    h = Chat(root, **kw)
    h.binding = h.binding.model_copy(
        update={"execution": h.binding.execution.model_copy(update={"max_document_attempts_per_job": budget})}
    )
    return h


async def new(client):
    response = await client.post("/api/documents", json={"task": TASK, "binding": "local"})
    response.raise_for_status()
    return response.json()


async def step(client, doc, action="resume"):
    return await client.post(
        f"/api/documents/{doc['id']}/step", json={"revision": doc["revision"], "action": action}
    )


async def read(client, doc):
    return (await client.get(f"/api/documents/{doc['id']}")).raise_for_status().json()


async def edit(client, doc, draft=PLAN, approve=True):
    return await client.put(
        f"/api/documents/{doc['id']}/outline",
        json={"revision": doc["revision"], "draft": draft, "approve": approve},
    )


async def start(h, client, plan=PLAN):
    doc = await new(client)
    h.replies.append(("Bad outline", "length"))
    assert events(await step(client, doc))[-1][0] == "completed"
    return (await edit(client, await read(client, doc), plan)).raise_for_status().json()


async def test_v26_backup_and_zero_gate(tmp_path):
    path = tmp_path / "old.db"
    cid = older_store(path, 25)
    with ConversationStore.open(path) as store:
        from chat_harness.storage.migrations import LATEST
        assert schema(store.backup) == 25 and schema(path) == LATEST
        assert store.get_conversation(cid) and not store.documents.exists(cid)
    h = chat(tmp_path, budget=0)
    async with h.open() as (_, _, client):
        assert (await client.post("/api/documents", json={"task": TASK, "binding": "local"})).status_code == 409
        assert "documents_enabled" not in (await client.get("/api/bindings")).text


async def test_edit_reopen_write_and_export_erasure(tmp_path):
    h = chat(tmp_path)
    async with h.open() as (store, ctl, client):
        pin = ctl.memory.remember("Finch seed library private-pin-marker")
        ctl.memory.pin(pin.id)
        from web_support import PAGE_A, fake_tavily, result, web

        h.web, h.searches, h.fetches = web(
            fake_tavily([result(PAGE_A, "Garden seed records", None)]),
            {PAGE_A: "<article><p>Private-source-marker seed records for the garden.</p></article>"},
        )
        ctl.web = h.web
        h.replies.append(("Private-history-marker [S1].", "stop"))
        await h.send(client, "Search the web for garden seed records")
        assert (await h.latest(client))["sources"]
        before = (len(h.searches.requests), len(h.fetches.requests))
        assert all(before)
        doc = await new(client)
        h.replies.append(("malformed-plan-marker", "length"))
        await step(client, doc)
        doc = await read(client, doc)
        assert doc["draft"] == "malformed-plan-marker" and doc["used"] == 1
        assert (await edit(client, doc, "X | a\nx | b")).status_code == 409
        saved = (await edit(client, doc, PLAN, False)).json()
        assert (await edit(client, doc)).status_code == 409
        assert saved["used"] == 1
    async with h.open() as (store, ctl, client):
        assert (await read(client, doc))["draft"] == PLAN
        doc = (await edit(client, saved)).json()
        assert doc["state"] == "writing" and doc["used"] == 1
        for action in ("messages", "retry", "continue"):
            body = {
                "messages": {"text": "foreign-history-marker"},
                "continue": {"attempt_id": "x", "answer_message_id": "y"},
            }.get(action, {})
            assert (await client.post(f"/api/conversations/{doc['id']}/{action}", json=body)).status_code == 409
        bodies = ["Intake body " + "á" * 250, "Catalog marker.", "Return marker."]
        for i, body in enumerate(bodies):
            h.replies.append((body, "stop"))
            assert events(await step(client, doc))[-1][0] == "completed"
            doc = await read(client, doc)
            sent = h.transport.bodies[-1]["messages"]
            assert h.rendered[-1] == sent and len(sent) == 2 and TASK in sent[-1]["content"]
            if i:
                assert "á" * 240 in sent[-1]["content"] and "á" * 241 not in sent[-1]["content"]
            assert (len(h.searches.requests), len(h.fetches.requests)) == before
            assert all(
                marker not in str(sent).casefold()
                for marker in ("private-pin-marker", "private-history-marker", "private-source-marker")
            )
        assert doc["state"] == "complete" and doc["used"] == 4
        url = f"/api/documents/{doc['id']}/export/"
        assert (await client.get(url + "1")).status_code == 409
        expected = "\n\n".join(
            f"## {p['title']}\n\n{body}" for p, body in zip(doc["sections"], bodies, strict=True)
        )
        assert (await client.get(url + str(doc["revision"]))).text == expected == doc["markdown"]
        for deleted in (False, True):
            if deleted:
                store.delete_conversation(doc["id"])
            db, dump, _ = export_store(h.db, tmp_path / str(deleted))
            with closing(sqlite3.connect(db)) as copy:
                assert (copy.execute("select task from document_jobs").fetchone()[0] is None) == deleted
            for marker in (TASK, "malformed-plan-marker", "Catalog marker.", "Return marker.", "Pass it on"):
                assert (marker in dump.read_text()) != deleted
                assert (marker.encode() in db.read_bytes()) != deleted


async def test_cutoff_failed_continue_retry_and_model_switch(tmp_path):
    h = chat(tmp_path, budget=5, attempts=4)
    async with h.open() as (_, _, client):
        doc = await start(h, client, "First | Alpha\nSecond | Beta")
        h.replies.append(("Part", "length"))
        await step(client, doc)
        doc = await read(client, doc)
        assert doc["actions"] == ["retry", "continue"]
        h.load(1)
        assert (await step(client, doc, "continue")).status_code == 409
        h.load(0)
        h.replies.append((" one.", "stop"))
        await step(client, doc, "continue")
        doc = await read(client, doc)
        assert doc["sections"][0]["body"] == "Part one." and doc["position"] == 2
        h.replies.append(("Text\n</think>\n## First", "stop"))
        await step(client, doc)
        doc = await read(client, doc)
        assert doc["problem"] and doc["pending"].endswith("## First") and doc["state"] == "writing"
        h.replies.append(("", "stop"))
        await step(client, doc, "retry")
        assert "previous draft was rejected" not in str(h.transport.bodies[-1]["messages"])
        doc = await read(client, doc)
        assert doc["used"] == 5 and not doc["actions"] and doc["sections"][0]["body"] == "Part one."


async def test_dispatch_race_recovery_and_delete(tmp_path):
    h = chat(tmp_path, budget=3)
    async with h.open() as (store, c1, client):
        doc = await start(h, client, "First | Alpha\nSecond | Beta")
        h.replies.append(("Accepted.", "stop"))
        await step(client, doc)
        doc = await read(client, doc)
        async with h.open() as (_, c2, _):
            t1 = await documents.prepare_part(c1, doc["id"], doc["revision"], "resume")
            t2 = await documents.prepare_part(c2, doc["id"], doc["revision"], "resume")
            t1.dispatch()  # persist claim as if the worker died before reading the stream
            with pytest.raises(HarnessError):
                c2.start(t2)
            c1.release(t1)
            with patch("chat_harness.storage.store.owner_alive", return_value=False):
                store.abandon_orphaned()
            got = await read(client, doc)
            assert got["used"] == 3 and got["last_outcome"] == "abandoned" and not got["actions"]
            assert got["sections"][0]["body"] == "Accepted."
    async with h.open() as (store, c, client):
        doc = await new(client)
        stale = await documents.prepare_part(c, doc["id"], doc["revision"], "resume")
        store.delete_conversation(doc["id"])
        with pytest.raises(HarnessError):
            c.start(stale)
        assert not store.attempts(stale.turn_id)


@pytest.mark.parametrize("outcome", ["failed", "cancelled", "heading"])
async def test_failed_section_charges_and_releases(tmp_path, outcome):
    import httpx
    from support import chunk, sse, streamed

    h = chat(tmp_path, budget=4, attempts=1)
    async with h.open() as (_, ctl, client):
        doc = await start(h, client, "First | Alpha\nSecond | Beta")
        if outcome == "cancelled":
            h.replies.append(respond(streamed(sse(chunk("unfinished")), hang=15)()))
            turn = await documents.prepare_part(ctl, doc["id"], doc["revision"], "resume")
            running = ctl.start(turn)
            while (await asyncio.wait_for(running.events.get(), 3)).kind != "text_delta":
                pass
            running.cancel()
            await running.task
        else:
            h.replies.append(("paragraph\n## First", "stop") if outcome == "heading" else httpx.Response(503))
            await step(client, doc)
    async with h.open() as (_, _, client):
        doc = await read(client, doc)
        assert doc["used"] == 2 and not doc["actions"] and not doc["running"]
        assert doc["position"] == 1 and not doc["sections"][0]["body"]
        if outcome == "heading":
            assert "heading" in doc["problem"]


async def test_required_fit_and_whole_excerpt_removal(tmp_path, monkeypatch):
    from chat_harness.domain import Exactness, TokenCount

    h = chat(tmp_path)
    async with h.open() as (_, ctl, client):
        doc = await start(h, client)
        for marker in ("old-excerpt", "new-excerpt"):
            h.replies.append((marker, "stop"))
            await step(client, doc)
            doc = await read(client, doc)
        count = ctl.adapter("local").count_input

        async def fit_without_old(messages):
            if "old-excerpt" in messages[-1].content:
                return TokenCount(50000, "fixture", Exactness.ESTIMATE)
            return await count(messages)

        monkeypatch.setattr(ctl.adapter("local"), "count_input", fit_without_old)
        h.replies.append(("Finish.", "stop"))
        await step(client, doc)
        sent = h.transport.bodies[-1]["messages"][-1]["content"]
        assert "new-excerpt" in sent and "old-excerpt" not in sent
        doc = await new(client)

        async def too_large(messages):
            return TokenCount(50000, "fixture", Exactness.ESTIMATE)

        monkeypatch.setattr(ctl.adapter("local"), "count_input", too_large)
        calls = len(h.transport.bodies)
        assert (await step(client, doc)).status_code == 422
        assert (await read(client, doc))["used"] == 0 and len(h.transport.bodies) == calls


@pytest.mark.parametrize("heading_retry", [False, True], ids=["write", "heading-retry"])
async def test_document_provider_count(llama_provider, heading_retry):
    """Use --binding=local on the resolved GGUF to check the part request through its native counter."""
    from chat_harness.domain import ContextPolicy

    adapter = llama_provider.adapter
    await adapter.prepare()
    packed = await documents.pack_section(
        adapter,
        ContextPolicy(4096, None, 32, 256),
        TASK,
        [{}, {"position": 1, "title": "First", "purpose": "Sort the tray"}],
        1,
        heading_retry=heading_retry,
    )
    assert packed.input_count.value > 0 and packed.input_count == await adapter.count_input(packed.messages)


async def test_frozen_limits_and_erasure_survive_reopen(tmp_path):
    h = chat(tmp_path, budget=5, attempts=2)
    async with h.open() as (store, _, client):
        doc = await start(h, client, "First | Quality\nSecond | Receipt")
        expected_cap = h.binding.execution.max_output_tokens
        with pytest.raises(sqlite3.IntegrityError):
            store._conn.execute("UPDATE document_jobs SET ceiling=90")
    h.binding = h.binding.model_copy(
        update={
            "execution": h.binding.execution.model_copy(
                update={
                    "max_document_attempts_per_job": 0,
                    "max_attempts_per_turn": 8,
                    "max_output_tokens": expected_cap + 1,
                }
            )
        }
    )
    async with h.open() as (store, _, client):
        h.replies.append(("First text.", "stop"))
        await step(client, doc)
        doc = await read(client, doc)
        turn = store.last_turn(doc["id"])
        assert (
            doc["ceiling"] == 5 and turn.budget.max_attempts == 2 and turn.budget.max_output_tokens == expected_cap
        )
        with pytest.raises(sqlite3.IntegrityError):
            store._conn.execute(
                "UPDATE document_parts SET accepted_id=? WHERE position=2", (turn.answer_message_id,)
            )
        store.delete_conversation(doc["id"])
        for sql in (
            "UPDATE document_jobs SET task='restore'",
            "UPDATE document_jobs SET draft='restore'",
            "UPDATE document_parts SET purpose='restore'",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                store._conn.execute(sql)


async def test_section_assignment_keeps_later_prerequisites_with_their_action(tmp_path):
    h = chat(tmp_path)
    task = (
        "Write the fictional lantern instructions. Pick up the card. Record the color before lighting "
        "the lamp. Give the card to the steward."
    )
    # The person moved the dependency-bearing section after collection during outline review.
    approved = [
        "Collect | Pick up the card.",
        "Log | Record the color before lighting the lamp.",
        "Return | Give the card to the steward.",
    ]
    async with h.open() as (_, _, client):
        doc = (await client.post("/api/documents", json={"task": task, "binding": "local"})).json()
        h.replies.append(("\n".join([approved[1], approved[0], approved[2]]), "stop"))
        await step(client, doc)
        doc = (await edit(client, await read(client, doc), "\n".join(approved))).json()
        for index, answer in enumerate(("Pick up the card.", "Log the color, then light the lamp.")):
            h.replies.append((answer, "stop"))
            await step(client, doc)
            doc = await read(client, doc)
            sent = h.transport.bodies[-1]["messages"]
            assert sent == h.rendered[-1]
            system, user = (message["content"] for message in sent)
            assert "Leave other sections' actions and results to them" in system
            assert "Preserve the required order" in system
            assert task in user and f"[Write now] {approved[index]}" in user
            assert "Omit the heading, labels and introductory remarks." in user
            assert all(f"[Later] {line}" in user for line in approved[index + 1 :])
            assignment = system.split("\n\n", 1)[0].removeprefix("Write only this purpose: ")
            assert assignment.startswith(approved[index].split(" | ")[1])
            assert "Give the card" not in assignment
            if index:
                assert f"[Already written] {approved[0]}" in user
        assert doc["used"] == 3 and doc["position"] == 3


@pytest.mark.parametrize(
    "final_purpose,body",
    [
        ("Entregar el paño al finalizar el procedimiento.", "Entrega el paño a la encargada."),
        ("Cerrar la vitrina y entregar el paño.", "Cierra la vitrina y entrega el paño a la encargada."),
    ],
)
async def test_final_assignment_distinguishes_finishing_from_a_requested_closure(tmp_path, final_purpose, body):
    h = chat(tmp_path)
    task = f"Escribe una guía para la vitrina. Localiza el paño. {final_purpose} La encargada recibe el paño."
    async with h.open() as (_, _, client):
        doc = (await client.post("/api/documents", json={"task": task, "binding": "local"})).json()
        plan = "Preparación | Localizar el paño.\nEntrega | " + final_purpose
        h.replies.extend([(plan, "stop"), ("Localiza el paño.", "stop"), (body, "stop")])
        await step(client, doc)
        doc = (await edit(client, await read(client, doc), plan)).json()
        await step(client, doc)
        await step(client, await read(client, doc))
        sent = h.transport.bodies[-1]["messages"]
        assert sent == h.rendered[-1]
        user = sent[-1]["content"]
        assert task in user
        assignment = user.split("Earlier section excerpts")[-1]
        assert "For a handoff, include the item and its recipient from the brief" in assignment
        assert sent[0]["content"].startswith("Write only this purpose: " + final_purpose + "\n\n")
        assert "End at the outcome requested in the brief" in assignment
        assert "Finishing the procedure implies no additional action" in assignment
    async with h.open() as (_, _, client):
        saved = await read(client, doc)
        assert saved["state"] == "complete" and saved["used"] == 3
        assert saved["sections"][-1]["body"] == body


@pytest.mark.parametrize("initial_check", [False, True], ids=["receive-only", "requested-check"])
async def test_intake_does_not_turn_a_later_entry_into_a_prerequisite(tmp_path, initial_check):
    h = chat(tmp_path)
    intake = "Receive returned lanterns in the orange tray."
    if initial_check:
        intake += " Check each lantern's label on receipt."
    task = intake + " Record batch MOSS-7 in Ledger Elm before shelving. Give the key to the steward."
    purpose = "Receive the returned lanterns." + (" Check their labels." if initial_check else "")
    plan = (
        f"Arrival | {purpose}\nEntry | Record the batch before shelving.\nTransfer | Give the key to the steward."
    )
    async with h.open() as (_, _, client):
        doc = (
            (await client.post("/api/documents", json={"task": task, "binding": "local"}))
            .raise_for_status()
            .json()
        )
        h.replies.extend([(plan, "stop"), (intake, "stop")])
        (await step(client, doc)).raise_for_status()
        doc = (await edit(client, await read(client, doc), plan)).raise_for_status().json()
        (await step(client, doc)).raise_for_status()
        first = h.transport.bodies[-1]["messages"]
        assert first == h.rendered[-1]
        system, user = (m["content"] for m in first)
        assert "Leave other sections' actions and results to them" in system
        assert "Include a check, reason or requirement only when the brief requests it for this purpose" in system
        assert task in user and "[Later] Entry | Record the batch before shelving." in user
        assert system.startswith("Write only this purpose: " + purpose + "\n\n")
        assert ("Check each lantern's label" in user) == initial_check
    async with h.open() as (store, _, client):
        doc = await read(client, doc)
        assert doc["sections"][0]["body"] == intake and doc["used"] == 2
        h.replies.append(("Record batch MOSS-7 in Ledger Elm before shelving.", "stop"))
        (await step(client, doc)).raise_for_status()
        second = h.transport.bodies[-1]["messages"]
        assert second == h.rendered[-1]
        assert "[Write now] Entry | Record the batch before shelving." in second[-1]["content"]
        doc = await read(client, doc)
        assert doc["position"] == 3 and doc["sections"][0]["body"] == intake and doc["used"] == 3
        assert len(store.attempts(store.last_turn(doc["id"]).id)) == 1


@pytest.mark.parametrize("first_person", [False, True], ids=["instructions", "requested-narration"])
async def test_section_prose_assigns_actions_once_and_respects_requested_voice(tmp_path, first_person):
    h = chat(tmp_path)
    voice = "Cuenta en primera persona lo que hiciste." if first_person else "Da instrucciones al lector."
    task = (
        f"Escribe en español. {voice} Recibe el sello en la bandeja roja. "
        "Anota SELLO-2 en el Libro Prado antes de entregar el sello a la encargada."
    )
    plan = (
        "Entrada | Recibir el sello.\nRegistro | Anotar el código antes de entregar.\nEntrega | Entregar el sello."
    )
    bodies = (
        [
            "Recibí el sello en la bandeja roja.",
            "Anoté SELLO-2 en el Libro Prado.",
            "Entregué el sello a la encargada.",
        ]
        if first_person
        else [
            "Recibe el sello en la bandeja roja.",
            "Anota SELLO-2 en el Libro Prado.",
            "Entrega el sello a la encargada.",
        ]
    )
    async with h.open() as (_, _, client):
        doc = (
            (await client.post("/api/documents", json={"task": task, "binding": "local"}))
            .raise_for_status()
            .json()
        )
        h.replies.extend([(plan, "stop"), (bodies[0], "stop")])
        (await step(client, doc)).raise_for_status()
        doc = (await edit(client, await read(client, doc), plan)).raise_for_status().json()
        (await step(client, doc)).raise_for_status()
        first = h.transport.bodies[-1]["messages"]
        assert first == h.rendered[-1]
        assert first[0]["content"].startswith("Write only this purpose: Recibir el sello.\n\n")
    async with h.open() as (store, _, client):
        for position, body in enumerate(bodies[1:], 2):
            h.replies.append((body, "stop"))
            (await step(client, await read(client, doc))).raise_for_status()
            sent = h.transport.bodies[-1]["messages"]
            assert sent == h.rendered[-1]
            user = sent[-1]["content"]
            assert task in user and f"{position}. [Write now] " in user
            assignment = sent[0]["content"].split("\n\n", 1)[0].removeprefix("Write only this purpose: ")
            assert "State each action once in its assigned section" in sent[0]["content"]
            assert "Combine an action and its details in one statement" in sent[0]["content"]
            assert "address the reader with imperative verbs" in sent[0]["content"]
            assert "Follow an explicitly requested narrative voice" in sent[0]["content"]
            assert "<reference>" in user and "</reference>" in user
            purpose = plan.splitlines()[position - 1].split(" | ")[1]
            assert assignment.startswith(purpose)
            assert "Write only this purpose: " not in user
            assert user.endswith("Omit the heading, labels and introductory remarks.")
        assert len(store.attempts(store.last_turn(doc["id"]).id)) == 1
    async with h.open() as (_, _, client):
        saved = await read(client, doc)
        assert saved["state"] == "complete" and saved["used"] == 4
        assert saved["markdown"] == "\n\n".join(
            f"## {title}\n\n{body}" for title, body in zip(("Entrada", "Registro", "Entrega"), bodies, strict=True)
        )
        assert (await client.get(f"/api/documents/{doc['id']}/export/{saved['revision']}")).text == saved[
            "markdown"
        ]


@pytest.mark.parametrize("label", ["Entrega:", "**Entrega**:", "Entrega |", "**Entrega** |"])
async def test_inline_title_repetition_pauses_and_retry_preserves_a_real_command(tmp_path, label):
    h = chat(tmp_path, attempts=2)
    rejected = f"{label} Entrega el sello a la encargada."
    async with h.open() as (_, _, client):
        doc = await start(h, client, "Preparación | Localizar el sello.\nEntrega | Entregar el sello.")
        h.replies.extend([("Localiza el sello.", "stop"), (rejected, "stop")])
        (await step(client, doc)).raise_for_status()
        (await step(client, await read(client, doc))).raise_for_status()
    async with h.open() as (_, _, client):
        saved = await read(client, doc)
        assert saved["pending"] == rejected and saved["problem"] == documents.REPEATED_HEADING
        assert saved["actions"] == ["retry"] and saved["sections"][1]["body"] is None
        assert saved["sections"][0]["body"] == "Localiza el sello."
        body = "Entrega el sello: la encargada lo recibe."
        h.replies.append((body, "stop"))
        (await step(client, saved, "retry")).raise_for_status()
        sent = h.transport.bodies[-1]["messages"]
        assert sent == h.rendered[-1] and "rejected because it printed a section title" in sent[-1]["content"]
        saved = await read(client, doc)
        assert saved["state"] == "complete" and saved["used"] == 4 and saved["sections"][1]["body"] == body


@pytest.mark.parametrize(
    "version",
    [
        "original",
        "ordered",
        "entries",
        "entries-retry",
        "actions",
        "actions-retry",
        "prose",
        "prose-retry",
        "unknown",
    ],
)
async def test_continue_preexisting_section_uses_its_original_counted_base(tmp_path, monkeypatch, version):
    from chat_harness.domain import Exactness, TokenCount

    h = chat(tmp_path)
    async with h.open() as (_, ctl, client):
        doc = await start(h, client, "First | Open the case.\nLast | Give back the case.")
        h.replies.append(("Earlier accepted excerpt.", "stop"))
        await step(client, doc)
        doc = await read(client, doc)
        count = ctl.adapter("local").count_input

        async def fit_without_excerpt(messages):
            if "Earlier accepted excerpt." in messages[-1].content:
                return TokenCount(50000, "fixture", Exactness.ESTIMATE)
            return await count(messages)

        def historical_request(task, parts, position):
            if version == "ordered":
                return documents._ordered_section_request(task, parts, position)
            if version.startswith("prose"):
                system, before, after = documents._prose_section_request(task, parts, position)
                return system, before, after + (documents._HEADING_RETRY if version == "prose-retry" else "")
            if version.startswith("actions"):
                system, before, after = documents._action_section_request(task, parts, position)
                return system, before, after + (documents._HEADING_RETRY if version == "actions-retry" else "")
            if version.startswith("entries"):
                system, before, after = documents._entry_section_request(task, parts, position)
                return system, before, after + (documents._HEADING_RETRY if version == "entries-retry" else "")
            system, content, assignment = documents._previous_section_request(task, parts, position)
            return system, content, assignment if version == "original" else assignment + " Foreign instruction."

        h.replies.append(("Start", "length"))
        with monkeypatch.context() as old:
            old.setattr(ctl.adapter("local"), "count_input", fit_without_excerpt)
            old.setattr(documents, "_section_request", historical_request)
            await step(client, doc)
        earlier = h.transport.bodies[-1]["messages"]
        assert "Earlier accepted excerpt." not in earlier[-1]["content"]
    async with h.open() as (_, _, client):
        h.replies.append((" here.", "stop"))
        calls = len(h.transport.bodies)
        response = await step(client, await read(client, doc), "continue")
        saved = await read(client, doc)
        if version == "unknown":
            assert response.status_code == 409 and len(h.transport.bodies) == calls
            assert saved["pending"] == "Start" and saved["used"] == 3
            return
        response.raise_for_status()
        sent = h.transport.bodies[-1]["messages"]
        assert sent[:-1] == earlier and sent[-1] == {"role": "assistant", "content": "Start"}
        assert saved["sections"][1]["body"] == "Start here." and saved["used"] == 4


@pytest.mark.parametrize("requested_fields", ["el código", "el código y el nombre del visitante"])
async def test_recording_fields_come_from_the_brief_despite_a_prior_visitor_list(tmp_path, requested_fields):
    h = chat(tmp_path)
    task = f"Localiza la lista de visitantes en la caja gris. El código es PINO-6. Anota {requested_fields} en el Libro Pino."
    purpose = f"Anotar {requested_fields}."
    plan = f"Preparación | Localizar la lista.\nRegistro | {purpose}"
    async with h.open() as (_, _, client):
        doc = (
            (await client.post("/api/documents", json={"task": task, "binding": "local"}))
            .raise_for_status()
            .json()
        )
        h.replies.extend([(plan, "stop"), ("Localiza la lista de visitantes en la caja gris.", "stop")])
        await step(client, doc)
        doc = (await edit(client, await read(client, doc), plan)).raise_for_status().json()
        await step(client, doc)
    async with h.open() as (_, _, client):
        answer = f"Anota {requested_fields.replace('el código', 'el código PINO-6')} en el Libro Pino."
        h.replies.append((answer, "stop"))
        (await step(client, await read(client, doc))).raise_for_status()
        sent = h.transport.bodies[-1]["messages"]
        assert sent == h.rendered[-1]
        assert "Record only requested fields" in sent[0]["content"]
        assert "supplied values and destinations" in sent[0]["content"]
        context, excerpt = sent[1]["content"].split("Earlier section excerpts")
        excerpt, brief = excerpt.split("Document brief")
        assignment = sent[0]["content"].split("\n\n", 1)[0].removeprefix("Write only this purpose: ")
        assert "only for continuity" in context and "lista de visitantes" in excerpt
        assert task in brief and assignment.startswith(purpose)
        assert ("nombre" in assignment) == ("nombre" in requested_fields)
        assert (await read(client, doc))["sections"][1]["body"] == answer


@pytest.mark.parametrize("requested_check", [False, True], ids=["location-only", "explicit-permission-check"])
async def test_list_location_does_not_imply_permission_and_explicit_checks_survive_reopen(
    tmp_path, requested_check
):
    h = chat(tmp_path)
    purpose = "Localizar la lista de herramientas."
    task = "La lista de herramientas está en la carpeta violeta. "
    first = "Localiza la lista de herramientas en la carpeta violeta."
    if requested_check:
        task += "Antes de tomar la caja, verifica en la lista el permiso de uso. "
        purpose += " Verificar el permiso de uso antes de tomar la caja."
        first += " Verifica en la lista el permiso de uso antes de tomar la caja."
    task += "Anota el código CAJA-6 en el Libro Sauce. Entrega la caja a la encargada."
    purposes = [purpose, "Anotar el código.", "Entregar la caja."]
    plan = "\n".join(
        f"{title} | {goal}" for title, goal in zip(("Lista", "Registro", "Entrega"), purposes, strict=True)
    )
    bodies = [first, "Anota CAJA-6 en el Libro Sauce.", "Entrega la caja a la encargada."]
    async with h.open() as (_, _, client):
        doc = (
            (await client.post("/api/documents", json={"task": task, "binding": "local"}))
            .raise_for_status()
            .json()
        )
        h.replies.append((plan, "stop"))
        (await step(client, doc)).raise_for_status()
        doc = (await edit(client, await read(client, doc), plan)).raise_for_status().json()
    for position, body in enumerate(bodies, 1):
        async with h.open() as (_, _, client):
            h.replies.append((body, "stop"))
            (await step(client, await read(client, doc))).raise_for_status()
            sent = h.transport.bodies[-1]["messages"]
            assert sent == h.rendered[-1]
            system, user = (m["content"] for m in sent)
            assert system.startswith(f"Write only this purpose: {purposes[position - 1]}\n\n")
            assert user.split("Current purpose: ")[-1].startswith(purposes[position - 1] + "\n")
            assert (
                "A resource's name or location does not establish its contents or an authorization rule" in system
            )
            assert "only when the brief requests it for this purpose" in system
            assert task in user and ("verifica en la lista el permiso" in user) == requested_check
            saved = await read(client, doc)
            assert saved["used"] == position + 1
            assert [part["body"] for part in saved["sections"][:position]] == bodies[:position]
    async with h.open() as (_, _, client):
        saved = await read(client, doc)
        assert saved["state"] == "complete" and saved["used"] == 4
        assert saved["markdown"].count("Verifica") == int(requested_check)
        assert (await client.get(f"/api/documents/{doc['id']}/export/{saved['revision']}")).text == saved[
            "markdown"
        ]


async def test_current_purpose_is_the_system_assignment_while_later_steps_remain_reference(tmp_path):
    h = chat(tmp_path)
    task = (
        "Write a guide for the fictional Larch workshop. Receive brushes in the amber tray. "
        "The register is Book Ash. The batch is LARCH-5. Record the batch before shelving. "
        "Finish by giving the token to the steward."
    )
    purposes = ["Receive the brushes.", "Record the batch before shelving.", "Give the token to the steward."]
    plan = "\n".join(
        f"{title} | {goal}" for title, goal in zip(("Arrival", "Entry", "Transfer"), purposes, strict=True)
    )
    bodies = [
        "Receive the brushes in the amber tray.",
        "Record LARCH-5 in Book Ash before shelving.",
        "Give the token to the steward.",
    ]
    async with h.open() as (_, _, client):
        doc = (
            (await client.post("/api/documents", json={"task": task, "binding": "local"}))
            .raise_for_status()
            .json()
        )
        h.replies.append(("\n".join(reversed(plan.splitlines())), "stop"))
        (await step(client, doc)).raise_for_status()
        doc = (await edit(client, await read(client, doc), plan)).raise_for_status().json()
    for position, body in enumerate(bodies, 1):
        async with h.open() as (_, _, client):
            h.replies.append((body, "stop"))
            (await step(client, await read(client, doc))).raise_for_status()
            sent = h.transport.bodies[-1]["messages"]
            assert sent == h.rendered[-1]
            system, user = (m["content"] for m in sent)
            assert system.split("\n\n", 1)[0] == "Write only this purpose: " + purposes[position - 1]
            assert user.split("Current purpose: ")[-1].startswith(purposes[position - 1] + "\n")
            assert "Do not preview or summarize them, even in future tense" in system
            assert task in user and "<reference>" in user
            for later in purposes[position:]:
                assert later in user and later not in system
            assert (await read(client, doc))["sections"][0]["body"] == bodies[0]
    async with h.open() as (_, _, client):
        saved = await read(client, doc)
        assert saved["state"] == "complete" and saved["used"] == 4
        assert all(saved["markdown"].count(body) == 1 for body in bodies)
        assert (await client.get(f"/api/documents/{doc['id']}/export/{saved['revision']}")).text == saved[
            "markdown"
        ]


@pytest.mark.parametrize("retry_result", ["accepted", "another-heading", "cutoff"])
async def test_heading_retry_uses_counted_feedback_after_reopen(tmp_path, retry_result):
    h = chat(tmp_path, attempts=3 if retry_result == "cutoff" else 2)
    rejected = "## Recepción\n\nRejected draft marker."
    async with h.open() as (_, _, client):
        doc = await start(h, client, "Recepción | Recibir la caja.\nEntrega | Entregar la caja.")
        h.replies.append((rejected, "stop"))
        await step(client, doc)
        first = h.transport.bodies[-1]["messages"]
        assert (await read(client, doc))["pending"] == rejected
    async with h.open() as (store, _, client):
        doc = await read(client, doc)
        assert doc["problem"] == documents.REPEATED_HEADING and doc["actions"] == ["retry"]
        result, finish = {
            "accepted": ("Recibe la caja.", "stop"),
            "another-heading": ("**Recepción**\nOtra respuesta.", "stop"),
            "cutoff": ("Recibe", "length"),
        }[retry_result]
        h.replies.append((result, finish))
        (await step(client, doc, "retry")).raise_for_status()
        corrected = h.transport.bodies[-1]["messages"]
        assert corrected == h.rendered[-1] and corrected != first
        assert "rejected because it printed a section title" in corrected[-1]["content"]
        assert "Rejected draft marker." not in str(corrected)
        assert [
            row[0]
            for row in store._conn.execute(
                "SELECT content FROM messages WHERE turn_id=? AND role='assistant' ORDER BY rowid",
                (store.last_turn(doc["id"]).id,),
            )
        ] == [rejected, result]
        doc = await read(client, doc)
        assert doc["used"] == 3
        if retry_result == "another-heading":
            assert doc["actions"] == [] and doc["problem"] == documents.REPEATED_HEADING
            assert doc["sections"][0]["body"] is None and doc["pending"] == result
            calls = len(h.transport.bodies)
            assert (await step(client, doc, "retry")).status_code == 409 and len(h.transport.bodies) == calls
            return
    async with h.open() as (_, _, client):
        if retry_result == "cutoff":
            h.replies.append((" la caja.", "stop"))
            (await step(client, await read(client, doc), "continue")).raise_for_status()
            sent = h.transport.bodies[-1]["messages"]
            assert sent[:-1] == corrected and sent[-1] == {"role": "assistant", "content": "Recibe"}
        h.replies.append(("Entrega la caja.", "stop"))
        (await step(client, await read(client, doc))).raise_for_status()
        assert "previous draft was rejected" not in str(h.transport.bodies[-1]["messages"])
        saved = await read(client, doc)
        assert (
            saved["state"] == "complete"
            and saved["markdown"] == "## Recepción\n\nRecibe la caja.\n\n## Entrega\n\nEntrega la caja."
        )


async def test_heading_correction_must_fit_before_spending_the_retry(tmp_path, monkeypatch):
    from chat_harness.domain import Exactness, TokenCount

    h = chat(tmp_path, attempts=2)
    async with h.open() as (_, ctl, client):
        doc = await start(h, client)
        h.replies.append(("## Intake\nSave this draft.", "stop"))
        await step(client, doc)
        doc = await read(client, doc)
        count = ctl.adapter("local").count_input

        async def too_large_with_correction(messages):
            if "previous draft was rejected" in messages[-1].content:
                return TokenCount(50000, "fixture", Exactness.ESTIMATE)
            return await count(messages)

        monkeypatch.setattr(ctl.adapter("local"), "count_input", too_large_with_correction)
        calls = len(h.transport.bodies)
        assert (await step(client, doc, "retry")).status_code == 422
        saved = await read(client, doc)
        assert saved["revision"] == doc["revision"] and saved["pending"] == doc["pending"]
        assert saved["used"] == 2 and saved["actions"] == ["retry"] and len(h.transport.bodies) == calls


async def test_create_prepares_an_already_loaded_identified_local_gguf(tmp_path):
    from chat_harness.api import create_app
    from chat_harness.controller import Controller
    from support import adapter_for
    import httpx

    h = chat(tmp_path)
    with ConversationStore.open(h.db, synthetic=True) as store:
        controller = Controller(store, {"local": h.binding}, local_models=h.launcher,
                                make=lambda b: adapter_for(b, h.transport))
        app = create_app(controller, port=8765)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://127.0.0.1:8765") as client:
            response = await client.post("/api/documents", json={"task": TASK, "binding": "local"})
            assert response.status_code == 201, response.text
            cid = response.json()["id"]
            assert store.documents.exists(cid)


@pytest.mark.parametrize("cause", ["budget", "not-running"])
async def test_create_refuses_before_prepare_without_an_enabled_running_launcher(tmp_path, cause, monkeypatch):
    h = chat(tmp_path, budget=0 if cause == "budget" else 6)
    async with h.open() as (_, controller, client):
        async def forbidden_prepare(name):
            raise AssertionError("prepare must not run")

        monkeypatch.setattr(controller, "prepare", forbidden_prepare)
        if cause == "not-running":
            h.launcher.process.returncode = 1
        response = await client.post("/api/documents", json={"task": TASK, "binding": "local"})
        assert response.status_code == 409


async def test_a_document_conversation_cannot_create_an_unreachable_combined_file(tmp_path):
    h = chat(tmp_path)
    async with h.open() as (store, _, client):
        doc = await new(client)
        sources = [
            {"turn_id": "one", "answer_message_id": "a", "block_index": 0},
            {"turn_id": "two", "answer_message_id": "b", "block_index": 0},
        ]
        response = await client.post(f"/api/conversations/{doc['id']}/files",
                                     json={"name": "estanque.html", "sources": sources})
        assert response.status_code == 409
        assert store.combined_files.list(doc["id"]) == []
