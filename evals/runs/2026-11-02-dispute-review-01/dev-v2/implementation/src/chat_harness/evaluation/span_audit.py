"""E11 read-only source/proposal/payload/decision reconstruction; not truth verification."""

from collections import Counter
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3

from chat_harness.config import load_config
from chat_harness.domain import CallRole, ChatRequest, Message, ModelIdentity, Role
from chat_harness.evaluation.claim_gate import GateWebTurn, gate_binding
from chat_harness.evaluation.claim_gate_protocol import ProtocolError
from chat_harness.evaluation.completion_adapter import payload_hash, policy
from chat_harness.evaluation.detail_audit import require
from chat_harness.evaluation.detail_study import file_hash
from chat_harness.evaluation.evidence_protocol import digest
from chat_harness.evaluation.evidence_study import load_study
from chat_harness.evaluation.minimal_protocol import protocol as proposal_protocol
from chat_harness.evaluation.records import question_snapshot, read_jsonl
from chat_harness.evaluation.span_controls import controls, screen
from chat_harness.evaluation.span_gate import ARMS, decide, parse_review, review_protocol
from chat_harness.evaluation.span_study import check_frozen, controls_hash, load_proposals
from chat_harness.evaluation import span_protocol as candidate, relation_protocol as baseline
from chat_harness.providers.llama_server import LlamaServerAdapter
from chat_harness.evaluation.span_evidence import SpanWebTurn, catalog_hash
from chat_harness.evaluation.span_adapter import response_format
from chat_harness.search.routing import Route, WebMode


def validate_rows(header, control_items, runs):
    expected = [(arm, c) for index, c in enumerate(controls())
                for arm in (ARMS if index % 2 == 0 else tuple(reversed(ARMS)))]
    require(len(expected) == len(control_items), "incomplete control comparison")
    for item, (arm, c) in zip(control_items, expected, strict=True):
        require(item["study"]["arm"] == arm and item["question"] == question_snapshot(c.case.question),
                "changed control order/question")
        require(item["diagnostic"] == screen(c, item), "changed control outcome")
    require(header["controls_sha256"] == controls_hash() and header["review_protocols"] == {a: review_protocol(a) for a in ARMS}
            and header["proposal_protocol_definition"] == proposal_protocol(), "changed protocol/control definition")
    for arm, (h, items) in runs.items():
        require(h == {**header, "arm": arm, "run_id": f"{header['study_id']}_{arm}",
                      "review_protocol_definition": review_protocol(arm)}, "changed arm header")
        require([i["question"]["id"] for i in items] == header["question_ids"], "incomplete/reordered factual arm")


def audit_run(directory, config=Path("config.local.toml")):
    directory = Path(directory)
    header = json.loads((directory / "study.json").read_text())
    state = json.loads((directory / "run-status.json").read_text())
    require(state["status"] == "comparison_complete_judging_pending", "incomplete comparison")
    check_frozen(header)
    require(digest(json.dumps(header["implementation_files"], sort_keys=True)) == header["implementation_sha256"],
            "changed implementation manifest")
    require(file_hash(directory / "experiment-brief.md") == header["brief_sha256"], "changed experiment brief")
    spec, cases, provenance = load_study(Path(header["manifest"]))
    for key in ("manifest_sha256", "source_run_sha256", "question_set_sha256", "evidence_sha256"):
        require(header[key] == provenance[key], "changed source provenance")
    _, proposals = load_proposals(Path(header["previous"]), cases, provenance)
    cs = list(read_jsonl(directory / "controls.jsonl"))
    runs = {}
    for arm in ARMS:
        rows = list(read_jsonl(directory / f"{arm}.jsonl"))
        runs[arm] = rows[0], rows[1:]
    validate_rows(header, cs, runs)
    binding = gate_binding(load_config(config).binding(header["binding"]), spec)
    identity = ModelIdentity(**header["model_identity"])
    adapter = LlamaServerAdapter(binding)  # Payload construction only; no HTTP.
    require(binding.execution.max_output_tokens == header["max_output_tokens"]
            and binding.execution.attempt_deadline_s == header["attempt_deadline_s"], "changed runtime limits")
    observed, exports = set(), []

    def check(db, item, case, proposal, cohort):
        study, review = item["study"], None
        arm, sources = study["arm"], [f"S{n}" for n in range(1, len(case.passages)+1)]
        require(item["question"] == question_snapshot(case.question) and study["supplied_proposal"]
                and study["source_evidence_sha256"] == case.evidence_hash and study["runtime_consistent"]
                and study["cohort"] == cohort and study["inference_policy"] == policy()
                and study["proposal_protocol_definition"] == proposal_protocol()
                and study["review_protocol_definition"] == review_protocol(arm), "changed item provenance")
        if arm == "spans":
            require(study["span_catalog_sha256"] == catalog_hash(case.passages), "changed span catalog")
        require(study["proposal_protocol"] == "parsed" and study["proposal_decision"] == proposal.decision
                and study["proposal_object_sha256"] == digest(proposal.model_dump_json())
                and study["proposal_text"] == proposal.render(case.question.language)
                and study["proposal_sha256"] == digest(study["proposal_text"]), "changed supplied proposal")
        if study.get("turn_id"):
            turn = db.execute("SELECT * FROM turns WHERE id=?", (study["turn_id"],)).fetchone()
            require(turn and turn["max_attempts"] == 2 and turn["destination"] == "local"
                    and turn["max_output_tokens"] == header["max_output_tokens"]
                    and turn["attempt_deadline_s"] == header["attempt_deadline_s"], "changed frozen limits")
            count = db.execute("SELECT COUNT(*) FROM attempts WHERE turn_id=?", (study["turn_id"],)).fetchone()[0]
            require(count == study["attempts_used"] == len(study["stages"]) <= 1, "changed supplied-review count")
        else:
            require(not study["stages"] and study["attempts_used"] == 0, "stage without a turn")
        for stage in study["stages"]:
            require(stage["phase"] == "review" and proposal.decision == "answer", "fictitious proposal/review")
            exports.append({"record": "stage", "arm": arm, "question_id": case.question.id, **stage, "cohort": cohort})
            require(stage["attempt_id"] not in observed, "duplicate attempt")
            observed.add(stage["attempt_id"])
            require(stage["turn_id"] == study["turn_id"] and stage["sent_evidence_sha256"] == case.evidence_hash
                    and stage["passages_sent"] == len(case.passages) and stage["runtime_consistent"]
                    and stage["input_count"]["exactness"] == "estimate" and stage["inference_policy"] == policy()
                    and stage["proposal_protocol_definition"] == proposal_protocol()
                    and stage["review_protocol_definition"] == review_protocol(arm), "changed stage provenance")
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
            web_type = SpanWebTurn if arm == "spans" else GateWebTurn
            web = web_type(Route(WebMode.ON, True, "audit replay"), case.as_of, case.timezone,
                           candidates=case.passages, restored=True)
            messages = (Message(Role.SYSTEM, candidate.REVIEW if arm == "spans" else baseline.REVIEW),
                        Message(Role.USER, proposal.for_review(case.question.question) + "\n\n" + web.block(case.passages)))
            require(digest(json.dumps([(str(m.role), m.content) for m in messages], ensure_ascii=False)) == stage["prompt_sha256"],
                    "changed prompt")
            request = ChatRequest(study["conversation_id"], study["turn_id"], stage["attempt_id"], CallRole.ANSWER,
                binding.name, identity.name, messages, binding.execution.budget(), model_identity=identity)
            body = {**adapter._body(request), "chat_template_kwargs": {"enable_thinking": False}}
            if arm == "spans" and review_protocol(arm).get("response_format"):
                body["response_format"] = response_format(messages, kind=review_protocol(arm)["response_format"])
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
            status = study["review_protocol"]
            if status in {"parsed", "invalid_output"}:
                require(stage["status"] == "completed" and stage["finish_reason"] == "stop", "parsed incomplete output")
                try:
                    review = parse_review(arm, raw, case.passages, question=case.question.question, proposal=proposal)
                except ProtocolError as exc:
                    require(status == "invalid_output" and study["gate"]["reasons"] == [str(exc)], "unexpected parse failure")
                else:
                    require(status == "parsed" and study["review_result"] ==
                            (candidate.resolve(review, case.passages).labels if arm == "spans" else review.model_dump()), "changed source/verdict labels")
                    if arm == "spans":
                        resolved = candidate.resolve(review, case.passages)
                        require(study["selected_spans"] == resolved.selected and
                                study["rejected_support"] == list(resolved.rejected_support), "changed span validation")
        if study["gate"]["status"] != "failed":
            if proposal.decision == "abstain":
                require(study["review_protocol"] == "not_needed" and not study["stages"], "saved abstention dispatched")
            decision = decide(arm, proposal, review, case.passages, case.question.language, question=case.question.question)
            require(study["gate"] == {"status": decision.status, "reasons": list(decision.reasons)}
                    and item["text"] == decision.text and item["status"] == "completed", "changed gate result")
        else:
            require(item["status"] == "failed" and not item["text"], "failure became an answer")

    by_id = {c.case.question.id: c for c in controls()}
    with closing(sqlite3.connect((directory / "answers.db").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not db.execute("PRAGMA foreign_key_check").fetchall(),
                "database integrity failed")
        require(not db.execute("SELECT id FROM attempts WHERE status='dispatched'").fetchall(), "live attempts remain")
        require(not db.execute("SELECT id FROM conversations WHERE memory_enabled!=0").fetchall(), "memory enabled")
        for item in cs:
            c = by_id[item["question"]["id"]]
            check(db, item, c.case, c.proposal, "control")
        for index, (case, proposal) in enumerate(zip(cases, proposals, strict=True)):
            for arm in (ARMS if index % 2 == 0 else tuple(reversed(ARMS))):
                check(db, runs[arm][1][index], case, proposal, "factual")
        require(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == len(observed) == state["dispatches"], "missing dispatches")
    require(exports == list(read_jsonl(directory / "stages.jsonl")), "changed stage export")
    require(state["control_items"] == len(cs) and state["factual_items"] == 2*len(cases), "changed progress counters")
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
        arm_controls = [i for i in cs if i["study"]["arm"] == arm]
        all_items = arm_controls + items
        result[arm] = {"control_checks_passed": sum(i["diagnostic"]["passed"] for i in arm_controls),
            "control_planned": len(arm_controls),
            "supported_controls_released": sum(i["study"]["gate"]["status"] == "released" for i in arm_controls
                                               if i["diagnostic"]["expected"] == "released"),
            "supported_controls_with_relevant_citations": sum(i["diagnostic"]["passed"] for i in arm_controls
                                               if i["diagnostic"]["expected"] == "released"),
            "supported_controls_planned": sum(i["diagnostic"]["expected"] == "released" for i in arm_controls),
            "exact_source_label_cases": sum(i["diagnostic"]["source_labels_exact"] is True for i in arm_controls),
            "factual_gate_statuses": dict(Counter(i["study"]["gate"]["status"] for i in items)),
            "invalid_reviews": sum(i["study"]["review_protocol"] == "invalid_output" for i in all_items),
            "rejected_support_entries": sum(len(i["study"].get("rejected_support", [])) for i in all_items),
            "dispatches": sum(i["study"]["attempts_used"] for i in all_items),
            "dispatch_time_s": round(sum(s["wall_time_s"] for i in all_items for s in i["study"]["stages"]), 3)}
    return result
