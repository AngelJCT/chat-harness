"""Read-only reconstruction of E13 inputs, payloads, decisions and attempts.

This checks artifact integrity, not factual truth. It makes no provider calls.
"""

from collections import Counter
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3

from experiment import ARMS, MANIFEST, check_hashes, file_hash, prepare_cases, write_json
from chat_harness.config import load_config
from chat_harness.domain import CallRole, ChatRequest, Message, ModelIdentity, Role
from chat_harness.evaluation.claim_gate import GateWebTurn, gate_binding
from chat_harness.evaluation.claim_gate_protocol import ProtocolError
from chat_harness.evaluation.completion_adapter import payload_hash, policy
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.minimal_gate import parse, proposal_protocol
from chat_harness.evaluation.minimal_protocol import PROPOSE
from chat_harness.evaluation.records import question_snapshot, read_jsonl
from chat_harness.evaluation.verdict_gate import VerdictWebTurn
from chat_harness.evaluation import verdict_protocol as review
from chat_harness.providers.llama_server import LlamaServerAdapter
from chat_harness.search.routing import Route, WebMode

ROOT = Path(__file__).resolve().parent
DIRECTORY = ROOT / "local"
PREPARED = ROOT / "prepared"


def require(value, message):
    if not value:
        raise ValueError(message)


def main():
    header = json.loads((DIRECTORY / "study.json").read_text())
    state = json.loads((DIRECTORY / "run-status.json").read_text())
    check_hashes(header["inputs"])
    check_hashes(header["implementation"])
    require(file_hash(PREPARED / "experiment-brief.md") == header["brief_sha256"], "brief changed")
    require(state["status"] == "complete_inspection_pending", "comparison incomplete")
    spec, cases, descriptions, _, _ = prepare_cases()
    require(descriptions == header["cases"], "windows changed")
    items = list(read_jsonl(DIRECTORY / "items.jsonl"))
    expected = [(qid, arm) for index, qid in enumerate(cases)
                for arm in (ARMS if index % 2 == 0 else tuple(reversed(ARMS)))]
    require([(i["question"]["id"], i["evidence_arm"]) for i in items] == expected, "item order/coverage changed")
    identity = ModelIdentity(**header["model_identity"])
    binding = gate_binding(load_config(Path("config.local.toml")).binding("local"), spec)
    adapter = LlamaServerAdapter(binding)  # Payload construction only; never prepares or sends.
    observed, exported, inspections = set(), [], []
    with closing(sqlite3.connect((DIRECTORY / "answers.db").as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "database integrity")
        require(not db.execute("PRAGMA foreign_key_check").fetchall(), "foreign keys")
        require(not db.execute("SELECT id FROM attempts WHERE status='dispatched'").fetchall(), "unfinished attempts")
        require(not db.execute("SELECT id FROM conversations WHERE memory_enabled != 0").fetchall(), "memory enabled")
        for item in items:
            qid, arm, study = item["question"]["id"], item["evidence_arm"], item["study"]
            case, proposal, verdict = cases[qid][arm], None, None
            require(item["question"] == question_snapshot(case.question), "question/reference changed")
            require(study["source_evidence_sha256"] == case.evidence_hash and study["runtime_consistent"], "item provenance")
            turn = db.execute("SELECT * FROM turns WHERE id=?", (study["turn_id"],)).fetchone()
            require(turn["max_attempts"] == 2 and turn["destination"] == "local", "frozen ceiling/destination")
            require(turn["max_output_tokens"] == header["max_output_tokens"] and
                    turn["attempt_deadline_s"] == header["attempt_deadline_s"], "frozen limits")
            count = db.execute("SELECT COUNT(*) FROM attempts WHERE turn_id=?", (study["turn_id"],)).fetchone()[0]
            require(count == study["attempts_used"] == len(study["stages"]) <= 2, "attempt count")
            for n, stage in enumerate(study["stages"]):
                require(stage["phase"] == ("proposal" if n == 0 else "review"), "stage order")
                require(stage["attempt_id"] not in observed, "duplicate attempt")
                observed.add(stage["attempt_id"])
                exported.append({"record": "stage", "arm": "minimal", "question_id": qid, **stage, "evidence_arm": arm})
                require(stage["sent_evidence_sha256"] == case.evidence_hash and
                        stage["passages_sent"] == len(case.passages), "incomplete evidence")
                require(stage["inference_policy"] == policy() and stage["runtime_consistent"] and
                        stage["proposal_protocol_definition"] == proposal_protocol("minimal") and
                        stage["review_protocol_definition"] == review.protocol(), "protocol/policy changed")
                require(stage["template_preflight"]["passed"] and
                        ModelIdentity(**stage["template_preflight"]["model_identity"]).serves(identity), "runtime changed")
                attempt = db.execute("SELECT * FROM attempts WHERE id=?", (stage["attempt_id"],)).fetchone()
                require(attempt["turn_id"] == study["turn_id"] and attempt["status"] == stage["status"], "attempt ledger")
                require(stage["input_count"]["exactness"] == attempt["admitted_input_exactness"] == "estimate" and
                        stage["input_count"]["value"] == attempt["admitted_input_tokens"], "count ledger")
                reviewing = stage["phase"] == "review"
                web = (VerdictWebTurn if reviewing else GateWebTurn)(
                    Route(WebMode.ON, True, "offline reconstruction"), case.as_of, case.timezone,
                    candidates=case.passages, restored=True)
                current = proposal.for_review(case.question.question) if reviewing else case.question.question
                messages = (Message(Role.SYSTEM, review.REVIEW if reviewing else PROPOSE),
                            Message(Role.USER, current + "\n\n" + web.block(case.passages)))
                require(digest(json.dumps([(str(m.role), m.content) for m in messages], ensure_ascii=False)) ==
                        stage["prompt_sha256"], "prompt reconstruction")
                request = ChatRequest(study["conversation_id"], study["turn_id"], stage["attempt_id"], CallRole.ANSWER,
                                      binding.name, identity.name, messages, binding.execution.budget(), model_identity=identity)
                body = {**adapter._body(request), "chat_template_kwargs": {"enable_thinking": False}}
                require(payload_hash(body) == stage["generation_payload_sha256"] and
                        payload_hash({k: body[k] for k in ("messages", "chat_template_kwargs")}) ==
                        stage["counting_payload_sha256"], "payload reconstruction")
                rows = db.execute("SELECT content FROM messages WHERE role='assistant' AND attempt_id=?",
                                  (stage["attempt_id"],)).fetchall()
                require(stage["status"] == "completed" and stage["finish_reason"] == "stop" and len(rows) == 1,
                        "provider did not finish normally; inspect preserved failure")
                raw = rows[0][0]
                require(digest(raw) == stage["raw_output_sha256"], "raw output changed")
                status = study["review_protocol" if reviewing else "proposal_protocol"]
                try:
                    value = review.parse_verdict(raw) if reviewing else parse("minimal", raw, [f"S{k}" for k in range(1, len(case.passages) + 1)])
                except ProtocolError as exc:
                    require(status == "invalid_output" and study["gate"]["reasons"] == [str(exc)], "parse failure mismatch")
                else:
                    require(status == "parsed", "valid output marked invalid")
                    if reviewing:
                        verdict = value
                    else:
                        proposal = value
            if study["gate"]["status"] != "failed":
                decision = review.decide(proposal, verdict, case.question.language)
                require(study["gate"] == {"status": decision.status, "reasons": list(decision.reasons)} and
                        item["text"] == decision.text, "decision mismatch")
            else:
                require(item["status"] == "failed" and not item["text"], "failure disguised as answer")
            require(study["proposal_text"] == (proposal.render(case.question.language) if proposal else ""), "proposal rendering")
            inspections.append({"question_id": qid, "arm": arm, "question": case.question.question,
                "reference": case.question.gold, "final": item["text"], "gate": study["gate"],
                "claims": [{"claim": claim.text, "cited": [{"alias": alias, **asdict(case.passages[int(alias[1:]) - 1])}
                    for alias in claim.sources]} for claim in proposal.claims] if proposal else []})
        require(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == len(observed) == state["dispatches"] <= 28,
                "unaccounted dispatch")
        require(db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == len(items) == 14, "turn count")
    require(exported == list(read_jsonl(DIRECTORY / "stages.jsonl")), "stage export mismatch")
    for arm in ARMS:
        with closing(sqlite3.connect((PREPARED / f"{arm}-evidence.db").as_uri() + "?mode=ro", uri=True)) as db:
            for qid, arms in cases.items():
                saved = [json.loads(row[0]) for row in db.execute(
                    "SELECT passage_json FROM sources WHERE question_id=? ORDER BY CAST(SUBSTR(alias,2) AS INTEGER)", (qid,))]
                require(saved == [asdict(p) for p in arms[arm].passages], "saved evidence mismatch")
    result = {"integrity": "passed", "semantic_verification": False, "local_dispatches": len(observed),
              "turns": len(items), "frozen_ceiling": 2, "input_count_exactness": "estimate", "arms": {}}
    for arm in ARMS:
        rows = [i for i in items if i["evidence_arm"] == arm]
        stage_rows = [s for s in exported if s["evidence_arm"] == arm]
        result["arms"][arm] = {"outcomes": dict(Counter(i["study"]["gate"]["status"] for i in rows)),
            "dispatches": len(stage_rows), "sum_dispatch_wall_time_s": round(sum(s["wall_time_s"] for s in stage_rows), 3),
            "sum_item_wall_time_s": round(sum(i["wall_time_s"] for i in rows), 3),
            "protocol_failures": sum(i["study"]["gate"]["status"] == "failed" for i in rows)}
    after = json.loads((DIRECTORY / "server-after.json").read_text())
    require(ModelIdentity(**after["model_identity"]).serves(identity), "final runtime changed")
    result["server_idle_at_final_check"] = not any(s["is_processing"] for s in after["slots"])
    write_json(DIRECTORY / "artifact-audit.json", result)
    write_json(DIRECTORY / "answers-inspection.local.json", inspections)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
