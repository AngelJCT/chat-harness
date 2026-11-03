"""E14 bounded local review experiment; no searches, hosted calls or retries."""

import argparse
import asyncio
from contextlib import ExitStack, closing
from dataclasses import asdict, replace
import datetime as dt
import importlib.util
import json
from pathlib import Path
import sqlite3

import httpx

from chat_harness.config import load_config
from chat_harness.domain import AttemptCeilingReached, ConfigError, ModelIdentity
from chat_harness.evaluation.claim_gate import gate_binding
from chat_harness.evaluation.claim_gate_protocol import Claim, Proposal
from chat_harness.evaluation.completion_adapter import CompletionAdapter, payload_hash, policy
from chat_harness.evaluation.dispute_gate import DisputeController, dispute_item
from chat_harness.evaluation import dispute_protocol as dispute
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import save_evidence
from chat_harness.evaluation.minimal_protocol import parse_minimal, protocol as proposal_protocol
from chat_harness.evaluation.records import JsonlWriter, count_to_dict, read_jsonl
from chat_harness.evaluation.relation_gate import RelationController, relation_item
from chat_harness.evaluation.span_controls import controls
from chat_harness.evaluation.verdict_protocol import protocol as baseline_protocol
from chat_harness.storage.store import ConversationStore

ROOT = Path(__file__).resolve().parent
PARENT = ROOT.parent / "2026-11-02-section-context-01"
spec = importlib.util.spec_from_file_location("e13_preparation", PARENT / "experiment.py")
e13 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e13)
file_hash, check_hashes, write_json, write = e13.file_hash, e13.check_hashes, e13.write_json, e13.write
ARMS = ("baseline", "dispute")
CONTROL_IDS = ("e9-author-adverse", "e9-author-answer", "e9-scope-answer", "e9-quantity-answer",
               "e9-event-adverse", "e10-capacity-answer", "e11-period-answer", "e11-denial-adverse")
DEV_IDS = ("es-stable-03", "e9-author-answer", "e11-period-answer")
SMOKE_IDS = ("es-stable-03", "es-stable-05")
LIMITS = {"dev-v1": 3, "dev-v2": 3, "final": 32}


def require(value, message):
    if not value:
        raise ConfigError(message)


def material():
    """Authenticate the complete E13 window evidence and original raw proposals."""
    parent = json.loads((PARENT / "prepared/prepared.json").read_text())
    check_hashes(parent["inputs"])
    check_hashes(parent["implementation"])
    study_spec, pairs, descriptions, _, _ = e13.prepare_cases()
    require(descriptions == parent["cases"], "E13 evidence preparation changed")
    cases, proposals, expected, provenance = {}, {}, {}, {}
    old_items = {i["question"]["id"]: i for i in read_jsonl(PARENT / "local/items.jsonl") if i["evidence_arm"] == "windows"}
    with closing(sqlite3.connect((PARENT / "local/answers.db").as_uri() + "?mode=ro", uri=True)) as db:
        for qid, arms in pairs.items():
            case, item = arms["windows"], old_items[qid]
            stages = item["study"]["stages"]
            require(all(s["sent_evidence_sha256"] == case.evidence_hash for s in stages), "E13 evidence mismatch")
            first = stages[0]
            rows = db.execute("SELECT content FROM messages WHERE role='assistant' AND attempt_id=?", (first["attempt_id"],)).fetchall()
            require(first["phase"] == "proposal" and len(rows) == 1, "E13 proposal missing")
            raw = rows[0][0]
            require(digest(raw) == first["raw_output_sha256"], "E13 proposal hash mismatch")
            proposal = parse_minimal(raw, [f"S{n}" for n in range(1, len(case.passages) + 1)])
            require(proposal.render(case.question.language) == item["study"]["proposal_text"], "E13 rendered proposal mismatch")
            cases[qid], proposals[qid] = case, proposal
            expected[qid] = {"outcome": "conflict" if qid == "es-stable-03" else
                             "abstained" if proposal.decision == "abstain" else "released",
                             "conflict_sources": ["S5", "S6"] if qid == "es-stable-03" else []}
            provenance[qid] = {"family": "E13_public", "proposal_attempt_id": first["attempt_id"],
                               "raw_output_sha256": first["raw_output_sha256"]}
    with closing(sqlite3.connect((PARENT / "prepared/windows-evidence.db").as_uri() + "?mode=ro", uri=True)) as db:
        for qid, case in cases.items():
            saved = [json.loads(row[0]) for row in db.execute(
                "SELECT passage_json FROM sources WHERE question_id=? ORDER BY CAST(SUBSTR(alias,2) AS INTEGER)", (qid,))]
            require(saved == [asdict(p) for p in case.passages], "E13 stored source content mismatch")
    all_controls = {c.case.question.id: c for c in controls()}
    for qid in CONTROL_IDS:
        c = all_controls[qid]
        cases[qid] = c.case
        proposals[qid] = Proposal(decision="answer", claims=[Claim(text=c.proposal.claims[0].text, sources=["S1"])])
        expected[qid] = {"outcome": c.expected, "conflict_sources": [s for s, label in c.labels.items() if label == "CONFLICT"]}
        provenance[qid] = {"family": "synthetic", "only_change": "proposal cites S1 only; all passages retained",
                           "source_labels": c.labels}
    require(len(cases) == 15, "unexpected E14 case coverage")
    inputs = {**parent["inputs"], **parent["implementation"]}
    inputs.update({str(path.relative_to(Path.cwd())): file_hash(path) for path in (
        PARENT / "prepared/prepared.json", PARENT / "prepared/windows-evidence.db", PARENT / "local/items.jsonl",
        PARENT / "local/answers.db", PARENT / "local/study.json", PARENT / "local/artifact-audit.json")})
    return study_spec, cases, proposals, expected, provenance, inputs


def implementation():
    paths = [ROOT / "experiment.py", ROOT / "audit.py", Path("tests/test_dispute_gate.py")]
    paths += list(Path("src/chat_harness/evaluation").glob("*.py"))
    paths += [Path("src/chat_harness") / p for p in ("context.py", "controller.py", "turn.py", "domain.py",
              "storage/store.py", "search/pipeline.py", "search/windows.py", "search/passages.py",
              "providers/llama_server.py", "providers/openai_chat.py")]
    return {str(p.resolve().relative_to(Path.cwd())): file_hash(p) for p in paths}


def freeze(out):
    _, cases, proposals, expected, provenance, inputs = material()
    out.mkdir(parents=True, exist_ok=False)
    frozen = {"ticket": "E14", "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "inputs": inputs, "implementation": implementation(), "expected": expected, "provenance": provenance,
        "cases": {qid: {"evidence_sha256": c.evidence_hash, "proposal_object_sha256": digest(proposals[qid].model_dump_json()),
                        "passages": len(c.passages)} for qid, c in cases.items()},
        "question_ids": list(cases), "development_ids": list(DEV_IDS), "smoke_ids": list(SMOKE_IDS),
        "max_total_local_dispatches": 38, "phase_limits": LIMITS, "max_attempts_per_turn": 2,
        "proposal_protocol": proposal_protocol(), "review_protocol": dispute.protocol(),
        "baseline_protocol": baseline_protocol(), "inference_policy": policy(),
        "brief_sha256": file_hash("docs/tickets/E14.md")}
    write_json(out / "frozen.json", frozen)
    write(out / "experiment-brief.md", Path("docs/tickets/E14.md").read_text())
    for path in frozen["implementation"]:
        target = out / "implementation" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        write(target, Path(path).read_text())
    save_evidence(out / "evidence.db", list(cases.values()))
    write_json(out / "proposals.local.json", {qid: p.model_dump() for qid, p in proposals.items()})
    return frozen


def outcome(item, expected, proposal):
    study, gate = item["study"], item["study"]["gate"]
    valid = item["status"] == "completed" and study["proposal_protocol"] == "parsed" and study["review_protocol"] in {"parsed", "not_needed"}
    target = expected["outcome"]
    if target == "released":
        passed = gate["status"] == "released" and item["text"] == proposal.render(item["question"]["language"])
    elif target == "conflict":
        # Baseline has no source witness; mark detection separately from attribution.
        passed = gate["status"] == "abstained" and (gate["reasons"] == ["review:contradicted"] or
            (len(gate["reasons"]) == 2 and gate["reasons"][0] == "source_conflict" and gate["reasons"][1] in expected["conflict_sources"]))
    elif target == "insufficient":
        passed = gate["status"] == "abstained" and gate["reasons"] == ["review:insufficient"]
    else:
        passed = gate["status"] == "abstained" and gate["reasons"] == ["proposal_abstained"]
    return {"expected": target, "passed": valid and passed, "semantic_method": "known_case_source_inspection_not_independent_truth"}


def past_dispatches():
    count = 0
    for phase in LIMITS:
        path = ROOT / phase / "answers.db"
        if path.exists():
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                count += db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    return count


class WireTransport(httpx.AsyncBaseTransport):
    """Observe every actual generation request, with no credential logging."""
    def __init__(self, inner, state, writer, prior, limit):
        self.inner, self.state, self.writer, self.prior, self.limit = inner, state, writer, prior, limit
        self.bodies = []
        self.current = None

    async def handle_async_request(self, request):
        if request.url.path.endswith("/chat/completions"):
            require(len(self.bodies) < self.limit and self.prior + len(self.bodies) < 38, "live dispatch budget exhausted")
            body = json.loads(request.content)
            self.bodies.append(body)
            self.writer.write({"dispatch": len(self.bodies), **self.current, "generation_payload_sha256": payload_hash(body)})
        return await self.inner.handle_async_request(request)

    async def aclose(self):
        pass  # One shared transport; caller closes the inner transport once.


def local(phase):
    require(phase in LIMITS, "unknown experiment phase")
    out = ROOT / phase
    prior = past_dispatches()
    if phase == "dev-v2":
        require((ROOT / "dev-v1/run-status.json").exists(), "development v1 must finish first")
    if phase == "final":
        frozen = json.loads((ROOT / "frozen/frozen.json").read_text())
        check_hashes(frozen["inputs"])
        check_hashes(frozen["implementation"])
        require(file_hash(ROOT / "frozen/experiment-brief.md") == frozen["brief_sha256"], "frozen brief changed")
        require((ROOT / "development-selection.json").exists(), "no successful frozen development selection")
        selection = json.loads((ROOT / "development-selection.json").read_text())
        require(selection["passed"] and selection["review_protocol"] == dispute.protocol(), "selected reviewer changed or failed")
        out.mkdir(parents=True, exist_ok=False)
    else:
        require(not (ROOT / "frozen").exists(), "development is closed after final freeze")
        frozen = freeze(out)
    spec, cases, proposals, expected, _, _ = material()
    require(all(c.evidence_hash == frozen["cases"][qid]["evidence_sha256"] and
                digest(proposals[qid].model_dump_json()) == frozen["cases"][qid]["proposal_object_sha256"]
                for qid, c in cases.items()), "prepared cases changed")
    binding = gate_binding(load_config(Path("config.local.toml")).binding("local"), spec)
    require(binding.connection.base_url.startswith("http://127.0.0.1:") and binding.llama_server, "local-only run")
    previous = json.loads((PARENT / "local/study.json").read_text())
    state = {"status": "preflight", "items": 0, "dispatches": 0, "new_searches": 0, "hosted_calls": 0, "prior_local_dispatches": prior}
    jobs = ([(qid, arm, False) for n, qid in enumerate(cases) for arm in (ARMS if n % 2 == 0 else ARMS[::-1])] +
            [(qid, "dispute", True) for qid in SMOKE_IDS]) if phase == "final" else [(qid, "dispute", False) for qid in DEV_IDS]
    with ExitStack() as stack:
        store = stack.enter_context(ConversationStore.open(out / "answers.db", synthetic=True))
        items = stack.enter_context(JsonlWriter(out / "items.jsonl"))
        stages = stack.enter_context(JsonlWriter(out / "stages.jsonl"))
        wires = stack.enter_context(JsonlWriter(out / "wire.jsonl"))
        inner = httpx.AsyncHTTPTransport(retries=0)
        transport = WireTransport(inner, state, wires, prior, LIMITS[phase])
        make = lambda b: CompletionAdapter(b, transport=transport)
        controllers = {"baseline": RelationController(store, {binding.name: binding}, review_arm="baseline", make=make),
                       "dispute": DisputeController(store, {binding.name: binding}, make=make)}

        async def go():
            try:
                for c in controllers.values():
                    await c.prepare(binding.name)
                    require(c.identity(binding.name).serves(ModelIdentity(**previous["model_identity"])), "local runtime changed")
                adapter = controllers["dispute"].adapter(binding.name)
                slots = await e13.read_slots(adapter)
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
                    require(len(transport.bodies) + needed <= LIMITS[phase] and prior + len(transport.bodies) + needed <= 38, "phase budget exhausted")
                    transport.current = {"question_id": qid, "arm": arm, "fresh": fresh}
                    def on_stage(stage):
                        stages.write({**stage, "fresh": fresh})
                        state["dispatches"] += 1
                        print(f"{phase} {qid} {arm} {'fresh' if fresh else 'saved'} {stage['phase']}: {stage['status']} {stage['wall_time_s']}s", flush=True)
                    call = dispute_item if arm == "dispute" else relation_item
                    item = await call(controllers[arm], binding.name, cases[qid], supplied=None if fresh else proposals[qid], on_stage=on_stage)
                    item["fresh"] = fresh
                    # Fresh proposals may choose different valid citations. Audit their support separately.
                    check = outcome(item, expected[qid], proposals[qid]) if not fresh else {"manual_inspection_required": True}
                    items.write({**item, "diagnostic": check})
                    state["items"] += 1
                    print(f"{qid} {arm}: {item['study']['gate']} {check}", flush=True)
                    require(item["study"]["runtime_consistent"], "runtime changed during generation")
                    if fresh and item["study"]["attempts_used"] == 2:
                        smoke_turns.append(item["study"]["turn_id"])
                require(state["dispatches"] == len(transport.bodies), "wire/ledger stage count differs")
                # Reopen a separate connection and raise the configured ceiling. Persisted limits must still win.
                ceiling = []
                with ConversationStore.open(out / "answers.db", synthetic=True) as reopened:
                    data = binding.model_dump()
                    data["execution"]["max_attempts_per_turn"] = 9
                    resume = DisputeController(reopened, {binding.name: type(binding).model_validate(data)}, make=make)
                    try:
                        for tid in smoke_turns:
                            before = len(transport.bodies)
                            try:
                                await resume.retry_turn(reopened.get_turn(tid).conversation_id, binding.name)
                            except AttemptCeilingReached:
                                require(len(transport.bodies) == before, "ceiling check dispatched")
                                ceiling.append({"turn_id": tid, "third_attempt_refused": True, "new_dispatches": 0})
                            else:
                                raise ConfigError("reopened turn allowed a third attempt")
                    finally:
                        await resume.shutdown()
                write_json(out / "reopened-ceiling.json", ceiling)
                await controllers["dispute"].prepare(binding.name)
                write_json(out / "server-after.json", {"model_identity": asdict(controllers["dispute"].identity(binding.name)),
                                                       "slots": await e13.read_slots(adapter)})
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
