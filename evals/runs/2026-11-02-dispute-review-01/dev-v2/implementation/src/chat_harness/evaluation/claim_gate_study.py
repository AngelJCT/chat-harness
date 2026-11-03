"""python -m chat_harness.evaluation.claim_gate_study run | report (E4, opt-in)."""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
import statistics
import sys
import tomllib

from chat_harness.config import load_config
from chat_harness.domain import ConfigError, HarnessError, new_id
from chat_harness.evaluation.claim_gate import GateController, gate_binding, gate_item
from chat_harness.evaluation.claim_gate_protocol import ARMS, PROTOCOL_VERSION
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import RuntimeChanged, load_study, save_evidence
from chat_harness.evaluation.judge import WRONG
from chat_harness.evaluation.records import JsonlWriter, read_jsonl
from chat_harness.evaluation.report import outcome
from chat_harness.evaluation.run import run_header
from chat_harness.policy import destination_of
from chat_harness.storage.store import ConversationStore

REPO_ROOT = Path(__file__).resolve().parents[3]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m chat_harness.evaluation.claim_gate_study")
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("run")
    runner.add_argument("--manifest", type=Path, default=Path("evals/factual/claim-gate-pilot.toml"))
    runner.add_argument("--binding", required=True)
    runner.add_argument("--config", default="config.local.toml")
    runner.add_argument("--out", type=Path)
    report = commands.add_parser("report")
    report.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    try:
        return run(args) if args.command == "run" else report_study(args.directory)
    except (HarnessError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def run(args) -> int:
    # Reuse E3's read-only source validation. E4's paired arms are fixed, not
    # configurable via the legacy manifest's optional arms field.
    spec, cases, provenance = load_study(args.manifest)
    if "arms" in tomllib.loads(args.manifest.read_text()):
        raise ConfigError("E4 fixes its paired arms to proposal/guarded; omit arms in the manifest")
    binding = gate_binding(load_config(args.config).binding(args.binding), spec)
    if binding.llama_server is None or not destination_of(binding).local or not binding.detects:
        raise ConfigError("E4 live runs require a detecting local llama-server binding")
    if binding.execution.evidence_limit_tokens is None:
        raise ConfigError("E4 needs an evidence allowance")
    study_id = new_id("claim_gate")
    directory = args.out or Path("evals/runs") / f"{dt.date.today()}-{binding.name}-{study_id}"
    directory.mkdir(parents=True, exist_ok=False)
    database, evidence_database = directory / "answers.db", directory / "evidence.db"
    save_evidence(evidence_database, cases)
    with ExitStack() as stack:
        writers = {arm: stack.enter_context(JsonlWriter(directory / f"{arm}.jsonl")) for arm in ARMS}
        stages = stack.enter_context(JsonlWriter(directory / "stages.jsonl"))
        store = stack.enter_context(ConversationStore.open(database, synthetic=True))
        controller = GateController(store, {binding.name: binding})

        async def go():
            try:
                await controller.prepare(binding.name)
                controller.expected_identity = controller.identity(binding.name)
                if controller.expected_identity is None:
                    raise ConfigError("llama-server did not provide a runtime identity")
                actual = controller.adapter(binding.name).binding
                implementation = [Path(__file__), Path(__file__).with_name("claim_gate.py"),
                    Path(__file__).with_name("claim_gate_protocol.py"), Path(__file__).with_name("evidence_study.py")]
                common = {"study_id": study_id, "protocol_version": PROTOCOL_VERSION,
                    "model_identity": asdict(controller.expected_identity), "model_name": controller.expected_identity.name,
                    "database": str(database), "evidence_database": str(evidence_database),
                    "max_attempts_per_turn": 2, "context_policy": asdict(actual.context_policy()),
                    "memory": "off", "new_search": False, "order": "proposal then review for each question",
                    "implementation_sha256": digest("\n".join(p.read_text() for p in sorted(implementation))), **provenance}
                with (directory / "study.json").open("x", encoding="utf-8") as f:
                    json.dump({**common, "arms": ARMS, "manifest": str(args.manifest)}, f, indent=2)
                    f.write("\n")
                for arm, writer in writers.items():
                    writer.write({**run_header(controller.adapter(binding.name), run_id=f"{study_id}_{arm}",
                        set_path=spec.question_set, set_sha256=provenance["question_set_sha256"],
                        questions=len(cases), repo_root=REPO_ROOT, arm=arm), **common,
                        "kind": "claim_gate_study", "note": "Paired on one proposal, not independent generations. "
                        "Item wall time includes admission; stage wall time covers dispatch and streaming."})
                for n, case in enumerate(cases, 1):
                    def on_stage(stage):
                        stages.write(stage)
                        print(f"[{n}/{len(cases)}] {case.question.id} {stage['phase']} "
                              f"{stage['status']} {stage['wall_time_s']}s", flush=True)
                    pair = await gate_item(controller, binding.name, case, on_stage)
                    for arm, record in pair.items():
                        writers[arm].write(record)
                    status = pair["guarded"]["study"]["gate"]["status"]
                    print(f"[{n}/{len(cases)}] {case.question.id} gate={status}", flush=True)
                    if not pair["guarded"]["study"]["runtime_consistent"]:
                        raise RuntimeChanged("runtime changed; partial records retained, comparison refused")
            finally:
                await controller.shutdown()

        try:
            asyncio.run(go())
        except KeyboardInterrupt:
            print(f"interrupted; partial records kept in {directory}", file=sys.stderr)
            return 130
    print(f"wrote {directory}")
    return 0


def correct(item: dict) -> bool:
    return bool(item["status"] == "completed" and item["text"].strip() and outcome(item) == {
        "answer": "correct", "abstain": "abstained", "reject_premise": "premise_rejected"
    }[item["question"]["expected"]])


def comparison(runs: dict[str, tuple[dict, list[dict]]]) -> str:
    if set(runs) != set(ARMS):
        raise ConfigError("E4 comparison needs both paired arms")
    first = runs["proposal"][0]
    planned = first["question_ids"]
    keys = ("study_id", "question_ids", "question_set_sha256", "manifest_sha256", "evidence_sha256",
            "model_identity", "sampling", "max_output_tokens", "attempt_deadline_s",
            "max_attempts_per_turn", "implementation_sha256", "judge_signature")
    indexed = {}
    for arm, (header, items) in runs.items():
        if any(header.get(k) != first.get(k) for k in keys):
            raise ConfigError(f"{arm}: study inputs/runtime/settings differ")
        ids = [i["question"]["id"] for i in items]
        if len(ids) != len(set(ids)) or set(ids) - set(planned):
            raise ConfigError(f"{arm}: duplicate or unexpected questions")
        for item in items:
            study = item["study"]
            if not study["runtime_consistent"] or any(not s["runtime_consistent"] or
                s["sent_evidence_sha256"] != study["source_evidence_sha256"] for s in study["stages"]):
                raise ConfigError(f"{arm}: runtime or sent evidence changed")
        indexed[arm] = {i["question"]["id"]: i for i in items}
    pairs = []
    for qid in planned:
        a, b = (indexed[arm].get(qid) for arm in ARMS)
        if a is None or b is None:
            continue
        if a["question"] != b["question"] or any(a["study"].get(k) != b["study"].get(k) for k in
            ("turn_id", "stages", "proposal_sha256", "source_evidence_sha256", "gate")):
            raise ConfigError(f"{qid}: proposal and guarded records are not from the same turn")
        if a["study"]["proposal_sha256"] != digest(a["text"]):
            raise ConfigError(f"{qid}: proposal text changed")
        pairs.append((a, b))
    lines = ["# E4 paired claim-gate pilot", "", f"Model: {first['model_name']}",
        f"Build: {first['model_identity']['build']}", f"Judge: {first.get('judge_signature')}", "",
        f"Complete pairs: {len(pairs)}/{len(planned)}. Each pair shares one proposal, sources and runtime.",
        "Review is a second call to the same model, not independent factual verification.", "",
        "| Arm | Correct / all planned | Recorded | Wrong | Unnecessary abstention (answerable) | Premise rejected | Failures or blank | Invalid protocol |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for arm, (_, items) in runs.items():
        good = sum(correct(i) for i in items)
        wrong = sum(outcome(i) in WRONG for i in items)
        unnecessary = sum(i["question"]["expected"] == "answer" and outcome(i) == "abstained" for i in items)
        rejected = sum(outcome(i) == "premise_rejected" for i in items)
        failures = sum(i["status"] != "completed" or not i["text"].strip() for i in items)
        fields = ("proposal_protocol",) if arm == "proposal" else ("proposal_protocol", "review_protocol")
        invalid = sum(any(i["study"].get(k) == "invalid_output" for k in fields) for i in items)
        lines.append(f"| {arm} | {good}/{len(planned)} | {len(items)} | {wrong} | {unnecessary} | {rejected} | {failures} | {invalid} |")
    withheld = sum(outcome(a) in WRONG and b["study"]["gate"]["status"] == "abstained" for a, b in pairs)
    lost = sum(correct(a) and not correct(b) and b["study"]["gate"]["status"] == "abstained" for a, b in pairs)
    lines += ["", f"Wrong proposals withheld by abstention: {withheld}. Correct proposals lost to abstention: {lost}.",
        "Failure, missing and unjudged items count as not demonstrated correct. Blank output is not abstention.",
        "A generic abstention on a false-premise question is not credited as a premise correction.", "",
        "| Question | Proposal | Guarded | Gate | Attempts |", "| --- | --- | --- | --- | --- |"]
    for qid in planned:
        a, b = (indexed[arm].get(qid) for arm in ARMS)
        lines.append(f"| {qid} | {outcome(a) if a else 'missing'} | {outcome(b) if b else 'missing'} | "
            f"{b['study']['gate']['status'] if b else 'missing'} | {b['study']['attempts_used'] if b else 'unknown'} |")
    stages = [s for i in indexed["guarded"].values() for s in i["study"]["stages"]]
    lines += ["", f"Local dispatches recorded: {len(stages)}. No retry or repair calls."]
    for phase in ("proposal", "review"):
        times = [s["wall_time_s"] for s in stages if s["phase"] == phase]
        if times:
            lines.append(f"- {phase}: {len(times)} calls; total dispatch/stream time {sum(times):.3f}s; "
                         f"median {statistics.median(times):.3f}s.")
    times = [i["wall_time_s"] for i in indexed["guarded"].values()]
    if times:
        lines.append(f"Total paired item wall time (including admission/identity checks): {sum(times):.3f}s.")
    lines += ["", "Typed token usage remains per stage in the records; no estimated count is presented as exact.",
        "Single descriptive pilot, no Q4 qualification. Human spot checks and repetitions remain pending.", ""]
    return "\n".join(lines)


def report_study(directory: Path) -> int:
    runs = {}
    for arm in ARMS:
        records = list(read_jsonl(directory / f"{arm}.judged.jsonl"))
        if len(records) < 2 or records[0].get("kind") != "claim_gate_study" or records[1].get("record") != "judge":
            raise ConfigError(f"{arm}: not a judged E4 arm")
        signature = {k: records[1].get(k) for k in ("judge_binding", "judge_model_id", "judge_sampling")}
        runs[arm] = {**records[0], "judge_signature": signature}, [r for r in records[2:] if r.get("record") == "item"]
    result = comparison(runs)
    path = directory / "comparison.md"
    with path.open("x", encoding="utf-8") as f:
        f.write(result)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
