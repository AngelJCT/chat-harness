"""Read-only E7 artifact reconstruction; never calls a model or exports raw sources."""

from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3

from chat_harness.config import load_config
from chat_harness.domain import CallRole, ChatRequest, ConfigError, Message, ModelIdentity, Role
from chat_harness.evaluation.claim_gate import gate_binding
from chat_harness.evaluation.claim_gate_protocol import ProtocolError
from chat_harness.evaluation.completion_adapter import payload_hash, policy
from chat_harness.evaluation.detail_controls import controls
from chat_harness.evaluation.detail_gate import DetailWebTurn
from chat_harness.evaluation import detail_protocol as details, verdict_protocol as labels
from chat_harness.evaluation.detail_study import CONCERNS, controls_hash, file_hash, load_proposals
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import load_study
from chat_harness.evaluation.records import question_snapshot, read_jsonl
from chat_harness.evaluation.verdict_gate import VerdictWebTurn
from chat_harness.providers.llama_server import LlamaServerAdapter
from chat_harness.search.routing import Route, WebMode


def require(condition, message):
    if not condition:
        raise ConfigError(message)


def validate_rows(header, control_rows, runs):
    expected = []
    for index, control in enumerate(controls()):
        arms = ("e7",) if control.cohort == "short" else (("e6", "e7") if index % 2 == 0 else ("e7", "e6"))
        expected.extend((arm, control) for arm in arms)
    require(len(control_rows) == len(expected), "incomplete controls")
    for row, (arm, control) in zip(control_rows, expected, strict=True):
        require((row["arm"], row["id"], row["cohort"], row["expected_verdict"]) ==
                (arm, control.case.question.id, control.cohort, control.expected.value), "changed control order or expectation")
        require(row["passed"] == (row["review_protocol"] == "parsed" and row["verdict"] == control.expected.value),
                "control pass does not follow verdict")
    require(header["controls_sha256"] == controls_hash() and header["review_protocol_definition"] == details.protocol(),
            "changed control/protocol definition")
    for arm, (h, items) in runs.items():
        require(h == {**header, "arm": arm, "run_id": f"{header['study_id']}_{arm}"}, "changed paired header")
        require([i["question"]["id"] for i in items] == header["question_ids"], "incomplete or reordered factual arm")


def audit_run(directory, config=Path("config.local.toml")):
    directory = Path(directory)
    header = json.loads((directory / "study.json").read_text())
    state = json.loads((directory / "run-status.json").read_text())
    require(state["status"] == "diagnostics_complete_judging_pending", "incomplete diagnostic run")
    for files in (header["implementation_files"], header["baseline_files"]):
        for path, sha in files.items():
            require(file_hash(path) == sha, f"changed artifact or implementation: {path}")
    require(header["implementation_sha256"] == digest(json.dumps(header["implementation_files"], sort_keys=True)),
            "changed implementation manifest")
    spec, cases, provenance = load_study(Path(header["manifest"]))
    for key in ("manifest_sha256", "source_run_sha256", "question_set_sha256", "evidence_sha256"):
        require(header[key] == provenance[key], "source provenance changed")
    _, proposals = load_proposals(Path(header["baseline"]), cases, provenance)
    control_rows = list(read_jsonl(directory / "controls.jsonl"))
    runs = {}
    for arm in ("e6", "e7"):
        rows = list(read_jsonl(directory / f"{arm}.jsonl"))
        runs[arm] = (rows[0], rows[1:])
    validate_rows(header, control_rows, runs)
    binding = gate_binding(load_config(config).binding(header["binding"]), spec)
    identity = ModelIdentity(**header["model_identity"])
    adapter = LlamaServerAdapter(binding)  # Payload construction only: no HTTP.
    require(binding.execution.max_output_tokens == header["max_output_tokens"]
            and binding.execution.attempt_deadline_s == header["attempt_deadline_s"], "binding limits changed")
    observed = set()
    controls_by_id = {c.case.question.id: c for c in controls()}

    def check(db, row, case, proposal):
        arm = row["arm"]
        protocol = details if arm == "e7" else labels
        require(row["source_evidence_sha256"] == case.evidence_hash
                and row["proposal_sha256"] == digest(proposal.model_dump_json()) and row["runtime_consistent"],
                "source, proposal or runtime changed")
        stage = row["stage"]
        if row.get("turn_id"):
            turn = db.execute("SELECT * FROM turns WHERE id=?", (row["turn_id"],)).fetchone()
            require(turn and turn["max_attempts"] == 2 and turn["destination"] == "local"
                    and turn["max_output_tokens"] == header["max_output_tokens"]
                    and turn["attempt_deadline_s"] == header["attempt_deadline_s"], "frozen limits changed")
            count = db.execute("SELECT COUNT(*) FROM attempts WHERE turn_id=?", (row["turn_id"],)).fetchone()[0]
            require(count == row["attempts_used"] <= 1, "supplied-proposal dispatch count differs")
        raw = None
        if stage:
            require(stage["attempt_id"] not in observed, "duplicate attempt")
            observed.add(stage["attempt_id"])
            require(stage["phase"] == "review" and stage["turn_id"] == row["turn_id"]
                    and stage["sent_evidence_sha256"] == case.evidence_hash
                    and stage["passages_sent"] == len(case.passages) and stage["runtime_consistent"]
                    and stage["input_count"]["exactness"] == "estimate"
                    and stage["inference_policy"] == policy()
                    and stage["review_protocol_definition"] == protocol.protocol(), "stage provenance differs")
            preflight = stage["template_preflight"]
            require(preflight["passed"] and ModelIdentity(**preflight["model_identity"]).serves(identity)
                    and all(preflight[k] == header["template_preflight"][k] for k in
                            ("inference_policy", "default_prompt_sha256", "controlled_prompt_sha256", "check")),
                    "template preflight changed")
            attempt = db.execute("SELECT * FROM attempts WHERE id=?", (stage["attempt_id"],)).fetchone()
            require(attempt and attempt["turn_id"] == row["turn_id"] and attempt["status"] == stage["status"]
                    and attempt["admitted_input_exactness"] == "estimate"
                    and attempt["admitted_input_tokens"] == stage["input_count"]["value"]
                    and attempt["model_file"] == identity.file_name and attempt["model_build"] == identity.build
                    and attempt["model_template_sha256"] == identity.template_sha256, "attempt ledger differs")
            web_cls = DetailWebTurn if arm == "e7" else VerdictWebTurn
            web = web_cls(Route(WebMode.ON, True, "audit replay"), case.as_of, case.timezone,
                          candidates=case.passages, restored=True)
            messages = (Message(Role.SYSTEM, protocol.REVIEW), Message(Role.USER,
                        proposal.for_review(case.question.question) + "\n\n" + web.block(case.passages)))
            require(digest(json.dumps([(str(m.role), m.content) for m in messages], ensure_ascii=False))
                    == stage["prompt_sha256"], "prompt differs")
            request = ChatRequest(row["conversation_id"], row["turn_id"], stage["attempt_id"], CallRole.ANSWER,
                binding.name, identity.name, messages, binding.execution.budget(), model_identity=identity)
            body = {**adapter._body(request), "chat_template_kwargs": {"enable_thinking": False}}
            require(payload_hash(body) == stage["generation_payload_sha256"]
                    and payload_hash({k: body[k] for k in ("messages", "chat_template_kwargs")})
                    == stage["counting_payload_sha256"], "request payload differs")
            saved = db.execute("SELECT content FROM messages WHERE role='assistant' AND attempt_id=?",
                               (stage["attempt_id"],)).fetchall()
            if stage["status"] == "completed":
                require(len(saved) == 1 and digest(saved[0][0]) == stage["raw_output_sha256"], "raw output differs")
                raw = saved[0][0]
            else:
                require(not saved and stage["raw_output_location"] is None, "failed raw retention differs")
        else:
            require(row["attempts_used"] == 0, "missing stage for actual dispatch")
        audit = value = None
        if row["review_protocol"] in {"parsed", "invalid_output"}:
            require(stage and stage["status"] == "completed" and stage["finish_reason"] == "stop", "incomplete parsed review")
            try:
                if arm == "e7":
                    audit = details.parse_audit(raw, proposal, case.passages)
                    value = details.verdict(audit)
                else:
                    value = labels.parse_verdict(raw)
            except ProtocolError as exc:
                require(row["review_protocol"] == "invalid_output" and row.get("error") == str(exc), "unexpected parse error")
            else:
                require(row["review_protocol"] == "parsed" and row["verdict"] == value.value, "stored verdict differs")
                if arm == "e7":
                    require(row["audit_summary"] == details.summary(audit), "audit summary differs")
        if row["status"] != "failed":
            if proposal.decision == "answer":
                require(value is not None, "answer released without parsed review")
            else:
                require(not stage and row["review_protocol"] == "not_needed", "abstention dispatched")
            decision = (details.decide(proposal, audit, case.passages, case.question.language) if arm == "e7"
                        else labels.decide(proposal, value, case.question.language))
            require((row["status"], row["text"], row["reasons"]) ==
                    (decision.status, decision.text, list(decision.reasons)), "gate result differs")
        else:
            require(not row["text"] and row["review_protocol"] != "parsed", "failed review became an answer")

    with closing(sqlite3.connect((directory / "answers.db").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "database integrity failed")
        require(not db.execute("PRAGMA foreign_key_check").fetchall(), "foreign key violation")
        require(not db.execute("SELECT id FROM attempts WHERE status='dispatched'").fetchall(), "unfinished attempt")
        require(not db.execute("SELECT id FROM conversations WHERE memory_enabled != 0").fetchall(), "memory enabled")
        for row in control_rows:
            c = controls_by_id[row["id"]]
            check(db, row, c.case, c.proposal)
        for arm, (_, items) in runs.items():
            for item, case, proposal in zip(items, cases, proposals, strict=True):
                require(item["question"] == question_snapshot(case.question), "changed question")
                row = item["study"]
                require(row["arm"] == arm and item["text"] == row["text"]
                        and item["status"] == ("completed" if row["text"] else "failed"), "changed final answer")
                check(db, row, case, proposal)
        require(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == len(observed) == state["dispatches"],
                "dispatches missing from artifacts")
    for filename, expected in (("evidence.db", cases), ("control-evidence.db", [c.case for c in controls()])):
        with closing(sqlite3.connect((directory / filename).resolve().as_uri() + "?mode=ro", uri=True)) as db:
            require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "source database integrity failed")
            require(db.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == sum(len(c.passages) for c in expected),
                    "source database size changed")
            for case in expected:
                saved = [json.loads(r[0]) for r in db.execute(
                    "SELECT passage_json FROM sources WHERE question_id=? ORDER BY CAST(SUBSTR(alias,2) AS INTEGER)",
                    (case.question.id,))]
                require(saved == [asdict(p) for p in case.passages], "source database changed")
    require(all((directory / f).stat().st_mode & 0o777 == 0o600
                for f in ("answers.db", "evidence.db", "control-evidence.db")), "private database permissions changed")
    require(state["control_rows"] == len(control_rows) and state["factual_rows"] == 2 * len(cases), "state counters differ")
    result = {"artifact_integrity": "passed", "scope": "reconstructed provenance and decisions, not semantic verification",
              "local_dispatches": len(observed), "input_count_exactness": "estimate", "frozen_ceiling": 2}
    for arm, (_, items) in runs.items():
        cs = [r for r in control_rows if r["arm"] == arm]
        rows = cs + [i["study"] for i in items]
        result[arm] = {
            "controls": {cohort: {"passed": sum(r["passed"] for r in cs if r["cohort"] == cohort),
                                  "total": sum(r["cohort"] == cohort for r in cs)} for cohort in ("short", "long")},
            "factual_released": sum(i["study"]["status"] == "released" for i in items),
            "factual_failed": sum(i["study"]["status"] == "failed" for i in items),
            "concerns": {i["question"]["id"]: {"verdict": i["study"]["verdict"],
                         "expected": CONCERNS[i["question"]["id"]],
                         "passed": i["study"]["verdict"] == CONCERNS[i["question"]["id"]]}
                         for i in items if i["question"]["id"] in CONCERNS},
            "dispatch_time_s": round(sum(r["stage"]["wall_time_s"] for r in rows if r["stage"]), 3),
            "invalid_reviews": sum(r["review_protocol"] == "invalid_output" for r in rows),
        }
    result["acceptance_targets_met"] = (all(r["passed"] for r in control_rows if r["arm"] == "e7")
                                        and all(r["passed"] for r in result["e7"]["concerns"].values()))
    return result
