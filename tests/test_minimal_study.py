"""E8 experiment ordering and reconstruction using isolated synthetic stores."""

import copy
from dataclasses import asdict
import json
from types import SimpleNamespace

import pytest

from chat_harness.domain import ConfigError
from chat_harness.evaluation import minimal_audit as auditing, minimal_study as command
from chat_harness.evaluation.completion_study import write_json
from chat_harness.evaluation.minimal_controls import controls, screen
from chat_harness.evaluation.minimal_gate import ARMS, proposal_protocol
from chat_harness.evaluation.minimal_protocol import PROPOSE
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import RuntimeChanged, save_evidence
from chat_harness.evaluation.records import JsonlWriter
from chat_harness.evaluation.verdict_protocol import protocol as review_protocol
from chat_harness.storage.store import ConversationStore
from support import Served, transport
from test_completion_control import binding_for_fixture, live_binding, server_for
from test_minimal_gate import controller_for, fixture_proposal


@pytest.mark.anyio
async def test_live_compatible_paired_run_and_payload_reconstruction(tmp_path, llama_provider, monkeypatch):
    first = controls()[0]
    binding = live_binding(llama_provider)
    ordered = [(arm, c) for index, c in enumerate(controls())
               for arm in (ARMS if index % 2 == 0 else tuple(reversed(ARMS)))] + [(a, first) for a in ARMS]
    replies = []
    for arm, control in ordered:
        replies.append(fixture_proposal(arm, control))
        if control.expected == "answer": replies.append("SUPPORTED")
    replies = iter(replies)
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=lambda b: next(replies)))
    state, cs, stages, items = command.initial_state(), [], [], {a: [] for a in ARMS}
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controllers = {a: controller_for(store, binding, t, a) for a in ARMS}
        try:
            for c in controllers.values(): await c.prepare(binding.name)
            header = {"study_id": "synthetic", "question_ids": [first.case.question.id], "binding": binding.name,
                "model_identity": asdict(controllers["baseline"].expected_identity),
                "template_preflight": controllers["baseline"].adapter(binding.name).preflight,
                "review_protocol_definition": review_protocol(), "proposal_protocols": {a: proposal_protocol(a) for a in ARMS},
                "controls_sha256": command.controls_hash(), "manifest": "synthetic",
                "max_output_tokens": binding.execution.max_output_tokens, "attempt_deadline_s": binding.execution.attempt_deadline_s,
                "implementation_files": {}, "implementation_sha256": digest("{}"), "historical_files": {},
                **{k: "fixture" for k in ("manifest_sha256", "source_run_sha256", "question_set_sha256", "evidence_sha256")}}
            def keep(cohort, arm, item): (cs if cohort == "control" else items[arm]).append(item)
            await command.run_phases(controllers, binding.name, [first.case], state, keep, stages.append)
            assert state["control_items"] == 24 and state["factual_items"] == 2
            assert state["dispatches"] == t.count == sum(i["study"]["attempts_used"] for i in cs + items["baseline"] + items["minimal"])
            if not llama_provider.live:
                assert t.count == 40 and all(i["diagnostic"]["passed"] for i in cs)
        finally:
            for c in controllers.values(): await c.shutdown()
    (tmp_path / "experiment-brief.md").write_text("synthetic test plan\n")
    header["brief_sha256"] = command.file_hash(tmp_path / "experiment-brief.md")
    write_json(tmp_path / "study.json", header)
    write_json(tmp_path / "run-status.json", state)
    for filename, rows in (("controls.jsonl", cs), ("stages.jsonl", stages)):
        with JsonlWriter(tmp_path / filename) as w:
            for row in rows: w.write(row)
    runs = {}
    for arm in ARMS:
        h = {**header, "arm": arm, "run_id": f"synthetic_{arm}", "proposal_protocol_definition": proposal_protocol(arm)}
        runs[arm] = h, items[arm]
        with JsonlWriter(tmp_path / f"{arm}.jsonl") as w:
            w.write(h)
            for item in items[arm]: w.write(item)
    save_evidence(tmp_path / "evidence.db", [first.case])
    save_evidence(tmp_path / "control-evidence.db", [c.case for c in controls()])
    monkeypatch.setattr(auditing, "load_study", lambda p: (None, [first.case], {k: "fixture" for k in
        ("manifest_sha256", "source_run_sha256", "question_set_sha256", "evidence_sha256")}))
    monkeypatch.setattr(auditing, "load_config", lambda p: SimpleNamespace(binding=lambda n: binding))
    monkeypatch.setattr(auditing, "gate_binding", lambda b, s: b)
    result = auditing.audit_run(tmp_path)
    assert result["artifact_integrity"] == "passed" and result["local_dispatches"] == t.count
    for change in ("missing", "order", "screen", "header"):
        altered, altered_runs = copy.deepcopy(cs), copy.deepcopy(runs)
        if change == "missing": altered.pop()
        elif change == "order": altered.reverse()
        elif change == "screen": altered[0]["diagnostic"]["passed"] = not altered[0]["diagnostic"]["passed"]
        else: altered_runs["minimal"][0]["proposal_protocol_definition"] = {}
        with pytest.raises(ConfigError): auditing.validate_rows(header, altered, altered_runs)
    altered = copy.deepcopy(cs)
    altered[0]["study"]["stages"][0]["generation_payload_sha256"] = "changed"
    (tmp_path / "controls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in altered))
    with pytest.raises(ConfigError, match="payload"): auditing.audit_run(tmp_path)


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["invalid", "runtime"])
async def test_partial_results_survive_and_runtime_drift_stops_new_calls(tmp_path, monkeypatch, failure):
    cs, served = controls()[:2], Served()
    monkeypatch.setattr(command, "controls", lambda: cs)
    calls = 0
    def reply(body):
        nonlocal calls
        calls += 1
        if calls == 1:
            if failure == "runtime": served.swap("/models/fixture/changed.gguf")
            return "invalid proposal"
        return '{"answer":null,"sources":[]}' if body["messages"][0]["content"] == PROPOSE else '{"decision":"abstain","claims":[]}'
    t = transport(server_for(served=served, reply=reply))
    state, rows, stages = command.initial_state(), [], []
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controllers = {a: controller_for(store, binding_for_fixture(), t, a) for a in ARMS}
        try:
            job = command.run_phases(controllers, "local", [cs[0].case], state,
                lambda cohort, arm, item: rows.append(item), stages.append)
            if failure == "runtime":
                with pytest.raises(RuntimeChanged): await job
                assert state["dispatches"] == t.count == len(rows) == 1
            else:
                await job
                assert state["status"] == "comparison_complete_judging_pending" and len(rows) == 6
                assert rows[0]["study"]["proposal_protocol"] == "invalid_output" and not rows[0]["text"]
            assert all(not c._claimed for c in controllers.values())
            assert state["dispatches"] == t.count == len(stages)
        finally:
            for c in controllers.values(): await c.shutdown()


def test_diagnostic_screen_does_not_credit_failures_or_disputed_optional_numbers():
    c = controls()[0]
    item = {"status": "completed", "text": "The Arlen is the longest river at 430 km. [S1]",
            "study": {"proposal_protocol": "parsed", "review_protocol": "parsed", "gate": {"status": "released"}}}
    assert not screen(c, item)["passed"]
    item["text"] = "Arlen [S1]"
    assert screen(c, item)["passed"]
    item["study"]["review_protocol"] = "invalid_output"
    assert not screen(c, item)["passed"]
    item["study"]["gate"]["status"] = "failed"
    assert not screen(controls()[1], item)["passed"]


def test_existing_directory_is_not_overwritten(tmp_path):
    marker = tmp_path / "marker"
    marker.write_text("keep")
    with pytest.raises(FileExistsError): command.run(SimpleNamespace(out=tmp_path))
    assert marker.read_text() == "keep"
