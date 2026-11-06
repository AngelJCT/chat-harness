"""E11 ordered replay, artifact integrity and historical-proposal containment."""

import copy
from contextlib import closing
from dataclasses import asdict
import json
import sqlite3
from types import SimpleNamespace

import pytest

from chat_harness.domain import ConfigError
from chat_harness.evaluation import span_audit as auditing, span_study as command
from chat_harness.evaluation.completion_study import write_json
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import RuntimeChanged, save_evidence
from chat_harness.evaluation.minimal_protocol import protocol as proposal_protocol
from chat_harness.evaluation.records import JsonlWriter, question_snapshot
from chat_harness.evaluation.span_controls import controls
from chat_harness.evaluation.span_gate import ARMS, review_protocol
from chat_harness.storage.store import ConversationStore
from support import Served, transport
from test_completion_control import binding_for_fixture, live_binding, server_for
from test_span_gate import controller_for, fixture_review


@pytest.mark.anyio
async def test_live_compatible_replay_and_complete_payload_audit(tmp_path, llama_provider, monkeypatch):
    first, binding = controls()[0], live_binding(llama_provider)
    ordered = [(arm, c) for index, c in enumerate(controls())
               for arm in (ARMS if index % 2 == 0 else tuple(reversed(ARMS)))] + [(a, first) for a in ARMS]
    replies = iter(fixture_review(arm, c) for arm, c in ordered)
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=lambda b: next(replies)))
    state, cs, stages, items = command.initial_state(), [], [], {a: [] for a in ARMS}
    provenance = {k: "fixture" for k in ("manifest_sha256", "source_run_sha256", "question_set_sha256", "evidence_sha256")}
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controllers = {a: controller_for(store, binding, t, a) for a in ARMS}
        try:
            for c in controllers.values(): await c.prepare(binding.name)
            header = {"study_id": "synthetic", "question_ids": [first.case.question.id], "binding": binding.name,
                "model_identity": asdict(controllers["baseline"].expected_identity),
                "template_preflight": controllers["baseline"].adapter(binding.name).preflight,
                "review_protocols": {a: review_protocol(a) for a in ARMS}, "proposal_protocol_definition": proposal_protocol(),
                "controls_sha256": command.controls_hash(), "manifest": "synthetic", "previous": "synthetic-e8",
                "max_output_tokens": binding.execution.max_output_tokens, "attempt_deadline_s": binding.execution.attempt_deadline_s,
                "implementation_files": {}, "implementation_sha256": digest("{}"), "historical_files": {}, **provenance}
            def keep(cohort, arm, item): (cs if cohort == "control" else items[arm]).append(item)
            await command.run_phases(controllers, binding.name, [first.case], [first.proposal], state, keep, stages.append)
            assert state["control_items"] == 48 and state["factual_items"] == 2 and state["dispatches"] == t.count == 50
            assert all(not c._claimed for c in controllers.values())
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
        h = {**header, "arm": arm, "run_id": f"synthetic_{arm}", "review_protocol_definition": review_protocol(arm)}
        runs[arm] = h, items[arm]
        with JsonlWriter(tmp_path / f"{arm}.jsonl") as w:
            w.write(h)
            for item in items[arm]: w.write(item)
    save_evidence(tmp_path / "evidence.db", [first.case])
    save_evidence(tmp_path / "control-evidence.db", [c.case for c in controls()])
    monkeypatch.setattr(auditing, "load_study", lambda p: (None, [first.case], provenance))
    monkeypatch.setattr(auditing, "load_proposals", lambda d, c, p: ({}, [first.proposal]))
    monkeypatch.setattr(auditing, "load_config", lambda p: SimpleNamespace(binding=lambda n: binding))
    monkeypatch.setattr(auditing, "gate_binding", lambda b, s: b)
    result = auditing.audit_run(tmp_path)
    assert result["artifact_integrity"] == "passed" and result["local_dispatches"] == 50
    if not llama_provider.live:
        assert result["spans"]["control_checks_passed"] == 24
        assert result["baseline"]["supported_controls_released"] == 12
        assert result["baseline"]["supported_controls_with_relevant_citations"] == 12
    for change in ("missing", "order", "screen", "header"):
        altered, altered_runs = copy.deepcopy(cs), copy.deepcopy(runs)
        if change == "missing": altered.pop()
        elif change == "order": altered.reverse()
        elif change == "screen": altered[0]["diagnostic"]["passed"] = not altered[0]["diagnostic"]["passed"]
        else: altered_runs["spans"][0]["review_protocol_definition"] = {}
        with pytest.raises(ConfigError): auditing.validate_rows(header, altered, altered_runs)
    for change in ("payload", "answer", "label", "proposal", "catalog", "selection", "rejection"):
        altered = copy.deepcopy(cs)
        candidate = next(i for i in altered if i["study"]["arm"] == "spans")
        if change == "payload": candidate["study"]["stages"][0]["generation_payload_sha256"] = "changed"
        elif change == "answer": candidate["text"] = "Unsupported replacement [S1]"
        elif change == "label": candidate["study"]["review_result"]["S4"] = "SUPPORT"
        elif change == "proposal": candidate["study"]["proposal_object_sha256"] = "changed"
        elif change == "catalog": candidate["study"]["span_catalog_sha256"] = "changed"
        elif change == "selection": candidate["study"]["selected_spans"] = {}
        else: candidate["study"]["rejected_support"] = ["S1"]
        (tmp_path / "controls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in altered))
        with pytest.raises(ConfigError): auditing.audit_run(tmp_path)


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["invalid", "runtime", "source_drift"])
async def test_partial_records_survive_and_drift_stops_next_dispatch(tmp_path, monkeypatch, failure):
    cs, served, checks = controls()[:2], Served(), 0
    monkeypatch.setattr(command, "controls", lambda: cs)
    calls = 0
    def reply(body):
        nonlocal calls
        calls += 1
        if failure == "runtime": served.swap("/models/fixture/changed.gguf")
        return "invalid private response"
    def guard():
        nonlocal checks
        checks += 1
        if failure == "source_drift" and checks == 2: raise ConfigError("source drift")
    t = transport(server_for(served=served, reply=reply))
    state, rows, stages = command.initial_state(), [], []
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controllers = {a: controller_for(store, binding_for_fixture(), t, a) for a in ARMS}
        try:
            task = command.run_phases(controllers, "local", [cs[0].case], [cs[0].proposal], state,
                lambda cohort, arm, item: rows.append(item), stages.append, guard)
            if failure != "invalid":
                with pytest.raises(RuntimeChanged if failure == "runtime" else ConfigError): await task
                assert state["dispatches"] == t.count == len(rows) == 1
            else:
                await task
                assert state["status"] == "comparison_complete_judging_pending" and len(rows) == 6
                assert all(i["status"] == "failed" and not i["text"] for i in rows)
            assert all(not c._claimed for c in controllers.values())
            assert state["dispatches"] == t.count == len(stages)
        finally:
            for c in controllers.values(): await c.shutdown()


def test_changed_historical_source_or_code_is_refused(tmp_path):
    f = tmp_path / "frozen"
    f.write_text("original")
    h = {"implementation_files": {str(f): command.file_hash(f)}, "historical_files": {}}
    command.check_frozen(h)
    f.write_text("changed")
    with pytest.raises(ConfigError): command.check_frozen(h)


def test_raw_e8_proposal_must_match_frozen_export(tmp_path):
    c = controls()[0]
    provenance = {k: "synthetic" for k in ("manifest_sha256", "source_run_sha256", "question_set_sha256", "evidence_sha256")}
    write_json(tmp_path / "study.json", {**provenance, "implementation_files": {}, "historical_files": {}})
    raw = json.dumps({"answer": c.proposal.claims[0].text, "sources": c.proposal.claims[0].sources})
    with closing(sqlite3.connect(tmp_path / "answers.db", isolation_level=None)) as db:
        db.execute("CREATE TABLE messages(content TEXT, attempt_id TEXT, role TEXT)")
        db.execute("INSERT INTO messages VALUES(?, 'synthetic', 'assistant')", (raw,))
    text = c.proposal.render(c.case.question.language)
    row = {"record": "item", "question": question_snapshot(c.case.question), "study": {
        "runtime_consistent": True, "source_evidence_sha256": c.case.evidence_hash,
        "proposal_protocol": "parsed", "proposal_protocol_definition": proposal_protocol(),
        "proposal_text": text, "proposal_sha256": digest(text),
        "stages": [{"attempt_id": "synthetic", "raw_output_sha256": digest(raw), "finish_reason": "stop",
                    "status": "completed", "phase": "proposal"}]}}
    with JsonlWriter(tmp_path / "minimal.jsonl") as w:
        w.write({"record": "run"})
        w.write(row)
    _, values = command.load_proposals(tmp_path, [c.case], provenance)
    assert values[0].render("en") == text
    with closing(sqlite3.connect(tmp_path / "answers.db", isolation_level=None)) as db:
        db.execute("UPDATE messages SET content=?", ('{"answer":null,"sources":[]}',))
    with pytest.raises(ConfigError, match="raw proposal"): command.load_proposals(tmp_path, [c.case], provenance)


def test_existing_directory_is_not_overwritten(tmp_path):
    marker = tmp_path / "marker"
    marker.write_text("keep")
    with pytest.raises(FileExistsError): command.run(SimpleNamespace(out=tmp_path))
    assert marker.read_text() == "keep"


@pytest.mark.anyio
async def test_live_compatible_development_version_audit(tmp_path, llama_provider, monkeypatch):
    from chat_harness.evaluation import span_development_audit as dev
    from chat_harness.evaluation.completion_adapter import policy
    from chat_harness.evaluation.span_protocol import REVIEW
    from chat_harness.evaluation.span_gate import span_item
    cs, binding = controls()[:2], live_binding(llama_provider)
    replies = iter(fixture_review("spans", c) for c in cs)
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=lambda b: next(replies)))
    (tmp_path / "implementation").mkdir()
    frozen = tmp_path / "implementation" / "synthetic.py"
    frozen.write_text("# synthetic version snapshot\n")
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            await controller.prepare(binding.name)
            header = {"purpose": "development_only", "binding": binding.name, "frozen_ceiling": 2,
                "inference_policy": policy(), "protocol": review_protocol("spans"), "review_instruction": REVIEW,
                "implementation_files": {"synthetic.py": command.file_hash(frozen)},
                "control_ids": [c.case.question.id for c in cs],
                "source_hashes": {c.case.question.id: c.case.evidence_hash for c in cs},
                "model_identity": asdict(controller.expected_identity),
                "sampling": {"temperature": binding.model.temperature, "top_p": binding.model.top_p},
                "max_output_tokens": binding.execution.max_output_tokens,
                "attempt_deadline_s": binding.execution.attempt_deadline_s}
            rows = []
            for c in cs:
                item = await span_item(controller, binding.name, c.case, supplied=c.proposal)
                item["diagnostic"] = dev.screen(c, item)
                rows.append(item)
        finally:
            await controller.shutdown()
    write_json(tmp_path / "study.json", header)
    write_json(tmp_path / "run-status.json", {"status": "development_complete", "items": 2,
        "dispatches": t.count, "checks_passed": sum(r["diagnostic"]["passed"] for r in rows)})
    with JsonlWriter(tmp_path / "controls.jsonl") as writer:
        for row in rows: writer.write(row)
    save_evidence(tmp_path / "evidence.db", [c.case for c in cs])
    monkeypatch.setattr(dev, "development_controls", lambda: cs)
    monkeypatch.setattr(dev, "load_study", lambda p: (None, [], {}))
    monkeypatch.setattr(dev, "load_config", lambda p: SimpleNamespace(binding=lambda n: binding))
    monkeypatch.setattr(dev, "gate_binding", lambda b, s: b)
    assert dev.audit_development(tmp_path)["dispatches"] == 2
    original = (tmp_path / "controls.jsonl").read_text()
    for change in ("payload", "decision", "snapshot"):
        altered = copy.deepcopy(rows)
        if change == "payload": altered[0]["study"]["stages"][0]["generation_payload_sha256"] = "changed"
        elif change == "decision": altered[0]["text"] = "unsupported replacement"
        else: frozen.write_text("# changed snapshot\n")
        (tmp_path / "controls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in altered))
        with pytest.raises(ConfigError): dev.audit_development(tmp_path)
    (tmp_path / "controls.jsonl").write_text(original)
