"""E7 paired experiment controls, replay integrity and artifact reconstruction."""

import copy
from contextlib import closing
from dataclasses import asdict
import json
import sqlite3
from types import SimpleNamespace

import pytest

from chat_harness.domain import ConfigError, ModelIdentity
from chat_harness.evaluation import detail_audit as auditing, detail_study as command
from chat_harness.evaluation.completion_adapter import CompletionAdapter, policy
from chat_harness.evaluation.completion_study import write_json
from chat_harness.evaluation.detail_controls import controls
from chat_harness.evaluation.detail_gate import DetailController
from chat_harness.evaluation.detail_protocol import REVIEW, protocol
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import RuntimeChanged, save_evidence
from chat_harness.evaluation.records import JsonlWriter, question_snapshot
from chat_harness.evaluation.verdict_gate import VerdictController
from chat_harness.storage.store import ConversationStore
from support import transport
from test_completion_control import live_binding, server_for
from test_detail_gate import fixture_audit


@pytest.mark.anyio
async def test_live_compatible_paired_replay_and_artifact_audit(tmp_path, llama_provider, monkeypatch):
    control = controls()[0]
    binding = live_binding(llama_provider)
    e7 = iter([json.dumps(fixture_audit(c)) for c in controls()] + [json.dumps(fixture_audit(control))])
    e6 = iter([c.expected.value for c in controls() if c.cohort == "long"] + [control.expected.value])
    t = llama_provider.transport if llama_provider.live else transport(server_for(
        reply=lambda b: next(e7) if b["messages"][0]["content"] == REVIEW else next(e6)))
    state, control_rows, items = command.initial_state(), [], {"e6": [], "e7": []}
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controllers = {"e6": VerdictController(store, {binding.name: binding}, make=lambda b: CompletionAdapter(b, transport=t)),
                       "e7": DetailController(store, {binding.name: binding}, make=lambda b: CompletionAdapter(b, transport=t))}
        try:
            for c in controllers.values(): await c.prepare(binding.name)
            adapter = controllers["e7"].adapter(binding.name)
            header = {"study_id": "synthetic", "question_ids": [control.case.question.id], "binding": binding.name,
                "model_identity": asdict(controllers["e7"].expected_identity), "inference_policy": policy(),
                "template_preflight": adapter.preflight, "review_protocol_definition": protocol(),
                "controls_sha256": command.controls_hash(), "manifest": "synthetic", "baseline": "synthetic",
                "max_output_tokens": binding.execution.max_output_tokens,
                "attempt_deadline_s": binding.execution.attempt_deadline_s,
                "implementation_files": {}, "implementation_sha256": digest("{}"), "baseline_files": {},
                **{k: "fixture" for k in ("manifest_sha256", "source_run_sha256", "question_set_sha256", "evidence_sha256")}}
            def on_factual(case, row): items[row["arm"]].append(command.factual_item(case, row))
            await command.run_phases(controllers, binding.name, [control.case], [control.proposal], state,
                                     control_rows.append, on_factual)
            assert state["control_rows"] == 66 and state["factual_rows"] == 2
            assert state["dispatches"] == t.count == 68 and all(r["passed"] for r in control_rows)
        finally:
            for c in controllers.values(): await c.shutdown()
    write_json(tmp_path / "study.json", header)
    write_json(tmp_path / "run-status.json", state)
    with JsonlWriter(tmp_path / "controls.jsonl") as writer:
        for row in control_rows: writer.write(row)
    runs = {}
    for arm in ("e6", "e7"):
        h = {**header, "arm": arm, "run_id": f"synthetic_{arm}"}
        runs[arm] = (h, items[arm])
        with JsonlWriter(tmp_path / f"{arm}.jsonl") as writer:
            writer.write(h)
            for item in items[arm]: writer.write(item)
    save_evidence(tmp_path / "evidence.db", [control.case])
    save_evidence(tmp_path / "control-evidence.db", [c.case for c in controls()])
    monkeypatch.setattr(auditing, "load_study", lambda p: (None, [control.case], {k: "fixture" for k in
        ("manifest_sha256", "source_run_sha256", "question_set_sha256", "evidence_sha256")}))
    monkeypatch.setattr(auditing, "load_proposals", lambda *args: ({}, [control.proposal]))
    monkeypatch.setattr(auditing, "load_config", lambda p: SimpleNamespace(binding=lambda n: binding))
    monkeypatch.setattr(auditing, "gate_binding", lambda b, s: b)
    audited = auditing.audit_run(tmp_path)
    assert audited["local_dispatches"] == 68 and audited["artifact_integrity"] == "passed"
    for field in ("missing", "order", "expected", "passed", "header"):
        altered, altered_runs = copy.deepcopy(control_rows), copy.deepcopy(runs)
        if field == "missing": altered.pop()
        elif field == "order": altered.reverse()
        elif field == "expected": altered[0]["expected_verdict"] = "INSUFFICIENT"
        elif field == "passed": altered[0]["passed"] = False
        else: altered_runs["e7"][0]["review_protocol_definition"] = {}
        with pytest.raises(ConfigError): auditing.validate_rows(header, altered, altered_runs)
    # Reconstructed audit refuses raw-payload drift even if summary fields look valid.
    altered = copy.deepcopy(control_rows)
    altered[0]["stage"]["generation_payload_sha256"] = "changed"
    (tmp_path / "controls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in altered))
    with pytest.raises(ConfigError, match="request payload"):
        auditing.audit_run(tmp_path)


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["semantic", "invalid", "runtime"])
async def test_failures_retained_and_runtime_drift_stops_later_diagnostics(tmp_path, monkeypatch, failure):
    # Orchestration unit: no provider or fabricated timing/measurement result.
    cs = controls()[:2]
    monkeypatch.setattr(command, "controls", lambda: cs)
    calls = []
    async def review(controller, binding, case, proposal):
        calls.append(case.question.id)
        return {"id": case.question.id, "status": "failed" if failure == "invalid" else "released",
            "review_protocol": "invalid_output" if failure == "invalid" else "parsed", "verdict": "SUPPORTED",
            "attempts_used": 1, "runtime_consistent": failure != "runtime"}
    monkeypatch.setattr(command, "review_case", review)
    monkeypatch.setattr(command, "baseline_review", review)
    rows, facts, state = [], [], command.initial_state()
    job = command.run_phases({"e6": None, "e7": None}, "fixture", [cs[0].case], [cs[0].proposal], state,
                             rows.append, lambda c, r: facts.append(r))
    if failure == "runtime":
        with pytest.raises(RuntimeChanged): await job
        assert len(calls) == len(rows) == 1 and not facts
    else:
        await job
        assert len(calls) == 4 and len(rows) == len(facts) == 2
        assert not rows[1]["passed"] and state["status"] == "diagnostics_complete_judging_pending"
    assert state["dispatches"] == len(calls)


def test_existing_output_is_not_overwritten(tmp_path):
    marker = tmp_path / "marker"
    marker.write_text("keep")
    with pytest.raises(FileExistsError): command.run(SimpleNamespace(out=tmp_path))
    assert marker.read_text() == "keep"


def test_replay_refuses_changed_raw_proposal_and_settings(tmp_path):
    control = controls()[0]
    case, proposal = control.case, control.proposal
    provenance = {k: "fixture" for k in ("manifest_sha256", "source_run_sha256", "question_set_sha256", "evidence_sha256")}
    header = {**provenance, "implementation_files": {},
        "model_identity": asdict(ModelIdentity("/fixture.gguf", "fixture", 8192, "synthetic")),
        "sampling": {"temperature": 0, "top_p": 1}, "max_output_tokens": 64, "attempt_deadline_s": 5,
        "context_policy": {}, "max_attempts_per_turn": 2, "inference_policy": policy()}
    write_json(tmp_path / "study.json", header)
    with JsonlWriter(tmp_path / "proposal.jsonl") as writer:
        writer.write(header)
        writer.write({"question": question_snapshot(case.question), "status": "completed", "text": proposal.render("en"),
            "study": {"runtime_consistent": True, "source_evidence_sha256": case.evidence_hash, "proposal_protocol": "parsed",
                      "stages": [{"attempt_id": "fixture", "raw_output_sha256": digest(proposal.model_dump_json()), "finish_reason": "stop"}]}})
    with closing(sqlite3.connect(tmp_path / "answers.db", isolation_level=None)) as db:
        db.execute("CREATE TABLE messages (attempt_id TEXT, role TEXT, content TEXT)")
        db.execute("INSERT INTO messages VALUES ('fixture','assistant',?)", (proposal.model_dump_json(),))
    _, proposals = command.load_proposals(tmp_path, [case], provenance)
    assert proposals == [proposal]
    for field in ("sampling", "max_output_tokens", "inference_policy"):
        altered = copy.deepcopy(header)
        altered[field] = None
        with pytest.raises(ConfigError): command.validate_settings(header, altered)
    altered = dict(provenance, evidence_sha256="changed")
    with pytest.raises(ConfigError): command.load_proposals(tmp_path, [case], altered)
    with closing(sqlite3.connect(tmp_path / "answers.db", isolation_level=None)) as db:
        db.execute("UPDATE messages SET content='changed'")
    with pytest.raises(ConfigError, match="raw proposal"):
        command.load_proposals(tmp_path, [case], provenance)
