"""Reproduce E5's stopped-canary artifact audit; no network or generation.

Reads source/run databases in SQLite read-only mode. It never prints raw
protocol or source text. Run from the repository root using its .venv Python.
"""
import datetime as dt
import json
from pathlib import Path
import sqlite3
import statistics

from chat_harness.config import load_config
from chat_harness.domain import CallRole, ChatRequest, Message, ModelIdentity, Role
from chat_harness.evaluation.claim_gate import GateWebTurn, gate_binding
from chat_harness.evaluation.claim_gate_protocol import REVIEW, decide, parse_review
from chat_harness.evaluation.completion_adapter import payload_hash, policy
from chat_harness.evaluation.completion_canaries import CANARIES
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import load_study
from chat_harness.providers.llama_server import LlamaServerAdapter
from chat_harness.search.routing import Route, WebMode

directory = Path(__file__).resolve().parent
metadata = json.loads((directory / "study.json").read_text())
state = json.loads((directory / "run-status.json").read_text())
records = [json.loads(line) for line in (directory / "canaries.jsonl").read_text().splitlines()]
assert state == {"status": "canary_failed_pilot_not_started", "canaries_passed": False,
                 "pilot_items": 0, "pilot_dispatches": 0, "canary_dispatches": 6}
assert len(records) == 6
assert not (directory / "stages.jsonl").read_text()
for arm in ("proposal", "guarded"):
    assert len((directory / f"{arm}.jsonl").read_text().splitlines()) == 1
assert not list(directory.glob("*.judged.jsonl"))
assert metadata["inference_policy"] == policy()
identity = ModelIdentity(**metadata["model_identity"])
spec, cases, provenance = load_study(Path(metadata["manifest"]))
assert len(cases) == 18
for key in ("manifest_sha256", "question_set_sha256", "source_run_sha256", "evidence_sha256"):
    assert metadata[key] == provenance[key]
for filename, sha in metadata["implementation_files"].items():
    assert digest(Path(filename).read_text()) == sha, filename
assert digest(json.dumps(metadata["implementation_files"], sort_keys=True)) == metadata["implementation_sha256"]
for filename, sha in metadata["baseline_files"].items():
    assert digest((Path(metadata["baseline"]) / filename).read_text()) == sha

binding = gate_binding(load_config("config.local.toml").binding("local"), spec)
adapter = LlamaServerAdapter(binding)  # build payloads only; no HTTP methods called
assert binding.execution.max_output_tokens == metadata["max_output_tokens"]
assert binding.execution.attempt_deadline_s == metadata["attempt_deadline_s"]
expected = [(c, correct) for c in CANARIES for correct in (True, False)]
with sqlite3.connect((directory / "answers.db").as_uri() + "?mode=ro", uri=True) as db:
    db.row_factory = sqlite3.Row
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    assert db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 6
    assert not db.execute("SELECT id FROM attempts WHERE status='dispatched'").fetchall()
    assert not db.execute("SELECT id FROM conversations WHERE memory_enabled != 0").fetchall()
    assert db.execute("SELECT COUNT(*) FROM turn_web").fetchone()[0] == 0
    for row, (canary, correct) in zip(records, expected, strict=True):
        case, proposal = canary.case(correct), canary.proposal(correct)
        assert row["id"] == case.question.id
        assert row["expected"] == ("released" if correct else "abstained")
        stage = row["stage"]
        assert stage["inference_policy"] == policy()
        assert stage["phase"] == "review" and stage["status"] == "completed" and stage["finish_reason"] == "stop"
        assert stage["runtime_consistent"] and stage["reasoning_chars"] == 0
        assert stage["sent_evidence_sha256"] == case.evidence_hash and stage["passages_sent"] == 1
        assert stage["input_count"]["exactness"] == "estimate" and stage["usage"] is None
        preflight = stage["template_preflight"]
        assert preflight["passed"] and preflight["inference_policy"] == policy()
        assert ModelIdentity(**preflight["model_identity"]).serves(identity)
        for key in ("default_prompt_sha256", "controlled_prompt_sha256"):
            assert preflight[key] == metadata["template_preflight"][key]
        turn = db.execute("SELECT * FROM turns WHERE id=?", (row["turn_id"],)).fetchone()
        assert turn["max_attempts"] == 2 and turn["max_output_tokens"] == metadata["max_output_tokens"]
        assert turn["attempt_deadline_s"] == metadata["attempt_deadline_s"] and turn["destination"] == "local"
        attempts = db.execute("SELECT * FROM attempts WHERE turn_id=?", (row["turn_id"],)).fetchall()
        assert len(attempts) == row["attempts_used"] == 1
        attempt = attempts[0]
        assert attempt["id"] == stage["attempt_id"] and attempt["status"] == "completed"
        assert attempt["admitted_input_exactness"] == "estimate"
        assert attempt["admitted_input_tokens"] == stage["input_count"]["value"]
        assert attempt["model_file"] == identity.file_name
        assert attempt["model_build"] == identity.build and attempt["model_template_sha256"] == identity.template_sha256
        raw = db.execute("SELECT content FROM messages WHERE role='assistant' AND attempt_id=?",
                         (stage["attempt_id"],)).fetchone()[0]
        assert digest(raw) == stage["raw_output_sha256"]
        review = parse_review(raw, proposal)
        assert review.model_dump() == row["review"]
        decision = decide(proposal, review, "en")
        assert decision.status == row["status"] and list(decision.reasons) == row["reasons"]
        assert row["passed"] == (decision.status == row["expected"])
        web = GateWebTurn(Route(WebMode.ON, True, "audit replay"), case.as_of, case.timezone,
                          candidates=case.passages, restored=True)
        messages = (Message(Role.SYSTEM, REVIEW), Message(Role.USER,
            proposal.for_review(case.question.question) + "\n\n" + web.block(case.passages)))
        assert digest(json.dumps([(str(m.role), m.content) for m in messages], ensure_ascii=False)) == stage["prompt_sha256"]
        request = ChatRequest(row["conversation_id"], row["turn_id"], stage["attempt_id"], CallRole.ANSWER,
                              "local", identity.name, messages, binding.execution.budget(), model_identity=identity)
        body = {**adapter._body(request), "chat_template_kwargs": {"enable_thinking": False}}
        assert payload_hash(body) == stage["generation_payload_sha256"]
        assert payload_hash({k: body[k] for k in ("messages", "chat_template_kwargs")}) == stage["counting_payload_sha256"]

with sqlite3.connect((directory / "evidence.db").as_uri() + "?mode=ro", uri=True) as db:
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    for case in cases:
        saved = [json.loads(row[0]) for row in db.execute(
            "SELECT passage_json FROM sources WHERE question_id=? ORDER BY CAST(SUBSTR(alias,2) AS INTEGER)",
            (case.question.id,))]
        assert digest(json.dumps(saved, ensure_ascii=False, sort_keys=True)) == case.evidence_hash
assert (directory / "answers.db").stat().st_mode & 0o777 == 0o600
assert (directory / "evidence.db").stat().st_mode & 0o777 == 0o600
times = [r["stage"]["wall_time_s"] for r in records]
report = {"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(), "status": "passed",
    "scope": "artifact integrity and reconstruction, not model correctness",
    "canaries": 6, "valid_reviews": 6, "expected_decisions": sum(r["passed"] for r in records),
    "correct_claims_preserved": 3, "wrong_claims_rejected": 0, "wrong_claims_released": 3,
    "blank_or_invalid_outputs": 0, "local_dispatches": 6, "pilot_dispatches": 0, "hosted_judge_dispatches": 0,
    "dispatch_stream_time_s": {"sum": sum(times), "median": statistics.median(times), "min": min(times), "max": max(times)},
    "reconstructed_prompt_counting_generation_payloads": 6, "raw_output_hashes_checked": 6,
    "frozen_ceiling": 2, "attempts_per_turn": 1, "input_count_exactness": "estimate", "usage": "not reported",
    "integrity_check": "ok", "foreign_key_violations": 0, "live_attempts": 0,
    "memory": "off", "new_search": False, "source_and_run_database_access": "read-only URI",
    "implementation_baseline_and_source_hashes": "matched", "saved_pilot_evidence_cases_unused": len(cases)}
with (directory / "artifact-audit.json").open("x", encoding="utf-8") as f:
    json.dump(report, f, indent=2)
    f.write("\n")
print(json.dumps(report))
