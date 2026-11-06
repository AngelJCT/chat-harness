"""E3: source isolation, counted dispatches and honest audits.

The provider-facing happy path uses fixture transports and also runs with
--binding=<name>. Deliberate bad-output/network/identity cases stay fixtures.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from chat_harness.context import Pack
from chat_harness.domain import AttemptCeilingReached, ConfigError, Exactness, Message, Role, TokenCount
from chat_harness.evaluation.evidence_protocol import parse_answer
from chat_harness.evaluation.evidence_study import (
    EvidenceCase, RuntimeChanged, StudyController, StudyManifest, load_study, replay_web, save_evidence, study_binding, study_item, study_items,
)
from chat_harness.evaluation.questions import Category, Question, Status
from chat_harness.evaluation.records import JsonlWriter, question_snapshot
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.study import comparison, main
from chat_harness.search.passages import Passage
from chat_harness.search.routing import Route, WebMode
from chat_harness.storage.store import ConversationStore, WebRecord
from support import Served, adapter_for, chunk, fake_llama_server, make_binding, respond, sse, transport


TEXT = "Molybdenum has atomic number 42. Tungsten has chemical symbol W."
QUESTION = Question(id="q1", language="en", category=Category.STABLE,
                    question="What is the atomic number of molybdenum?", gold=["42"], status=Status.CONFIRMED)
CASE = EvidenceCase(QUESTION, (Passage("https://fixture.invalid/elements", "Elements", TEXT, False,
                    "2026-10-27T00:00:00+00:00", None, None),),
                    dt.datetime(2026, 10, 27, tzinfo=dt.timezone.utc), "UTC", "turn_source")


def protocol(**updates):
    data = {"status": "sufficient", "gaps": [], "answer": "Molybdenum has atomic number 42 [S1].",
            "claims": [{"text": "Molybdenum has atomic number 42", "support": [
                {"source": "S1", "quote": "Molybdenum has atomic number 42."}]}]}
    data.update(updates)
    return json.dumps(data)


def reply(body):
    content = body["messages"][-1]["content"]
    if '"claims"' in content:
        return protocol()
    if "Experimental evidence assessment" in content:
        return json.dumps({"status": "sufficient", "gaps": [], "answer": "42 [S1]."})
    return "42 [S1]." if "[S1]" in content else "42."


def fixture_controller(store, *, responder=reply, execution=None, server=None):
    binding = make_binding("local", connection={"base_url": "http://fixture.invalid/v1"},
        llama_server={"base_url": "http://fixture.invalid"},
        execution={"max_attempts_per_turn": 1, "evidence_limit_tokens": 4096, **(execution or {})})
    t = transport(server or fake_llama_server(reply=responder))
    return StudyController(store, {binding.name: binding}, make=lambda b: adapter_for(b, t)), t


def test_quotes_validate_attribution_without_claiming_entailment():
    result = parse_answer(protocol(), "claim_support", {"S1": TEXT})
    assert result.audit["status"] == "parsed"
    assert result.audit["all_claims_have_located_quotes"]
    assert result.audit["claims"][0]["semantic_support"] == "unassessed"
    assert not result.audit["sufficiency_verified"]
    assert TEXT not in json.dumps(result.audit)
    wrong = json.loads(protocol())
    wrong["claims"][0]["support"][0]["source"] = "S2"
    check = parse_answer(json.dumps(wrong), "claim_support", {"S1": TEXT}).audit
    assert check["claims"][0]["quotes"][0]["result"] == "unknown_source"
    wrong["claims"][0]["support"][0] = {"source": "S1", "quote": "Molybdenum has atomic number 43."}
    assert parse_answer(json.dumps(wrong), "claim_support", {"S1": TEXT}).audit["claims"][0]["quotes"][0]["result"] == "quote_not_found"


def test_quote_presence_is_not_semantic_proof_and_missing_claims_are_visible():
    raw = protocol(answer="Tungsten has atomic number 42. Another factual assertion.", claims=[
        {"text": "Tungsten has atomic number 42.", "support": [{"source": "S1", "quote": "Molybdenum has atomic number 42."}]}])
    audit = parse_answer(raw, "claim_support", {"S1": TEXT}).audit
    assert audit["claims"][0]["quotes"][0]["result"] == "quote_found"
    assert audit["semantic_support"] == "unassessed"  # matching digits/quotation never earns "supported"
    assert audit["unmapped_answer_chars"] > 0
    raw = protocol(claims=[{"text": "not in the answer", "support": []}])
    audit = parse_answer(raw, "claim_support", {"S1": TEXT}).audit
    assert not audit["claims"][0]["claim_in_answer"]
    assert not audit["all_claims_have_located_quotes"]


@pytest.mark.parametrize("raw", ["", "looks sufficient", '{"answer":"42"}', '{"status":"sufficient","gaps":[],"answer":42}',
                                     '{"status":"sufficient","gaps":[],"answer":" "}', protocol() + " extra"])
def test_invalid_protocol_is_not_a_success_or_an_abstention(raw):
    result = parse_answer(raw, "sufficiency", {"S1": TEXT})
    assert result.answer == "" and result.audit["status"] == "invalid_output"


def test_wrapped_json_and_unicode_whitespace_preserve_quote_checks():
    raw = protocol(claims=[{"text": "Molybdenum has atomic number 42", "support":[
        {"source": "S1", "quote": "Cafe\u0301\nnumber 42."}]}])
    result = parse_answer("```json\n" + raw + "\n```", "claim_support", {"S1": "Café number 42."})
    assert result.audit["claims"][0]["quotes"][0]["result"] == "quote_found"
    changed = raw.replace("number 42.", "number 42")
    assert parse_answer(changed, "claim_support", {"S1": "Café number 42."}).audit["status"] == "parsed"


@pytest.fixture
async def study_provider(request, llama_provider):
    if llama_provider.live:
        return llama_provider
    t = transport(fake_llama_server(reply=reply))
    binding = make_binding("local", connection={"base_url": "http://fixture.invalid/v1"},
        llama_server={"base_url": "http://fixture.invalid"}, execution={"evidence_limit_tokens": 4096})
    llama_provider.adapter = adapter_for(binding, t)
    llama_provider.transport = t
    return llama_provider


@pytest.mark.anyio
@pytest.mark.parametrize("arm", ["bare", "replay", "sufficiency", "claim_support"])
async def test_study_path_persists_one_attempt_and_frozen_evidence(tmp_path, study_provider, arm):
    spec = StudyManifest(source_run=Path("unused"), question_set=Path("unused"), question_ids=["q1"])
    binding = study_binding(study_provider.adapter.binding, spec)
    study_provider.adapter = adapter_for(binding, study_provider.transport)
    with ConversationStore.open(tmp_path / "study.db", synthetic=True) as store:
        controller = StudyController(store, {binding.name: binding}, make=lambda b: study_provider.adapter)
        gold_sentinel = "FIXTURE_GOLD_NOT_FOR_GENERATION"
        note_sentinel = "FIXTURE_EVALUATION_NOTE_NOT_FOR_GENERATION"
        case = replace(CASE, question=QUESTION.model_copy(update={"gold": [gold_sentinel], "notes": note_sentinel}))
        record = await study_item(controller, binding.name, case, arm)
        assert record["status"] == "completed", record["error"]
        turn = store.get_turn(record["study"]["turn_id"])
        assert turn.attempts == 1 and turn.budget.max_attempts == 1
        assert not store.get_conversation(turn.conversation_id).memory_enabled
        assert record["status"] == "completed", record["error"]
        assert record["text"].strip(), record["study"]["protocol"]
        assert record["study"]["input_count"]["exactness"] in {"exact", "estimate"}
        assert record["study"]["passages_sent"] == (0 if arm == "bare" else 1)
        assert turn.web is None  # replay must not record a new search
        body = study_provider.transport.bodies[-1]
        assert len(body["messages"]) == 1
        assert body["messages"][0]["role"] == "user"
        assert "gold" not in body["messages"][0]["content"]
        assert "Reference:" not in body["messages"][0]["content"]
        assert gold_sentinel not in json.dumps(body)
        assert note_sentinel not in json.dumps(body)
        assert (TEXT in body["messages"][0]["content"]) == (arm != "bare")
        with pytest.raises(AttemptCeilingReached):
            await controller.retry_turn(turn.conversation_id, binding.name)
        await controller.shutdown()


@pytest.mark.anyio
async def test_malformed_output_is_kept_in_database_not_retried_or_exported(tmp_path):
    with ConversationStore.open(tmp_path / "study.db", synthetic=True) as store:
        controller, t = fixture_controller(store, responder=lambda b: "not JSON: " + TEXT)
        record = await study_item(controller, "local", CASE, "claim_support")
        assert record["status"] == "completed" and record["text"] == ""
        assert record["study"]["protocol"]["status"] == "invalid_output"
        assert store.get_turn(record["study"]["turn_id"]).answer_text == "not JSON: " + TEXT
        assert t.count == 1 and TEXT not in json.dumps(record)
        await controller.shutdown()


@pytest.mark.anyio
async def test_interrupted_output_does_not_claim_a_saved_answer_or_retry(tmp_path):
    base = fake_llama_server()
    partial = "partial fixture quotation: " + TEXT

    async def interrupted(request):
        if request.url.path.endswith("/chat/completions"):
            return respond(sse(chunk(partial)))  # Deliberate EOF without a terminal event.
        return await base(request)

    with ConversationStore.open(tmp_path / "study.db", synthetic=True) as store:
        controller, t = fixture_controller(store, server=interrupted)
        record = await study_item(controller, "local", CASE, "claim_support")
        turn = store.get_turn(record["study"]["turn_id"])
        assert record["status"] == "failed" and record["text"] == ""
        assert turn.answer_text is None
        assert record["study"]["raw_output_location"] is None
        assert record["study"]["raw_output_sha256"] == digest(partial)
        assert partial not in json.dumps(record)
        assert t.count == turn.attempts == turn.budget.max_attempts == 1
        await controller.shutdown()


@pytest.mark.anyio
async def test_different_evidence_does_not_silently_fit_a_smaller_arm(tmp_path):
    with ConversationStore.open(tmp_path / "study.db", synthetic=True) as store:
        controller, t = fixture_controller(store, execution={"evidence_limit_tokens": 1})
        record = await study_item(controller, "local", CASE, "claim_support")
        assert record["status"] == "refused" and t.count == 0
        assert not store.last_turn(record["study"]["conversation_id"])
        await controller.shutdown()


@pytest.mark.anyio
async def test_order_is_rotated_and_each_arm_uses_identical_sources(tmp_path):
    cases = [CASE, replace(CASE, question=QUESTION.model_copy(update={"id":"q2"}))]
    with ConversationStore.open(tmp_path / "study.db", synthetic=True) as store:
        controller, t = fixture_controller(store)
        records = [r async for r in study_items(controller, "local", cases, ["replay", "sufficiency", "claim_support"])]
        assert [a for a, r in records] == ["replay", "sufficiency", "claim_support", "sufficiency", "claim_support", "replay"]
        assert len({r["study"]["sent_evidence_sha256"] for a, r in records}) == 1
        assert t.count == 6
        await controller.shutdown()


def source_fixture(tmp_path):
    question_set = tmp_path / "questions.toml"
    text = '\n'.join(['[[question]]', 'id="q1"', 'language="en"', 'category="stable"',
                      'status="confirmed"', f'question={json.dumps(QUESTION.question)}', 'gold=["42"]'])
    question_set.write_text(text)
    database = tmp_path / "source.db"
    binding = make_binding(execution={"evidence_limit_tokens":4096})
    web = replace(replay_web(CASE,"replay"), route=Route(WebMode.ON,True,"fixture","fixture query"),
                  provider_host="search.fixture.invalid",search_status="ok")
    pack = Pack((Message(Role.USER,QUESTION.question),),TokenCount(1,"fixture",Exactness.ESTIMATE),
                binding.context_policy(),0,0,web=web,evidence=CASE.passages)
    with ConversationStore.open(database,synthetic=True) as store:
        cid = store.create_conversation(memory_enabled=False,web_mode="on").id
        turn = store.admit_turn(cid,QUESTION.question,binding,context=pack.policy,web=WebRecord.of(pack),evidence=pack)
        tid = turn.id
    source_run = tmp_path / "source.jsonl"
    with JsonlWriter(source_run) as out:
        out.write({"record":"run","database":str(database),"question_set_sha256":digest(text)})
        out.write({"record":"item","question":question_snapshot(QUESTION),
                   "harness":{"turn_id":tid,"web":vars(WebRecord.of(pack))}})
    manifest=tmp_path / "pilot.toml"
    manifest.write_text(f'source_run={json.dumps(str(source_run))}\nquestion_set={json.dumps(str(question_set))}\nquestion_ids=["q1"]\n')
    return manifest


def test_original_study_evidence_and_questions_are_read_only(tmp_path):
    manifest = source_fixture(tmp_path)
    spec, cases, metadata = load_study(manifest)
    source = Path(metadata["source_database"])
    before = (source.stat().st_size, source.stat().st_mtime_ns)
    assert len(cases) == 1 and cases[0].passages == CASE.passages
    assert all(c.question.status == Status.CONFIRMED for c in cases)
    load_study(manifest)
    assert (source.stat().st_size, source.stat().st_mtime_ns) == before
    saved=tmp_path / "evidence.db"
    save_evidence(saved,cases)
    with closing(sqlite3.connect(saved)) as db:
        row=db.execute("SELECT question_id,alias,passage_json FROM sources").fetchone()
        assert row[:2]==("q1","S1") and json.loads(row[2])["text"]==TEXT
    with pytest.raises(FileExistsError):
        save_evidence(saved,cases)


def test_changed_gold_or_missing_source_snapshot_is_refused(tmp_path):
    manifest=source_fixture(tmp_path)
    spec,cases,metadata=load_study(manifest)
    spec.question_set.write_text(spec.question_set.read_text().replace('gold=["42"]','gold=["43"]'))
    with pytest.raises(ConfigError,match="hashes differ"):
        load_study(manifest)


def test_cli_refuses_existing_run_directory_before_contacting_model(tmp_path,monkeypatch):
    import chat_harness.evaluation.study as command
    manifest=source_fixture(tmp_path)
    binding=make_binding("local",model={"detect":True,"model_id":None,"context_limit_tokens":None},
        connection={"base_url":"http://127.0.0.1:8080/v1"},llama_server={"base_url":"http://127.0.0.1:8080"},
        execution={"evidence_limit_tokens":4096})
    monkeypatch.setattr(command,"load_config",lambda _:SimpleNamespace(binding=lambda _:binding))
    target=tmp_path / "preserve"; target.mkdir(); (target / "marker").write_text("kept")
    assert main(["run","--manifest",str(manifest),"--binding","local","--out",str(target)])==2
    assert (target / "marker").read_text()=="kept"


@pytest.mark.anyio
async def test_runtime_change_before_dispatch_refuses_without_an_attempt(tmp_path):
    served=Served()
    binding=make_binding("local",model={"detect":True,"model_id":None,"context_limit_tokens":None},
        llama_server={"base_url":"http://fixture.invalid"},execution={"max_attempts_per_turn":1,"evidence_limit_tokens":4096})
    t=transport(fake_llama_server(served=served,reply=reply))
    with ConversationStore.open(tmp_path / "study.db",synthetic=True) as store:
        controller=StudyController(store,{"local":binding},make=lambda b:adapter_for(b,t))
        await controller.prepare("local"); controller.expected_identity=controller.identity("local")
        served.swap("/models/fixture/B-Q4_K_M.gguf")
        with pytest.raises(RuntimeChanged):
            await study_item(controller,"local",CASE,"replay")
        assert t.count==0 and not controller._claimed
        await controller.shutdown()


@pytest.mark.anyio
async def test_runtime_change_after_dispatch_keeps_result_and_stops_the_study(tmp_path):
    served=Served()
    binding=make_binding("local",model={"detect":True,"model_id":None,"context_limit_tokens":None},
        llama_server={"base_url":"http://fixture.invalid"},execution={"max_attempts_per_turn":1,"evidence_limit_tokens":4096})
    def swap_on_answer(body):
        served.swap("/models/fixture/B-Q4_K_M.gguf")
        return "42."
    t=transport(fake_llama_server(served=served,reply=swap_on_answer))
    with ConversationStore.open(tmp_path / "study.db",synthetic=True) as store:
        controller=StudyController(store,{"local":binding},make=lambda b:adapter_for(b,t))
        await controller.prepare("local"); controller.expected_identity=controller.identity("local")
        stream=study_items(controller,"local",[CASE],["bare","replay"])
        arm,record=await anext(stream)
        assert record["status"]=="completed" and not record["study"]["runtime_consistent"]
        assert store.get_turn(record["study"]["turn_id"]).attempts==1
        with pytest.raises(RuntimeChanged):
            await anext(stream)
        assert t.count==1
        await controller.shutdown()


def test_jsonl_never_overwrites_results(tmp_path):
    path = tmp_path / "run.jsonl"
    with JsonlWriter(path) as out:
        out.write({"preserve": True})
    with pytest.raises(FileExistsError):
        JsonlWriter(path)
    assert path.read_text() == '{"preserve": true}\n'


def test_report_keeps_failure_and_invalid_outputs_in_all_item_denominators():
    header = {"study_id":"study", "model_name":"fixture", "model_identity":{"build":"fixture"},
              "protocol_version":1, "question_ids":["q1","q2","q3"]}
    def item(qid, label, text="42", protocol_status="not_requested"):
        return {"question":{**question_snapshot(QUESTION), "id":qid}, "status":"completed", "text":text,
                "judge":{"status":"judged", "label":label, "hedged":False},
                "study":{"runtime_consistent":True, "protocol":{"status":protocol_status}}}
    items = [item("q1","correct"), item("q2","abstained"), item("q3","correct","","invalid_output")]
    items[2]["judge"] = {"status":"not_judged","reason":"no answer"}
    result = comparison({"replay":(header,items)})
    assert "| replay | 3/3 | 1/3 | 1/2 |" in result
    assert "| q3 | no_answer_text |" in result
    assert "| 1 | 1 | 1 |" in result
    with pytest.raises(ConfigError):
        comparison({"replay":(header,items),"sufficiency":({**header,"sampling":{"temperature":1}},items)})
