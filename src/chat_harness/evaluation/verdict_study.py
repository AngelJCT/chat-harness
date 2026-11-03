"""E6 local evidence-verdict experiment: run --binding local | report DIRECTORY."""

from __future__ import annotations

import argparse
import asyncio
from contextlib import ExitStack
from dataclasses import asdict
import datetime as dt
import json
from pathlib import Path
import statistics
import sys
import tomllib

from chat_harness.config import load_config
from chat_harness.domain import ConfigError, HarnessError, ModelIdentity, new_id
from chat_harness.evaluation.claim_gate import gate_binding
from chat_harness.evaluation.claim_gate_protocol import ARMS, PROTOCOL_VERSION
from chat_harness.evaluation.claim_gate_study import comparison, correct
from chat_harness.evaluation.completion_adapter import CompletionAdapter, policy
from chat_harness.evaluation.completion_study import (
    BASELINE, ROOT, baseline_protocol_check, judged_run, validate_baseline, write_json,
)
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import RuntimeChanged, load_study, save_evidence
from chat_harness.evaluation.records import JsonlWriter, question_snapshot, read_jsonl
from chat_harness.evaluation.run import run_header
from chat_harness.evaluation.verdict_controls import controls, run_control
from chat_harness.evaluation.verdict_gate import VerdictController, verdict_item
from chat_harness.evaluation.verdict_protocol import Verdict, protocol
from chat_harness.storage.store import ConversationStore

COMPLETION_BASELINE = Path("evals/runs/2026-11-02-local-completion-pilot-01")


def controls_hash():
    return digest(json.dumps([{"cohort": c.cohort, "question": question_snapshot(c.case.question),
        "evidence_sha256": c.case.evidence_hash, "as_of": c.case.as_of.isoformat(), "timezone": c.case.timezone,
        "proposal": c.proposal.model_dump(), "expected": c.expected.value} for c in controls()],
        ensure_ascii=False, sort_keys=True))


def initial_state():
    return {"status": "started", "controls_passed": False, "controls_recorded": 0,
            "control_dispatches": 0, "pilot_items": 0, "pilot_dispatches": 0}


async def run_phases(controller, binding, cases, state, on_control, on_stage, on_pair):
    results = []
    for control in controls():
        result = await run_control(controller, binding, control)
        results.append(result)
        state["controls_recorded"] += 1
        state["control_dispatches"] += result["attempts_used"]
        on_control(result)
        if not result["runtime_consistent"]:
            raise RuntimeChanged("runtime changed during controls; pilot refused")
    state["controls_passed"] = len(results) == 18 and all(r["passed"] for r in results)
    if not state["controls_passed"]:
        state["status"] = "controls_failed_pilot_not_started"
        return 3
    for case in cases:
        def keep(stage):
            state["pilot_dispatches"] += 1
            on_stage(stage)
        pair = await verdict_item(controller, binding, case, keep)
        on_pair(pair)
        state["pilot_items"] += 1
        if not pair["guarded"]["study"]["runtime_consistent"]:
            raise RuntimeChanged("runtime changed; partial results retained, comparison refused")
    state["status"] = "pilot_complete_judging_pending"
    return 0


def validate_e5(directory, current):
    previous = json.loads((directory / "study.json").read_text())
    if not ModelIdentity(**previous["model_identity"]).serves(ModelIdentity(**current["model_identity"])):
        raise ConfigError("E5/E6 runtime differs")
    for key in ("sampling", "max_output_tokens", "attempt_deadline_s", "context_policy", "max_attempts_per_turn",
                "inference_policy", "question_ids", "manifest_sha256", "evidence_sha256", "question_set_sha256"):
        if previous.get(key) != current.get(key):
            raise ConfigError(f"E5/E6 {key} differs")
    for file, sha in previous["implementation_files"].items():
        if digest(Path(file).read_text()) != sha:
            raise ConfigError(f"historical E5 implementation changed: {file}")
    records = list(read_jsonl(directory / "canaries.jsonl"))
    regression = [c for c in controls() if c.cohort == "regression"]
    if [r["id"] for r in records] != [c.case.question.id for c in regression]:
        raise ConfigError("E5/E6 regression controls differ")
    for record, control in zip(records, regression, strict=True):
        if (record["stage"]["sent_evidence_sha256"] != control.case.evidence_hash
                or not record["stage"]["runtime_consistent"]):
            raise ConfigError("E5 control source or runtime differs")


def run(args):
    spec, cases, provenance = load_study(args.manifest)
    if "arms" in tomllib.loads(args.manifest.read_text()):
        raise ConfigError("E6 fixes its paired arms; omit arms in the manifest")
    binding = gate_binding(load_config(args.config).binding(args.binding), spec)
    baseline = list(read_jsonl(args.baseline / "proposal.jsonl"))
    baseline_protocol_check(args.baseline, baseline[0]["implementation_sha256"])
    study_id = new_id("verdict")
    directory = args.out or Path("evals/runs") / f"{dt.date.today()}-{binding.name}-{study_id}"
    directory.mkdir(parents=True, exist_ok=False)
    database = directory / "answers.db"
    save_evidence(directory / "evidence.db", cases)
    save_evidence(directory / "control-evidence.db", [c.case for c in controls()])
    state = initial_state()
    with ExitStack() as stack:
        store = stack.enter_context(ConversationStore.open(database, synthetic=True))
        control_writer = stack.enter_context(JsonlWriter(directory / "controls.jsonl"))
        stages = stack.enter_context(JsonlWriter(directory / "stages.jsonl"))
        writers = {arm: stack.enter_context(JsonlWriter(directory / f"{arm}.jsonl")) for arm in ARMS}
        controller = VerdictController(store, {binding.name: binding}, make=CompletionAdapter)

        async def go():
            try:
                await controller.prepare(binding.name)
                adapter = controller.adapter(binding.name)
                actual = adapter.binding
                common = {**run_header(adapter, run_id=study_id, set_path=spec.question_set,
                    set_sha256=provenance["question_set_sha256"], questions=len(cases), repo_root=ROOT),
                    **provenance, "kind": "verdict_study", "study_id": study_id,
                    "protocol_version": PROTOCOL_VERSION, "review_protocol_definition": protocol(),
                    "inference_policy": policy(), "template_preflight": adapter.preflight,
                    "model_identity": asdict(controller.expected_identity), "model_name": controller.expected_identity.name,
                    "max_attempts_per_turn": 2, "context_policy": asdict(actual.context_policy()),
                    "database": str(database), "evidence_database": str(directory / "evidence.db"),
                    "control_evidence_database": str(directory / "control-evidence.db"),
                    "memory": "off", "new_search": False, "baseline": str(args.baseline),
                    "completion_baseline": str(args.completion_baseline), "historical_baseline": True,
                    "controls_sha256": controls_hash(), "control_ids": [c.case.question.id for c in controls()],
                    "note": "E4 proposal protocol; E6 whole-answer verdict; E5 thinking-off policy. "
                    "Historical E4 factual baseline uses a different thinking mode; no isolated causal claim."}
                common["cohorts"] = validate_baseline(baseline[0], baseline[1:], common, cases)
                validate_e5(args.completion_baseline, common)
                implementation = [Path(__file__).with_name(n) for n in (
                    "verdict_study.py", "verdict_protocol.py", "verdict_controls.py", "verdict_gate.py",
                    "completion_study.py", "completion_adapter.py", "completion_canaries.py", "claim_gate.py",
                    "claim_gate_protocol.py", "claim_gate_study.py", "evidence_study.py")]
                implementation.append(Path(__file__).parents[1] / "providers" / "llama_server.py")
                common["implementation_files"] = {str(p.relative_to(ROOT)): digest(p.read_text()) for p in implementation}
                common["implementation_sha256"] = digest(json.dumps(common["implementation_files"], sort_keys=True))
                common["baseline_files"] = {str(folder / name): digest((folder / name).read_text()) for folder, names in (
                    (args.baseline, ("study.json", "proposal.jsonl", "guarded.jsonl")),
                    (args.completion_baseline, ("study.json", "canaries.jsonl", "run-status.json"))) for name in names}
                old = {r["question"]["id"]: r for r in baseline[1:]}
                for case in cases[:len(common["cohorts"]["regression"])]:
                    controller.case = case
                    pack = await controller._stage_pack(binding.name, actual.context_policy())
                    sha = digest(json.dumps([(str(m.role), m.content) for m in pack.messages], ensure_ascii=False))
                    if sha != old[case.question.id]["study"]["stages"][0]["prompt_sha256"]:
                        raise ConfigError("E6 proposal prompt differs from E4")
                write_json(directory / "study.json", {**common, "arms": ARMS, "manifest": str(args.manifest)})
                for arm, writer in writers.items():
                    writer.write({**common, "arm": arm, "run_id": f"{study_id}_{arm}"})

                def on_control(result):
                    control_writer.write(result)
                    print(f"{result['id']}: {result['verdict'] or result['status']}; passed={result['passed']}; "
                        f"{result['stage']['wall_time_s'] if result['stage'] else 'no dispatch'}s", flush=True)

                def on_stage(stage):
                    stages.write(stage)
                    print(f"{stage['question_id']} {stage['phase']}: {stage['status']} {stage['wall_time_s']}s", flush=True)

                def on_pair(pair):
                    for arm, record in pair.items():
                        writers[arm].write(record)
                    print(f"{pair['guarded']['question']['id']} gate={pair['guarded']['study']['gate']['status']}", flush=True)

                return await run_phases(controller, binding.name, cases, state, on_control, on_stage, on_pair)
            except BaseException as exc:
                state.update(status="interrupted_or_failed", error=str(exc))
                raise
            finally:
                await controller.shutdown()
                write_json(directory / "run-status.json", state)

        result = asyncio.run(go())
    print(f"wrote {directory}")
    return result


def validate_report_inputs(header, runs, control_records):
    expected = controls()
    if header.get("review_protocol_definition") != protocol() or header.get("controls_sha256") != controls_hash():
        raise ConfigError("review protocol or controls changed")
    if [r["id"] for r in control_records] != [c.case.question.id for c in expected]:
        raise ConfigError("missing, reordered or unexpected controls")
    for row, control in zip(control_records, expected, strict=True):
        stage = row["stage"]
        if (not row["passed"] or row["verdict"] != control.expected.value or row["expected_verdict"] != control.expected.value
                or row["attempts_used"] != 1 or not row["runtime_consistent"] or row["review_protocol"] != "parsed"
                or not stage or stage["status"] != "completed" or stage["finish_reason"] != "stop"
                or not stage["runtime_consistent"] or stage["sent_evidence_sha256"] != control.case.evidence_hash
                or row["status"] != ("released" if control.expected is Verdict.SUPPORTED else "abstained")):
            raise ConfigError("a required control failed")
    identity = ModelIdentity(**header["model_identity"])
    stages = [r["stage"] for r in control_records]
    for h, items in runs.values():
        if (h.get("review_protocol_definition") != protocol() or h.get("inference_policy") != policy()
                or h.get("cohorts") != header["cohorts"]):
            raise ConfigError("paired protocol/policy/cohorts differ")
        ids = [i["question"]["id"] for i in items]
        if ids != header["question_ids"]:
            raise ConfigError("incomplete or reordered factual arm")
        for item in items:
            study = item["study"]
            if study.get("review_protocol_definition") != protocol() or study.get("inference_policy") != policy():
                raise ConfigError("item protocol or inference policy changed")
            if study.get("review_protocol") == "parsed":
                try:
                    verdict = Verdict(study["review_verdict"])
                except (KeyError, ValueError):
                    raise ConfigError("invalid stored verdict") from None
                if study["gate"]["status"] != ("released" if verdict is Verdict.SUPPORTED else "abstained"):
                    raise ConfigError("gate disagrees with verdict")
            stages.extend(study["stages"])
    for stage in stages:
        preflight = stage.get("template_preflight", {})
        if (stage.get("review_protocol_definition") != protocol() or stage.get("inference_policy") != policy()
                or stage["input_count"]["exactness"] != "estimate" or not preflight.get("passed")
                or preflight.get("inference_policy") != policy()
                or not ModelIdentity(**preflight["model_identity"]).serves(identity)):
            raise ConfigError("stage policy/count/preflight changed")
    comparison(runs)  # Paired turns, source/runtime checks, planned denominator.


def report(directory):
    state = json.loads((directory / "run-status.json").read_text())
    if not state["controls_passed"] or state["status"] != "pilot_complete_judging_pending":
        raise ConfigError("E6 cannot compare an incomplete or failed-control pilot")
    runs = {arm: judged_run(directory, arm) for arm in ARMS}
    header = runs["proposal"][0]
    control_records = list(read_jsonl(directory / "controls.jsonl"))
    validate_report_inputs(header, runs, control_records)
    for file, sha in header["baseline_files"].items():
        if digest(Path(file).read_text()) != sha:
            raise ConfigError("historical baseline changed")
    previous = {arm: judged_run(Path(header["baseline"]), arm) for arm in ARMS}
    if any(h["judge_signature"] != header["judge_signature"] for h, _ in previous.values()):
        raise ConfigError("historical judge differs")
    n = len(header["cohorts"]["regression"])
    lines = ["# E6 whole-answer evidence verdict", "", "All 18 predeclared synthetic controls passed.",
        "E4's factual baseline is historical and used a different thinking mode. E5 never ran factual items.",
        "No isolated causal claim or Q4 qualification follows from this descriptive pilot.", "",
        f"| Regression arm | E4 correct / {n} | E6 correct / {n} |", "| --- | --- | --- |"]
    for arm in ARMS:
        current = [i for i in runs[arm][1] if i["question"]["id"] in header["cohorts"]["regression"]]
        lines.append(f"| {arm} | {sum(map(correct, previous[arm][1]))}/{n} | {sum(map(correct, current))}/{n} |")
    for cohort, ids in header["cohorts"].items():
        subset = {arm: ({**h, "question_ids": ids}, [i for i in items if i["question"]["id"] in ids])
                  for arm, (h, items) in runs.items()}
        lines += ["", comparison(subset).replace("# E4 paired claim-gate pilot", f"## E6 {cohort}")]
        pairs = zip(subset["proposal"][1], subset["guarded"][1], strict=True)
        gains = losses = 0
        for a, b in pairs:
            gains += not correct(a) and correct(b)
            losses += correct(a) and not correct(b)
        lines.append(f"All-cause correct-outcome gains from the gate: {gains}; losses: {losses}.")
    times = [r["stage"]["wall_time_s"] for r in control_records]
    lines += ["", f"Controls: {len(times)} dispatches; summed dispatch/stream time {sum(times):.3f}s, "
              f"median {statistics.median(times):.3f}s. These are separate from factual-pilot cost.", ""]
    with (directory / "comparison.md").open("x", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("run")
    runner.add_argument("--manifest", type=Path, default=Path("evals/factual/completion-pilot.toml"))
    runner.add_argument("--baseline", type=Path, default=BASELINE)
    runner.add_argument("--completion-baseline", type=Path, default=COMPLETION_BASELINE)
    runner.add_argument("--config", default="config.local.toml")
    runner.add_argument("--binding", required=True)
    runner.add_argument("--out", type=Path)
    reporter = commands.add_parser("report")
    reporter.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    try:
        return run(args) if args.command == "run" else report(args.directory)
    except (HarnessError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted; partial records retained", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
