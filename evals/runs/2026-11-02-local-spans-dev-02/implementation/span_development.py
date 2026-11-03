"""E11 bounded development run; saved versions are diagnostics, not qualification."""

import argparse
import asyncio
from dataclasses import asdict
import json
from pathlib import Path

from chat_harness.config import load_config
from chat_harness.domain import ConfigError, ModelIdentity
from chat_harness.evaluation.claim_gate import gate_binding
from chat_harness.evaluation.completion_adapter import policy
from chat_harness.evaluation.span_adapter import SpanAdapter
from chat_harness.evaluation.completion_study import ROOT, write_json
from chat_harness.evaluation.detail_study import file_hash
from chat_harness.evaluation.evidence_study import load_study, save_evidence
from chat_harness.evaluation.span_controls import development_controls, screen
from chat_harness.evaluation.span_gate import SpanController, span_item, review_protocol
from chat_harness.evaluation.span_protocol import REVIEW
from chat_harness.evaluation.records import JsonlWriter
from chat_harness.evaluation.run import run_header
from chat_harness.storage.store import ConversationStore


def run(args):
    args.out.mkdir(parents=True, exist_ok=False)
    controls = development_controls()
    spec, _, provenance = load_study(Path("evals/factual/completion-pilot.toml"))
    binding = gate_binding(load_config(args.config).binding(args.binding), spec)
    previous = json.loads(Path("evals/runs/2026-11-02-local-relations-pilot-01/study.json").read_text())
    files = {str(p): file_hash(p) for p in Path("src/chat_harness/evaluation").glob("span_*.py")}
    snapshot = args.out / "implementation"
    snapshot.mkdir()
    for path in files:
        (snapshot / Path(path).name).write_bytes(Path(path).read_bytes())
    save_evidence(args.out / "evidence.db", [c.case for c in controls])
    state = {"status": "started", "items": 0, "dispatches": 0, "checks_passed": 0}
    with ConversationStore.open(args.out / "answers.db", synthetic=True) as store, JsonlWriter(args.out / "controls.jsonl") as writer:
        controller = SpanController(store, {binding.name: binding}, review_arm="spans", make=SpanAdapter)
        async def go():
            try:
                await controller.prepare(binding.name)
                if not controller.expected_identity.serves(ModelIdentity(**previous["model_identity"])):
                    raise ConfigError("development runtime differs from E9")
                adapter = controller.adapter(binding.name)
                header = {**run_header(adapter, run_id=args.out.name, set_path=spec.question_set,
                    set_sha256=provenance["question_set_sha256"], questions=len(controls), repo_root=ROOT),
                    "purpose": "development_only", "model_identity": asdict(controller.expected_identity),
                    "protocol": review_protocol("spans"), "review_instruction": REVIEW,
                    "template_preflight": adapter.preflight,
                    "inference_policy": policy(), "context_policy": asdict(adapter.binding.context_policy()),
                    "implementation_files": files, "control_ids": [c.case.question.id for c in controls],
                    "source_hashes": {c.case.question.id: c.case.evidence_hash for c in controls},
                    "frozen_ceiling": 2, "new_search": False, "memory": "off"}
                write_json(args.out / "study.json", header)
                for c in controls:
                    if any(file_hash(path) != sha for path, sha in files.items()):
                        raise ConfigError("development implementation changed mid-run")
                    item = await span_item(controller, binding.name, c.case, supplied=c.proposal)
                    item["diagnostic"] = screen(c, item)
                    writer.write(item)
                    state["items"] += 1
                    state["dispatches"] += item["study"]["attempts_used"]
                    state["checks_passed"] += item["diagnostic"]["passed"]
                    print(c.case.question.id, item["study"]["gate"], "pass=", item["diagnostic"]["passed"], flush=True)
                    if not item["study"]["runtime_consistent"]:
                        raise ConfigError("development runtime changed")
                state["status"] = "development_complete"
            except BaseException as exc:
                state.update(status="interrupted_or_failed", error=str(exc))
                raise
            finally:
                await controller.shutdown()
                write_json(args.out / "run-status.json", state)
        asyncio.run(go())
    print(json.dumps(state))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--binding", required=True)
    run(parser.parse_args())
