"""Reproduce E4 artifact checks locally; raw passages/outputs are never printed."""
import datetime as dt
import json
import sqlite3
from pathlib import Path

from chat_harness.evaluation.claim_gate import GateWebTurn
from chat_harness.evaluation.claim_gate_protocol import PROPOSE, REVIEW, ProtocolError, decide, parse_proposal, parse_review
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import load_study
from chat_harness.search.routing import Route, WebMode

directory = Path(__file__).resolve().parent
metadata = json.loads((directory / "study.json").read_text())
spec, cases, provenance = load_study(Path(metadata["manifest"]))
by_id = {c.question.id: c for c in cases}
assert provenance["manifest_sha256"] == metadata["manifest_sha256"]
assert provenance["evidence_sha256"] == metadata["evidence_sha256"]
runs = {arm: [json.loads(s) for s in (directory / f"{arm}.jsonl").read_text().splitlines()]
        for arm in ("proposal", "guarded")}
for arm, rows in runs.items():
    assert [r["question"]["id"] for r in rows[1:]] == spec.question_ids
    assert rows[0]["max_attempts_per_turn"] == 2
stages = [json.loads(s) for s in (directory / "stages.jsonl").read_text().splitlines()]
assert stages == [{"record": "stage", "question_id": r["question"]["id"], **s}
                  for r in runs["guarded"][1:] for s in r["study"]["stages"]]
raw_checked = prompts_checked = gate_checked = 0
with sqlite3.connect((directory / "answers.db").as_uri() + "?mode=ro", uri=True) as db:
    db.row_factory = sqlite3.Row
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    assert not db.execute("SELECT id FROM attempts WHERE status='dispatched'").fetchall()
    assert db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == len(stages)
    assert not db.execute("SELECT id FROM conversations WHERE memory_enabled != 0").fetchall()
    assert db.execute("SELECT COUNT(*) FROM turn_web").fetchone()[0] == 0
    for a, b in zip(runs["proposal"][1:], runs["guarded"][1:], strict=True):
        study = b["study"]
        case = by_id[b["question"]["id"]]
        assert study["runtime_consistent"]
        assert study["source_evidence_sha256"] == case.evidence_hash
        assert study["proposal_sha256"] == digest(a["text"])
        assert a["study"]["stages"] == study["stages"]
        if study.get("turn_id"):
            turn = db.execute("SELECT * FROM turns WHERE id=?", (study["turn_id"],)).fetchone()
            assert turn["max_attempts"] == 2
            attempts = db.execute("SELECT * FROM attempts WHERE turn_id=? ORDER BY seq", (turn["id"],)).fetchall()
            assert len(attempts) == study["attempts_used"] == len(study["stages"]) <= 2
        raw = {}
        for stage in study["stages"]:
            assert stage["runtime_consistent"] and stage["sent_evidence_sha256"] == case.evidence_hash
            assert stage["input_count"]["exactness"] in {"exact", "estimate"}
            attempt = db.execute("SELECT * FROM attempts WHERE id=?", (stage["attempt_id"],)).fetchone()
            assert attempt["model_file"] == Path(metadata["model_identity"]["model_path"]).name
            assert attempt["model_build"] == metadata["model_identity"]["build"]
            assert attempt["model_template_sha256"] == metadata["model_identity"]["template_sha256"]
            row = db.execute("SELECT content FROM messages WHERE role='assistant' AND attempt_id=?", (stage["attempt_id"],)).fetchone()
            if stage["status"] == "completed":
                assert row is not None and digest(row["content"]) == stage["raw_output_sha256"]
                raw[stage["phase"]] = row["content"]
                raw_checked += 1
            else:
                assert row is None and stage["raw_output_location"] is None
        proposal = review = None
        if study["proposal_protocol"] == "parsed":
            proposal = parse_proposal(raw["proposal"], [f"S{n}" for n in range(1, len(case.passages) + 1)])
            assert proposal.render(case.question.language) == a["text"]
        elif study["proposal_protocol"] == "invalid_output":
            try:
                parse_proposal(raw["proposal"], [f"S{n}" for n in range(1, len(case.passages) + 1)])
                raise AssertionError("invalid proposal unexpectedly parsed")
            except ProtocolError:
                pass
        if study["review_protocol"] == "parsed":
            review = parse_review(raw["review"], proposal)
            assert review.model_dump() == study["review"]
        web = GateWebTurn(Route(WebMode.ON, True, "audit replay"), case.as_of, case.timezone,
                          candidates=case.passages, restored=True)
        for stage in study["stages"]:
            reviewing = stage["phase"] == "review"
            current = proposal.for_review(case.question.question) if reviewing else case.question.question
            messages = [("system", REVIEW if reviewing else PROPOSE),
                        ("user", current + "\n\n" + web.block(case.passages))]
            assert digest(json.dumps(messages, ensure_ascii=False)) == stage["prompt_sha256"]
            prompts_checked += 1
        if study["gate"]["status"] != "failed":
            decision = decide(proposal, review, case.question.language)
            assert decision.status == study["gate"]["status"]
            assert list(decision.reasons) == study["gate"]["reasons"]
            assert decision.text == b["text"] and b["status"] == "completed"
            gate_checked += 1
        else:
            assert not b["text"] and b["status"] == "failed"
implementation = [Path("src/chat_harness/evaluation") / f for f in
                  ("claim_gate_study.py", "claim_gate.py", "claim_gate_protocol.py", "evidence_study.py")]
# The CLI already froze identity. A later fix made that initialization automatic
# for library callers too. The running process retained its imported old code;
# keep that exact file to reproduce the header's implementation hash.
snapshot = directory / "claim_gate_at_run_start.py"
assert digest("\n".join((snapshot if p.name == "claim_gate.py" else p).read_text()
                       for p in sorted(implementation))) == metadata["implementation_sha256"]
report = {"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(), "status": "passed",
          "planned_pairs": len(cases), "recorded_pairs": len(runs["guarded"]) - 1,
          "dispatches": len(stages), "completed_raw_hashes_checked": raw_checked,
          "prompts_reconstructed_and_checked": prompts_checked, "gate_outputs_reproduced": gate_checked,
          "frozen_ceiling": 2, "memory": "off", "new_search": False,
          "integrity_check": "ok", "foreign_key_violations": 0, "live_attempts": 0,
          "runtime_source_prompt_and_implementation_hashes": "matched",
          "source_database_access": "read-only URI", "semantic_support": "not verified by this audit"}
with (directory / "artifact-audit.json").open("x") as out:
    json.dump(report, out, indent=2)
    out.write("\n")
print(json.dumps(report))
