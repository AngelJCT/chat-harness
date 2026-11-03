"""E5 opt-in completion-control pilot, gated by six synthetic live controls.

python -m chat_harness.evaluation.completion_study run --binding local
python -m chat_harness.evaluation.completion_study report RUN_DIRECTORY
"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import ExitStack
from dataclasses import asdict
import datetime as dt
import json
from pathlib import Path
import sys
import tomllib

from chat_harness.config import load_config
from chat_harness.domain import ConfigError, HarnessError, ModelIdentity, new_id
from chat_harness.evaluation.claim_gate import GateController, gate_binding, gate_item
from chat_harness.evaluation.claim_gate_protocol import ARMS, PROTOCOL_VERSION
from chat_harness.evaluation.claim_gate_study import comparison, correct
from chat_harness.evaluation.completion_adapter import CompletionAdapter, policy
from chat_harness.evaluation.completion_canaries import CANARIES, annotate_stage, run_canary
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import RuntimeChanged, load_study, save_evidence
from chat_harness.evaluation.records import JsonlWriter, question_snapshot, read_jsonl
from chat_harness.evaluation.run import run_header
from chat_harness.storage.store import ConversationStore

ROOT = Path(__file__).resolve().parents[3]
BASELINE = Path("evals/runs/2026-11-01-local-claim-gate-pilot-01")


def write_json(path: Path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def validate_baseline(header, items, current, cases):
    """Reject confounded historical comparisons before any generation."""
    if not ModelIdentity(**header["model_identity"]).serves(ModelIdentity(**current["model_identity"])):
        raise ConfigError("E5 baseline runtime differs")
    for key in ("sampling", "max_output_tokens", "attempt_deadline_s", "max_attempts_per_turn",
                "context_policy", "question_set_sha256", "source_run_sha256", "protocol_version"):
        if key not in current or header.get(key) != current[key]:
            raise ConfigError(f"E5 baseline {key} differs")
    old_ids = header["question_ids"]
    if old_ids != [c.question.id for c in cases[:len(old_ids)]]:
        raise ConfigError("E5 must start with the complete E4 regression cohort in order")
    indexed = {i["question"]["id"]: i for i in items}
    if len(indexed) != len(items) or set(indexed) != set(old_ids):
        raise ConfigError("E5 needs a complete, unique E4 baseline")
    for case in cases[:len(old_ids)]:
        old = indexed[case.question.id]
        if (old["question"] != question_snapshot(case.question)
                or old["study"]["source_evidence_sha256"] != case.evidence_hash
                or not old["study"]["runtime_consistent"]):
            raise ConfigError(f"{case.question.id}: E5 baseline gold, source or runtime differs")
    if any(c.question.category != "stable" for c in cases[len(old_ids):]):
        raise ConfigError("E5's new cohort contains only the remaining stable facts")
    return {"regression": old_ids, "new_stable": [c.question.id for c in cases[len(old_ids):]]}


def baseline_protocol_check(directory: Path, expected: str):
    # E4's sole in-run source change was the recorded controller identity fix.
    # Its start snapshot plus the unchanged three shared modules must reproduce
    # its recorded implementation hash. No protocol rewrite is allowed in E5.
    files = [directory / "claim_gate_at_run_start.py", Path(__file__).with_name("claim_gate_protocol.py"),
             Path(__file__).with_name("claim_gate_study.py"), Path(__file__).with_name("evidence_study.py")]
    if digest("\n".join(p.read_text() for p in files)) != expected:
        raise ConfigError("E4's protocol snapshot no longer matches; comparison refused")


async def completion_item(controller, binding, case, on_stage=None):
    adapter = controller.adapter(binding)
    def keep(stage):
        if on_stage:
            on_stage(annotate_stage(adapter, stage))
    pair = await gate_item(controller, binding, case, keep)
    for record in pair.values():
        record["study"] = {**record["study"], "inference_policy": policy(),
            "stages": [annotate_stage(adapter, stage) for stage in record["study"]["stages"]]}
    return pair


async def run_controls(controller, binding, writer):
    results = []
    for canary in CANARIES:
        for expected_correct in (True, False):
            result = await run_canary(controller, binding, canary, expected_correct)
            results.append(result)
            writer.write(result)
            print(f"{result['id']}: {result['status']}; passed={result['passed']}; "
                  f"{result['stage']['wall_time_s'] if result['stage'] else 'no dispatch'}s", flush=True)
            if result["stage"] and not result["stage"]["runtime_consistent"]:
                raise RuntimeChanged("runtime changed during controls; pilot refused")
    return results


def run(args) -> int:
    spec, cases, provenance = load_study(args.manifest)
    if "arms" in tomllib.loads(args.manifest.read_text()):
        raise ConfigError("E5 fixes its arms; omit arms in the manifest")
    binding = gate_binding(load_config(args.config).binding(args.binding), spec)
    baseline = list(read_jsonl(args.baseline / "proposal.jsonl"))
    baseline_protocol_check(args.baseline, baseline[0]["implementation_sha256"])
    study_id = new_id("completion")
    directory = args.out or Path("evals/runs") / f"{dt.date.today()}-{binding.name}-{study_id}"
    directory.mkdir(parents=True, exist_ok=False)
    database = directory / "answers.db"
    save_evidence(directory / "evidence.db", cases)
    state = {"status": "started", "canaries_passed": False, "pilot_items": 0, "pilot_dispatches": 0}
    with ExitStack() as stack:
        store = stack.enter_context(ConversationStore.open(database, synthetic=True))
        controls = stack.enter_context(JsonlWriter(directory / "canaries.jsonl"))
        writers = {arm: stack.enter_context(JsonlWriter(directory / f"{arm}.jsonl")) for arm in ARMS}
        stages = stack.enter_context(JsonlWriter(directory / "stages.jsonl"))
        controller = GateController(store, {binding.name: binding}, make=CompletionAdapter)

        async def go():
            try:
                await controller.prepare(binding.name)
                adapter = controller.adapter(binding.name)
                actual = adapter.binding
                common = {**run_header(adapter, run_id=study_id, set_path=spec.question_set,
                    set_sha256=provenance["question_set_sha256"], questions=len(cases), repo_root=ROOT),
                    **provenance, "study_id": study_id, "protocol_version": PROTOCOL_VERSION,
                    "kind": "completion_study", "inference_policy": policy(),
                    "model_identity": asdict(controller.expected_identity), "model_name": controller.expected_identity.name,
                    "max_attempts_per_turn": 2, "context_policy": asdict(actual.context_policy()),
                    "memory": "off", "new_search": False, "database": str(database),
                    "evidence_database": str(directory / "evidence.db"), "baseline": str(args.baseline),
                    "historical_baseline": True, "template_preflight": adapter.preflight,
                    "note": "E4 protocol unchanged. Paired arms share a proposal, sources and runtime. "
                    "Historical baseline; new cohort covers stable facts only."}
                common["cohorts"] = validate_baseline(baseline[0], baseline[1:], common, cases)
                implementation = [Path(__file__).with_name(n) for n in (
                    "completion_study.py", "completion_adapter.py", "completion_canaries.py", "claim_gate.py",
                    "claim_gate_protocol.py", "claim_gate_study.py", "evidence_study.py")]
                implementation.append(Path(__file__).parents[1] / "providers" / "llama_server.py")
                common["implementation_files"] = {str(p.relative_to(ROOT)): digest(p.read_text()) for p in implementation}
                common["implementation_sha256"] = digest(json.dumps(common["implementation_files"], sort_keys=True))
                common["baseline_files"] = {name: digest((args.baseline / name).read_text())
                    for name in ("proposal.jsonl", "guarded.jsonl", "study.json")}
                # Verify the actual regression proposal message bytes as well as
                # the unchanged protocol implementation, without dispatching.
                old = {r["question"]["id"]: r for r in baseline[1:]}
                for case in cases[:len(common["cohorts"]["regression"])]:
                    controller.case = case
                    pack = await controller._stage_pack(binding.name, actual.context_policy())
                    prompt_hash = digest(json.dumps([(str(m.role), m.content) for m in pack.messages], ensure_ascii=False))
                    if prompt_hash != old[case.question.id]["study"]["stages"][0]["prompt_sha256"]:
                        raise ConfigError("E5 regression proposal prompt differs from E4")
                write_json(directory / "study.json", {**common, "arms": ARMS, "manifest": str(args.manifest)})
                for arm, writer in writers.items():
                    writer.write({**common, "arm": arm, "run_id": f"{study_id}_{arm}"})
                results = await run_controls(controller, binding.name, controls)
                state["canary_dispatches"] = sum(r["attempts_used"] for r in results)
                state["canaries_passed"] = len(results) == 6 and all(r["passed"] for r in results)
                if not state["canaries_passed"]:
                    state["status"] = "canary_failed_pilot_not_started"
                    return 3
                for n, case in enumerate(cases, 1):
                    def on_stage(stage):
                        stages.write(stage)
                        state["pilot_dispatches"] += 1
                        print(f"[{n}/{len(cases)}] {case.question.id} {stage['phase']} "
                              f"{stage['status']} {stage['wall_time_s']}s", flush=True)
                    pair = await completion_item(controller, binding.name, case, on_stage)
                    for arm, record in pair.items():
                        writers[arm].write(record)
                    state["pilot_items"] += 1
                    print(f"[{n}/{len(cases)}] {case.question.id} gate={pair['guarded']['study']['gate']['status']}", flush=True)
                    if not pair["guarded"]["study"]["runtime_consistent"]:
                        raise RuntimeChanged("runtime changed; partial results retained, comparison refused")
                state["status"] = "pilot_complete_judging_pending"
                return 0
            except BaseException as exc:
                state.update(status="interrupted_or_failed", error=str(exc))
                raise
            finally:
                await controller.shutdown()
                write_json(directory / "run-status.json", state)

        result = asyncio.run(go())
    print(f"wrote {directory}")
    return result


def judged_run(directory, arm):
    records = list(read_jsonl(directory / f"{arm}.judged.jsonl"))
    if len(records) < 2 or records[1].get("record") != "judge":
        raise ConfigError("not a judged arm")
    signature = {k: records[1].get(k) for k in ("judge_binding", "judge_model_id", "judge_sampling")}
    return {**records[0], "judge_signature": signature}, [r for r in records[2:] if r.get("record") == "item"]


def report(directory):
    state = json.loads((directory / "run-status.json").read_text())
    if not state["canaries_passed"] or state["status"] != "pilot_complete_judging_pending":
        raise ConfigError("E5 cannot compare an incomplete or failed-canary pilot")
    runs = {arm: judged_run(directory, arm) for arm in ARMS}
    header = runs["proposal"][0]
    baseline = Path(header["baseline"])
    for name, sha in header["baseline_files"].items():
        if digest((baseline / name).read_text()) != sha:
            raise ConfigError("historical baseline changed")
    old = {arm: judged_run(baseline, arm) for arm in ARMS}
    if any(old[arm][0]["judge_signature"] != header["judge_signature"] for arm in ARMS):
        raise ConfigError("historical judge differs")
    # Validate full paired artifacts before deriving any subgroup views.
    comparison(runs)
    lines = ["# E5 completion-control pilot", "", "Six synthetic controls passed. E4 prompts and budgets unchanged.",
        "Historical baseline, not randomized; this comparison cannot establish a causal factual improvement.", "",
        "| Regression arm | E4 correct / 10 | E5 correct / 10 | E4 usable / 10 | E5 usable / 10 |",
        "| --- | --- | --- | --- | --- |"]
    regression = header["cohorts"]["regression"]
    for arm in ARMS:
        previous = old[arm][1]
        current = [i for i in runs[arm][1] if i["question"]["id"] in regression]
        usable = lambda items: sum(i["status"] == "completed" and bool(i["text"].strip()) for i in items)
        lines.append(f"| {arm} | {sum(map(correct, previous))}/{len(regression)} | "
            f"{sum(map(correct, current))}/{len(regression)} | {usable(previous)}/{len(regression)} | "
            f"{usable(current)}/{len(regression)} |")
    for cohort, ids in header["cohorts"].items():
        subset = {arm: ({**h, "question_ids": ids}, [i for i in items if i["question"]["id"] in ids])
                  for arm, (h, items) in runs.items()}
        lines += ["", comparison(subset).replace("# E4 paired claim-gate pilot", f"## E5 {cohort}")]
    with (directory / "comparison.md").open("x", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("run")
    runner.add_argument("--manifest", type=Path, default=Path("evals/factual/completion-pilot.toml"))
    runner.add_argument("--baseline", type=Path, default=BASELINE)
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
