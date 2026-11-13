"""Feedback on answers (T12a, D11): Correct and Mark good.

Each is an explicit user action on a turn's stored answer, in a conversation
with Remember across chats on, and saves one memory item at revision 1,
active at once:
- Correct, saved as a note: the user's text as an ordinary note (a fact),
  through the remember path, so maintenance derives it as usual;
- Correct, saved as an example: an exemplar whose answer is the user's text;
- Mark good: an exemplar whose answer is the stored answer, unchanged.
  Refused for an answer carrying D8 flags, and for an answer that already has
  an active approval.

An exemplar copies the request it answered and takes an applicability phrase
(the request, unless the user gives a shorter one). The item and its feedback
row commit in one transaction; database triggers recheck what is checked here.

A feedback row holds references only: the answer's message, turn, attempt,
and conversation, the turn's binding and model, and the memory item. It never
holds text, so forgetting the item reaches every copy of the correction. The
turn's evidence (turn_evidence) and the memory its attempt sent
(attempt_memory) are reached by those ids, never copied.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from chat_harness.domain import HarnessError, new_id
from chat_harness.grounding import INFORMATION_KINDS
from chat_harness.memory import (
    APPROVAL,
    EXEMPLAR,
    PROVENANCE,
    SHORT_ID,
    MemoryItem,
    MemoryOff,
    clean_applicability,
    clean_project,
    clean_text,
)
from chat_harness.storage.memory import UNCHANGED, insert_note, new_note
from chat_harness.storage.store import ConversationStore, _now

TYPES = ("correction", "approval")
SAVED_AS = ("note", "exemplar")
MEMORY_OFF = ("Remember across chats is off for this conversation: it saves no memory and retrieves none, so "
              "an answer here cannot be corrected into memory or marked good; nothing was saved")


class UnknownAnswer(HarnessError):
    pass


class FeedbackRefused(HarnessError):
    """The answer cannot take this feedback (not its turn's answer, flagged, or already approved)."""


@dataclass(frozen=True)
class Feedback:
    id: str
    feedback_type: str  # correction | approval
    saved_as: str  # note | exemplar
    memory_id: str
    message_id: str
    turn_id: str
    attempt_id: str
    conversation_id: str
    binding_name: str
    model_id: str
    created_at: str


@dataclass(frozen=True)
class Answer:
    """A stored assistant message, as feedback reads it."""

    message_id: str
    turn_id: str
    attempt_id: str
    conversation_id: str
    binding_name: str
    model_id: str
    request_text: str
    answer_text: str
    project: str | None
    memory_enabled: bool
    is_turn_answer: bool
    flags: dict[str, int]  # D8 flag kind -> count, for the attempt that wrote it
    approved_by: str | None  # the active exemplar that approved it


_ANSWER = """
    SELECT a.id, a.turn_id, a.attempt_id, a.conversation_id, a.content AS answer_text, a.role,
           t.answer_message_id, t.binding_name, COALESCE(p.model_id, p.model_file, t.model_id) AS model_id,
           u.content AS request_text, c.project, c.memory_enabled,
           (SELECT m.id FROM memory_items m
            WHERE m.source_message_id = a.id AND m.outcome = 'approved' AND m.status = 'active') AS approved_by
    FROM messages a JOIN turns t ON t.id = a.turn_id
                    JOIN attempts p ON p.id = a.attempt_id AND p.turn_id = t.id
                    JOIN conversations c ON c.id = a.conversation_id
                    JOIN messages u ON u.turn_id = t.id AND u.role = 'user'
    WHERE a.id = ?"""


class FeedbackStore:
    def __init__(self, store: ConversationStore) -> None:
        self._store = store
        self._conn = store._conn

    # --- reading --------------------------------------------------------------------

    def answer(self, message_id: str) -> Answer:
        return _answer(self._conn, message_id)

    def refusal(self, message_id: str, feedback_type: str) -> str | None:
        """Why this feedback would be refused now, or None when it would be taken."""
        try:
            _check(_answer(self._conn, message_id), feedback_type)
        except (UnknownAnswer, FeedbackRefused, MemoryOff) as exc:
            return str(exc)
        return None

    def for_message(self, message_id: str) -> list[Feedback]:
        rows = self._conn.execute("SELECT * FROM feedback WHERE message_id = ? ORDER BY created_at, id",
                                  (message_id,)).fetchall()
        return [Feedback(**dict(r)) for r in rows]

    def for_memory(self, memory_id: str) -> Feedback | None:
        row = self._conn.execute("SELECT * FROM feedback WHERE memory_id = ?", (memory_id,)).fetchone()
        return None if row is None else Feedback(**dict(row))

    # --- changes --------------------------------------------------------------------

    def correct(
        self,
        message_id: str,
        text: str,
        *,
        saved_as: str,
        kind: str = "note",
        request: str | None = None,
        applicability: str | None = None,
        project: Any = UNCHANGED,
    ) -> tuple[Feedback, MemoryItem]:
        """Save the user's correction of a stored answer, as a note (a fact) or as an exemplar (how to answer).
        `project` UNCHANGED: the conversation's project; None: General."""
        if saved_as not in SAVED_AS:
            raise FeedbackRefused(f"a correction is saved as one of: {', '.join(SAVED_AS)}")
        with self._store._tx() as tx:
            answer = _check(_answer(tx, message_id), "correction")
            scope = answer.project if project is UNCHANGED else clean_project(project)
            if saved_as == "note":
                if request is not None or applicability is not None:
                    raise FeedbackRefused("a correction saved as a note has no request or phrase; save it as an "
                                          "example to give them")
                item = new_note(text, project=scope, kind=kind, source_conversation_id=answer.conversation_id)
            else:
                item = _exemplar(answer, clean_text(text, "a corrected answer"), outcome="corrected", project=scope,
                                 request=request, applicability=applicability)
            return self._insert(tx, answer, item, "correction", saved_as), item

    def approve(
        self,
        message_id: str,
        *,
        request: str | None = None,
        applicability: str | None = None,
        project: Any = UNCHANGED,
    ) -> tuple[Feedback, MemoryItem]:
        """Mark a stored answer good: an exemplar with the answer unchanged."""
        with self._store._tx() as tx:
            answer = _check(_answer(tx, message_id), "approval")
            scope = answer.project if project is UNCHANGED else clean_project(project)
            item = _exemplar(answer, answer.answer_text, outcome="approved", project=scope, request=request,
                             applicability=applicability)
            return self._insert(tx, answer, item, "approval", "exemplar"), item

    def _insert(
        self, tx: sqlite3.Connection, answer: Answer, item: MemoryItem, feedback_type: str, saved_as: str
    ) -> Feedback:
        insert_note(tx, item)
        feedback = Feedback(
            id=new_id("fb"), feedback_type=feedback_type, saved_as=saved_as, memory_id=item.id,
            message_id=answer.message_id, turn_id=answer.turn_id, attempt_id=answer.attempt_id,
            conversation_id=answer.conversation_id, binding_name=answer.binding_name, model_id=answer.model_id,
            created_at=item.created_at,
        )
        tx.execute(
            """INSERT INTO feedback (id, feedback_type, saved_as, memory_id, message_id, turn_id, attempt_id,
                                     conversation_id, binding_name, model_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (feedback.id, feedback.feedback_type, feedback.saved_as, feedback.memory_id, feedback.message_id,
             feedback.turn_id, feedback.attempt_id, feedback.conversation_id, feedback.binding_name,
             feedback.model_id, feedback.created_at),
        )
        return feedback


def _answer(conn: sqlite3.Connection, message_id: str) -> Answer:
    row = conn.execute(_ANSWER, (message_id,)).fetchone()
    if row is None or row["role"] != "assistant":
        raise UnknownAnswer(f"no stored answer {message_id!r}")
    flags = {r["kind"]: r["n"] for r in conn.execute(
        "SELECT kind, COUNT(*) AS n FROM answer_flags WHERE attempt_id = ? GROUP BY kind ORDER BY kind",
        (row["attempt_id"],))}
    return Answer(
        message_id=row["id"], turn_id=row["turn_id"], attempt_id=row["attempt_id"],
        conversation_id=row["conversation_id"], binding_name=row["binding_name"], model_id=row["model_id"],
        request_text=row["request_text"], answer_text=row["answer_text"], project=row["project"],
        memory_enabled=bool(row["memory_enabled"]), is_turn_answer=row["answer_message_id"] == row["id"],
        flags=flags, approved_by=row["approved_by"],
    )


def _check(answer: Answer, feedback_type: str) -> Answer:
    if feedback_type not in TYPES:
        raise FeedbackRefused(f"feedback is one of: {', '.join(TYPES)}")
    if not answer.memory_enabled:
        raise MemoryOff(MEMORY_OFF)
    if not answer.is_turn_answer:
        raise FeedbackRefused("this message is no longer its turn's answer (the turn was answered again); "
                              "give feedback on the current answer")
    if feedback_type == "approval":
        # A mismatch refuses; an information flag (one source only, a name in no source) does not: the page
        # shows it and the person marking the answer good has seen it.
        mismatches = {kind: n for kind, n in answer.flags.items() if kind not in INFORMATION_KINDS}
        if mismatches:
            found = ", ".join(f"{n} {kind.replace('_', ' ')}" for kind, n in mismatches.items())
            raise FeedbackRefused(f"this answer carries D8 flags ({found}); marking it good is refused; "
                                  "correct it instead")
        if answer.approved_by is not None:
            raise FeedbackRefused(f"this answer is already marked good ({answer.approved_by[:SHORT_ID]})")
    return answer


def _exemplar(
    answer: Answer, text: str, *, outcome: str, project: str | None, request: str | None, applicability: str | None
) -> MemoryItem:
    request_text = clean_text(answer.request_text if request is None else request, "a request")
    now = _now()
    return MemoryItem(
        id=new_id("mem"), kind=EXEMPLAR, project=project, original_text=text, original_language=None,
        canonical_text_en=None, aliases=(), provenance=APPROVAL if outcome == "approved" else PROVENANCE,
        source_conversation_id=answer.conversation_id, status="active", revision=1, created_at=now,
        updated_at=now, deleted_at=None, request_text=request_text,
        applicability=clean_applicability(request_text if applicability is None else applicability),
        source_message_id=answer.message_id, outcome=outcome,
    )
