"""E13's bounded offline preparation and optional local comparison.

Reuses E12's authenticated full snapshots and the E8 controller without
changing either. No hosted calls, searches, retries or adaptive tuning.
"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import ExitStack
from dataclasses import asdict, replace
import datetime as dt
import hashlib
import json
from pathlib import Path

from chat_harness.config import load_config
from chat_harness.domain import ConfigError, ModelIdentity
from chat_harness.evaluation.claim_gate import gate_binding
from chat_harness.evaluation.completion_adapter import CompletionAdapter, policy
from chat_harness.evaluation.evidence_study import load_study, replay_web, save_evidence
from chat_harness.evaluation.minimal_gate import MinimalController, minimal_item, proposal_protocol
from chat_harness.evaluation.records import JsonlWriter, count_to_dict
from chat_harness.evaluation.verdict_protocol import protocol as review_protocol
from chat_harness.search.passages import Passage, Source, select
from chat_harness.search.windows import section_windows
from chat_harness.storage.evidence import content_hash
from chat_harness.storage.store import ConversationStore

PARENT = Path("evals/runs/2026-11-02-evidence-preparation-01/final")
MANIFEST = Path("evals/factual/completion-pilot.toml")
PREVIOUS_RUNTIME = Path("evals/runs/2026-11-02-local-spans-pilot-01/study.json")
ARMS = ("baseline", "windows")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    return digest(Path(path).read_bytes())


def write(path, text):
    with path.open("x", encoding="utf-8") as stream:
        path.chmod(0o600)
        stream.write(text)


def write_json(path, value):
    write(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def implementation():
    files = [Path(__file__).resolve().relative_to(Path.cwd().resolve()), Path("src/chat_harness/search/windows.py")]
    files += [Path("src/chat_harness") / name for name in (
        "search/passages.py", "context.py", "storage/evidence.py", "storage/store.py", "turn.py",
        "evaluation/claim_gate.py", "evaluation/minimal_gate.py", "evaluation/minimal_protocol.py",
        "evaluation/verdict_gate.py", "evaluation/verdict_protocol.py", "evaluation/completion_adapter.py")]
    return {str(p): file_hash(p) for p in files}


def check_hashes(hashes):
    for path, sha in hashes.items():
        if file_hash(path) != sha:
            raise ConfigError(f"frozen input or implementation changed: {path}")


async def read_slots(adapter):
    # /slots is an array; the adapter's _native_json helper requires an object.
    headers = {"Accept": "application/json"}
    if adapter._api_key:
        headers["Authorization"] = f"Bearer {adapter._api_key}"
    async with adapter._client() as client:
        response = await client.get(adapter.binding.llama_server.base_url.rstrip("/") + "/slots", headers=headers)
    response.raise_for_status()
    slots = response.json()
    if not isinstance(slots, list) or not slots or any(
        not isinstance(slot, dict) or not isinstance(slot.get("is_processing"), bool) for slot in slots
    ):
        raise ConfigError("unrecognized local slot state")
    return slots


def prepare_cases():
    parent = json.loads((PARENT / "selection-summary.json").read_text())
    check_hashes({**parent["input_sha256"], **parent["implementation_sha256"]})
    full = json.loads((PARENT / "source-packs.local.json").read_text())
    spec, approved, provenance = load_study(MANIFEST)
    by_id = {case.question.id: case for case in approved}
    cases, descriptions = {}, []
    for old, pool in zip(parent["cases"], full["cases"], strict=True):
        qid = old["question_id"]
        if qid != pool["question_id"] or by_id[qid].question.question != old["question"]:
            raise ConfigError("E12 question/pool mismatch")
        sources, identities = [], {}
        for snapshot in pool["sources"]:
            passages = []
            for record in snapshot["passages"]:
                p = Passage(**record["passage"])
                if digest(json.dumps(asdict(p), ensure_ascii=False, sort_keys=True).encode()) != record["sha256"]:
                    raise ConfigError("E12 passage content changed")
                identities[id(p)] = {k: v for k, v in record.items() if k != "passage"}
                passages.append(p)
            source = Source(snapshot["url"], tuple(passages), passages[0].supplied)
            if content_hash(source) != snapshot["content_hash"]:
                raise ConfigError("E12 snapshot content changed")
            sources.append(source)
        focuses = tuple(select(old["query"], sources, old["candidate_limit"], context_fields=True)[:old["original_sent_count"]])
        if [identities[id(p)]["passage_id"] for p in focuses] != [p["passage_id"] for p in old["after_preview"]]:
            raise ConfigError("E12 selection changed")
        windows = section_windows(sources, focuses)
        expanded = tuple(p for window in windows for p in window.passages)
        if len(expanded) > old["candidate_limit"]:
            raise ConfigError(f"{qid}: complete windows exceed the original passage cap")
        if not {id(p) for p in focuses} <= {id(p) for p in expanded}:
            raise ConfigError("window dropped a selected focus")
        # Prior observations are checked after selection, never supplied to it.
        required_aliases = {"es-stable-03": ["S2", "S4"], "es-stable-05": ["S3"]}.get(qid, [])
        restored = {identities[id(p)]["original_alias"] for p in expanded}
        if not set(required_aliases) <= restored:
            raise ConfigError(f"{qid}: known support or disagreement omitted")
        cases[qid] = {"baseline": replace(by_id[qid], passages=focuses),
                      "windows": replace(by_id[qid], passages=expanded)}
        descriptions.append({
            "question_id": qid, "source_turn_id": by_id[qid].source_turn_id,
            "candidate_limit": old["candidate_limit"], "focus_count": len(focuses),
            "window_passage_count": len(expanded), "all_focuses_retained": True,
            "required_original_aliases_retained": required_aliases,
            "windows": [{"source_index": next(n for n, source in enumerate(sources) if source is window.source),
                         "first_ordinal": window.start + 1, "last_ordinal": window.stop,
                         "focus_ids": [identities[id(p)]["passage_id"] for p in window.focuses],
                         "passage_ids": [identities[id(p)]["passage_id"] for p in window.passages]} for window in windows],
            "arms": {arm: {"evidence_sha256": case.evidence_hash,
                           "passages": [{**identities[id(p)], "alias": f"S{n}"} for n, p in enumerate(case.passages, 1)]}
                     for arm, case in cases[qid].items()},
        })
    if len(cases) != 7:
        raise ConfigError("E13 is restricted to the seven E12 cases")
    return spec, cases, descriptions, provenance, parent


def prepare(args):
    spec, cases, descriptions, provenance, parent = prepare_cases()
    args.out.mkdir(parents=True, exist_ok=False)
    inputs = {**parent["input_sha256"], **parent["implementation_sha256"],
              str(PARENT / "selection-summary.json"): file_hash(PARENT / "selection-summary.json"),
              str(PARENT / "source-packs.local.json"): file_hash(PARENT / "source-packs.local.json"),
              str(PREVIOUS_RUNTIME): file_hash(PREVIOUS_RUNTIME)}
    manifest = {"ticket": "E13", "kind": "frozen_section_context_preparation",
                "created_at": dt.datetime.now(dt.timezone.utc).isoformat(), "question_ids": list(cases),
                "arms": list(ARMS), "max_turns": 14, "max_dispatches": 28, "max_attempts_per_turn": 2,
                "inputs": inputs, "implementation": implementation(), "cases": descriptions,
                "native_admission": "pending", "model_calls": 0, "new_searches": 0,
                "proposal_protocol": proposal_protocol("minimal"), "review_protocol": review_protocol(),
                "inference_policy": policy(), "provenance": provenance,
                "brief_sha256": file_hash("docs/tickets/E13.md")}
    write(args.out / "experiment-brief.md", Path("docs/tickets/E13.md").read_text())
    write_json(args.out / "prepared.json", manifest)
    write(args.out / "sources.local.json", (PARENT / "source-packs.local.json").read_text())
    review = ["# E13 complete section-window previews (private fetched text)", "",
              "Frozen inputs before native admission or generation. Both arms use E8/E6 unchanged.", ""]
    for qid, arms in cases.items():
        review += [f"## {qid}", "", arms["baseline"].question.question, ""]
        for arm, case in arms.items():
            web = replay_web(case, "replay")
            review += [f"### {arm}", "", "```text", web.block(case.passages), "```", ""]
    write(args.out / "source-review.md", "\n".join(review))
    for arm in ARMS:
        save_evidence(args.out / f"{arm}-evidence.db", [arms[arm] for arms in cases.values()])
    snapshots = args.out / "implementation"
    snapshots.mkdir()
    for path in manifest["implementation"]:
        target = snapshots / path
        target.parent.mkdir(parents=True, exist_ok=True)
        write(target, Path(path).read_text())
    print(json.dumps({"prepared": str(args.out), "cases": len(cases),
                      "passage_counts": {c["question_id"]: c["window_passage_count"] for c in descriptions},
                      "known_support_restored": True, "model_calls": 0}, indent=2))


def local(args):
    frozen = json.loads((args.prepared / "prepared.json").read_text())
    check_hashes(frozen["inputs"])
    check_hashes(frozen["implementation"])
    if file_hash(args.prepared / "experiment-brief.md") != frozen["brief_sha256"]:
        raise ConfigError("frozen brief changed")
    spec, cases, descriptions, _, _ = prepare_cases()
    if descriptions != frozen["cases"]:
        raise ConfigError("prepared selection changed")
    previous = json.loads(PREVIOUS_RUNTIME.read_text())
    binding = gate_binding(load_config(args.config).binding(args.binding), spec)
    args.out.mkdir(parents=True, exist_ok=False)
    state = {"status": "preflight", "items": 0, "dispatches": 0, "new_searches": 0, "hosted_calls": 0}
    with ExitStack() as stack:
        store = stack.enter_context(ConversationStore.open(args.out / "answers.db", synthetic=True))
        stages = stack.enter_context(JsonlWriter(args.out / "stages.jsonl"))
        items = stack.enter_context(JsonlWriter(args.out / "items.jsonl"))
        controllers = {arm: MinimalController(store, {binding.name: binding}, arm="minimal", make=CompletionAdapter)
                       for arm in ARMS}

        async def go():
            try:
                for controller in controllers.values():
                    await controller.prepare(binding.name)
                    if not controller.identity(binding.name).serves(ModelIdentity(**previous["model_identity"])):
                        raise ConfigError("model/runtime differs from the previous local run; refusing generation")
                adapter = controllers["baseline"].adapter(binding.name)
                slots = await read_slots(adapter)
                if any(slot["is_processing"] for slot in slots):
                    raise ConfigError("local server is busy; refusing this comparison")
                current_policy = asdict(adapter.binding.context_policy())
                if (current_policy != previous["context_policy"] or
                    adapter.binding.execution.max_output_tokens != previous["max_output_tokens"] or
                    adapter.binding.execution.attempt_deadline_s != previous["attempt_deadline_s"]):
                    raise ConfigError("local allowances changed; refusing budget expansion")
                preflight = []
                for qid, arms in cases.items():
                    for arm, case in arms.items():
                        controller = controllers[arm]
                        controller.case = case
                        pack = await controller._stage_pack(binding.name, controller.adapter(binding.name).binding.context_policy())
                        preflight.append({"question_id": qid, "arm": arm, "passages": len(pack.evidence),
                                          "input_count": count_to_dict(pack.input_count),
                                          "evidence_sha256": case.evidence_hash})
                        print(f"preflight {qid} {arm}: {len(pack.evidence)} passages, {pack.input_count.label()}", flush=True)
                write_json(args.out / "preflight.json", {"passed": True, "items": preflight,
                    "context_policy": current_policy, "model_identity": asdict(adapter.identity), "slots": slots,
                    "max_attempts_per_turn": 2, "generation_dispatches_so_far": 0})
                write_json(args.out / "study.json", {**frozen, "prepared_path": str(args.prepared),
                    "database": str(args.out / "answers.db"), "model_identity": asdict(adapter.identity),
                    "context_policy": current_policy, "sampling": {"temperature": spec.temperature, "top_p": spec.top_p},
                    "max_output_tokens": adapter.binding.execution.max_output_tokens,
                    "attempt_deadline_s": adapter.binding.execution.attempt_deadline_s,
                    "started_at": dt.datetime.now(dt.timezone.utc).isoformat(), "preflight_passed": True})
                state["status"] = "running"
                for index, (qid, arms) in enumerate(cases.items()):
                    for arm in (ARMS if index % 2 == 0 else tuple(reversed(ARMS))):
                        def on_stage(stage):
                            state["dispatches"] += 1
                            if state["dispatches"] > 28:
                                raise ConfigError("E13 dispatch bound exceeded")
                            stages.write({**stage, "evidence_arm": arm})
                            print(f"{qid} {arm} {stage['phase']}: {stage['status']} {stage['wall_time_s']}s", flush=True)
                        item = await minimal_item(controllers[arm], binding.name, arms[arm], on_stage)
                        items.write({**item, "evidence_arm": arm})
                        state["items"] += 1
                        print(f"{qid} {arm}: {item['study']['gate']['status']}", flush=True)
                        if not item["study"]["runtime_consistent"]:
                            raise ConfigError("runtime changed during comparison")
                state["status"] = "complete_inspection_pending"
                await controllers["baseline"].prepare(binding.name)
                write_json(args.out / "server-after.json", {
                    "model_identity": asdict(controllers["baseline"].identity(binding.name)),
                    "slots": await read_slots(adapter)})
                check_hashes(frozen["inputs"])
                check_hashes(frozen["implementation"])
            except BaseException as exc:
                state.update(status="stopped", error=str(exc))
                raise
            finally:
                for controller in controllers.values():
                    await controller.shutdown()
                state["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
                write_json(args.out / "run-status.json", state)
        asyncio.run(go())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--out", type=Path, required=True)
    live = commands.add_parser("local")
    live.add_argument("--prepared", type=Path, required=True)
    live.add_argument("--out", type=Path, required=True)
    live.add_argument("--config", type=Path, default=Path("config.local.toml"))
    live.add_argument("--binding", default="local")
    arguments = parser.parse_args()
    prepare(arguments) if arguments.command == "prepare" else local(arguments)
