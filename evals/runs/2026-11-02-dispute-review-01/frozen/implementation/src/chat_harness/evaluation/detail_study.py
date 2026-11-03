"""E7 fixed-proposal reviewer comparison; run --binding local | report DIR."""

from __future__ import annotations

import argparse
import asyncio
from contextlib import ExitStack, closing
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sqlite3

from chat_harness.config import load_config
from chat_harness.domain import ConfigError, ModelIdentity, new_id
from chat_harness.evaluation.claim_gate import gate_binding
from chat_harness.evaluation.claim_gate_protocol import ABSTENTION, parse_proposal
from chat_harness.evaluation.claim_gate_study import correct
from chat_harness.evaluation.completion_adapter import CompletionAdapter, policy
from chat_harness.evaluation.completion_study import ROOT, judged_run, write_json
from chat_harness.evaluation.detail_controls import controls
from chat_harness.evaluation.detail_gate import DetailController, review_case
from chat_harness.evaluation.detail_protocol import protocol
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import RuntimeChanged, load_study, save_evidence
from chat_harness.evaluation.records import JsonlWriter, question_snapshot, read_jsonl, refused_fields
from chat_harness.evaluation.run import run_header
from chat_harness.evaluation.verdict_controls import Control, run_control
from chat_harness.evaluation.verdict_gate import VerdictController
from chat_harness.evaluation.verdict_protocol import Verdict
from chat_harness.storage.store import ConversationStore

BASELINE = Path("evals/runs/2026-11-02-local-verdict-pilot-01")
MANIFEST = Path("evals/factual/completion-pilot.toml")
CONCERNS = {"es-stable-03": "CONTRADICTED", "es-stable-04": "CONTRADICTED", "es-stable-05": "INSUFFICIENT"}


def file_hash(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def controls_hash():
    return digest(json.dumps([{"id": c.case.question.id, "cohort": c.cohort,
        "question": question_snapshot(c.case.question), "source": c.case.evidence_hash,
        "as_of": c.case.as_of.isoformat(), "timezone": c.case.timezone,
        "proposal": c.proposal.model_dump(), "expected": c.expected.value} for c in controls()],
        ensure_ascii=False, sort_keys=True))


def load_proposals(directory, cases, provenance):
    """Read E6 raw proposals locally, validating against its exported record."""
    header = json.loads((directory / "study.json").read_text())
    for key in ("manifest_sha256", "source_run_sha256", "question_set_sha256", "evidence_sha256"):
        if header[key] != provenance[key]:
            raise ConfigError(f"E6 replay provenance changed: {key}")
    for file, sha in header["implementation_files"].items():
        if file_hash(file) != sha:
            raise ConfigError(f"historical implementation changed: {file}")
    rows = list(read_jsonl(directory / "proposal.jsonl"))[1:]
    if [r["question"]["id"] for r in rows] != [c.question.id for c in cases]:
        raise ConfigError("missing, reordered or duplicate E6 proposals")
    proposals = []
    with closing(sqlite3.connect((directory / "answers.db").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for row, case in zip(rows, cases, strict=True):
            study = row["study"]
            if (row["question"] != question_snapshot(case.question) or not study["runtime_consistent"]
                    or study["source_evidence_sha256"] != case.evidence_hash
                    or row["status"] != "completed" or study["proposal_protocol"] != "parsed"):
                raise ConfigError("E6 proposal question, source or status differs")
            stage = study["stages"][0]
            saved = db.execute("SELECT content FROM messages WHERE attempt_id=? AND role='assistant'",
                               (stage["attempt_id"],)).fetchall()
            if len(saved) != 1 or digest(saved[0][0]) != stage["raw_output_sha256"] or stage["finish_reason"] != "stop":
                raise ConfigError("E6 raw proposal changed or incomplete")
            proposal = parse_proposal(saved[0][0], [f"S{n}" for n in range(1, len(case.passages) + 1)])
            if proposal.render(case.question.language) != row["text"]:
                raise ConfigError("E6 rendered proposal changed")
            proposals.append(proposal)
    return header, proposals


def validate_settings(previous, current):
    if not ModelIdentity(**previous["model_identity"]).serves(ModelIdentity(**current["model_identity"])):
        raise ConfigError("E6/E7 runtime differs")
    for key in ("sampling", "max_output_tokens", "attempt_deadline_s", "context_policy",
                "max_attempts_per_turn", "inference_policy"):
        if previous[key] != current[key]:
            raise ConfigError(f"E6/E7 settings differ: {key}")


async def baseline_review(controller, binding, case, proposal):
    if proposal.decision == "abstain":
        return {"record": "review", "id": case.question.id, "verdict": None, "review_protocol": "not_needed",
            "status": "abstained", "text": ABSTENTION[case.question.language], "stage": None,
            "attempts_used": 0, "runtime_consistent": True, "reasons": ["proposal_abstained"],
            "source_evidence_sha256": case.evidence_hash, "proposal_sha256": digest(proposal.model_dump_json())}
    row = await run_control(controller, binding, Control("replay", case, proposal, Verdict.SUPPORTED))
    for key in ("passed", "expected_verdict", "cohort"):
        row.pop(key)
    row.update(record="review", source_evidence_sha256=case.evidence_hash,
               proposal_sha256=digest(proposal.model_dump_json()), text="")
    if row["status"] == "released":
        row["text"] = proposal.render(case.question.language)
    elif row["status"] == "abstained":
        row["text"] = ABSTENTION[case.question.language]
    return row


def initial_state():
    return {"status": "started", "control_rows": 0, "factual_rows": 0, "dispatches": 0}


async def run_phases(controllers, binding, cases, proposals, state, on_control, on_factual):
    async def run_one(arm, case, proposal):
        fn = review_case if arm == "e7" else baseline_review
        row = await fn(controllers[arm], binding, case, proposal)
        row["arm"] = arm
        state["dispatches"] += row["attempts_used"]
        return row

    for index, control in enumerate(controls()):
        arms = ("e7",) if control.cohort == "short" else (("e6", "e7") if index % 2 == 0 else ("e7", "e6"))
        for arm in arms:
            row = await run_one(arm, control.case, control.proposal)
            row.update(cohort=control.cohort, expected_verdict=control.expected.value,
                       passed=row["review_protocol"] == "parsed" and row["verdict"] == control.expected.value)
            state["control_rows"] += 1
            on_control(row)
            if not row["runtime_consistent"]:
                raise RuntimeChanged("runtime drift; remaining diagnostics refused")
    for index, (case, proposal) in enumerate(zip(cases, proposals, strict=True)):
        for arm in (("e6", "e7") if index % 2 == 0 else ("e7", "e6")):
            row = await run_one(arm, case, proposal)
            state["factual_rows"] += 1
            on_factual(case, row)
            if not row["runtime_consistent"]:
                raise RuntimeChanged("runtime drift; remaining diagnostics refused")
    state["status"] = "diagnostics_complete_judging_pending"


def factual_item(case, row):
    # Raw audit/quotes never enter this export or the judge's unchanged prompt.
    return {"record": "item", "question": question_snapshot(case.question),
        **refused_fields(ConfigError("review failed")),
        "status": "completed" if row["text"] else "failed", "text": row["text"],
        "error": None if row["text"] else {"kind": "review_failed", "message": row.get("error", "review failed"),
                                         "http_status": None},
        "wall_time_s": row["stage"]["wall_time_s"] if row["stage"] else 0.0,
        "study": {**row, "semantic_support": "model_assessed_not_verified", "supplied_proposal": True}}


def run(args):
    # Refuse an existing destination before doing any preparation or inference.
    args.out.mkdir(parents=True, exist_ok=False)
    spec, cases, provenance = load_study(args.manifest)
    old, proposals = load_proposals(args.baseline, cases, provenance)
    binding = gate_binding(load_config(args.config).binding(args.binding), spec)
    directory, state = args.out, initial_state()
    save_evidence(directory / "evidence.db", cases)
    save_evidence(directory / "control-evidence.db", [c.case for c in controls()])
    with ExitStack() as stack:
        store = stack.enter_context(ConversationStore.open(directory / "answers.db", synthetic=True))
        control_writer = stack.enter_context(JsonlWriter(directory / "controls.jsonl"))
        writers = {arm: stack.enter_context(JsonlWriter(directory / f"{arm}.jsonl")) for arm in ("e6", "e7")}
        controllers = {"e6": VerdictController(store, {binding.name: binding}, make=CompletionAdapter),
                       "e7": DetailController(store, {binding.name: binding}, make=CompletionAdapter)}

        async def go():
            try:
                for controller in controllers.values():
                    await controller.prepare(binding.name)
                controller = controllers["e7"]
                identity = controller.expected_identity
                if not controllers["e6"].expected_identity.serves(identity):
                    raise ConfigError("paired runtime differs")
                adapter = controller.adapter(binding.name)
                study_id = new_id("detail")
                header = {**run_header(adapter, run_id=study_id, set_path=spec.question_set,
                    set_sha256=provenance["question_set_sha256"], questions=len(cases), repo_root=ROOT),
                    **provenance, "kind": "detail_study", "study_id": study_id,
                    "manifest": str(args.manifest), "baseline": str(args.baseline),
                    "database": str(directory / "answers.db"), "model_identity": asdict(identity),
                    "model_name": identity.name, "max_attempts_per_turn": 2,
                    "context_policy": asdict(adapter.binding.context_policy()), "inference_policy": policy(),
                    "template_preflight": adapter.preflight, "review_protocol_definition": protocol(),
                    "controls_sha256": controls_hash(), "concerns": CONCERNS,
                    "question_ids": [c.question.id for c in cases], "memory": "off", "new_search": False,
                    "note": "Paired reviews of identical supplied proposals. E6 factual cases are reused regressions. "
                            "No new proposal calls, independent semantic verification or Q4 qualification."}
                validate_settings(old, header)
                implementation = dict(old["implementation_files"])
                implementation.update({str(p.relative_to(ROOT)): file_hash(p) for p in
                    Path(__file__).parent.glob("detail_*.py")})
                header["implementation_files"] = implementation
                header["implementation_sha256"] = digest(json.dumps(implementation, sort_keys=True))
                header["baseline_files"] = {str(args.baseline / name): file_hash(args.baseline / name)
                    for name in ("study.json", "proposal.jsonl", "guarded.jsonl", "guarded.judged.jsonl", "answers.db")}
                header["control_source_characters"] = {c.case.question.id: sum(len(p.text) for p in c.case.passages)
                                                        for c in controls()}
                if any(header["control_source_characters"][c.case.question.id] < 4300
                       for c in controls() if c.cohort == "long"):
                    raise ConfigError("long controls are shorter than predeclared")
                # Check ALL packs before generation, with no truncation or retrieval change.
                for target in controllers.values():
                    for case, proposal in ([(c.case, c.proposal) for c in controls()] + list(zip(cases, proposals))):
                        if proposal.decision == "answer":
                            target.case = case
                            await target._stage_pack(binding.name, target.adapter(binding.name).binding.context_policy(), proposal)
                write_json(directory / "study.json", header)
                for arm, writer in writers.items():
                    writer.write({**header, "arm": arm, "run_id": f"{study_id}_{arm}"})

                def on_control(row):
                    control_writer.write(row)
                    print(f"{row['arm']} {row['id']}: {row['verdict'] or row['status']}, passed={row['passed']}", flush=True)

                def on_factual(case, row):
                    writers[row["arm"]].write(factual_item(case, row))
                    print(f"{row['arm']} {row['id']}: {row['verdict'] or row['status']}", flush=True)

                await run_phases(controllers, binding.name, cases, proposals, state, on_control, on_factual)
            except BaseException as exc:
                state.update(status="interrupted_or_failed", error=str(exc))
                raise
            finally:
                for controller in controllers.values():
                    await controller.shutdown()
                write_json(directory / "run-status.json", state)
        asyncio.run(go())
    print(f"wrote {directory}")
    return 0


def report(directory):
    from chat_harness.evaluation.detail_audit import audit_run
    integrity = audit_run(directory)
    runs = {arm: judged_run(directory, arm) for arm in ("e6", "e7")}
    if runs["e6"][0]["judge_signature"] != runs["e7"][0]["judge_signature"]:
        raise ConfigError("paired judge differs")
    for arm, (_, items) in runs.items():
        originals = list(read_jsonl(directory / f"{arm}.jsonl"))[1:]
        if len(items) != len(originals) or any({k: v for k, v in a.items() if k != "judge"} != b
                for a, b in zip(items, originals, strict=True)):
            raise ConfigError("judged records differ from original answers")
    summary = {**integrity, "reference_correct": {arm: sum(correct(i) for i in items)
                                                 for arm, (_, items) in runs.items()},
               "reference_denominator": len(runs["e7"][1])}
    write_json(directory / "comparison.json", summary)
    print(json.dumps(summary, indent=2))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run")
    run_parser.add_argument("--binding", required=True)
    run_parser.add_argument("--config", type=Path, required=True)
    run_parser.add_argument("--out", type=Path, required=True)
    run_parser.add_argument("--manifest", type=Path, default=MANIFEST)
    run_parser.add_argument("--baseline", type=Path, default=BASELINE)
    sub.add_parser("report").add_argument("directory", type=Path)
    args = parser.parse_args()
    return run(args) if args.command == "run" else report(args.directory)


if __name__ == "__main__":
    raise SystemExit(main())
