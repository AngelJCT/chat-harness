"""E11 paired source-review experiment; run --binding local | report DIR."""

import argparse
import asyncio
from contextlib import ExitStack, closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3

from chat_harness.config import load_config
from chat_harness.domain import ConfigError, new_id
from chat_harness.evaluation.claim_gate import gate_binding
from chat_harness.evaluation.claim_gate_study import correct
from chat_harness.evaluation.completion_adapter import policy
from chat_harness.evaluation.span_adapter import SpanAdapter
from chat_harness.evaluation.completion_study import ROOT, judged_run, write_json
from chat_harness.evaluation.detail_study import MANIFEST, file_hash, validate_settings
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import RuntimeChanged, load_study, save_evidence
from chat_harness.evaluation.minimal_protocol import parse_minimal, protocol as proposal_protocol
from chat_harness.evaluation.records import JsonlWriter, question_snapshot, read_jsonl
from chat_harness.evaluation.span_controls import controls, screen
from chat_harness.evaluation.span_gate import ARMS, SpanController, span_item, review_protocol
from chat_harness.evaluation.run import run_header
from chat_harness.storage.store import ConversationStore

PREVIOUS = Path("evals/runs/2026-11-02-local-minimal-pilot-01")
BASELINE = Path("evals/runs/2026-11-02-local-relations-pilot-01")


def controls_hash():
    return digest(json.dumps([{"question": question_snapshot(c.case.question), "evidence": c.case.evidence_hash,
        "as_of": c.case.as_of.isoformat(), "timezone": c.case.timezone, "proposal": c.proposal.model_dump(),
        "labels": c.labels, "expected": c.expected} for c in controls()], ensure_ascii=False, sort_keys=True))


def check_frozen(header):
    for key in ("implementation_files", "historical_files"):
        for path, sha in header[key].items():
            if file_hash(path) != sha:
                raise ConfigError(f"frozen {key} changed: {path}")


def load_proposals(directory, cases, provenance):
    header = json.loads((directory / "study.json").read_text())
    for key in ("manifest_sha256", "source_run_sha256", "question_set_sha256", "evidence_sha256"):
        if header[key] != provenance[key]:
            raise ConfigError(f"E8 replay provenance changed: {key}")
    check_frozen(header)
    rows = list(read_jsonl(directory / "minimal.jsonl"))[1:]
    if [r["question"]["id"] for r in rows] != [c.question.id for c in cases]:
        raise ConfigError("missing, reordered or duplicate E8 proposals")
    proposals = []
    with closing(sqlite3.connect((directory / "answers.db").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for row, case in zip(rows, cases, strict=True):
            study = row["study"]
            if (row["question"] != question_snapshot(case.question) or not study["runtime_consistent"]
                    or study["source_evidence_sha256"] != case.evidence_hash or study["proposal_protocol"] != "parsed"
                    or study["proposal_protocol_definition"] != proposal_protocol()):
                raise ConfigError("E8 proposal question, source or protocol differs")
            stage = study["stages"][0]
            saved = db.execute("SELECT content FROM messages WHERE attempt_id=? AND role='assistant'",
                               (stage["attempt_id"],)).fetchall()
            if (len(saved) != 1 or digest(saved[0][0]) != stage["raw_output_sha256"] or stage["finish_reason"] != "stop"
                    or stage["status"] != "completed" or stage["phase"] != "proposal"):
                raise ConfigError("E8 raw proposal changed or incomplete")
            proposal = parse_minimal(saved[0][0], [f"S{n}" for n in range(1, len(case.passages)+1)])
            text = proposal.render(case.question.language)
            if text != study["proposal_text"] or digest(text) != study["proposal_sha256"]:
                raise ConfigError("E8 rendered proposal changed")
            proposals.append(proposal)
    return header, proposals


def initial_state():
    return {"status": "started", "control_items": 0, "factual_items": 0, "dispatches": 0}


async def run_phases(controllers, binding, cases, proposals, state, on_item, on_stage, guard=lambda: None):
    entries = (("control", [(c.case, c.proposal, c) for c in controls()]),
               ("factual", [(c, p, None) for c, p in zip(cases, proposals, strict=True)]))
    for cohort, rows in entries:
        for index, (case, proposal, control) in enumerate(rows):
            for arm in (ARMS if index % 2 == 0 else tuple(reversed(ARMS))):
                guard()
                def keep(stage):
                    state["dispatches"] += 1
                    on_stage({**stage, "cohort": cohort})
                item = await span_item(controllers[arm], binding, case, supplied=proposal, on_stage=keep)
                item["study"]["cohort"] = cohort
                if control:
                    item["diagnostic"] = screen(control, item)
                state["control_items" if control else "factual_items"] += 1
                on_item(cohort, arm, item)
                if not item["study"]["runtime_consistent"]:
                    raise RuntimeChanged("runtime drift; remaining source reviews refused")
                guard()
    state["status"] = "comparison_complete_judging_pending"


def run(args):
    args.out.mkdir(parents=True, exist_ok=False)
    spec, cases, provenance = load_study(args.manifest)
    _, proposals = load_proposals(args.previous, cases, provenance)
    old = json.loads((args.baseline / "study.json").read_text())
    check_frozen(old)
    from chat_harness.evaluation.span_development_audit import audit_development
    if not 1 <= len(args.development) <= 3 or len(set(args.development)) != len(args.development):
        raise ConfigError("one to three distinct development versions required")
    development = {str(p): audit_development(p, args.config) for p in args.development}
    if sum(a["dispatches"] for a in development.values()) > 54:
        raise ConfigError("development dispatch ceiling exceeded")
    binding = gate_binding(load_config(args.config).binding(args.binding), spec)
    directory, state = args.out, initial_state()
    save_evidence(directory / "evidence.db", cases)
    save_evidence(directory / "control-evidence.db", [c.case for c in controls()])
    with ExitStack() as stack:
        store = stack.enter_context(ConversationStore.open(directory / "answers.db", synthetic=True))
        control_writer = stack.enter_context(JsonlWriter(directory / "controls.jsonl"))
        stage_writer = stack.enter_context(JsonlWriter(directory / "stages.jsonl"))
        writers = {a: stack.enter_context(JsonlWriter(directory / f"{a}.jsonl")) for a in ARMS}
        controllers = {a: SpanController(store, {binding.name: binding}, review_arm=a, make=SpanAdapter) for a in ARMS}

        async def go():
            try:
                for c in controllers.values():
                    await c.prepare(binding.name)
                identity = controllers["spans"].expected_identity
                if not identity.serves(controllers["baseline"].expected_identity):
                    raise ConfigError("paired runtime differs")
                adapter = controllers["spans"].adapter(binding.name)
                study_id = new_id("spans")
                header = {**run_header(adapter, run_id=study_id, set_path=spec.question_set,
                    set_sha256=provenance["question_set_sha256"], questions=len(cases), repo_root=ROOT),
                    **provenance, "kind": "span_study", "study_id": study_id,
                    "manifest": str(args.manifest), "previous": str(args.previous), "baseline": str(args.baseline),
                    "database": str(directory / "answers.db"), "model_identity": asdict(identity), "model_name": identity.name,
                    "max_attempts_per_turn": 2, "context_policy": asdict(adapter.binding.context_policy()),
                    "inference_policy": policy(), "template_preflight": adapter.preflight,
                    "proposal_protocol_definition": proposal_protocol(), "review_protocols": {a: review_protocol(a) for a in ARMS},
                    "controls_sha256": controls_hash(), "question_ids": [c.question.id for c in cases],
                    "development": development,
                    "control_ids": [c.case.question.id for c in controls()], "memory": "off", "new_search": False,
                    "note": "Fresh reviews of identical E8 minimal proposals and complete evidence. Only review varies. "
                            "Supplied proposals are input; no fictitious proposal calls. Reused cases are not held-out qualification."}
                validate_settings(old, header)
                implementation = dict(old["implementation_files"])
                # Include all prior evaluation modules now reused by this milestone.
                implementation.update({str(p.relative_to(ROOT)): file_hash(p) for p in Path(__file__).parent.glob("focused_*.py")})
                implementation.update({str(p.relative_to(ROOT)): file_hash(p) for p in Path(__file__).parent.glob("span_*.py")})
                header["implementation_files"] = implementation
                header["implementation_sha256"] = digest(json.dumps(implementation, sort_keys=True))
                historical = [args.previous / name for name in ("study.json", "minimal.jsonl", "answers.db", "comparison.json")]
                historical += [Path("evals/runs/2026-11-02-local-focused-pilot-01") / name for name in
                               ("study.json", "comparison.json", "final-validation.json", "answers.db")]
                historical += [args.baseline / "study.json", args.baseline / "relations.jsonl", args.baseline / "answers.db"]
                for path in args.development:
                    historical += [path / name for name in ("study.json", "controls.jsonl", "run-status.json", "answers.db", "evidence.db", "artifact-audit.json")]
                    historical += list((path / "implementation").glob("*.py"))
                historical += [args.manifest, spec.question_set, Path(provenance["source_run"]), Path(provenance["source_database"])]
                header["historical_files"] = {str(p): file_hash(p) for p in historical}
                header["control_source_characters"] = {c.case.question.id: sum(len(p.text) for p in c.case.passages) for c in controls()}
                if any(n < 4000 for n in header["control_source_characters"].values()):
                    raise ConfigError("control source bundles shorter than predeclared")
                old_items = {r["question"]["id"]: r for r in list(read_jsonl(args.baseline / "relations.jsonl"))[1:]}
                for arm, target in controllers.items():
                    for case, proposal in [(c.case, c.proposal) for c in controls()] + list(zip(cases, proposals)):
                        if proposal.decision == "abstain":
                            continue
                        target.case = case
                        pack = await target._stage_pack(binding.name, target.adapter(binding.name).binding.context_policy(), proposal)
                        if arm == "baseline" and case.question.id in old_items:
                            sha = digest(json.dumps([(str(m.role), m.content) for m in pack.messages], ensure_ascii=False))
                            if sha != old_items[case.question.id]["study"]["stages"][0]["prompt_sha256"]:
                                raise ConfigError("baseline review prompt differs from E9")
                with (directory / "experiment-brief.md").open("x") as f:
                    f.write((ROOT / "docs/tickets/E11.md").read_text())
                header["brief_sha256"] = file_hash(directory / "experiment-brief.md")
                write_json(directory / "study.json", header)
                for arm, writer in writers.items():
                    writer.write({**header, "arm": arm, "run_id": f"{study_id}_{arm}", "review_protocol_definition": review_protocol(arm)})
                def on_stage(stage):
                    stage_writer.write(stage)
                    print(f"{stage['arm']} {stage['question_id']}: {stage['status']} {stage['wall_time_s']}s", flush=True)
                def on_item(cohort, arm, item):
                    (control_writer if cohort == "control" else writers[arm]).write(item)
                    print(f"{arm} {item['question']['id']} {item['study']['gate']} "
                          f"check={item.get('diagnostic', {}).get('passed')}", flush=True)
                await run_phases(controllers, binding.name, cases, proposals, state, on_item, on_stage,
                                 lambda: check_frozen(header))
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
    from chat_harness.evaluation.span_audit import audit_run
    result = audit_run(directory)
    runs = {a: judged_run(directory, a) for a in ARMS}
    if runs["baseline"][0]["judge_signature"] != runs["spans"][0]["judge_signature"]:
        raise ConfigError("paired judges differ")
    for arm, (header, items) in runs.items():
        original = list(read_jsonl(directory / f"{arm}.jsonl"))
        if {k: v for k, v in header.items() if k != "judge_signature"} != original[0]:
            raise ConfigError("judged header differs")
        if len(items) != len(original)-1 or any({k: v for k, v in a.items() if k != "judge"} != b
                for a, b in zip(items, original[1:], strict=True)):
            raise ConfigError("judged answers differ")
    pairs = list(zip(runs["baseline"][1], runs["spans"][1], strict=True))
    result.update(reference_correct={a: sum(correct(i) for i in rows) for a, (_, rows) in runs.items()},
        reference_denominator=len(pairs),
        reference_gains=[b["question"]["id"] for a, b in pairs if not correct(a) and correct(b)],
        reference_losses=[b["question"]["id"] for a, b in pairs if correct(a) and not correct(b)],
        source_inspection_required=True)
    result["avoidable_reference_losses"] = [q for q in result["reference_losses"] if q != "es-stable-03"]
    write_json(directory / "comparison.json", result)
    print(json.dumps(result, indent=2))
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--binding", required=True)
    r.add_argument("--config", required=True, type=Path)
    r.add_argument("--out", required=True, type=Path)
    r.add_argument("--manifest", type=Path, default=MANIFEST)
    r.add_argument("--previous", type=Path, default=PREVIOUS)
    r.add_argument("--baseline", type=Path, default=BASELINE)
    r.add_argument("--development", action="append", type=Path, required=True)
    sub.add_parser("report").add_argument("directory", type=Path)
    args = p.parse_args()
    return run(args) if args.command == "run" else report(args.directory)


if __name__ == "__main__":
    raise SystemExit(main())
