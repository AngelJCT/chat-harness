"""E5 precondition and artifact integrity tests (synthetic, no live generation)."""

import asyncio
import copy
from dataclasses import asdict
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from chat_harness.domain import ConfigError
from chat_harness.evaluation import completion_study as command
from chat_harness.evaluation.claim_gate import GateController
from chat_harness.evaluation.completion_adapter import CompletionAdapter
from chat_harness.evaluation.completion_canaries import CANARIES
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import StudyManifest
from chat_harness.evaluation.records import JsonlWriter, question_snapshot, read_jsonl
from chat_harness.storage.store import ConversationStore
from test_completion_control import binding_for_fixture, server_for
from support import transport


def baseline_fixture(tmp_path):
    binding, case = binding_for_fixture(), CANARIES[0].case(True)
    spec = StudyManifest(source_run=Path("unused"), question_set=Path("unused"), question_ids=[case.question.id])
    binding = command.gate_binding(binding, spec)
    async def prepare():
        with ConversationStore.open(tmp_path / "baseline.db", synthetic=True) as store:
            controller = GateController(store, {"local": binding}, make=lambda b: CompletionAdapter(
                b, transport=transport(server_for())))
            try:
                await controller.prepare("local")
                controller.case = case
                adapter = controller.adapter("local")
                pack = await controller._stage_pack("local", adapter.binding.context_policy())
                header = {"model_identity": asdict(adapter.identity), "sampling": {"temperature": 0.0, "top_p": 1.0},
                    "context_policy": asdict(adapter.binding.context_policy()), "max_attempts_per_turn": 2,
                    "max_output_tokens": binding.execution.max_output_tokens,
                    "attempt_deadline_s": binding.execution.attempt_deadline_s, "question_set_sha256": "synthetic-set",
                    "source_run_sha256": "synthetic-source", "protocol_version": 1,
                    "question_ids": [case.question.id], "implementation_sha256": "synthetic-code"}
                item = {"question": question_snapshot(case.question), "study": {"runtime_consistent": True,
                    "source_evidence_sha256": case.evidence_hash, "stages": [{"prompt_sha256": digest(json.dumps(
                        [(str(m.role), m.content) for m in pack.messages], ensure_ascii=False))}]}}
                return header, item
            finally:
                await controller.shutdown()
    header, item = asyncio.run(prepare())
    return binding, case, spec, header, item


@pytest.mark.parametrize("changed", ["capacity", "template_sha256", "build", "file_mtime", "gold",
    "source_evidence", "sampling", "max_output_tokens", "attempt_deadline_s", "context_policy", "question_set_sha256"])
def test_comparison_refuses_changed_baseline(tmp_path, changed):
    _, case, _, header, item = baseline_fixture(tmp_path)
    current = copy.deepcopy(header)
    if changed in {"capacity", "template_sha256", "build", "file_mtime"}:
        current["model_identity"][changed] = 4096 if changed == "capacity" else "changed"
    elif changed == "gold":
        item["question"]["gold"] = ["changed"]
    elif changed == "source_evidence":
        item["study"]["source_evidence_sha256"] = "changed"
    else:
        current[changed] = "changed"
    with pytest.raises(ConfigError):
        command.validate_baseline(header, [item], current, [case])


def test_failed_canaries_prevent_pilot_and_preserve_exclusive_artifacts(tmp_path, monkeypatch):
    binding, case, spec, header, item = baseline_fixture(tmp_path)
    baseline = tmp_path / "baseline"
    baseline.mkdir()
    for arm in ("proposal", "guarded"):
        with JsonlWriter(baseline / f"{arm}.jsonl") as writer:
            writer.write(header)
            writer.write(item)
    command.write_json(baseline / "study.json", header)
    manifest = tmp_path / "manifest.toml"
    manifest.write_text("# synthetic fixture")
    provenance = {k: header[k] for k in ("question_set_sha256", "source_run_sha256", "question_ids")}
    monkeypatch.setattr(command, "load_study", lambda path: (spec, [case], provenance))
    monkeypatch.setattr(command, "load_config", lambda path: SimpleNamespace(binding=lambda name: binding))
    monkeypatch.setattr(command, "baseline_protocol_check", lambda *args: None)
    # All fixture reviews say supported: the three wrong-claim controls fail.
    t = transport(server_for())
    monkeypatch.setattr(command, "CompletionAdapter", lambda b: CompletionAdapter(b, transport=t))
    async def forbidden(*args, **kwargs):
        pytest.fail("a failed canary must prevent any pilot dispatch")
    monkeypatch.setattr(command, "completion_item", forbidden)
    args = SimpleNamespace(manifest=manifest, config="unused", binding="local", baseline=baseline, out=tmp_path / "run")
    assert command.run(args) == 3
    state = json.loads((args.out / "run-status.json").read_text())
    assert state["status"] == "canary_failed_pilot_not_started" and state["pilot_dispatches"] == 0
    assert state["canary_dispatches"] == t.count == 6
    results = list(read_jsonl(args.out / "canaries.jsonl"))
    assert sum(r["passed"] for r in results) == 3
    assert len(list(read_jsonl(args.out / "proposal.jsonl"))) == 1
    with ConversationStore.open(args.out / "answers.db", synthetic=True) as store:
        assert all(store.get_turn(r["turn_id"]).attempts == 1 for r in results)
    with pytest.raises(ConfigError, match="incomplete"):
        command.report(args.out)
    with pytest.raises(FileExistsError):
        command.run(args)
    assert t.count == 6
