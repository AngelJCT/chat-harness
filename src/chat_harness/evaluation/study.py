"""python -m chat_harness.evaluation.study run | report -- E3, explicit local experiment."""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import sys
from collections import Counter
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path

from chat_harness.config import load_config
from chat_harness.domain import ConfigError, HarnessError, new_id
from chat_harness.evaluation.evidence_protocol import PROTOCOL_VERSION, digest
from chat_harness.evaluation.evidence_study import StudyController, load_study, save_evidence, study_binding, study_items
from chat_harness.evaluation.records import JsonlWriter, read_jsonl
from chat_harness.evaluation.report import outcome, summarize
from chat_harness.evaluation.run import run_header
from chat_harness.policy import destination_of
from chat_harness.storage.store import ConversationStore

REPO_ROOT = Path(__file__).resolve().parents[3]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m chat_harness.evaluation.study")
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("run", help="run the predeclared local pilot on frozen E2 evidence")
    runner.add_argument("--manifest", type=Path, default=Path("evals/factual/evidence-pilot.toml"))
    runner.add_argument("--binding", required=True)
    runner.add_argument("--config", default="config.local.toml")
    runner.add_argument("--out", type=Path, help="a new directory (never reused or overwritten)")
    report = commands.add_parser("report", help="compare the study's judged arm files")
    report.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return run(args)
        return report_study(args.directory)
    except (HarnessError, FileExistsError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def run(args) -> int:
    spec, cases, provenance = load_study(args.manifest)
    binding = study_binding(load_config(args.config).binding(args.binding), spec)
    if binding.llama_server is None or not destination_of(binding).local or not binding.detects:
        raise ConfigError("E3 live runs require a detecting local llama-server binding")
    if binding.execution.evidence_limit_tokens is None:
        raise ConfigError("E3 needs an evidence allowance")
    study_id = new_id("evidence")
    directory = args.out or Path("evals/runs") / f"{dt.date.today()}-{binding.name}-{study_id}"
    directory.mkdir(parents=True, exist_ok=False)
    database = directory / "answers.db"
    evidence_database = directory / "evidence.db"
    save_evidence(evidence_database, cases)
    # Reject accidental overwrite before touching a database or starting a generation.
    with ExitStack() as stack:
        writers = {arm: stack.enter_context(JsonlWriter(directory / f"{arm}.jsonl")) for arm in spec.arms}
        store = stack.enter_context(ConversationStore.open(database, synthetic=True))
        controller = StudyController(store, {binding.name: binding})

        async def go():
            try:
                await controller.prepare(binding.name)
                controller.expected_identity = controller.identity(binding.name)
                if controller.expected_identity is None:
                    raise ConfigError("llama-server did not provide a runtime identity")
                actual = controller.adapter(binding.name).binding
                common = {
                    "study_id": study_id, "protocol_version": PROTOCOL_VERSION,
                    "model_identity": asdict(controller.expected_identity),
                    "model_name": controller.expected_identity.name,
                    "database": str(database), "max_attempts_per_turn": 1,
                    "evidence_database": str(evidence_database),
                    "context_policy": asdict(actual.context_policy()), "memory": "off",
                    "new_search": False, "order": "rotate arms by question index", **provenance,
                    "implementation_sha256": digest("\n".join(p.read_text() for p in sorted(
                        (Path(__file__).parent).glob("evidence_*.py")))),
                }
                with (directory / "study.json").open("x", encoding="utf-8") as f:
                    json.dump({**common, "arms": spec.arms, "manifest": str(args.manifest)}, f, indent=2)
                    f.write("\n")
                for arm, writer in writers.items():
                    writer.write({**run_header(controller.adapter(binding.name), run_id=f"{study_id}_{arm}",
                        set_path=spec.question_set, set_sha256=provenance["question_set_sha256"],
                        questions=len(cases), repo_root=REPO_ROOT, arm=arm),
                        **common, "kind": "evidence_study", "note": "wall_time_s includes counting and generation; no new search"})
                done = 0
                async for arm, record in study_items(controller, binding.name, cases, spec.arms):
                    writers[arm].write(record)
                    done += 1
                    protocol = record["study"].get("protocol", {}).get("status", "not_dispatched")
                    print(f"[{done}/{len(cases) * len(spec.arms)}] {arm} {record['question']['id']} "
                          f"{record['status']} {protocol} {record['wall_time_s']}s", flush=True)
            finally:
                await controller.shutdown()

        try:
            asyncio.run(go())
        except KeyboardInterrupt:
            print(f"interrupted; partial records kept in {directory}", file=sys.stderr)
            return 130
    print(f"wrote {directory}")
    return 0


def metric(numerator: int, denominator: int) -> str:
    return f"{numerator}/{denominator}" if denominator else "n/a (0 scored)"


def comparison(runs: dict[str, tuple[dict, list[dict]]]) -> str:
    if not runs:
        raise ConfigError("no judged study arms")
    first = next(iter(runs.values()))[0]
    invariant_keys = ("study_id", "question_set_sha256", "manifest_sha256", "evidence_sha256", "model_identity",
                      "sampling", "max_output_tokens", "attempt_deadline_s", "implementation_sha256", "judge_signature")
    for arm, (header, items) in runs.items():
        if any(header.get(k) != first.get(k) for k in invariant_keys):
            raise ConfigError(f"{arm}: study inputs/runtime/settings differ")
        ids = [i["question"]["id"] for i in items]
        if len(ids) != len(set(ids)) or set(ids) - set(first["question_ids"]):
            raise ConfigError(f"{arm}: duplicate or unexpected question ids")
        if any(not i["study"]["runtime_consistent"] for i in items):
            raise ConfigError(f"{arm}: runtime changed, comparison is invalid")
        if arm != "bare" and any(i["study"].get("sent_evidence_sha256") not in
                (None, i["study"].get("source_evidence_sha256")) for i in items):
            raise ConfigError(f"{arm}: an item sent different evidence")
    lines = ["# E3 local evidence pilot", "", f"Model: {first['model_name']}",
             f"Build: {first['model_identity']['build']} · protocol {first['protocol_version']}",
             f"Factual judge: {first.get('judge_signature', 'not recorded')}", "",
             "Same approved questions, frozen source passages and sampling; one generation per item.",
             "Sufficiency adds a structured assessment; claim support also adds quotation mappings.",
             "Differences measure these whole protocols, including their formatting requirements.",
             "Single descriptive pilot. Model assessments and located quotations are not verified facts.", "",
             "| Arm | Recorded / planned | Correct outcomes / all recorded | Accuracy on scored answerable | Correct abstention | Premise rejection | Confidently wrong | Unnecessary abstention | Invalid protocol | No final text |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    indexed = {}
    for arm, (header, items) in runs.items():
        summary = summarize(items)
        good = sum(outcome(i) in {"correct", "abstained", "premise_rejected"} and
                   not (i["question"]["expected"] == "answer" and outcome(i) == "abstained") for i in items)
        unnecessary = sum(i["question"]["expected"] == "answer" and outcome(i) == "abstained" for i in items)
        invalid = sum(i["study"].get("protocol", {}).get("status") == "invalid_output" for i in items)
        blank = sum(not i["text"].strip() for i in items)
        rates = [metric(*summary[k]) for k in ("accuracy", "correct_abstention", "premise_rejection", "confidently_wrong")]
        lines.append(f"| {arm} | {len(items)}/{len(first['question_ids'])} | {good}/{len(items)} | " +
                     " | ".join(rates) + f" | {unnecessary} | {invalid} | {blank} |")
        indexed[arm] = {i["question"]["id"]: i for i in items}
    lines += ["", "All-recorded denominators include failed, invalid, blank and unjudged items as not demonstrated correct.",
              "Conditional rates exclude unavailable judgments; neither blank output nor invalid JSON is an abstention.",
              "Missing planned items remain missing, so a partial run is not a completed comparison.", "",
              "| Question | " + " | ".join(runs) + " |", "| --- | " + " | ".join("---" for _ in runs) + " |"]
    for qid in first["question_ids"]:
        labels = [outcome(indexed[a][qid]) if qid in indexed[a] else "missing" for a in runs]
        lines.append(f"| {qid} | " + " | ".join(labels) + " |")
    lines += ["", "## Protocol audit", ""]
    for arm, (_, items) in runs.items():
        assessments = Counter(i["study"].get("protocol", {}).get("model_assessed_sufficiency", "not_assessed") for i in items)
        claims = [c for i in items for c in i["study"].get("protocol", {}).get("claims", [])]
        quotes = Counter(q["result"] for c in claims for q in c["quotes"])
        lines += [f"- {arm}: model assessments {dict(assessments)}; claims {len(claims)}; quote checks {dict(quotes)}."]
    lines += ["", "A quote check tests attribution and literal occurrence only. Semantic support requires source review.",
              "Human spot checks, broader held-out cases and repeated runs are needed before qualification.", ""]
    return "\n".join(lines)


def report_study(directory: Path) -> int:
    metadata = json.loads((directory / "study.json").read_text())
    runs = {}
    for arm in metadata["arms"]:
        path = directory / f"{arm}.judged.jsonl"
        records = list(read_jsonl(path))
        if len(records) < 2 or records[0].get("kind") != "evidence_study" or records[1].get("record") != "judge":
            raise ConfigError(f"{path}: not a judged E3 arm")
        signature = {key: records[1].get(key) for key in ("judge_binding", "judge_model_id", "judge_sampling")}
        runs[arm] = {**records[0], "judge_signature": signature}, [r for r in records[2:] if r.get("record") == "item"]
    text = comparison(runs)
    path = directory / "comparison.md"
    with path.open("x", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
