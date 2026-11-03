"""Read-only E15 reconstruction of actual payloads, outputs, decisions and counts."""

import argparse
from collections import Counter
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3

from experiment import ROOT, ARMS, LIMITS, ADDED_IDS, check_hashes, file_hash, material, outcome, require, write_json
from chat_harness.config import load_config
from chat_harness.domain import CallRole, ChatRequest, Message, ModelIdentity, Role
from chat_harness.evaluation.claim_gate import GateWebTurn, gate_binding
from chat_harness.evaluation.claim_gate_protocol import ProtocolError
from chat_harness.evaluation.completion_adapter import payload_hash, policy
from chat_harness.evaluation.absence_gate import AbsenceWebTurn
from chat_harness.evaluation.dispute_gate import DisputeWebTurn
from chat_harness.evaluation import absence_protocol as candidate, dispute_protocol as baseline
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.minimal_protocol import PROPOSE, parse_minimal, protocol as proposal_protocol
from chat_harness.evaluation.records import question_snapshot, read_jsonl
from chat_harness.providers.llama_server import LlamaServerAdapter
from chat_harness.search.routing import Route, WebMode


def archived_review(frozen_dir):
    return (frozen_dir / "review-instruction.txt").read_text()


def audit(phase):
    directory = ROOT / phase
    frozen_dir = ROOT / "frozen" if phase == "final" else directory
    header = json.loads((directory / "study.json").read_text())
    state = json.loads((directory / "run-status.json").read_text())
    check_hashes(header["inputs"])
    for path, sha in header["implementation"].items():
        require(file_hash(frozen_dir / "implementation" / path) == sha, "archived implementation changed")
    require(file_hash(frozen_dir / "experiment-brief.md") == header["brief_sha256"], "archived brief changed")
    require(state["status"] == "complete_inspection_pending", "run incomplete")
    review_text = archived_review(frozen_dir)
    require(digest(review_text) == header["review_protocol"]["review_instruction_sha256"], "review prompt mismatch")
    spec, cases, supplied, expected, _, _, historical = material()
    items = list(read_jsonl(directory / "items.jsonl"))
    stages = list(read_jsonl(directory / "stages.jsonl"))
    wires = list(read_jsonl(directory / "wire.jsonl"))
    bodies = json.loads((directory / "wire-payloads.local.json").read_text())
    require([[i["question"]["id"], i["study"]["arm"], i["fresh"]] for i in items] == header["jobs"], "item order/coverage changed")
    identity = ModelIdentity(**header["model_identity"])
    binding = gate_binding(load_config(Path("config.local.toml")).binding("local"), spec)
    adapter = LlamaServerAdapter(binding)  # Payload construction only, no provider I/O.
    observed, exported, inspections, checks = set(), [], [], []
    with closing(sqlite3.connect((directory / "answers.db").as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "database integrity")
        require(not db.execute("PRAGMA foreign_key_check").fetchall(), "foreign keys")
        require(not db.execute("SELECT id FROM attempts WHERE status='dispatched'").fetchall(), "unfinished attempt")
        require(not db.execute("SELECT id FROM conversations WHERE memory_enabled != 0").fetchall(), "memory enabled")
        for item in items:
            qid, study, fresh = item["question"]["id"], item["study"], item["fresh"]
            arm, case = study["arm"], cases[qid]
            sources = [f"S{n}" for n in range(1, len(case.passages) + 1)]
            proposal, review = (None if fresh else supplied[qid]), None
            require(item["question"] == question_snapshot(case.question), "question/reference mismatch")
            require(study["source_evidence_sha256"] == case.evidence_hash and study["runtime_consistent"], "evidence/runtime changed")
            tid = study.get("turn_id")
            if tid:
                turn = db.execute("SELECT * FROM turns WHERE id=?", (tid,)).fetchone()
                require(turn["max_attempts"] == 2 and turn["destination"] == "local", "ceiling/destination changed")
                require(turn["max_output_tokens"] == header["max_output_tokens"] and
                        turn["attempt_deadline_s"] == header["attempt_deadline_s"], "frozen budget changed")
                count = db.execute("SELECT COUNT(*) FROM attempts WHERE turn_id=?", (tid,)).fetchone()[0]
                require(count == study["attempts_used"] == len(study["stages"]) <= 2, "ledger count mismatch")
            else:
                require(not fresh and proposal.decision == "abstain" and study["attempts_used"] == 0 and not study["stages"], "missing turn")
            for n, stage in enumerate(study["stages"]):
                reviewing = stage["phase"] == "review"
                require(stage["phase"] == ("proposal" if fresh and n == 0 else "review"), "unexpected stage order")
                require(stage["attempt_id"] not in observed, "duplicate attempt")
                observed.add(stage["attempt_id"])
                exported.append({"record": "stage", "arm": arm, "question_id": qid, **stage, "fresh": fresh})
                require(stage["sent_evidence_sha256"] == case.evidence_hash and stage["passages_sent"] == len(case.passages), "source lost")
                require(stage["inference_policy"] == policy() and stage["runtime_consistent"] and
                        stage["proposal_protocol_definition"] == proposal_protocol() and stage["review_protocol_definition"] ==
                        (header["review_protocol"] if arm == "absence" else baseline.protocol()), "protocol drift")
                require(stage["template_preflight"]["passed"] and ModelIdentity(**stage["template_preflight"]["model_identity"]).serves(identity), "runtime drift")
                attempt = db.execute("SELECT * FROM attempts WHERE id=?", (stage["attempt_id"],)).fetchone()
                require(attempt["turn_id"] == tid and attempt["status"] == stage["status"], "attempt mismatch")
                require(stage["input_count"]["exactness"] == attempt["admitted_input_exactness"] == "estimate" and
                        stage["input_count"]["value"] == attempt["admitted_input_tokens"] and
                        stage["input_count"]["method"] == attempt["admitted_input_method"], "token count mismatch")
                web_type = (AbsenceWebTurn if arm == "absence" else DisputeWebTurn) if reviewing else GateWebTurn
                web = web_type(Route(WebMode.ON, True, "offline audit"), case.as_of, case.timezone,
                               candidates=case.passages, restored=True)
                system = (review_text if arm == "absence" else baseline.REVIEW) if reviewing else PROPOSE
                current = proposal.for_review(case.question.question) if reviewing else case.question.question
                messages = (Message(Role.SYSTEM, system), Message(Role.USER, current + "\n\n" + web.block(case.passages)))
                require(digest(json.dumps([(str(m.role), m.content) for m in messages], ensure_ascii=False)) == stage["prompt_sha256"], "prompt reconstruction")
                request = ChatRequest(study["conversation_id"], tid, stage["attempt_id"], CallRole.ANSWER, binding.name,
                                      identity.name, messages, binding.execution.budget(), model_identity=identity)
                body = {**adapter._body(request), "chat_template_kwargs": {"enable_thinking": False}}
                index = len(observed) - 1
                require(body == bodies[index] and payload_hash(body) == stage["generation_payload_sha256"] ==
                        wires[index]["generation_payload_sha256"], "actual generation payload mismatch")
                require(payload_hash({k: body[k] for k in ("messages", "chat_template_kwargs")}) == stage["counting_payload_sha256"], "counting payload mismatch")
                require(wires[index]["dispatch"] == index + 1 and wires[index]["question_id"] == qid and
                        wires[index]["arm"] == arm and wires[index]["fresh"] == fresh, "wire ownership mismatch")
                rows = db.execute("SELECT content FROM messages WHERE role='assistant' AND attempt_id=?", (stage["attempt_id"],)).fetchall()
                require(stage["status"] == "completed" and stage["finish_reason"] == "stop" and len(rows) == 1, "non-normal provider outcome")
                raw = rows[0][0]
                require(digest(raw) == stage["raw_output_sha256"], "raw output changed")
                try:
                    value = baseline.parse_review(raw, sources) if reviewing else parse_minimal(raw, sources)
                except ProtocolError as exc:
                    require(study["review_protocol" if reviewing else "proposal_protocol"] == "invalid_output" and
                            study["gate"]["reasons"] == [str(exc)], "parse failure mismatch")
                else:
                    require(study["review_protocol" if reviewing else "proposal_protocol"] == "parsed", "valid output marked invalid")
                    if reviewing:
                        review = value
                        require(study["review_result"] == value.as_dict(), "parsed review mismatch")
                    else:
                        proposal = value
            if study["gate"]["status"] != "failed":
                decision = baseline.decide(proposal, review, sources, case.question.language)
                require(study["gate"] == {"status": decision.status, "reasons": list(decision.reasons)} and item["text"] == decision.text, "decision mismatch")
            else:
                require(item["status"] == "failed" and not item["text"], "failed review released text")
            require(study["proposal_text"] == proposal.render(case.question.language) and
                    study["proposal_object_sha256"] == digest(proposal.model_dump_json()), "proposal changed")
            if not fresh:
                check = outcome(item, expected[qid], proposal)
                require(item["diagnostic"] == check, "diagnostic changed")
                checks.append({"question_id": qid, "arm": arm, **check})
            inspections.append({"question_id": qid, "arm": arm, "fresh": fresh, "question": case.question.question,
                "final": item["text"], "gate": study["gate"], "review": study.get("review_result"),
                "claims": [{"text": claim.text, "cited": [{"alias": s, **asdict(case.passages[int(s[1:]) - 1])} for s in claim.sources]} for claim in proposal.claims],
                "known_opposing_sources": [{"alias": s, **asdict(case.passages[int(s[1:]) - 1])} for s in expected[qid]["conflict_sources"]]})
        require(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == len(observed) == len(wires) == len(bodies) ==
                state["dispatches"] == state["wire_dispatches"] <= LIMITS[phase], "unaccounted generation")
        require(db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == sum("turn_id" in i["study"] for i in items), "unaccounted turn")
    require(exported == stages, "stage export mismatch")
    with closing(sqlite3.connect((frozen_dir / "evidence.db").as_uri() + "?mode=ro", uri=True)) as db:
        for qid, case in cases.items():
            saved = [json.loads(r[0]) for r in db.execute(
                "SELECT passage_json FROM sources WHERE question_id=? ORDER BY CAST(SUBSTR(alias,2) AS INTEGER)", (qid,))]
            require(saved == [asdict(p) for p in case.passages], "frozen source snapshot mismatch")
    archived_proposals = json.loads((frozen_dir / "proposals.local.json").read_text())
    require(archived_proposals == {qid: p.model_dump() for qid, p in supplied.items()}, "frozen proposals changed")
    require(json.loads((frozen_dir / "historical-baseline.json").read_text()) == historical, "historical baseline changed")
    after = json.loads((directory / "server-after.json").read_text())
    require(ModelIdentity(**after["model_identity"]).serves(identity), "final runtime drift")
    result = {"integrity": "passed", "semantic_verification": False, "local_dispatches": len(observed),
              "items": len(items), "turns": sum("turn_id" in i["study"] for i in items), "frozen_ceiling": 2,
              "input_count_exactness": "estimate", "server_idle_at_final_check": not any(s["is_processing"] for s in after["slots"]),
              "checks": checks, "arms": {}}
    for arm in ARMS:
        rows = [i for i in items if i["study"]["arm"] == arm and not i["fresh"]]
        arm_stages = [s for s in stages if s["arm"] == arm and not s["fresh"]]
        result["arms"][arm] = {"outcomes": dict(Counter(i["study"]["gate"]["status"] for i in rows)),
            "passed": sum(i["diagnostic"]["passed"] for i in rows), "items": len(rows), "dispatches": len(arm_stages),
            "sum_dispatch_wall_time_s": round(sum(s["wall_time_s"] for s in arm_stages), 3),
            "sum_item_wall_time_s": round(sum(i["wall_time_s"] for i in rows), 3),
            "protocol_failures": sum(i["study"]["gate"]["status"] == "failed" for i in rows)}
    if phase == "final":
        def describe(rows):
            return {"items": len(rows), "passed": sum(i["diagnostic"]["passed"] for i in rows),
                "sum_dispatch_wall_time_s": round(sum(s["wall_time_s"] for i in rows for s in i["study"]["stages"]), 3),
                "dispatches": sum(len(i["study"]["stages"]) for i in rows)}
        current = [i for i in items if i["study"]["arm"] == "absence" and not i["fresh"]]
        result["cohorts"] = {
            "original_15_historical_comparison": {"historical_E14": describe(historical),
                "current_E15": describe([i for i in current if i["question"]["id"] not in ADDED_IDS])},
            "four_added_fresh_comparison": {arm: describe([i for i in items if not i["fresh"] and
                i["study"]["arm"] == arm and i["question"]["id"] in ADDED_IDS]) for arm in ARMS}}
    write_json(directory / "artifact-audit.json", result)
    write_json(directory / "answers-inspection.local.json", inspections)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=LIMITS)
    audit(parser.parse_args().phase)
