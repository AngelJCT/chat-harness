"""E15 bounded local review, reusing E14's authenticated baseline and helpers."""

import argparse
import asyncio
from contextlib import ExitStack, closing
from dataclasses import asdict
import datetime as dt
import importlib.util
import json
from pathlib import Path
import sqlite3

import httpx

from chat_harness.config import load_config
from chat_harness.domain import AttemptCeilingReached, ModelIdentity
from chat_harness.evaluation.absence_gate import AbsenceController, absence_item
from chat_harness.evaluation import absence_protocol as candidate, dispute_protocol as baseline
from chat_harness.evaluation.claim_gate import gate_binding
from chat_harness.evaluation.completion_adapter import CompletionAdapter, policy
from chat_harness.evaluation.dispute_gate import DisputeController, dispute_item
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import save_evidence
from chat_harness.evaluation.minimal_protocol import protocol as proposal_protocol
from chat_harness.evaluation.records import JsonlWriter, count_to_dict, read_jsonl
from chat_harness.storage.store import ConversationStore
from controls import controls

ROOT = Path(__file__).resolve().parent
PARENT = ROOT.parent / "2026-11-02-dispute-review-01"
module_spec = importlib.util.spec_from_file_location("e14_experiment", PARENT / "experiment.py")
prior = importlib.util.module_from_spec(module_spec)
module_spec.loader.exec_module(prior)
file_hash, check_hashes, write_json, write, require = prior.file_hash, prior.check_hashes, prior.write_json, prior.write, prior.require
ARMS = ("dispute", "absence")
ADDED_IDS = tuple(c.case.question.id for c in controls())
DEV_IDS = ("e9-event-adverse", "es-stable-03", "e9-author-answer", "e15-event-supported-gap")
SMOKE_IDS = ("e9-event-adverse", "es-stable-03", "es-stable-05")
LIMITS = {"dev-v1": 4, "dev-v2": 4, "final": 28}
MAX_TOTAL = 36
outcome = prior.outcome


def material():
    parent = json.loads((PARENT / "frozen/frozen.json").read_text())
    check_hashes(parent["inputs"])
    check_hashes(parent["implementation"])
    validation = json.loads((PARENT / "final-validation.json").read_text())
    # STATUS is a living project record; E14's own code/results/brief stay immutable.
    prior_artifacts = {p: sha for p, sha in validation["artifact_sha256"].items() if p != "STATUS.md"}
    check_hashes(prior_artifacts)
    spec, cases, proposals, expected, provenance, inputs = prior.material()
    for qid, case in cases.items():
        require(case.evidence_hash == parent["cases"][qid]["evidence_sha256"] and
                digest(proposals[qid].model_dump_json()) == parent["cases"][qid]["proposal_object_sha256"], "E14 case changed")
    historical = [i for i in read_jsonl(PARENT / "final/items.jsonl") if i["study"]["arm"] == "dispute" and not i["fresh"]]
    require([i["question"]["id"] for i in historical] == list(cases), "E14 baseline coverage changed")
    for item in historical:
        qid = item["question"]["id"]
        require(item["diagnostic"] == outcome(item, expected[qid], proposals[qid]), "E14 diagnostic changed")
    for control in controls():
        qid = control.case.question.id
        cases[qid], proposals[qid] = control.case, control.proposal
        expected[qid] = {"outcome": control.expected, "conflict_sources": [s for s, label in control.labels.items() if label == "CONFLICT"]}
        provenance[qid] = {"family": "synthetic", "source_labels": control.labels,
            "base_case": "e9-event-answer" if qid.startswith("e15-") else qid,
            "changes": "S1-only proposal; replace only S2's opening sentence" if qid.startswith("e15-") else "S1-only proposal; passages unchanged"}
    require(len(cases) == 19, "unexpected case coverage")
    inputs.update({**parent["inputs"], **parent["implementation"], **prior_artifacts})
    inputs[str((PARENT / "final-validation.json").relative_to(Path.cwd()))] = file_hash(PARENT / "final-validation.json")
    return spec, cases, proposals, expected, provenance, inputs, historical


def implementation():
    paths = [ROOT / name for name in ("experiment.py", "audit.py", "controls.py")]
    paths += [Path("tests/test_absence_gate.py")]
    paths += [Path("src/chat_harness/evaluation") / name for name in ("absence_gate.py", "absence_protocol.py")]
    return {str(p.resolve().relative_to(Path.cwd())): file_hash(p) for p in paths}


def freeze(out):
    _, cases, proposals, expected, provenance, inputs, historical = material()
    out.mkdir(parents=True, exist_ok=False)
    frozen = {"ticket": "E15", "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "inputs": inputs, "implementation": implementation(), "expected": expected, "provenance": provenance,
        "cases": {qid: {"evidence_sha256": c.evidence_hash, "proposal_object_sha256": digest(proposals[qid].model_dump_json()),
                        "passages": len(c.passages)} for qid, c in cases.items()},
        "question_ids": list(cases), "development_ids": list(DEV_IDS), "smoke_ids": list(SMOKE_IDS), "added_ids": list(ADDED_IDS),
        "historical_baseline_ids": [i["question"]["id"] for i in historical],
        "max_total_local_dispatches": MAX_TOTAL, "phase_limits": LIMITS, "max_attempts_per_turn": 2,
        "proposal_protocol": proposal_protocol(), "review_protocol": candidate.protocol(),
        "baseline_protocol": baseline.protocol(), "inference_policy": policy(), "brief_sha256": file_hash("docs/tickets/E15.md")}
    write_json(out / "frozen.json", frozen)
    write(out / "experiment-brief.md", Path("docs/tickets/E15.md").read_text())
    write(out / "review-instruction.txt", candidate.REVIEW)
    for path in frozen["implementation"]:
        target = out / "implementation" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        write(target, Path(path).read_text())
    save_evidence(out / "evidence.db", list(cases.values()))
    write_json(out / "proposals.local.json", {qid: p.model_dump() for qid, p in proposals.items()})
    write_json(out / "historical-baseline.json", historical)
    return frozen


def past_dispatches():
    count = 0
    for phase in LIMITS:
        path = ROOT / phase / "answers.db"
        if path.exists():
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                count += db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    return count


class WireTransport(prior.WireTransport):
    async def handle_async_request(self, request):
        if request.url.path.endswith("/chat/completions"):
            require(self.prior + len(self.bodies) < MAX_TOTAL, "E15 live dispatch budget exhausted")
        return await super().handle_async_request(request)


def jobs_for(phase, cases):
    if phase != "final":
        return [(qid, "absence", False) for qid in DEV_IDS]
    jobs = [(qid, "absence", False) for qid in cases if qid not in ADDED_IDS]
    jobs += [(qid, arm, False) for n, qid in enumerate(ADDED_IDS) for arm in (ARMS if n % 2 == 0 else ARMS[::-1])]
    return jobs + [(qid, "absence", True) for qid in SMOKE_IDS]


def local(phase):
    out = ROOT / phase
    prior_calls = past_dispatches()
    if phase == "dev-v2":
        require((ROOT / "dev-v1/run-status.json").exists(), "development v1 must finish first")
    if phase == "final":
        frozen = json.loads((ROOT / "frozen/frozen.json").read_text())
        check_hashes(frozen["inputs"])
        check_hashes(frozen["implementation"])
        require(file_hash(ROOT / "frozen/experiment-brief.md") == frozen["brief_sha256"], "frozen brief changed")
        selection = json.loads((ROOT / "development-selection.json").read_text())
        require(selection["passed"] and selection["review_protocol"] == candidate.protocol(), "selected reviewer changed or failed")
        check_hashes(selection["audit_sha256"])
        out.mkdir(parents=True, exist_ok=False)
    else:
        require(not (ROOT / "frozen").exists(), "development is closed after final freeze")
        frozen = freeze(out)
    spec, cases, proposals, expected, _, _, _ = material()
    require(all(c.evidence_hash == frozen["cases"][qid]["evidence_sha256"] and
                digest(proposals[qid].model_dump_json()) == frozen["cases"][qid]["proposal_object_sha256"]
                for qid, c in cases.items()), "prepared cases changed")
    binding = gate_binding(load_config(Path("config.local.toml")).binding("local"), spec)
    require(binding.connection.base_url.startswith("http://127.0.0.1:") and binding.llama_server, "local-only run")
    previous = json.loads((PARENT / "final/study.json").read_text())
    state = {"status": "preflight", "items": 0, "dispatches": 0, "new_searches": 0, "hosted_calls": 0, "prior_local_dispatches": prior_calls}
    jobs = jobs_for(phase, cases)
    with ExitStack() as stack:
        store = stack.enter_context(ConversationStore.open(out / "answers.db", synthetic=True))
        items = stack.enter_context(JsonlWriter(out / "items.jsonl"))
        stages = stack.enter_context(JsonlWriter(out / "stages.jsonl"))
        wires = stack.enter_context(JsonlWriter(out / "wire.jsonl"))
        inner = httpx.AsyncHTTPTransport(retries=0)
        transport = WireTransport(inner, state, wires, prior_calls, LIMITS[phase])
        make = lambda b: CompletionAdapter(b, transport=transport)
        controllers = {"dispute": DisputeController(store, {binding.name: binding}, make=make),
                       "absence": AbsenceController(store, {binding.name: binding}, make=make)}

        async def go():
            try:
                for c in controllers.values():
                    await c.prepare(binding.name)
                    require(c.identity(binding.name).serves(ModelIdentity(**previous["model_identity"])), "local runtime changed")
                adapter = controllers["absence"].adapter(binding.name)
                slots = await prior.e13.read_slots(adapter)
                require(not any(s["is_processing"] for s in slots), "local server busy")
                context = asdict(adapter.binding.context_policy())
                require(context == previous["context_policy"] and adapter.binding.execution.max_output_tokens == previous["max_output_tokens"] and
                        adapter.binding.execution.attempt_deadline_s == previous["attempt_deadline_s"], "allowances changed")
                preflight = []
                for qid, arm, fresh in jobs:
                    controller = controllers[arm]
                    controller.case = cases[qid]
                    for stage, proposal in (("proposal", None), ("review", proposals[qid])):
                        if stage == "review" and proposal.decision == "abstain": continue
                        pack = await controller._stage_pack(binding.name, adapter.binding.context_policy(), proposal)
                        preflight.append({"question_id": qid, "arm": arm, "fresh": fresh, "stage": stage,
                            "input_count": count_to_dict(pack.input_count), "passages": len(pack.evidence), "evidence_sha256": cases[qid].evidence_hash})
                write_json(out / "preflight.json", {"passed": True, "items": preflight, "slots": slots, "generation_dispatches_so_far": len(transport.bodies)})
                write_json(out / "study.json", {**frozen, "phase": phase, "jobs": jobs, "database": str(out / "answers.db"),
                    "model_identity": asdict(adapter.identity), "context_policy": context,
                    "sampling": {"temperature": spec.temperature, "top_p": spec.top_p},
                    "max_output_tokens": adapter.binding.execution.max_output_tokens, "attempt_deadline_s": adapter.binding.execution.attempt_deadline_s})
                state["status"] = "running"
                smoke_turns = []
                for qid, arm, fresh in jobs:
                    needed = 2 if fresh else int(proposals[qid].decision == "answer")
                    require(len(transport.bodies) + needed <= LIMITS[phase] and prior_calls + len(transport.bodies) + needed <= MAX_TOTAL, "phase budget exhausted")
                    transport.current = {"question_id": qid, "arm": arm, "fresh": fresh}
                    def on_stage(stage):
                        stages.write({**stage, "fresh": fresh})
                        state["dispatches"] += 1
                        print(f"{phase} {qid} {arm} {'fresh' if fresh else 'saved'} {stage['phase']}: {stage['status']} {stage['wall_time_s']}s", flush=True)
                    call = absence_item if arm == "absence" else dispute_item
                    item = await call(controllers[arm], binding.name, cases[qid], supplied=None if fresh else proposals[qid], on_stage=on_stage)
                    item["fresh"] = fresh
                    check = outcome(item, expected[qid], proposals[qid]) if not fresh else {"manual_inspection_required": True}
                    items.write({**item, "diagnostic": check})
                    state["items"] += 1
                    print(f"{qid} {arm}: {item['study']['gate']} {check}", flush=True)
                    require(item["study"]["runtime_consistent"], "runtime changed during generation")
                    if fresh and item["study"]["attempts_used"] == 2:
                        smoke_turns.append(item["study"]["turn_id"])
                require(state["dispatches"] == len(transport.bodies), "wire/ledger stage count differs")
                ceiling = []
                with ConversationStore.open(out / "answers.db", synthetic=True) as reopened:
                    data = binding.model_dump()
                    data["execution"]["max_attempts_per_turn"] = 9
                    resume = AbsenceController(reopened, {binding.name: type(binding).model_validate(data)}, make=make)
                    try:
                        for tid in smoke_turns:
                            before = len(transport.bodies)
                            try:
                                await resume.retry_turn(reopened.get_turn(tid).conversation_id, binding.name)
                            except AttemptCeilingReached:
                                require(len(transport.bodies) == before, "ceiling check dispatched")
                                ceiling.append({"turn_id": tid, "third_attempt_refused": True, "new_dispatches": 0})
                            else:
                                require(False, "reopened turn allowed a third attempt")
                    finally:
                        await resume.shutdown()
                write_json(out / "reopened-ceiling.json", ceiling)
                await controllers["absence"].prepare(binding.name)
                write_json(out / "server-after.json", {"model_identity": asdict(controllers["absence"].identity(binding.name)),
                                                       "slots": await prior.e13.read_slots(adapter)})
                check_hashes(frozen["inputs"])
                check_hashes(frozen["implementation"])
                state["status"] = "complete_inspection_pending"
            except BaseException as exc:
                state.update(status="stopped", error=str(exc))
                raise
            finally:
                for c in controllers.values(): await c.shutdown()
                await inner.aclose()
                write_json(out / "wire-payloads.local.json", transport.bodies)
                state.update(wire_dispatches=len(transport.bodies), finished_at=dt.datetime.now(dt.timezone.utc).isoformat())
                write_json(out / "run-status.json", state)
        asyncio.run(go())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("freeze", *LIMITS))
    args = parser.parse_args()
    if args.phase == "freeze":
        frozen = freeze(ROOT / "frozen")
        print(json.dumps({"frozen": frozen["review_protocol"], "cases": len(frozen["cases"]), "model_calls": 0}))
    else:
        local(args.phase)
