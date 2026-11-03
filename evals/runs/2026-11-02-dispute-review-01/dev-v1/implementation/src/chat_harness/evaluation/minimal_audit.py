"""E8 read-only prompt/payload/decision reconstruction, not semantic verification."""

from collections import Counter
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3

from chat_harness.config import load_config
from chat_harness.domain import CallRole, ChatRequest, Message, ModelIdentity, Role
from chat_harness.evaluation.claim_gate import GateWebTurn, gate_binding
from chat_harness.evaluation.claim_gate_protocol import PROPOSE as BASE_PROPOSE, ProtocolError
from chat_harness.evaluation.completion_adapter import payload_hash, policy
from chat_harness.evaluation.detail_audit import require
from chat_harness.evaluation.detail_study import file_hash
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import load_study
from chat_harness.evaluation.minimal_controls import controls, screen
from chat_harness.evaluation.minimal_gate import ARMS, parse, proposal_protocol
from chat_harness.evaluation.minimal_protocol import PROPOSE
from chat_harness.evaluation.minimal_study import controls_hash
from chat_harness.evaluation.records import question_snapshot, read_jsonl
from chat_harness.evaluation.verdict_gate import VerdictWebTurn
from chat_harness.evaluation import verdict_protocol as review
from chat_harness.providers.llama_server import LlamaServerAdapter
from chat_harness.search.routing import Route, WebMode


def validate_rows(header, control_items, runs):
    expected = [(arm, c) for index, c in enumerate(controls())
                for arm in (ARMS if index % 2 == 0 else tuple(reversed(ARMS)))]
    require(len(expected) == len(control_items), "incomplete control comparison")
    for item, (arm, c) in zip(control_items, expected, strict=True):
        require(item["study"]["arm"] == arm and item["question"] == question_snapshot(c.case.question),
                "changed control order or question")
        require(item["diagnostic"] == screen(c, item), "changed diagnostic outcome")
    require(header["controls_sha256"] == controls_hash() and header["review_protocol_definition"] == review.protocol()
            and header["proposal_protocols"] == {a: proposal_protocol(a) for a in ARMS}, "changed protocol/control definition")
    for arm, (h, items) in runs.items():
        require(h == {**header, "arm": arm, "run_id": f"{header['study_id']}_{arm}",
                      "proposal_protocol_definition": proposal_protocol(arm)}, "changed arm header")
        require([i["question"]["id"] for i in items] == header["question_ids"], "incomplete or reordered factual arm")


def audit_run(directory, config=Path("config.local.toml")):
    directory = Path(directory)
    header = json.loads((directory / "study.json").read_text())
    state = json.loads((directory / "run-status.json").read_text())
    require(state["status"] == "comparison_complete_judging_pending", "incomplete comparison")
    for files in (header["implementation_files"], header["historical_files"]):
        for filename, sha in files.items():
            require(file_hash(filename) == sha, f"changed implementation or historical artifact: {filename}")
    require(digest(json.dumps(header["implementation_files"], sort_keys=True)) == header["implementation_sha256"],
            "changed implementation manifest")
    require(file_hash(directory / "experiment-brief.md") == header["brief_sha256"], "changed experiment brief")
    spec, cases, provenance = load_study(Path(header["manifest"]))
    for key in ("manifest_sha256", "source_run_sha256", "question_set_sha256", "evidence_sha256"):
        require(header[key] == provenance[key], "changed source provenance")
    control_items = list(read_jsonl(directory / "controls.jsonl"))
    runs = {}
    for arm in ARMS:
        rows = list(read_jsonl(directory / f"{arm}.jsonl"))
        runs[arm] = rows[0], rows[1:]
    validate_rows(header, control_items, runs)
    binding = gate_binding(load_config(config).binding(header["binding"]), spec)
    identity = ModelIdentity(**header["model_identity"])
    adapter = LlamaServerAdapter(binding)  # Construct payloads only; no HTTP.
    require(binding.execution.max_output_tokens == header["max_output_tokens"]
            and binding.execution.attempt_deadline_s == header["attempt_deadline_s"], "changed runtime limits")
    observed, stage_exports = set(), []

    def check(db, item, case, cohort):
        study, proposal, verdict = item["study"], None, None
        arm = study["arm"]
        require(study["source_evidence_sha256"] == case.evidence_hash and study["runtime_consistent"]
                and study["inference_policy"] == policy() and study["cohort"] == cohort
                and study["proposal_protocol_definition"] == proposal_protocol(arm)
                and study["review_protocol_definition"] == review.protocol(), "changed item provenance")
        if study.get("turn_id"):
            turn = db.execute("SELECT * FROM turns WHERE id=?", (study["turn_id"],)).fetchone()
            require(turn and turn["max_attempts"] == 2 and turn["destination"] == "local"
                    and turn["max_output_tokens"] == header["max_output_tokens"]
                    and turn["attempt_deadline_s"] == header["attempt_deadline_s"], "changed frozen limits")
            count = db.execute("SELECT COUNT(*) FROM attempts WHERE turn_id=?", (study["turn_id"],)).fetchone()[0]
            require(count == study["attempts_used"] == len(study["stages"]) <= 2, "changed attempt count")
        else:
            require(not study["stages"] and study["attempts_used"] == 0, "stage without a turn")
        for index, stage in enumerate(study["stages"]):
            reviewing = stage["phase"] == "review"
            require(stage["phase"] == ("proposal" if index == 0 else "review"), "reordered stage")
            stage_exports.append({"record": "stage", "arm": arm, "question_id": case.question.id, **stage, "cohort": cohort})
            require(stage["attempt_id"] not in observed, "duplicate attempt")
            observed.add(stage["attempt_id"])
            require(stage["turn_id"] == study["turn_id"] and stage["sent_evidence_sha256"] == case.evidence_hash
                    and stage["passages_sent"] == len(case.passages) and stage["runtime_consistent"]
                    and stage["input_count"]["exactness"] == "estimate" and stage["inference_policy"] == policy()
                    and stage["proposal_protocol_definition"] == proposal_protocol(arm)
                    and stage["review_protocol_definition"] == review.protocol(), "changed stage provenance")
            preflight = stage["template_preflight"]
            require(preflight["passed"] and ModelIdentity(**preflight["model_identity"]).serves(identity)
                    and all(preflight[k] == header["template_preflight"][k] for k in
                            ("inference_policy", "default_prompt_sha256", "controlled_prompt_sha256", "check")),
                    "changed rendering preflight")
            attempt = db.execute("SELECT * FROM attempts WHERE id=?", (stage["attempt_id"],)).fetchone()
            require(attempt and attempt["turn_id"] == study["turn_id"] and attempt["status"] == stage["status"]
                    and attempt["admitted_input_exactness"] == "estimate"
                    and attempt["admitted_input_tokens"] == stage["input_count"]["value"]
                    and attempt["model_file"] == identity.file_name and attempt["model_build"] == identity.build
                    and attempt["model_template_sha256"] == identity.template_sha256, "changed attempt ledger")
            web_cls = VerdictWebTurn if reviewing else GateWebTurn
            web = web_cls(Route(WebMode.ON, True, "audit replay"), case.as_of, case.timezone,
                          candidates=case.passages, restored=True)
            require(not reviewing or proposal is not None and proposal.decision == "answer", "review without parsed answer")
            system = review.REVIEW if reviewing else PROPOSE if arm == "minimal" else BASE_PROPOSE
            current = proposal.for_review(case.question.question) if reviewing else case.question.question
            messages = (Message(Role.SYSTEM, system), Message(Role.USER, current + "\n\n" + web.block(case.passages)))
            require(digest(json.dumps([(str(m.role), m.content) for m in messages], ensure_ascii=False)) == stage["prompt_sha256"],
                    "changed prompt")
            request = ChatRequest(study["conversation_id"], study["turn_id"], stage["attempt_id"], CallRole.ANSWER,
                binding.name, identity.name, messages, binding.execution.budget(), model_identity=identity)
            body = {**adapter._body(request), "chat_template_kwargs": {"enable_thinking": False}}
            require(payload_hash(body) == stage["generation_payload_sha256"] and
                    payload_hash({k: body[k] for k in ("messages", "chat_template_kwargs")}) == stage["counting_payload_sha256"],
                    "changed payload")
            saved = db.execute("SELECT content FROM messages WHERE role='assistant' AND attempt_id=?", (stage["attempt_id"],)).fetchall()
            raw = None
            if stage["status"] == "completed":
                require(len(saved) == 1 and digest(saved[0][0]) == stage["raw_output_sha256"], "changed raw output")
                raw = saved[0][0]
            else:
                require(not saved and stage["raw_output_location"] is None, "changed failed-output retention")
            status = study["review_protocol" if reviewing else "proposal_protocol"]
            if status in {"parsed", "invalid_output"}:
                require(stage["status"] == "completed" and stage["finish_reason"] == "stop", "parsed incomplete output")
                try:
                    value = review.parse_verdict(raw) if reviewing else parse(arm, raw, [f"S{n}" for n in range(1, len(case.passages) + 1)])
                except ProtocolError as exc:
                    require(status == "invalid_output" and study["gate"]["reasons"] == [str(exc)], "unexpected parse failure")
                else:
                    require(status == "parsed", "unrecorded valid output")
                    if reviewing:
                        verdict = value
                        require(study["review_verdict"] == value.value, "changed verdict")
                    else:
                        proposal = value
                        require(study["proposal_decision"] == value.decision, "changed proposal decision")
        text = proposal.render(case.question.language) if proposal is not None else ""
        require(study["proposal_text"] == text and study["proposal_sha256"] == digest(text), "changed rendered proposal")
        if study["gate"]["status"] != "failed":
            require(proposal is not None, "answer without a parsed proposal")
            if proposal.decision == "abstain":
                require(study["review_protocol"] == "not_needed" and len(study["stages"]) == 1, "abstention dispatched review")
            decision = review.decide(proposal, verdict, case.question.language)
            require(study["gate"] == {"status": decision.status, "reasons": list(decision.reasons)}
                    and item["text"] == decision.text and item["status"] == "completed", "changed gate result")
        else:
            require(item["status"] == "failed" and not item["text"], "failure became an answer")

    by_control = {c.case.question.id: c for c in controls()}
    with closing(sqlite3.connect((directory / "answers.db").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not db.execute("PRAGMA foreign_key_check").fetchall(),
                "database integrity failed")
        require(not db.execute("SELECT id FROM attempts WHERE status='dispatched'").fetchall(), "live attempts remain")
        require(not db.execute("SELECT id FROM conversations WHERE memory_enabled != 0").fetchall(), "memory enabled")
        for item in control_items:
            check(db, item, by_control[item["question"]["id"]].case, "control")
        for index, case in enumerate(cases):
            for arm in (ARMS if index % 2 == 0 else tuple(reversed(ARMS))):
                item = runs[arm][1][index]
                require(item["question"] == question_snapshot(case.question) and item["study"]["arm"] == arm, "changed factual question/arm")
                check(db, item, case, "factual")
        require(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == len(observed) == state["dispatches"], "missing dispatches")
    require(stage_exports == list(read_jsonl(directory / "stages.jsonl")), "changed stage export")
    require(state["control_items"] == len(control_items) and state["factual_items"] == 2 * len(cases), "changed progress counters")
    for filename, expected in (("evidence.db", cases), ("control-evidence.db", [c.case for c in controls()])):
        with closing(sqlite3.connect((directory / filename).resolve().as_uri() + "?mode=ro", uri=True)) as db:
            require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "source database integrity failed")
            require(db.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == sum(len(c.passages) for c in expected), "changed source count")
            for case in expected:
                saved = [json.loads(r[0]) for r in db.execute(
                    "SELECT passage_json FROM sources WHERE question_id=? ORDER BY CAST(SUBSTR(alias,2) AS INTEGER)", (case.question.id,))]
                require(saved == [asdict(p) for p in case.passages], "changed saved evidence")
    require(all((directory / f).stat().st_mode & 0o777 == 0o600 for f in ("answers.db", "evidence.db", "control-evidence.db")),
            "changed database permissions")
    result = {"artifact_integrity": "passed", "scope": "provenance/decision reconstruction, not semantic verification",
              "local_dispatches": len(observed), "frozen_ceiling": 2, "input_count_exactness": "estimate"}
    for arm, (_, items) in runs.items():
        cs = [i for i in control_items if i["study"]["arm"] == arm]
        all_items = cs + items
        result[arm] = {
            "control_screen_passed": sum(i["diagnostic"]["passed"] for i in cs), "control_planned": len(cs),
            "supported_controls_preserved": sum(i["diagnostic"]["passed"] for i in cs if i["diagnostic"]["expected"] == "answer"),
            "supported_controls_planned": sum(i["diagnostic"]["expected"] == "answer" for i in cs),
            "factual_gate_statuses": dict(Counter(i["study"]["gate"]["status"] for i in items)),
            "invalid_proposals": sum(i["study"]["proposal_protocol"] == "invalid_output" for i in all_items),
            "invalid_reviews": sum(i["study"]["review_protocol"] == "invalid_output" for i in all_items),
            "dispatches": sum(i["study"]["attempts_used"] for i in all_items),
            "dispatch_time_s": round(sum(s["wall_time_s"] for i in all_items for s in i["study"]["stages"]), 3),
            "item_wall_time_s": round(sum(i["wall_time_s"] for i in all_items), 3)}
    return result
