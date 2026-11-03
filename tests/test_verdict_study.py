"""E6 stop conditions and honest reporting; no fixture score is a measurement."""

import copy
from dataclasses import asdict
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from chat_harness.domain import ConfigError
from chat_harness.evaluation import verdict_study as command
from chat_harness.evaluation.completion_adapter import policy
from chat_harness.evaluation.completion_study import write_json
from chat_harness.evaluation.evidence_study import RuntimeChanged
from chat_harness.evaluation.records import JsonlWriter
from chat_harness.evaluation.verdict_controls import controls
from chat_harness.evaluation.verdict_protocol import Verdict, protocol
from chat_harness.storage.store import ConversationStore
from support import Served, transport
from test_completion_control import binding_for_fixture, live_binding, server_for
from test_verdict_gate import controller_for


@pytest.mark.anyio
async def test_live_compatible_control_gate_then_factual_pair_and_report_validation(tmp_path, llama_provider):
    control = controls()[0]
    replies = iter([c.expected.value for c in controls()] + [control.proposal.model_dump_json(), "SUPPORTED"])
    binding = live_binding(llama_provider)
    t = llama_provider.transport if llama_provider.live else transport(server_for(reply=lambda b: next(replies)))
    control_rows, stages, pairs, state = [], [], [], command.initial_state()
    with ConversationStore.open(tmp_path / "answers.db", synthetic=True) as store:
        controller = controller_for(store, binding, t)
        try:
            result = await command.run_phases(controller, binding.name, [control.case], state,
                control_rows.append, stages.append, pairs.append)
            assert result == 0 and state["controls_passed"]
            assert state["control_dispatches"] == 18 and state["pilot_dispatches"] == 2 and state["pilot_items"] == 1
            assert t.count == 20 and all(r["passed"] for r in control_rows)
            assert state["status"] == "pilot_complete_judging_pending"
            header = {"study_id": "synthetic", "question_ids": [control.case.question.id], "model_name": "fixture",
                "model_identity": asdict(controller.expected_identity), "review_protocol_definition": protocol(),
                "inference_policy": policy(), "controls_sha256": command.controls_hash(),
                "cohorts": {"regression": [control.case.question.id], "new_stable": []}}
            runs = {}
            for arm, item in pairs[0].items():
                item["judge"] = {"status": "judged", "label": "correct"}  # synthetic report fixture, not a hosted call
                runs[arm] = (header, [item])
            command.validate_report_inputs(header, runs, control_rows)
            # The public report must refuse changed semantic/policy/provenance fields.
            for field in ("verdict", "stage_failure", "source", "runtime", "attempts"):
                altered = copy.deepcopy(control_rows)
                if field == "verdict":
                    altered[1]["verdict"] = "SUPPORTED"
                elif field == "stage_failure":
                    altered[0]["stage"]["status"] = "failed"
                elif field == "source":
                    altered[0]["stage"]["sent_evidence_sha256"] = "changed"
                elif field == "runtime":
                    altered[0]["stage"]["template_preflight"]["model_identity"]["build"] = "changed"
                else:
                    altered[0]["attempts_used"] = 0
                with pytest.raises(ConfigError):
                    command.validate_report_inputs(header, runs, altered)
            for field in ("policy", "gate", "missing_item"):
                altered = copy.deepcopy(runs)
                if field == "policy":
                    altered["guarded"][1][0]["study"]["inference_policy"]["chat_template_kwargs"]["enable_thinking"] = True
                elif field == "gate":
                    altered["guarded"][1][0]["study"]["gate"]["status"] = "abstained"
                else:
                    altered["guarded"][1].clear()
                with pytest.raises(ConfigError):
                    command.validate_report_inputs(header, altered, control_rows)
        finally:
            await controller.shutdown()


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["wrong_verdict", "invalid_output", "runtime_change"])
async def test_control_failure_prevents_any_pilot_dispatch_and_keeps_partial_counts(tmp_path, monkeypatch, failure):
    served = Served()
    answers = iter(c.expected.value for c in controls())
    calls = 0
    def response(body):
        nonlocal calls
        calls += 1
        value = next(answers)
        if calls == 2:
            if failure == "runtime_change":
                served.swap("/models/fixture/changed.gguf")
            elif failure == "wrong_verdict":
                value = "SUPPORTED"
            else:
                value = "SUPPORTED because I say so"
        return value
    t = transport(server_for(served=served, reply=response))
    async def forbidden(*args, **kwargs):
        pytest.fail("pilot must not run after a failed control")
    monkeypatch.setattr(command, "verdict_item", forbidden)
    state, rows = command.initial_state(), []
    path = tmp_path / "answers.db"
    with ConversationStore.open(path, synthetic=True) as store:
        controller = controller_for(store, binding_for_fixture(), t)
        try:
            job = command.run_phases(controller, "local", [controls()[0].case], state, rows.append,
                                     lambda s: pytest.fail("unexpected pilot stage"), lambda p: None)
            if failure == "runtime_change":
                with pytest.raises(RuntimeChanged):
                    await job
                assert state["control_dispatches"] == state["controls_recorded"] == t.count == 2
            else:
                assert await job == 3
                assert state["status"] == "controls_failed_pilot_not_started"
                assert state["control_dispatches"] == state["controls_recorded"] == t.count == 18
            assert not state["controls_passed"] and state["pilot_dispatches"] == state["pilot_items"] == 0
            assert not rows[1]["passed"] and not controller._claimed
        finally:
            await controller.shutdown()
    with ConversationStore.open(path, synthetic=True) as store:
        assert all(store.get_turn(r["turn_id"]).attempts == 1 for r in rows)
    write_json(tmp_path / "run-status.json", state)
    with pytest.raises(ConfigError, match="incomplete"):
        command.report(tmp_path)


def test_cli_never_overwrites_a_run_even_before_model_prepare(tmp_path, monkeypatch):
    monkeypatch.setattr(command, "load_study", lambda p: (None, [], {}))
    monkeypatch.setattr(command, "load_config", lambda p: SimpleNamespace(binding=lambda n: binding_for_fixture()))
    monkeypatch.setattr(command, "gate_binding", lambda b, s: b)
    monkeypatch.setattr(command, "baseline_protocol_check", lambda *a: None)
    manifest = tmp_path / "manifest.toml"
    manifest.write_text("# fixture")
    with JsonlWriter(tmp_path / "proposal.jsonl") as f:
        f.write({"implementation_sha256": "fixture"})
    marker = tmp_path / "marker"
    marker.write_text("unchanged")
    args = SimpleNamespace(manifest=manifest, config="unused", binding="local", baseline=tmp_path,
                           completion_baseline=tmp_path, out=tmp_path)
    with pytest.raises(FileExistsError):
        command.run(args)
    assert marker.read_text() == "unchanged"
