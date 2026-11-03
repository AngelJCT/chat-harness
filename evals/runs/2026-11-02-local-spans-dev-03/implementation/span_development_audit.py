"""Reconstruct a saved E11 development version using its frozen instruction."""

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
from chat_harness.evaluation.span_controls import development_controls, screen
from chat_harness.evaluation.span_protocol import decide, resolve, parse_review
from chat_harness.evaluation.records import question_snapshot, read_jsonl
from chat_harness.providers.llama_server import LlamaServerAdapter
from chat_harness.evaluation.span_evidence import SpanWebTurn, catalog_hash
from chat_harness.evaluation.span_adapter import response_format
from chat_harness.search.routing import Route, WebMode


def audit_development(directory, config=Path("config.local.toml")):
    directory = Path(directory)
    header = json.loads((directory / "study.json").read_text())
    state = json.loads((directory / "run-status.json").read_text())
    rows = list(read_jsonl(directory / "controls.jsonl"))
    cs = development_controls()
    require(state["status"] == "development_complete" and len(rows) == len(cs) == state["items"], "incomplete development")
    require(header["purpose"] == "development_only" and header["frozen_ceiling"] == 2
            and header["inference_policy"] == policy(), "changed development policy")
    require(header["protocol"]["review_instruction_sha256"] == digest(header["review_instruction"]), "changed instruction")
    for path, sha in header["implementation_files"].items():
        require(file_hash(directory / "implementation" / Path(path).name) == sha, "changed saved implementation")
    require(header["control_ids"] == [c.case.question.id for c in cs]
            and header["source_hashes"] == {c.case.question.id: c.case.evidence_hash for c in cs}, "changed development cases")
    spec, _, _ = load_study(Path("evals/factual/completion-pilot.toml"))
    binding = gate_binding(load_config(config).binding(header["binding"]), spec)
    identity = ModelIdentity(**header["model_identity"])
    adapter = LlamaServerAdapter(binding)  # Payload construction only; no HTTP.
    require(binding.execution.max_output_tokens == header["max_output_tokens"]
            and binding.execution.attempt_deadline_s == header["attempt_deadline_s"]
            and header["sampling"] == {"temperature": binding.model.temperature, "top_p": binding.model.top_p}, "changed limits")
    observed = set()
    with closing(sqlite3.connect((directory / "answers.db").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                and not db.execute("PRAGMA foreign_key_check").fetchall(), "invalid development database")
        require(not db.execute("SELECT id FROM conversations WHERE memory_enabled!=0").fetchall(), "memory enabled")
        for item, c in zip(rows, cs, strict=True):
            case, proposal, study = c.case, c.proposal, item["study"]
            require(item["question"] == question_snapshot(case.question) and study["arm"] == "spans"
                    and study["supplied_proposal"] and study["source_evidence_sha256"] == case.evidence_hash
                    and study["proposal_object_sha256"] == digest(proposal.model_dump_json())
                    and study["proposal_text"] == proposal.render(case.question.language), "changed input")
            require(study["span_catalog_sha256"] == catalog_hash(case.passages), "changed span catalog")
            require(item["diagnostic"] == screen(c, item), "changed development outcome")
            turn = db.execute("SELECT * FROM turns WHERE id=?", (study["turn_id"],)).fetchone()
            require(turn["max_attempts"] == 2 and turn["destination"] == "local"
                    and turn["max_output_tokens"] == header["max_output_tokens"]
                    and turn["attempt_deadline_s"] == header["attempt_deadline_s"], "changed frozen limits")
            require(len(study["stages"]) == study["attempts_used"] == 1, "changed development count")
            stage = study["stages"][0]
            require(stage["attempt_id"] not in observed, "duplicate attempt")
            observed.add(stage["attempt_id"])
            require(stage["phase"] == "review" and stage["turn_id"] == study["turn_id"]
                    and stage["sent_evidence_sha256"] == case.evidence_hash
                    and stage["passages_sent"] == len(case.passages) and stage["runtime_consistent"]
                    and stage["input_count"]["exactness"] == "estimate"
                    and stage["review_protocol_definition"] == header["protocol"], "changed stage")
            attempt = db.execute("SELECT * FROM attempts WHERE id=?", (stage["attempt_id"],)).fetchone()
            require(attempt["turn_id"] == study["turn_id"] and attempt["status"] == stage["status"]
                    and attempt["admitted_input_exactness"] == "estimate"
                    and attempt["admitted_input_tokens"] == stage["input_count"]["value"]
                    and attempt["model_file"] == identity.file_name and attempt["model_build"] == identity.build
                    and attempt["model_template_sha256"] == identity.template_sha256, "changed ledger")
            web = SpanWebTurn(Route(WebMode.ON, True, "audit replay"), case.as_of, case.timezone,
                              candidates=case.passages, restored=True)
            messages = (Message(Role.SYSTEM, header["review_instruction"]),
                        Message(Role.USER, proposal.for_review(case.question.question) + "\n\n" + web.block(case.passages)))
            require(digest(json.dumps([(str(m.role), m.content) for m in messages], ensure_ascii=False)) == stage["prompt_sha256"], "changed prompt")
            request = ChatRequest(study["conversation_id"], study["turn_id"], stage["attempt_id"], CallRole.ANSWER,
                                  binding.name, identity.name, messages, binding.execution.budget(), model_identity=identity)
            body = {**adapter._body(request), "chat_template_kwargs": {"enable_thinking": False}}
            if header["protocol"].get("response_format"):
                body["response_format"] = response_format(messages, kind=header["protocol"]["response_format"])
            require(payload_hash(body) == stage["generation_payload_sha256"] and
                    payload_hash({k: body[k] for k in ("messages", "chat_template_kwargs")}) == stage["counting_payload_sha256"], "changed payload")
            raw = db.execute("SELECT content FROM messages WHERE role='assistant' AND attempt_id=?", (stage["attempt_id"],)).fetchall()
            if stage["status"] == "completed":
                require(len(raw) == 1 and digest(raw[0][0]) == stage["raw_output_sha256"], "changed raw review")
            else:
                require(not raw and study["gate"]["status"] == "failed", "failed call became an answer")
                continue
            if stage["finish_reason"] != "stop":
                require(study["gate"]["status"] == "failed" and not item["text"], "unfinished answer released")
                continue
            try:
                review = parse_review(raw[0][0], case.passages, version=header["protocol"]["name"], question=case.question.question, proposal=proposal)
            except ProtocolError as exc:
                require(study["review_protocol"] == "invalid_output" and not item["text"]
                        and study["gate"] == {"status": "failed", "reasons": [str(exc)]}, "changed invalid review")
            else:
                decision = decide(proposal, review, case.passages, case.question.language, question=case.question.question)
                resolved = resolve(review, case.passages)
                require(study["selected_spans"] == resolved.selected and
                        study["rejected_support"] == list(resolved.rejected_support), "changed span validation")
                require(study["review_protocol"] == "parsed" and study["review_result"] == resolve(review, case.passages).labels
                        and study["gate"] == {"status": decision.status, "reasons": list(decision.reasons)}
                        and item["text"] == decision.text, "changed decision")
        require(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == len(observed) == state["dispatches"], "missing dispatches")
    with closing(sqlite3.connect((directory / "evidence.db").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        require(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "invalid source database")
        for c in cs:
            saved = [json.loads(r[0]) for r in db.execute(
                "SELECT passage_json FROM sources WHERE question_id=? ORDER BY CAST(SUBSTR(alias,2) AS INTEGER)", (c.case.question.id,))]
            require(saved == [asdict(p) for p in c.case.passages], "changed saved evidence")
    require(all((directory / f).stat().st_mode & 0o777 == 0o600 for f in ("answers.db", "evidence.db")), "changed permissions")
    require(state["checks_passed"] == sum(i["diagnostic"]["passed"] for i in rows), "changed outcome total")
    return {"artifact_integrity": "passed", "purpose": "development_only", "dispatches": len(observed),
            "checks_passed": state["checks_passed"], "denominator": len(cs), "protocol": header["protocol"]}
