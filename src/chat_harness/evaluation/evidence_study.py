"""Frozen-evidence E3 experiment. The original evaluation database is read-only."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
import time
import tomllib
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import AsyncIterator, Literal, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from chat_harness.config import Binding
from chat_harness.context import pack_context
from chat_harness.controller import Controller
from chat_harness.domain import AttemptStatus, ConfigError, ContextRefused, HarnessError
from chat_harness.evaluation.evidence_protocol import ARMS, CLAIM_SUPPORT, SUFFICIENCY, digest, parse_answer
from chat_harness.evaluation.questions import Question, load_question_set
from chat_harness.evaluation.records import attempt_fields, count_to_dict, question_snapshot, read_jsonl, refused_fields
from chat_harness.search.passages import Passage, Source
from chat_harness.search.pipeline import WebTurn
from chat_harness.search.routing import Route, WebMode
from chat_harness.storage.evidence import sent_sources
from chat_harness.turn import Turn


class StudyManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source_run: Path
    question_set: Path
    question_ids: list[str] = Field(min_length=1)
    arms: list[Literal["bare", "replay", "sufficiency", "claim_support"]] = list(ARMS)
    temperature: float = Field(default=0, ge=0)
    top_p: float = Field(default=1, gt=0, le=1)


@dataclass(frozen=True)
class EvidenceCase:
    question: Question
    passages: tuple[Passage, ...]
    as_of: dt.datetime
    timezone: str | None
    source_turn_id: str

    @property
    def evidence_hash(self) -> str:
        return digest(json.dumps([asdict(p) for p in self.passages], ensure_ascii=False, sort_keys=True))


def load_study(path: Path) -> tuple[StudyManifest, list[EvidenceCase], dict]:
    try:
        raw = path.read_bytes()
        spec = StudyManifest.model_validate(tomllib.loads(raw.decode()))
    except (OSError, ValueError, ValidationError) as exc:
        raise ConfigError(f"invalid study manifest: {exc}") from None
    if not spec.arms or len(set(spec.arms)) != len(spec.arms) or len(set(spec.question_ids)) != len(spec.question_ids):
        raise ConfigError("study arms and question ids must be nonempty and unique")
    questions, set_hash = load_question_set(spec.question_set)
    approved = {q.id: q for q in questions.confirmed()}
    if any(qid not in approved for qid in spec.question_ids):
        raise ConfigError("every study question must already be confirmed in the question set (D12)")
    records = list(read_jsonl(spec.source_run))
    if not records or records[0].get("record") != "run" or not records[0].get("database"):
        raise ConfigError("source run needs an E2 run header and a saved evidence database")
    header = records[0]
    if header.get("question_set_sha256") != set_hash:
        raise ConfigError("source run and confirmed question set hashes differ")
    items = [r for r in records[1:] if r.get("record") == "item"]
    by_id = {r["question"]["id"]: r for r in items}
    if len(by_id) != len(items):
        raise ConfigError("source run contains duplicate question ids")
    database = Path(header["database"])
    if not database.exists():
        database = spec.source_run.with_name(database.name)
    if not database.is_file():
        raise ConfigError("source evidence database is missing")
    cases = []
    # Do not use ConversationStore.open: it migrates and recovers owners, which would mutate the source run.
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        for qid in spec.question_ids:
            item = by_id.get(qid)
            if item is None or item.get("question") != question_snapshot(approved[qid]):
                raise ConfigError(f"{qid}: source question/gold does not match the confirmed set")
            h = item.get("harness", {})
            web = h.get("web")
            turn_id = h.get("turn_id")
            if not turn_id or web is None or not web.get("as_of_utc"):
                raise ConfigError(f"{qid}: source run has no admitted evidence snapshot")
            sources = sent_sources(conn, turn_id)
            if len(sources) != web["passages_sent"]:
                raise ConfigError(f"{qid}: stored passages do not match the source run's count")
            if [s.alias for s in sources] != [f"S{n}" for n in range(1, len(sources) + 1)]:
                raise ConfigError(f"{qid}: stored source aliases are not contiguous")
            cases.append(EvidenceCase(approved[qid], tuple(s.passage for s in sources),
                dt.datetime.fromisoformat(web["as_of_utc"]), web.get("timezone"), turn_id))
    metadata = {
        "manifest_sha256": hashlib.sha256(raw).hexdigest(), "question_set_sha256": set_hash,
        "source_run": str(spec.source_run), "source_run_sha256": digest(spec.source_run.read_text()),
        "source_database": str(database), "question_ids": spec.question_ids,
        "evidence_sha256": digest(json.dumps([(c.question.id, c.evidence_hash) for c in cases])),
    }
    return spec, cases, metadata


def study_binding(binding: Binding, spec: StudyManifest) -> Binding:
    data = binding.model_dump()
    data["model"].update(temperature=spec.temperature, top_p=spec.top_p)
    data["execution"]["max_attempts_per_turn"] = 1
    return Binding.model_validate(data)


@dataclass(frozen=True)
class ReplayWebTurn(WebTurn):
    arm: str = "replay"

    def block(self, passages: Sequence[Passage], *, why_none: str | None = None) -> str:
        text = super().block(passages, why_none=why_none)
        if self.arm == "sufficiency":
            text += "\n\n" + SUFFICIENCY
        elif self.arm == "claim_support":
            text += "\n\n" + CLAIM_SUPPORT
        return text


def replay_web(case: EvidenceCase, arm: str) -> ReplayWebTurn:
    # A restored turn's route says it originally searched, not that this runner issues a new query.
    return ReplayWebTurn(Route(WebMode.ON, True, "replaying stored E2 evidence; no new search"),
        case.as_of, case.timezone, candidates=case.passages,
        sources=tuple(Source(p.url, (p,)) for p in case.passages), restored=True,
        none_reason="the saved source run sent no usable passage" if not case.passages else None, arm=arm)


class RuntimeChanged(ConfigError):
    pass


class StudyRecorder:
    """Use the normal attempt ledger; raw protocol JSON is not a D8 answer.

The study copies source snapshots to a separate evidence database. No fake
search/fetch record is created to satisfy the production evidence schema.
"""
    def __init__(self, store):
        self.store = store

    def attempt_dispatched(self, request, context):
        self.store.record_dispatch(request, context)

    def attempt_finished(self, turn_id, result):
        self.store.record_outcome(turn_id, result)


def save_evidence(path: Path, cases: Sequence[EvidenceCase]) -> None:
    # An isolated experiment artifact, not a migration of application or source-run schemas.
    with path.open("xb"):
        pass
    path.chmod(0o600)
    with closing(sqlite3.connect(path)) as db, db:  # closing: a connection's own `with` commits, never closes
        db.execute("CREATE TABLE sources (question_id TEXT NOT NULL, alias TEXT NOT NULL, passage_json TEXT NOT NULL, "
                   "PRIMARY KEY (question_id, alias))")
        db.executemany("INSERT INTO sources VALUES (?, ?, ?)", [(case.question.id, f"S{n}",
            json.dumps(asdict(p), ensure_ascii=False)) for case in cases for n, p in enumerate(case.passages, 1)])


class StudyController(Controller):
    """An isolated evaluation controller; production routing and prompts are unchanged."""

    case: EvidenceCase | None = None
    arm: str = "bare"
    expected_identity = None

    async def prepare(self, name: str) -> list[str]:
        notes = await super().prepare(name)
        identity = self.identity(name)
        if self.expected_identity is not None and (identity is None or not identity.serves(self.expected_identity)):
            raise RuntimeChanged("local model, build, template or slot capacity changed during the study")
        return notes

    async def new_turn(self, conversation_id, text, binding_name=None):
        assert self.case is not None and text == self.case.question.question
        binding = self.binding(binding_name)
        binding.check_limits()
        self._require_conversation(conversation_id)
        await self._claim(conversation_id, binding)
        try:
            self.require_destination(conversation_id, binding)
            await self.prepare(binding.name)
            binding = self.adapter(binding.name).binding
            policy = binding.context_policy()
            web = None if self.arm == "bare" else replay_web(self.case, self.arm)
            pack = await pack_context(self.adapter(binding.name).count_input, policy, system=None,
                                      history=(), current=text, web=web)
            if self.arm != "bare" and pack.evidence != self.case.passages:
                raise ContextRefused("all frozen passages must fit; refusing instead of comparing different evidence")
            # No turn_web record: no query/page fetch happened. The isolated evidence.db keeps the inputs.
            record = self.store.admit_turn(conversation_id, text, binding, context=policy,
                                          identity=self.identity(binding.name))
            return Turn(self.adapter(binding.name), pack.messages, conversation_id=conversation_id,
                        turn_id=record.id, budget=record.budget, recorder=StudyRecorder(self.store),
                        context=pack, model_identity=self.identity(binding.name))
        except BaseException:
            self._release(conversation_id)
            raise


async def study_item(controller: StudyController, binding: str, case: EvidenceCase, arm: str) -> dict:
    if arm not in ARMS:
        raise ConfigError(f"unknown study arm {arm}")
    controller.case, controller.arm = case, arm
    cid = controller.store.create_conversation(memory_enabled=False, web_mode="off" if arm == "bare" else "on").id
    started = time.monotonic()
    study = {"arm": arm, "conversation_id": cid, "source_turn_id": case.source_turn_id,
             "source_evidence_sha256": case.evidence_hash, "new_search": False, "runtime_consistent": True}
    try:
        turn = await controller.new_turn(cid, case.question.question, binding)
    except RuntimeChanged:
        raise
    except HarnessError as exc:
        return {"record": "item", "question": question_snapshot(case.question), **refused_fields(exc),
                "wall_time_s": round(time.monotonic() - started, 3), "study": study}
    try:
        stream = turn.dispatch()
        async for _ in stream:
            pass
    finally:
        controller.release(turn)
    result = stream.result
    parsed = parse_answer(result.text, arm, {f"S{n}": p.text for n, p in enumerate(turn.context.evidence, 1)})
    study.update(turn_id=turn.turn_id, attempt_id=result.attempt_id, protocol=parsed.audit,
        raw_output_sha256=digest(result.text),
        # The normal ledger discards interrupted partial text; never advertise a nonexistent answer.
        raw_output_location="attempt answer in the run database" if result.status is AttemptStatus.COMPLETED else None,
        input_count=count_to_dict(turn.context.input_count), passages_sent=len(turn.context.evidence),
        sent_evidence_sha256=digest(json.dumps([asdict(p) for p in turn.context.evidence], ensure_ascii=False, sort_keys=True)),
        prompt_sha256=digest(json.dumps([(str(m.role), m.content) for m in turn.context.messages], ensure_ascii=False)))
    try:
        await controller.prepare(binding)
    except HarnessError as exc:
        study["runtime_consistent"] = False
        study["runtime_check_error"] = str(exc)
    return {"record": "item", "question": question_snapshot(case.question), **attempt_fields(result),
            "text": parsed.answer if result.status is AttemptStatus.COMPLETED else "",
            "wall_time_s": round(time.monotonic() - started, 3), "study": study}


async def study_items(controller: StudyController, binding: str, cases: Sequence[EvidenceCase], arms: Sequence[str]
                      ) -> AsyncIterator[tuple[str, dict]]:
    for index, case in enumerate(cases):
        offset = index % len(arms)
        for arm in [*arms[offset:], *arms[:offset]]:
            record = await study_item(controller, binding, case, arm)
            yield arm, record
            if not record["study"]["runtime_consistent"]:
                raise RuntimeChanged("runtime changed while generating; partial results retained, comparison refused")
