"""Document job state. All decisions that can spend an attempt share the dispatch transaction."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from contextlib import AbstractContextManager

from chat_harness.config import Binding
from chat_harness.domain import DocumentTarget, HarnessError


class DocumentRefused(HarnessError):
    pass


REPEATED_HEADING = "The section repeated an outline heading."


def parse_outline(text: str) -> list[tuple[str, str]]:
    parts = []
    for line in text.splitlines():
        if line.strip():
            title, sep, purpose = line.partition("|")
            if not sep or not title.strip() or not purpose.strip():
                raise DocumentRefused("Each outline line needs a title | purpose.")
            parts.append((title.strip(), purpose.strip()))
    if not 2 <= len(parts) <= 4 or len({title.casefold() for title, _ in parts}) != len(parts):
        raise DocumentRefused("Approve two to four sections with distinct titles.")
    return parts


def section_problem(text: str, titles: list[str]) -> str | None:
    approved = {title.casefold() for title in titles}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.casefold() in {"<think>", "</think>"}:
            return "The section contains a reasoning delimiter."
        heading = re.fullmatch(r"#{1,6}\s+(.+?)\s*#*", stripped)
        label = heading[1] if heading else stripped
        for candidate in (label, re.split(r"[:|]", label, maxsplit=1)[0].strip()):
            emphasis = re.fullmatch(r"(\*\*|__)(.+?)\1", candidate)
            if (emphasis[2] if emphasis else candidate).casefold() in approved:
                return REPEATED_HEADING
    return None


class Documents:
    def __init__(self, connection: sqlite3.Connection, transaction: Callable[[], AbstractContextManager]):
        self.db = connection
        self.transaction = transaction

    def exists(self, cid: str) -> bool:
        return (
            self.db.execute("SELECT 1 FROM document_jobs WHERE conversation_id=?", (cid,)).fetchone() is not None
        )

    def get(self, cid: str) -> sqlite3.Row:
        row = self.db.execute(
            """SELECT j.*, c.archived_at FROM document_jobs j JOIN conversations c
            ON c.id=j.conversation_id WHERE c.id=? AND c.deleted_at IS NULL""",
            (cid,),
        ).fetchone()
        if row is None:
            raise DocumentRefused("This document is unavailable.")
        return row

    def parts(self, cid: str) -> list[sqlite3.Row]:
        return self.db.execute(
            """SELECT p.*, m.content AS body FROM document_parts p
            LEFT JOIN messages m ON m.id=p.accepted_id WHERE p.conversation_id=? ORDER BY p.position""",
            (cid,),
        ).fetchall()

    def usage(self, cid: str) -> sqlite3.Row:
        return self.db.execute(
            """SELECT count(*), count(CASE WHEN a.status='dispatched' THEN 1 END)
            FROM document_parts p JOIN attempts a ON a.turn_id=p.turn_id WHERE p.conversation_id=?""",
            (cid,),
        ).fetchone()

    def current(self, job: sqlite3.Row, parts: list[sqlite3.Row] | None = None) -> sqlite3.Row | None:
        if job["state"] != "complete":
            for part in self.parts(job["conversation_id"]) if parts is None else parts:
                if job["state"] == "outline" or (part["position"] and not part["accepted_id"]):
                    return part
        return None

    def writable(self, cid: str, revision: int) -> sqlite3.Row:
        job = self.get(cid)
        if job["revision"] != revision or job["archived_at"] or self.usage(cid)[1]:
            raise DocumentRefused("The document changed, is archived, or has an attempt in progress. Reopen it.")
        return job

    def edit(self, cid: str, revision: int, draft: str, approve: bool) -> None:
        with self.transaction() as tx:
            job = self.writable(cid, revision)
            if job["state"] != "outline":
                raise DocumentRefused("The approved outline is frozen.")
            if not self.usage(cid)[0]:
                raise DocumentRefused("Generate the outline before reviewing it.")
            if approve:
                parts = parse_outline(draft)
                if self.usage(cid)[0] + len(parts) > job["ceiling"]:
                    raise DocumentRefused("There are too few job attempts left to write the approved sections.")
                tx.executemany(
                    "INSERT INTO document_parts(conversation_id,position,title,purpose) VALUES(?,?,?,?)",
                    [(cid, i, title, purpose) for i, (title, purpose) in enumerate(parts, 1)],
                )
            tx.execute(
                "UPDATE document_jobs SET draft=?,state=?,revision=revision+1 WHERE conversation_id=?",
                (draft, "writing" if approve else "outline", cid),
            )

    def authorize(self, cid: str, target: DocumentTarget | None) -> sqlite3.Row | None:
        if target is None:
            if self.exists(cid):
                raise DocumentRefused("Use the document actions for this conversation.")
            return None
        job = self.writable(cid, target.revision)
        part = self.current(job)
        if part is None or part["position"] != target.position or job["launch"] != target.launch:
            raise DocumentRefused("The document section or its generating model and launch changed.")
        if self.usage(cid)[0] >= job["ceiling"]:
            raise DocumentRefused("The frozen document attempt ceiling has been reached.")
        return part

    def dispatch(self, cid: str, target: DocumentTarget | None, turn_id: str) -> None:
        part = self.authorize(cid, target)
        if part is not None:
            if part["turn_id"] != turn_id:
                raise DocumentRefused("This turn does not own the current section.")
            self.db.execute("UPDATE document_jobs SET revision=revision+1 WHERE conversation_id=?", (cid,))

    def keep(self, cid: str, turn_id: str, message_id: str, text: str, reason: str | None) -> None:
        if not self.exists(cid):
            return
        part = self.current(self.get(cid))
        if part is None or part["turn_id"] != turn_id:
            raise DocumentRefused("The document no longer owns this result.")
        if part["position"] == 0:
            self.db.execute("UPDATE document_jobs SET draft=? WHERE conversation_id=?", (text, cid))
        elif (
            reason == "stop"
            and text.strip()
            and not section_problem(text, [p["title"] for p in self.parts(cid)[1:]])
        ):
            self.db.execute("UPDATE document_parts SET accepted_id=? WHERE turn_id=?", (message_id, turn_id))
            if self.current(self.get(cid)) is None:
                self.db.execute("UPDATE document_jobs SET state='complete' WHERE conversation_id=?", (cid,))

    def create(self, tx: sqlite3.Connection, cid: str, task: str, binding: Binding, launch: str) -> None:
        execution = binding.execution
        tx.execute(
            """INSERT INTO document_jobs(conversation_id,task,binding,launch,limits,ceiling,state,draft)
            VALUES(?,?,?,?,?,?,'outline','')""",
            (
                cid,
                task,
                binding.name,
                launch,
                execution.model_dump_json(),
                execution.max_document_attempts_per_job,
            ),
        )
        tx.execute("INSERT INTO document_parts(conversation_id,position) VALUES(?,0)", (cid,))
        tx.execute("UPDATE conversations SET title=? WHERE id=?", (task.splitlines()[0][:60], cid))
