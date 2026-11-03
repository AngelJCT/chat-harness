"""E8 fresh baseline/minimal proposal comparison: run --binding local | report DIR."""

import argparse
import asyncio
from contextlib import ExitStack
from dataclasses import asdict
import json
from pathlib import Path

from chat_harness.config import load_config
from chat_harness.domain import ConfigError, new_id
from chat_harness.evaluation.claim_gate import gate_binding
from chat_harness.evaluation.claim_gate_study import correct
from chat_harness.evaluation.completion_adapter import CompletionAdapter, policy
from chat_harness.evaluation.completion_study import ROOT, judged_run, write_json
from chat_harness.evaluation.detail_study import BASELINE, MANIFEST, file_hash, load_proposals, validate_settings
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import RuntimeChanged, load_study, save_evidence
from chat_harness.evaluation.minimal_controls import controls, screen
from chat_harness.evaluation.minimal_gate import ARMS, MinimalController, minimal_item, proposal_protocol
from chat_harness.evaluation.records import JsonlWriter, question_snapshot, read_jsonl
from chat_harness.evaluation.run import run_header
from chat_harness.evaluation.verdict_protocol import protocol as review_protocol
from chat_harness.storage.store import ConversationStore

PREVIOUS = Path("evals/runs/2026-11-02-local-detail-pilot-01")


def controls_hash():
    return digest(json.dumps([{"question": question_snapshot(c.case.question), "source": c.case.evidence_hash,
        "as_of": c.case.as_of.isoformat(), "timezone": c.case.timezone, "expected": c.expected,
        "aliases": c.aliases, "forbidden_extras": c.forbidden_extras} for c in controls()],
        ensure_ascii=False, sort_keys=True))


def initial_state():
    return {"status": "started", "control_items": 0, "factual_items": 0, "dispatches": 0}


async def run_phases(controllers, binding, cases, state, on_item, on_stage):
    for cohort, entries in (("control", [(c.case, c) for c in controls()]), ("factual", [(c, None) for c in cases])):
        for index, (case, diagnostic) in enumerate(entries):
            for arm in (ARMS if index % 2 == 0 else tuple(reversed(ARMS))):
                def keep(stage):
                    state["dispatches"] += 1
                    on_stage({**stage, "cohort": cohort})
                item = await minimal_item(controllers[arm], binding, case, keep)
                item["study"]["cohort"] = cohort
                if diagnostic:
                    item["diagnostic"] = screen(diagnostic, item)
                state["control_items" if diagnostic else "factual_items"] += 1
                on_item(cohort, arm, item)
                if not item["study"]["runtime_consistent"]:
                    raise RuntimeChanged("runtime changed; remaining comparisons refused")
    state["status"] = "comparison_complete_judging_pending"


def run(args):
    args.out.mkdir(parents=True, exist_ok=False)
    spec, cases, provenance = load_study(args.manifest)
    old, _ = load_proposals(args.baseline, cases, provenance)
    previous = json.loads((args.previous / "study.json").read_text())
    for file, sha in previous["implementation_files"].items():
        if file_hash(file) != sha:
            raise ConfigError(f"historical implementation changed: {file}")
    binding = gate_binding(load_config(args.config).binding(args.binding), spec)
    directory, state = args.out, initial_state()
    save_evidence(directory / "evidence.db", cases)
    save_evidence(directory / "control-evidence.db", [c.case for c in controls()])
    with ExitStack() as stack:
        store = stack.enter_context(ConversationStore.open(directory / "answers.db", synthetic=True))
        control_writer = stack.enter_context(JsonlWriter(directory / "controls.jsonl"))
        stage_writer = stack.enter_context(JsonlWriter(directory / "stages.jsonl"))
        writers = {arm: stack.enter_context(JsonlWriter(directory / f"{arm}.jsonl")) for arm in ARMS}
        controllers = {arm: MinimalController(store, {binding.name: binding}, arm=arm, make=CompletionAdapter) for arm in ARMS}

        async def go():
            try:
                for c in controllers.values():
                    await c.prepare(binding.name)
                identity = controllers["baseline"].expected_identity
                if not identity.serves(controllers["minimal"].expected_identity):
                    raise ConfigError("paired runtime differs")
                adapter = controllers["baseline"].adapter(binding.name)
                study_id = new_id("minimal")
                header = {**run_header(adapter, run_id=study_id, set_path=spec.question_set,
                    set_sha256=provenance["question_set_sha256"], questions=len(cases), repo_root=ROOT),
                    **provenance, "kind": "minimal_study", "study_id": study_id,
                    "manifest": str(args.manifest), "baseline": str(args.baseline), "previous": str(args.previous),
                    "database": str(directory / "answers.db"), "model_identity": asdict(identity),
                    "model_name": identity.name, "max_attempts_per_turn": 2,
                    "context_policy": asdict(adapter.binding.context_policy()), "inference_policy": policy(),
                    "template_preflight": adapter.preflight, "review_protocol_definition": review_protocol(),
                    "proposal_protocols": {arm: proposal_protocol(arm) for arm in ARMS},
                    "controls_sha256": controls_hash(), "question_ids": [c.question.id for c in cases],
                    "control_ids": [c.case.question.id for c in controls()], "memory": "off", "new_search": False,
                    "note": "Fresh proposals under E4 versus E8; identical E6 reviewer, complete evidence and settings. "
                            "One variable, no factorial combination. Reused factual cases are regressions, not held-out qualification."}
                validate_settings(old, header)
                implementation = dict(previous["implementation_files"])
                implementation.update({str(p.relative_to(ROOT)): file_hash(p) for p in Path(__file__).parent.glob("minimal_*.py")})
                header["implementation_files"] = implementation
                header["implementation_sha256"] = digest(json.dumps(implementation, sort_keys=True))
                header["historical_files"] = {str(folder / name): file_hash(folder / name) for folder, names in (
                    (args.baseline, ("study.json", "proposal.jsonl", "answers.db")),
                    (args.previous, ("study.json", "comparison.json"))) for name in names}
                header["control_source_characters"] = {c.case.question.id: sum(len(p.text) for p in c.case.passages) for c in controls()}
                if any(n < 4000 for n in header["control_source_characters"].values()):
                    raise ConfigError("control source bundles shorter than predeclared")
                old_items = {r["question"]["id"]: r for r in list(read_jsonl(args.baseline / "proposal.jsonl"))[1:]}
                for arm, target in controllers.items():
                    for case in [c.case for c in controls()] + list(cases):
                        target.case = case
                        pack = await target._stage_pack(binding.name, target.adapter(binding.name).binding.context_policy())
                        if arm == "baseline" and case.question.id in old_items:
                            sha = digest(json.dumps([(str(m.role), m.content) for m in pack.messages], ensure_ascii=False))
                            if sha != old_items[case.question.id]["study"]["stages"][0]["prompt_sha256"]:
                                raise ConfigError("baseline proposal prompt differs from E6")
                brief = ROOT / "docs/tickets/E8.md"
                with (directory / "experiment-brief.md").open("x") as f:
                    f.write(brief.read_text())
                header["brief_sha256"] = file_hash(directory / "experiment-brief.md")
                write_json(directory / "study.json", header)
                for arm, writer in writers.items():
                    writer.write({**header, "arm": arm, "run_id": f"{study_id}_{arm}",
                                  "proposal_protocol_definition": proposal_protocol(arm)})

                def on_stage(stage):
                    stage_writer.write(stage)
                    print(f"{stage['arm']} {stage['question_id']} {stage['phase']}: {stage['status']} {stage['wall_time_s']}s", flush=True)

                def on_item(cohort, arm, item):
                    (control_writer if cohort == "control" else writers[arm]).write(item)
                    outcome = item.get("diagnostic", {}).get("passed", item["study"]["gate"]["status"])
                    print(f"{arm} {item['question']['id']} outcome={outcome}", flush=True)

                await run_phases(controllers, binding.name, cases, state, on_item, on_stage)
            except BaseException as exc:
                state.update(status="interrupted_or_failed", error=str(exc))
                raise
            finally:
                for c in controllers.values():
                    await c.shutdown()
                write_json(directory / "run-status.json", state)
        asyncio.run(go())
    print(f"wrote {directory}")
    return 0


def report(directory):
    from chat_harness.evaluation.minimal_audit import audit_run
    result = audit_run(directory)
    runs = {arm: judged_run(directory, arm) for arm in ARMS}
    if runs["baseline"][0]["judge_signature"] != runs["minimal"][0]["judge_signature"]:
        raise ConfigError("paired judges differ")
    for arm, (header, items) in runs.items():
        original = list(read_jsonl(directory / f"{arm}.jsonl"))
        if {k: v for k, v in header.items() if k != "judge_signature"} != original[0]:
            raise ConfigError("judged header differs")
        if len(items) != len(original) - 1 or any({k: v for k, v in a.items() if k != "judge"} != b
                for a, b in zip(items, original[1:], strict=True)):
            raise ConfigError("judged answers differ")
    result["reference_correct"] = {arm: sum(correct(i) for i in items) for arm, (_, items) in runs.items()}
    result["reference_denominator"] = len(runs["minimal"][1])
    pairs = list(zip(runs["baseline"][1], runs["minimal"][1], strict=True))
    result["reference_gains"] = [b["question"]["id"] for a, b in pairs if not correct(a) and correct(b)]
    result["reference_losses"] = [b["question"]["id"] for a, b in pairs if correct(a) and not correct(b)]
    result["source_inspection_required"] = True  # Reference grading cannot prove detail support/minimality.
    write_json(directory / "comparison.json", result)
    print(json.dumps(result, indent=2))
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run")
    run_parser.add_argument("--binding", required=True)
    run_parser.add_argument("--config", required=True, type=Path)
    run_parser.add_argument("--out", required=True, type=Path)
    run_parser.add_argument("--manifest", type=Path, default=MANIFEST)
    run_parser.add_argument("--baseline", type=Path, default=BASELINE)
    run_parser.add_argument("--previous", type=Path, default=PREVIOUS)
    sub.add_parser("report").add_argument("directory", type=Path)
    args = p.parse_args()
    return run(args) if args.command == "run" else report(args.directory)


if __name__ == "__main__":
    raise SystemExit(main())
