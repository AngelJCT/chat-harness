"""E6 artifact audit. Read-only databases; no HTTP, generation or raw-text export."""
import datetime as dt
import json
from pathlib import Path
import sqlite3
import statistics

from chat_harness.config import load_config
from chat_harness.domain import CallRole, ChatRequest, Message, ModelIdentity, Role
from chat_harness.evaluation.claim_gate import GateWebTurn, gate_binding
from chat_harness.evaluation.claim_gate_protocol import PROPOSE, ProtocolError, parse_proposal
from chat_harness.evaluation.completion_adapter import payload_hash, policy
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import load_study
from chat_harness.evaluation.records import read_jsonl
from chat_harness.evaluation.verdict_controls import controls
from chat_harness.evaluation.verdict_gate import VerdictWebTurn
from chat_harness.evaluation.verdict_protocol import REVIEW, decide, parse_verdict, protocol
from chat_harness.evaluation.verdict_study import controls_hash
from chat_harness.providers.llama_server import LlamaServerAdapter
from chat_harness.search.routing import Route, WebMode

directory = Path(__file__).resolve().parent
metadata = json.loads((directory / "study.json").read_text())
state = json.loads((directory / "run-status.json").read_text())
control_rows = list(read_jsonl(directory / "controls.jsonl"))
runs = {arm: list(read_jsonl(directory / f"{arm}.jsonl")) for arm in ("proposal", "guarded")}
stage_rows = list(read_jsonl(directory / "stages.jsonl"))
spec, cases, provenance = load_study(Path(metadata["manifest"]))
identity = ModelIdentity(**metadata["model_identity"])
assert state["status"] == "pilot_complete_judging_pending" and state["controls_passed"]
assert state["pilot_items"] == len(cases) == 18
assert metadata["controls_sha256"] == controls_hash()
assert metadata["review_protocol_definition"] == protocol() and metadata["inference_policy"] == policy()
for key in ("manifest_sha256", "question_set_sha256", "source_run_sha256", "evidence_sha256"):
    assert metadata[key] == provenance[key]
for filename, sha in metadata["implementation_files"].items():
    assert digest(Path(filename).read_text()) == sha, filename
assert digest(json.dumps(metadata["implementation_files"], sort_keys=True)) == metadata["implementation_sha256"]
for filename, sha in metadata["baseline_files"].items():
    assert digest(Path(filename).read_text()) == sha
assert len(control_rows) == state["controls_recorded"] == state["control_dispatches"] == 18
for arm, rows in runs.items():
    assert rows[0]["review_protocol_definition"] == protocol() and rows[0]["inference_policy"] == policy()
    assert [r["question"]["id"] for r in rows[1:]] == spec.question_ids
assert stage_rows == [{"record": "stage", "question_id": r["question"]["id"], **s}
                      for r in runs["guarded"][1:] for s in r["study"]["stages"]]
assert state["pilot_dispatches"] == len(stage_rows)
binding = gate_binding(load_config("config.local.toml").binding("local"), spec)
adapter = LlamaServerAdapter(binding)  # payload construction only; no network calls
assert binding.execution.max_output_tokens == metadata["max_output_tokens"]
assert binding.execution.attempt_deadline_s == metadata["attempt_deadline_s"]
checked_attempts = set()


def check_stage(db, stage, case, proposal, cid):
    assert stage["runtime_consistent"] and stage["sent_evidence_sha256"] == case.evidence_hash
    assert stage["passages_sent"] == len(case.passages)
    assert stage["review_protocol_definition"] == protocol() and stage["inference_policy"] == policy()
    assert stage["input_count"]["exactness"] == "estimate"
    preflight = stage["template_preflight"]
    assert preflight["passed"] and preflight["inference_policy"] == policy()
    assert ModelIdentity(**preflight["model_identity"]).serves(identity)
    for key in ("default_prompt_sha256", "controlled_prompt_sha256"):
        assert preflight[key] == metadata["template_preflight"][key]
    attempt = db.execute("SELECT * FROM attempts WHERE id=?", (stage["attempt_id"],)).fetchone()
    assert attempt["id"] not in checked_attempts
    checked_attempts.add(attempt["id"])
    assert attempt["turn_id"] == stage["turn_id"] and attempt["status"] == stage["status"]
    assert attempt["admitted_input_exactness"] == "estimate"
    assert attempt["admitted_input_tokens"] == stage["input_count"]["value"]
    assert attempt["model_file"] == identity.file_name
    assert attempt["model_build"] == identity.build and attempt["model_template_sha256"] == identity.template_sha256
    reviewing = stage["phase"] == "review"
    web_type = VerdictWebTurn if reviewing else GateWebTurn
    web = web_type(Route(WebMode.ON, True, "audit replay"), case.as_of, case.timezone,
                   candidates=case.passages, restored=True)
    current = proposal.for_review(case.question.question) if reviewing else case.question.question
    messages = (Message(Role.SYSTEM, REVIEW if reviewing else PROPOSE),
                Message(Role.USER, current + "\n\n" + web.block(case.passages)))
    assert digest(json.dumps([(str(m.role), m.content) for m in messages], ensure_ascii=False)) == stage["prompt_sha256"]
    request = ChatRequest(cid, stage["turn_id"], stage["attempt_id"], CallRole.ANSWER, "local", identity.name,
                          messages, binding.execution.budget(), model_identity=identity)
    body = {**adapter._body(request), "chat_template_kwargs": {"enable_thinking": False}}
    assert payload_hash(body) == stage["generation_payload_sha256"]
    assert payload_hash({k: body[k] for k in ("messages", "chat_template_kwargs")}) == stage["counting_payload_sha256"]
    saved = db.execute("SELECT content FROM messages WHERE role='assistant' AND attempt_id=?",
                       (stage["attempt_id"],)).fetchone()
    if stage["status"] == "completed":
        assert saved is not None and digest(saved[0]) == stage["raw_output_sha256"]
        return saved[0]
    assert saved is None and stage["raw_output_location"] is None
    return None


def check_turn(db, tid, attempts_used):
    row = db.execute("SELECT * FROM turns WHERE id=?", (tid,)).fetchone()
    assert row["max_attempts"] == 2 and row["max_output_tokens"] == metadata["max_output_tokens"]
    assert row["attempt_deadline_s"] == metadata["attempt_deadline_s"] and row["destination"] == "local"
    assert db.execute("SELECT COUNT(*) FROM attempts WHERE turn_id=?", (tid,)).fetchone()[0] == attempts_used <= 2


with sqlite3.connect((directory / "answers.db").as_uri() + "?mode=ro", uri=True) as db:
    db.row_factory = sqlite3.Row
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    assert not db.execute("SELECT id FROM attempts WHERE status='dispatched'").fetchall()
    assert not db.execute("SELECT id FROM conversations WHERE memory_enabled != 0").fetchall()
    assert db.execute("SELECT COUNT(*) FROM turn_web").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == len(control_rows) + len(stage_rows)
    for row, control in zip(control_rows, controls(), strict=True):
        assert row["id"] == control.case.question.id and row["cohort"] == control.cohort
        assert row["expected_verdict"] == control.expected.value and row["attempts_used"] == 1
        check_turn(db, row["turn_id"], 1)
        raw = check_stage(db, row["stage"], control.case, control.proposal, row["conversation_id"])
        verdict = parse_verdict(raw)
        decision = decide(control.proposal, verdict, control.case.question.language)
        assert row["review_protocol"] == "parsed" and row["verdict"] == verdict.value
        assert row["passed"] == (verdict is control.expected) and row["passed"]
        assert row["status"] == decision.status and row["reasons"] == list(decision.reasons)
    for a, b, case in zip(runs["proposal"][1:], runs["guarded"][1:], cases, strict=True):
        study = b["study"]
        assert a["study"]["stages"] == study["stages"]
        assert study["source_evidence_sha256"] == case.evidence_hash and study["runtime_consistent"]
        assert study["proposal_sha256"] == digest(a["text"])
        assert study["inference_policy"] == policy() and study["review_protocol_definition"] == protocol()
        if study.get("turn_id"):
            check_turn(db, study["turn_id"], study["attempts_used"])
        proposal = verdict = None
        for stage in study["stages"]:
            raw = check_stage(db, stage, case, proposal, study["conversation_id"])
            if stage["phase"] == "proposal":
                if study["proposal_protocol"] == "parsed":
                    proposal = parse_proposal(raw, [f"S{n}" for n in range(1, len(case.passages) + 1)])
                    assert proposal.render(case.question.language) == a["text"]
                elif study["proposal_protocol"] == "invalid_output":
                    try:
                        parse_proposal(raw, [f"S{n}" for n in range(1, len(case.passages) + 1)])
                        raise AssertionError("unexpected valid proposal")
                    except ProtocolError:
                        pass
            elif study["review_protocol"] == "parsed":
                assert stage["finish_reason"] == "stop"
                verdict = parse_verdict(raw)
                assert study["review_verdict"] == verdict.value
            elif study["review_protocol"] == "invalid_output":
                try:
                    parse_verdict(raw)
                    raise AssertionError("unexpected valid verdict")
                except ProtocolError:
                    pass
        if study["gate"]["status"] != "failed":
            decision = decide(proposal, verdict, case.question.language)
            assert study["gate"]["status"] == decision.status and study["gate"]["reasons"] == list(decision.reasons)
            assert b["text"] == decision.text and b["status"] == "completed"
        else:
            assert b["text"] == "" and b["status"] == "failed"
assert len(checked_attempts) == len(control_rows) + len(stage_rows)
for name, expected_cases in (("evidence.db", cases), ("control-evidence.db", [c.case for c in controls()])):
    with sqlite3.connect((directory / name).as_uri() + "?mode=ro", uri=True) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == sum(len(c.passages) for c in expected_cases)
        for case in expected_cases:
            saved = [json.loads(row[0]) for row in db.execute(
                "SELECT passage_json FROM sources WHERE question_id=? ORDER BY CAST(SUBSTR(alias,2) AS INTEGER)",
                (case.question.id,))]
            assert digest(json.dumps(saved, ensure_ascii=False, sort_keys=True)) == case.evidence_hash
for name in ("answers.db", "evidence.db", "control-evidence.db"):
    assert (directory / name).stat().st_mode & 0o777 == 0o600
times = [r["stage"]["wall_time_s"] for r in control_rows]
report = {"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(), "status": "passed",
    "scope": "artifact integrity and reconstruction, not independent semantic verification",
    "controls": len(control_rows), "controls_passed": sum(r["passed"] for r in control_rows),
    "control_dispatch_time_s": {"sum": sum(times), "median": statistics.median(times)},
    "factual_pairs": len(cases), "pilot_dispatches": len(stage_rows), "total_local_dispatches": len(checked_attempts),
    "reconstructed_prompt_counting_generation_payloads": len(checked_attempts),
    "frozen_ceiling": 2, "input_count_exactness": "estimate", "memory": "off", "new_search": False,
    "integrity_check": "ok", "foreign_key_violations": 0, "live_attempts": 0,
    "implementation_baseline_and_source_hashes": "matched", "source_and_run_database_access": "read-only URI"}
with (directory / "artifact-audit.json").open("x", encoding="utf-8") as out:
    json.dump(report, out, indent=2)
    out.write("\n")
print(json.dumps(report))
