"""HTTP API and web page over the shared controller (T5).

Served on 127.0.0.1 only, without authentication. Two checks keep other web
pages out: every request's Host must be a loopback name for this port (DNS
rebinding), and a state-changing request carrying an Origin must come from
this server's own origin (cross-site requests).

A refused turn returns a JSON error before anything is stored or sent. An
admitted attempt streams as server-sent events; it runs in a controller task,
so its outcome is recorded even if the reader goes away. A reader that goes
away before the end cancels the attempt, as Ctrl-C does in the CLI.

Memory routes (T9) save, list, correct (with a revision guard), and forget
the user's notes; each turn's `turn` event says which memory revisions it
sent, or why it sent none.

Each conversation has a web mode (T7). The `turn` event carries the turn's
routing, the sources it sent (once per source, with their aliases), and
whether its answer is "not from sources"; stored turns carry their web record.

T8: a completed attempt's event carries its D8 check and its citations, each
resolved against the store (a source of this turn, of an earlier turn, or
unknown); stored turns carry their sources, check, and citations too. Answer
text is returned as written, never rewritten or marked up.

T10a: the maintenance worker starts with the server. Its routes show the
backlog and pause, resume, or ask for a pass (Run now). Memory views carry the
machine-derived marks; revisions say who made them, and Undo restores the
revision before a maintenance job's.

T10b: candidate routes list suggested notes (with the message each came
from), accept one (optionally edited) as a note, reject one, or erase a
rejected one's text; Suggest notes queues a conversation's messages. Turning a
conversation's memory off withdraws its pending candidates.

T11: `/` serves the React interface from the bundle committed under
web/app (no Node at run time), under a Content-Security-Policy that allows only
this server's own origin. Two read-only
routes return what the store already records for a turn: its attempts'
diagnostics and its sources with their passage text.

T12a: `POST /api/feedback` corrects a stored answer (saved as a note or as an
exemplar) or marks it good (an exemplar). Stored turns carry their answer's
message id, its feedback, and why each action would be refused, so the
interface offers only what the API would take. Memory views list exemplars
with their request, answer, and phrase; the `turn` event and the diagnostics
say which exemplar revisions were sent, or why none were.

T13a: `/api/bindings` reads a detecting binding's loaded model from
llama-server, and gives its file, its capacity with the time it was read, the
limits cut to fit, and the counting label with its basis. `POST
/api/bindings/{name}/verify-counting` runs Verify counting and returns the
stored record. The `turn` event names the model and carries notices (a
changed model); stored turns and diagnostics keep the notices, and
diagnostics name each attempt's model.

T13b: `GET /api/local-models` lists the GGUF files in the configured folders
and says what answers on the managed binding's port and who started it (the
app, an earlier run, or you). `POST /api/local-models/load` loads one of them
and returns only after llama-server reports it; `POST /api/local-models/stop`
stops a server an earlier run left running. A failed start returns its exit
status and the last lines of its log.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from contextlib import asynccontextmanager
from importlib.resources import files
from urllib.parse import unquote
from typing import Any, AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator

from chat_harness.attachment import AttachmentRefused
from chat_harness.controller import (
    ATTACHMENT_TTL_S,
    Busy,
    ConversationDeleted,
    Controller,
    DeletionResult,
    RetryRefused,
    Running,
    SettingRefused,
    UnknownConversation,
)
from chat_harness.export import conversation_markdown
from chat_harness.domain import (
    AttemptCeilingReached,
    AttemptEvent,
    Cancelled,
    Completed,
    ConfigError,
    ContextRefused,
    Failed,
    HarnessError,
    ModelIdentity,
    Progress,
    TextDelta,
    TokenCount,
    UsageReported,
)
from chat_harness.context import Pack
from chat_harness.turn import Turn
from chat_harness.labels import attempt_summary, sent, source_lines, sources_note
from chat_harness.local_models import LoadRefused, StartFailed
from chat_harness.maintenance import MaintenanceRefused
from chat_harness.memory import (
    SHORT_ID,
    InvalidMemory,
    MemoryConflict,
    MemoryForgotten,
    MemoryItem,
    MemoryOff,
    MemoryRef,
    MemoryRevision,
    PinUsage,
    UndoRefused,
    UnknownMemory,
)
from chat_harness.policy import LOCAL, DestinationNotGranted, destination_of
from chat_harness.providers.llama_server import LlamaServerAdapter, LlamaServerError, VerificationIncomplete
from chat_harness.search.routing import DEFAULT_MODE, InvalidWebMode
from chat_harness.storage.evidence import TurnSource
from chat_harness.storage.extraction import Candidate, CandidateRefused, UnknownCandidate
from chat_harness.storage.feedback import Feedback, FeedbackRefused, UnknownAnswer
from chat_harness.storage.memory import UNCHANGED
from chat_harness.storage.migrations import StoreError
from chat_harness.storage.store import ModelOnRecord, TurnRecord
from chat_harness.storage.verification import VerificationRecord
from chat_harness.views import check_view, citation_views, sentence_views, source_views

class UnknownTurn(HarnessError):
    pass


_ERRORS: tuple[tuple[type[HarnessError], int, str], ...] = (
    (UnknownConversation, 404, "unknown_conversation"),
    (ConversationDeleted, 410, "conversation_deleted"),
    (UnknownTurn, 404, "unknown_turn"),
    (UnknownMemory, 404, "unknown_memory"),
    (UnknownCandidate, 404, "unknown_candidate"),
    (CandidateRefused, 409, "candidate_refused"),
    (UnknownAnswer, 404, "unknown_answer"),
    (FeedbackRefused, 409, "feedback_refused"),
    (MemoryConflict, 409, "memory_conflict"),
    (MemoryForgotten, 410, "memory_forgotten"),
    (MemoryOff, 409, "memory_off"),
    (InvalidMemory, 400, "invalid_memory"),
    (UndoRefused, 409, "undo_refused"),
    (MaintenanceRefused, 409, "maintenance_refused"),
    (InvalidWebMode, 400, "invalid_web_mode"),
    (DestinationNotGranted, 403, "destination_not_granted"),
    (Busy, 409, "busy"),
    (SettingRefused, 400, "setting_refused"),
    (AttachmentRefused, 422, "attachment_refused"),
    (AttemptCeilingReached, 409, "attempt_ceiling_reached"),
    (RetryRefused, 409, "retry_refused"),
    (ContextRefused, 422, "context_refused"),
    (VerificationIncomplete, 502, "verification_incomplete"),
    (LoadRefused, 409, "load_refused"),
    (StartFailed, 502, "start_failed"),
    (LlamaServerError, 503, "runtime_unavailable"),
    (ConfigError, 400, "binding_not_ready"),
    (StoreError, 500, "store_error"),
)

# The interface loads nothing from another host; links to sources are ordinary navigation, sent without a referrer.
APP_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; "
           "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
_APP_HEADERS = {"Content-Security-Policy": APP_CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-cache"}


_ASSET_TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png",
                ".woff2": "font/woff2", ".map": "application/json"}
WALL_TIME = "wall seconds between the attempt's stored start and finish, by this machine's clock"
SERVER_COUNTS = "as llama-server reported them"


class NewConversation(BaseModel):
    system_prompt: str | None = None
    project: str | None = None
    memory_enabled: bool = True
    web_mode: str = str(DEFAULT_MODE)


class ConversationChange(BaseModel):
    """Fields left out stay as they are."""

    memory_enabled: bool | None = None
    web_mode: str | None = None
    archived: bool | None = None  # T16: archive (leave out of the default list) or unarchive


class ConversationDeletion(BaseModel):
    forget_memory: bool = False  # also forget the notes and examples saved from it (T16)


class NewMemory(BaseModel):
    text: str
    project: str | None = None  # None: General
    kind: str = "note"
    language: str | None = None
    canonical_en: str | None = None
    aliases: list[str] = []
    conversation_id: str | None = None  # the conversation it is saved from, if any


class MemoryChange(BaseModel):
    """Fields left out stay as they are; null clears language, canonical_en, or aliases."""

    revision: int  # the revision the editor last saw
    text: str | None = None
    kind: str | None = None
    language: str | None = None
    canonical_en: str | None = None
    aliases: list[str] | None = None
    request: str | None = None  # an exemplar's
    applicability: str | None = None  # an exemplar's


class NewFeedback(BaseModel):
    """Correct (`correction`, saved as a note or an exemplar) or Mark good (`approval`, an exemplar) a stored
    answer. request and applicability default to the turn's request; project left out keeps the conversation's,
    null saves in General."""

    message_id: str
    type: str
    save_as: str | None = None  # a correction's: note | exemplar
    text: str | None = None  # a correction's text
    kind: str = "note"  # a note's kind
    request: str | None = None
    applicability: str | None = None
    project: str | None = None


class MemoryUndo(BaseModel):
    revision: int  # the revision the user saw: the maintenance job's


class CandidateAcceptance(BaseModel):
    """Fields left out keep the candidate's; project null saves the note in General."""

    text: str | None = None
    kind: str | None = None
    project: str | None = None


class NewMessage(BaseModel):
    text: str
    binding: str | None = None

    @field_validator("text")
    @classmethod
    def _not_blank(cls, text: str) -> str:
        if not text.strip():
            raise ValueError("text is blank")
        return text


class SettingsChange(BaseModel):
    """Switchable values for this process (T31). A part left out is not changed."""

    web: dict[str, Any] | None = None
    computed: list[str] | None = None
    context: dict[str, Any] | None = None


class NewGrant(BaseModel):
    host: str = Field(min_length=1)


class ModelLoad(BaseModel):
    path: str = Field(min_length=1)  # as the model list gives it


def create_app(controller: Controller, *, port: int) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        controller.maintenance.start()
        yield
        await controller.shutdown()

    app = FastAPI(title="chat-harness", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
    app.add_middleware(_LoopbackOnly, hosts=hosts)
    store = controller.store

    @app.exception_handler(HarnessError)
    async def _refused(_: Request, exc: HarnessError) -> JSONResponse:
        status, body = _error(exc)
        return JSONResponse({"error": body}, status_code=status)

    web = files("chat_harness") / "web"
    # The bundle is read once, when the app is made: the page this process serves is always the one built with
    # the code it runs. A bundle rebuilt or pulled later is served after a restart, never against older code.
    index_file, folder = web / "app" / "index.html", web / "app" / "assets"
    index_html = index_file.read_text(encoding="utf-8") if index_file.is_file() else None
    bundle = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()} if folder.is_dir() else {}

    @app.get("/", response_class=HTMLResponse)
    async def page() -> Response:
        if index_html is None:
            return HTMLResponse("The interface bundle is missing (web/app). Restore the committed one, or run "
                                "`pnpm build` in frontend/, then start serve again.", 503)
        return HTMLResponse(index_html, headers=_APP_HEADERS)

    @app.get("/assets/{name}")
    async def asset(name: str) -> Response:
        if name not in bundle:  # only files the bundle has; a name is never joined into a path
            return JSONResponse({"error": {"code": "not_found", "message": f"no asset {name!r}"}}, status_code=404)
        suffix = name[name.rfind("."):] if "." in name else ""
        return Response(bundle[name], media_type=_ASSET_TYPES.get(suffix, "application/octet-stream"),
                        headers=_APP_HEADERS)

    @app.get("/api/settings")
    async def settings() -> dict[str, Any]:
        """What this process runs under that the page cannot see otherwise: offline, the library, the optional
        checks. Read-only; the settings themselves are in the config file."""
        return await _settings_view(controller)

    @app.patch("/api/settings")
    async def change_settings(body: SettingsChange) -> dict[str, Any]:
        """Change switchable values for this process only (T31); the config file is not written. Refused
        while an answer is in progress."""
        controller.change_settings(web=body.web, computed=body.computed, context=body.context)
        return await _settings_view(controller)

    @app.get("/api/bindings")
    async def bindings() -> dict[str, Any]:
        return {"default": controller.default_binding,
                "bindings": [await _read_binding(controller, n) for n in controller.bindings]}

    @app.post("/api/bindings/{name}/verify-counting")
    async def verify_counting(name: str) -> dict[str, Any]:
        record = await controller.verify_counting(controller.binding(name).name)
        return {"verification": _verification(record), "binding": _binding(controller, name)}

    @app.get("/api/local-models")
    async def local_models() -> dict[str, Any]:
        return await _local_models(controller)

    @app.post("/api/local-models/load")
    async def load_model(body: ModelLoad) -> dict[str, Any]:
        model, lines, problem = await controller.load_model(body.path)
        name = controller.local_models.binding_name
        return {"loaded": model.path, "lines": lines, "binding": _binding(controller, name, problem),
                "local_models": await _local_models(controller)}

    @app.post("/api/local-models/stop")
    async def stop_earlier_server() -> dict[str, Any]:
        lines = await controller.stop_earlier_server()
        return {"lines": lines, "local_models": await _local_models(controller)}

    @app.post("/api/bindings/{name}/reset-cache")
    async def reset_cache(name: str) -> dict[str, Any]:
        return {"lines": await controller.reset_cache(name)}

    @app.get("/api/conversations")
    async def conversations(limit: int = 50, archived: bool = False, cursor: str | None = None) -> dict[str, Any]:
        if limit < 0:  # SQLite reads a negative LIMIT as "no limit": the whole table in one answer
            raise HarnessError("limit must be 0 or more")
        after = None
        if cursor is not None:
            updated_at, _, conversation_id = cursor.partition("|")
            if not updated_at or not conversation_id:
                raise HarnessError("invalid conversation cursor")
            after = (updated_at, conversation_id)
        rows = store.list_conversations(min(limit + 1, 2**63 - 1) if limit > 0 else limit, archived=archived, after=after)
        next_cursor = None
        if limit > 0 and len(rows) > limit:
            rows.pop()  # lookahead only
            last = rows[-1]
            next_cursor = f"{last.updated_at}|{last.id}"
        return {"conversations": [vars(c) for c in rows], "next_cursor": next_cursor}

    @app.post("/api/conversations", status_code=201)
    async def create_conversation(body: NewConversation) -> dict[str, Any]:
        record = store.create_conversation(body.system_prompt or None, project=body.project,
                                           memory_enabled=body.memory_enabled, web_mode=body.web_mode)
        return _conversation(controller, record.id)

    @app.get("/api/conversations/{conversation_id}")
    async def conversation(conversation_id: str) -> dict[str, Any]:
        return _conversation(controller, conversation_id)

    @app.get("/api/conversations/{conversation_id}/export")
    async def export(conversation_id: str) -> Response:
        """The conversation as a Markdown download (plan step 9.1). Read from the store; sent only to the page."""
        controller._require_conversation(conversation_id)
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        text = conversation_markdown(store, conversation_id, exported_at=now)
        return Response(text, media_type="text/markdown; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="conversation-{conversation_id}.md"',
            "Cache-Control": "no-store"})

    @app.patch("/api/conversations/{conversation_id}")
    async def change_conversation(conversation_id: str, body: ConversationChange) -> dict[str, Any]:
        _require(controller, conversation_id)
        lines: list[str] = []
        if body.memory_enabled is not None:
            _, lines = await controller.set_memory_enabled(conversation_id, body.memory_enabled)
        if body.web_mode is not None:
            store.set_web_mode(conversation_id, body.web_mode)
        if body.archived is not None:
            controller.set_archived(conversation_id, body.archived)
        return {**_conversation(controller, conversation_id), "lines": lines}

    @app.get("/api/conversations/{conversation_id}/deletion")
    async def deletion_preview(conversation_id: str) -> dict[str, Any]:
        return vars(controller.deletion_preview(conversation_id))

    @app.delete("/api/conversations/{conversation_id}")
    async def delete_conversation(conversation_id: str, body: ConversationDeletion | None = None) -> dict[str, Any]:
        result = await controller.delete_conversation(
            conversation_id, forget_memory=body is not None and body.forget_memory)
        return _deletion(result)

    @app.post("/api/conversations/{conversation_id}/suggest", status_code=202)
    async def suggest(conversation_id: str) -> dict[str, Any]:
        queued = controller.suggest(conversation_id)
        return {"queued": queued, "maintenance": controller.maintenance.status()}

    @app.put("/api/conversations/{conversation_id}/attachment")
    async def attach(conversation_id: str, request: Request) -> dict[str, Any]:
        """Read a file for the conversation's next message (T27). The body is the file's bytes; its name is
        the percent-encoded `X-Attachment-Name` header, so it is in no URL. The bytes are read into memory,
        up to `[web] local_max_file_bytes`, and not written anywhere; the passages wait in memory."""
        _require(controller, conversation_id)
        name = unquote(request.headers.get("x-attachment-name", ""))
        if controller.web is None:  # refused before a byte of the body is read: there is no bound to read it under
            raise AttachmentRefused("attaching a file needs a [web] section: its passage size and file size bound "
                                    "are set there")
        limit = controller.web.settings.local_max_file_bytes
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            raise AttachmentRefused(f"the file is over local_max_file_bytes ({limit}); nothing was attached")
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > limit:
                raise AttachmentRefused(f"the file is over local_max_file_bytes ({limit}); nothing was attached")
        attachment = await asyncio.to_thread(controller.read_file, name, bytes(data))
        return {"attachment": _attachment(controller.hold(conversation_id, attachment))}

    @app.delete("/api/conversations/{conversation_id}/attachment")
    async def detach(conversation_id: str) -> dict[str, Any]:
        _require(controller, conversation_id)
        return {"removed": controller.detach(conversation_id), "attachment": None}

    @app.post("/api/conversations/{conversation_id}/messages")
    async def message(conversation_id: str, body: NewMessage) -> StreamingResponse:
        """A turn without web work answers as before: a refusal is an HTTP error, and the stream opens with
        `turn`. A turn with web work (T17c) opens the stream at its first stage, sends a `stage` event for
        each, then `turn`; a refusal after that point is a `refused` event carrying the same error body."""
        stages: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()
        preparing = asyncio.create_task(controller.new_turn(
            conversation_id, body.text, body.binding, on_stage=lambda name, detail: stages.put_nowait((name, detail)),
            attachment=None if store.get_conversation(conversation_id) is None else controller.attachment(conversation_id)))
        first = asyncio.create_task(stages.get())
        try:
            await asyncio.wait({preparing, first}, return_when=asyncio.FIRST_COMPLETED)
        except BaseException:
            preparing.cancel()
            first.cancel()
            raise
        if preparing.done():
            first.cancel()
            return _stream(controller, controller.start(preparing.result()))
        return _staged(controller, preparing, first.result(), stages)

    @app.post("/api/conversations/{conversation_id}/retry")
    async def retry(conversation_id: str) -> StreamingResponse:
        turn = await controller.retry_turn(conversation_id)
        return _stream(controller, controller.start(turn))

    @app.get("/api/turns/{turn_id}/diagnostics")
    async def diagnostics(turn_id: str) -> dict[str, Any]:
        return _diagnostics(controller, turn_id)

    @app.get("/api/turns/{turn_id}/sources")
    async def turn_sources(turn_id: str) -> dict[str, Any]:
        _stored_turn(controller, turn_id)
        return {"turn_id": turn_id, "sources": _sources_with_passages(store.turn_sources(turn_id))}

    @app.post("/api/attempts/{attempt_id}/cancel")
    async def cancel(attempt_id: str) -> JSONResponse:
        if not controller.cancel(attempt_id):
            return JSONResponse({"error": {"code": "not_running", "message": f"attempt {attempt_id} is not running"}},
                                status_code=404)
        return JSONResponse({"cancelled": attempt_id})

    @app.post("/api/conversations/{conversation_id}/grants", status_code=201)
    async def grant(conversation_id: str, body: NewGrant) -> dict[str, Any]:
        if body.host == LOCAL:
            raise ConfigError("local destinations need no grant")
        _require(controller, conversation_id)
        return vars(store.grant(conversation_id, body.host))

    @app.delete("/api/conversations/{conversation_id}/grants/{host}")
    async def revoke(conversation_id: str, host: str) -> dict[str, Any]:
        _require(controller, conversation_id)
        return {"revoked": store.revoke(conversation_id, host)}

    @app.get("/api/memory")
    async def memories(include_forgotten: bool = False, kind: str | None = None) -> dict[str, Any]:
        items = controller.memory.items(include_forgotten=include_forgotten, kind=kind)
        return {"synthetic": store.synthetic, "memory": [_memory(controller, i) for i in items]}

    @app.post("/api/memory", status_code=201)
    async def remember(body: NewMemory) -> dict[str, Any]:
        item = controller.remember(
            body.text, conversation_id=body.conversation_id, project=body.project, kind=body.kind,
            language=body.language, canonical_en=body.canonical_en, aliases=body.aliases,
        )
        return _memory(controller, item)

    @app.get("/api/memory/pins")
    async def pin_usage() -> dict[str, Any]:
        """T44: each scope's pinned characters and limit (General, then each project with an active memory)."""
        return {"scopes": [_pin_usage(u) for u in controller.memory.pin_usage()]}

    @app.get("/api/memory/{memory_id}")
    async def memory(memory_id: str) -> dict[str, Any]:
        item = controller.memory.get(memory_id)
        if item is None:
            raise UnknownMemory(f"no memory {memory_id!r}")
        return {**_memory(controller, item), "revisions": [_revision(r) for r in controller.memory.revisions(memory_id)]}

    @app.patch("/api/memory/{memory_id}")
    async def edit_memory(memory_id: str, body: MemoryChange) -> dict[str, Any]:
        given = body.model_fields_set
        clearable = {name: getattr(body, name) for name in ("language", "canonical_en", "aliases") if name in given}
        item = controller.edit(memory_id, revision=body.revision, text=body.text, kind=body.kind,
                               request=body.request, applicability=body.applicability, **clearable)
        return _memory(controller, item)

    @app.post("/api/feedback", status_code=201)
    async def feedback(body: NewFeedback) -> dict[str, Any]:
        fields: dict[str, Any] = {"request": body.request, "applicability": body.applicability}
        if "project" in body.model_fields_set:
            fields["project"] = body.project
        if body.type == "approval":
            if body.text is not None or body.save_as not in (None, "exemplar"):
                raise FeedbackRefused("marking an answer good saves it unchanged, as an example; correct it to "
                                      "save different text")
            found, item = controller.approve(body.message_id, **fields)
        elif body.type == "correction":
            if body.text is None or body.save_as is None:
                raise FeedbackRefused("a correction needs its text and save_as (note or exemplar)")
            if body.save_as == "note":
                fields = {k: v for k, v in fields.items() if k == "project" or v is not None}
                fields["kind"] = body.kind
            found, item = controller.correct(body.message_id, body.text, saved_as=body.save_as, **fields)
        else:
            raise FeedbackRefused("type is correction or approval")
        return {"feedback": _feedback(found), "memory": _memory(controller, item)}

    @app.post("/api/memory/{memory_id}/undo")
    async def undo_memory(memory_id: str, body: MemoryUndo) -> dict[str, Any]:
        return _memory(controller, controller.memory.undo(memory_id, revision=body.revision))

    @app.post("/api/memory/{memory_id}/pin")
    async def pin_memory(memory_id: str) -> dict[str, Any]:
        """T44: the note's record, and its scope's pinned characters and limit after the pin."""
        item = controller.memory.pin(memory_id)
        return {**_memory(controller, item), "pin_usage": _pin_usage(controller.memory.usage(item.project))}

    @app.post("/api/memory/{memory_id}/unpin")
    async def unpin_memory(memory_id: str) -> dict[str, Any]:
        item = controller.memory.unpin(memory_id)
        return {**_memory(controller, item), "pin_usage": _pin_usage(controller.memory.usage(item.project))}

    @app.get("/api/maintenance")
    async def maintenance() -> dict[str, Any]:
        return controller.maintenance.status()

    @app.post("/api/maintenance/run", status_code=202)
    async def run_maintenance() -> dict[str, Any]:
        controller.maintenance.run_now()
        return controller.maintenance.status()

    @app.post("/api/maintenance/pause")
    async def pause_maintenance() -> dict[str, Any]:
        controller.maintenance.pause()
        return controller.maintenance.status()

    @app.post("/api/maintenance/resume")
    async def resume_maintenance() -> dict[str, Any]:
        controller.maintenance.resume()
        return controller.maintenance.status()

    @app.get("/api/candidates")
    async def candidates(status: str = "pending", conversation_id: str | None = None,
                         project: str | None = None, general: bool = False) -> dict[str, Any]:
        """status `all` lists every status; `general` lists General candidates only."""
        scope = None if general else project if project is not None else UNCHANGED
        found = controller.maintenance.extracts.candidates(
            status=None if status == "all" else status, conversation_id=conversation_id, project=scope)
        return {"candidates": [_candidate(c) for c in found]}

    @app.post("/api/candidates/{candidate_id}/accept")
    async def accept(candidate_id: str, body: CandidateAcceptance) -> dict[str, Any]:
        project = body.project if "project" in body.model_fields_set else UNCHANGED
        candidate, item = controller.accept(candidate_id, text=body.text, kind=body.kind, project=project)
        return {"candidate": _candidate(candidate), "memory": _memory(controller, item)}

    @app.post("/api/candidates/{candidate_id}/reject")
    async def reject(candidate_id: str) -> dict[str, Any]:
        return {"candidate": _candidate(controller.reject(candidate_id))}

    @app.post("/api/candidates/{candidate_id}/erase")
    async def erase(candidate_id: str) -> dict[str, Any]:
        candidate, lines = controller.erase(candidate_id)
        return {"candidate": _candidate(candidate), "lines": lines}

    @app.delete("/api/memory/{memory_id}")
    async def forget(memory_id: str) -> dict[str, Any]:
        forgotten, lines = await controller.forget(memory_id)
        return {**_memory(controller, forgotten.item), "lines": lines}

    return app


class _LoopbackOnly:
    """Refuse requests not addressed to this loopback server, and cross-site state changes."""

    def __init__(self, app: Any, *, hosts: set[str]) -> None:
        self.app = app
        self.hosts = hosts
        self.origins = {f"http://{h}" for h in hosts}

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
            refusal = None
            if headers.get("host") not in self.hosts:
                refusal = "this server answers only requests addressed to 127.0.0.1, localhost, or [::1] on its port"
            elif scope["method"] not in ("GET", "HEAD") and headers.get("origin", None) not in (None, *self.origins):
                refusal = "cross-origin requests are refused"
            if refusal is not None:
                response = JSONResponse({"error": {"code": "forbidden", "message": refusal}}, status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


# --- representations -------------------------------------------------------------


def _require(controller: Controller, conversation_id: str) -> None:
    controller._require_conversation(conversation_id)  # 404 unknown, 410 deleted


def _deletion(result: DeletionResult) -> dict[str, Any]:
    d = result.deletion
    return {"deleted": d.conversation_id, "turns": d.turns, "messages_cleared": d.messages,
            "snapshots_cleared": d.snapshots_cleared, "snapshots_kept": d.snapshots_kept,
            "notes_kept": result.notes_kept, "examples_kept": result.examples_kept, "forgotten": result.forgotten,
            "server_cache_erased": result.server_cache_erased, "lines": result.lines}


async def _local_models(controller: Controller) -> dict[str, Any]:
    if controller.local_models is None:
        return {"configured": False, "binding": None, "folders": [], "problems": [], "loading": None, "server": None,
                "exited": None, "models": []}
    return await controller.local_models.status(loading=controller.pool.loading)


async def _read_binding(controller: Controller, name: str) -> dict[str, Any]:
    """A binding's view; a detecting binding's loaded model is read from llama-server first (T13a)."""
    problem = None
    if controller.bindings[name].detects:
        try:
            await controller.prepare(name)
        except HarnessError as exc:
            problem = str(exc)
    return _binding(controller, name, problem)


def _binding(controller: Controller, name: str, problem: str | None = None) -> dict[str, Any]:
    configured = controller.bindings[name]
    info: dict[str, Any] = {"name": name, "model_id": configured.model.model_id, "ready": False, "problem": None,
                            "destination": None, "input_counting": None, "context": None, "notes": controller.notes(name),
                            "detects": configured.detects, "model": None, "counting_basis": None}
    try:
        info["destination"] = destination_of(configured).label
        adapter = controller.adapter(name)
        detecting = controller.detecting(name)
        if detecting is not None:
            info["model"] = _identity(detecting.identity)
            if problem is not None or detecting.unfit is not None or detecting.identity is None:
                raise ConfigError(problem or detecting.unfit or "the loaded model has not been read")
        binding = adapter.binding  # fitted to the loaded model, for a detecting binding
        policy = binding.context_policy()
        report = adapter.capabilities()
    except HarnessError as exc:
        info["problem"] = str(exc)
        return info
    info.update(
        ready=True,
        model_id=binding.model.model_id,
        endpoint=report.endpoint,
        input_counting=str(report.input_counting),
        counting_basis=_counting_basis(configured, adapter),
        context={
            "capacity": report.context_limit_tokens,
            "working": policy.working_limit_tokens,
            "soft": policy.soft_limit_tokens,
            "margin": policy.safety_margin_tokens,
            "output_reserve": policy.reserve_tokens,
            "input_allowance": policy.hard_input_allowance,
        },
    )
    if detecting is not None:
        profile = configured.execution
        info["context"].update(
            capacity_source="llama-server /props slot context (n_ctx)", capacity_read_at=detecting.identity.read_at,
            profile_working=profile.working_limit_tokens, profile_soft=profile.soft_limit_tokens,
            cut=policy.working_limit_tokens < profile.working_limit_tokens,
        )
    return info


def _attachment(attachment) -> dict[str, Any] | None:
    """A file waiting for a conversation's next message (T27): what names it, never its text."""
    if attachment is None:
        return None
    info = attachment.info
    return {"name": info.name, "bytes": info.bytes, "sha256": info.sha256, "passages": info.passages,
            "waits_s": ATTACHMENT_TTL_S}


async def _settings_view(controller: Controller) -> dict[str, Any]:
    """The settings as one consistent reading: the controller's values are read here, on the event loop where
    they are changed; only the library's index file is read in a worker thread."""
    web = controller.web
    library = None if web is None or web.library is None else await asyncio.to_thread(_library_view, web.library)
    return _settings(controller, library)


def _library_view(library) -> dict[str, Any]:
    built = library.built_at()
    files, passages = library.counts()
    # T35: the form the index was built in, and the form the setting asks for; they differ until a reindex.
    return {"roots": [root.name for root in library.roots], "indexed": built is not None,
            "built_at": built, "files": files, "passages": passages,
            "file_code": library.form(), "file_code_wanted": library.file_code}


def _settings(controller: Controller, library: dict[str, Any] | None) -> dict[str, Any]:
    web = controller.web
    switches = controller.settings()
    now, started = switches["now"], switches["started"]
    changed = [f"{part}.{name}" for part in ("web", "context") if now[part] is not None
               for name in now[part] if started[part] is None or now[part][name] != started[part][name]]
    if now["computed"] != started["computed"]:
        changed.append("computed")
    return {
        # Every switch in `WEB_SWITCHES`, under its own name; `enabled` is shown as `online`.
        "web": None if web is None else {
            "online": now["web"]["enabled"], "library": library,
            **{name: value for name, value in now["web"].items() if name != "enabled"},
        },
        "computed": list(controller.computed),
        "context": now["context"],
        # T31: what the process started with (the config file's values) and which were changed since.
        "started": started, "changed": changed,
    }


def _counting_basis(binding, adapter) -> str | None:
    """Why the binding's counts carry their label."""
    if isinstance(adapter, LlamaServerAdapter):
        if adapter.detects:
            return adapter.counting_basis
        native = binding.llama_server
        if native.input_counting == "exact":
            return f"qualified in config: {native.input_counting_source}"
        return "configured as estimate"
    return None


def _identity(identity: ModelIdentity | None) -> dict[str, Any] | None:
    if identity is None:
        return None
    return {"file": identity.file_name, "path": identity.model_path, "size_bytes": identity.file_size,
            "modified": identity.file_mtime, "build": identity.build, "template_sha256": identity.template_sha256,
            "request_model": identity.request_model, "capacity": identity.capacity, "slots": identity.slots,
            "read_at": identity.read_at}


def _model_on_record(model: ModelOnRecord | None) -> dict[str, Any] | None:
    return None if model is None else vars(model)


def _verification(record: VerificationRecord) -> dict[str, Any]:
    fields = {k: v for k, v in vars(record).items() if k != "probes"}
    return {**fields, "basis": record.basis,
            "probes": [{"native": p.native, "prompt_n": p.prompt_n, "cache_n": p.cache_n, "matches": p.matches}
                       for p in record.probes]}


def _conversation(controller: Controller, conversation_id: str) -> dict[str, Any]:
    store = controller.store
    record = controller._require_conversation(conversation_id)
    turns = []
    known = store.aliases(conversation_id)
    for t in store.turns(conversation_id):
        attempts = store.attempts(t.id)
        # An empty or failed retry leaves the earlier answer on display, with that attempt's notes.
        memory_attempt = t.answer_attempt_id or (attempts[-1].id if attempts else None)
        used = controller.memory.used(memory_attempt) if memory_attempt else []
        turns.append({
            "id": t.id, "seq": t.seq, "binding": t.binding_name, "model_id": t.model_id,
            "notices": list(t.notices),
            "destination": t.destination, "user_text": t.user_text, "answer_text": t.answer_text,
            "answer_message_id": t.answer_message_id,
            "attempts_used": t.attempts, "max_attempts": t.budget.max_attempts,
            "last_attempt_status": attempts[-1].status if attempts else None,
            # T25: "controller:<kind>" when the controller computed the stored answer; null: a model wrote it.
            "answered_by": next((x.answered_by for x in attempts if x.id == t.answer_attempt_id), None),
            "memory_used": [_ref(r, controller) for r in used if not r.pinned],
            "pinned_used": [_ref(r, controller) for r in used if r.pinned],  # T44: the notes that went as pins
            "feedback": None if t.answer_message_id is None else _answer_feedback(controller, t.answer_message_id),
            "web": _stored_web(t),
            "sources": source_views([(s.alias, s.passage) for s in store.turn_sources(t.id)]),
            "check": check_view(store.answer_check(t.answer_attempt_id)),
            "citations": [] if t.answer_text is None else citation_views(t.answer_text, t.seq, known),
            # The answer's sentences and what each cites, for the page's proof view. What is cited, not what is true.
            "sentences": [] if t.answer_text is None else sentence_views(t.answer_text, t.seq, known),
        })
    return {**vars(record), "grants": [vars(g) for g in store.grants(conversation_id)], "turns": turns,
            # T27: the file waiting for the next message, so a reloaded page still shows it.
            "attachment": _attachment(controller.attachment(conversation_id))}


def _stored_turn(controller: Controller, turn_id: str) -> TurnRecord:
    try:
        turn = controller.store.get_turn(turn_id)
    except StoreError:  # the store's refusal of an id it does not hold
        raise UnknownTurn(f"no stored turn {turn_id!r}") from None
    controller._require_conversation(turn.conversation_id)  # a deleted conversation's turns answer 410
    return turn


def _diagnostics(controller: Controller, turn_id: str) -> dict[str, Any]:
    """What the store recorded for a turn's attempts. Nothing here is measured now; a value not stored is null."""
    store = controller.store
    t = _stored_turn(controller, turn_id)
    policy = t.context
    attempts = []
    for a in store.attempts(t.id):
        wall = None
        if a.started_at is not None and a.finished_at is not None:
            wall = round((dt.datetime.fromisoformat(a.finished_at) - dt.datetime.fromisoformat(a.started_at))
                         .total_seconds(), 3)
        server = (a.server_prompt_tokens, a.server_cached_tokens, a.server_generated_tokens)
        used = controller.memory.used(a.id)
        attempts.append({
            "id": a.id, "seq": a.seq, "status": a.status, "finish_reason": a.finish_reason,
            "interrupted": a.interrupted, "error_kind": a.error_kind, "error_message": a.error_message,
            "http_status": a.http_status, "reported_model": a.reported_model, "delivered_chars": a.delivered_chars,
            "started_at": a.started_at, "finished_at": a.finished_at, "wall_s": wall,
            "admitted_input": _count(a.admitted_input), "input": _count(a.input_tokens),
            "output": _count(a.output_tokens),
            "context_exchanges": a.context_exchanges, "context_left_out": a.context_left_out,
            "server": None if all(v is None for v in server) else {
                "prompt": server[0], "cached": server[1], "generated": server[2], "label": SERVER_COUNTS},
            "memory_sent": [_ref(r, controller) for r in used if not r.pinned],
            "pinned_sent": [_ref(r, controller) for r in used if r.pinned],  # T44
            "model": _model_on_record(a.model),
            "no_lookup_note": a.no_lookup_note,
            "answered_by": a.answered_by,  # T25: null when a model answered
        })
    return {
        "turn_id": t.id, "conversation_id": t.conversation_id, "seq": t.seq, "binding": t.binding_name,
        "model_id": t.model_id, "model": _model_on_record(t.model), "notices": list(t.notices),
        "destination": t.destination, "budget": vars(t.budget),
        "context": None if policy is None else {
            "working": policy.working_limit_tokens, "soft": policy.soft_limit_tokens,
            "margin": policy.safety_margin_tokens, "output_reserve": policy.reserve_tokens,
            "input_allowance": policy.hard_input_allowance, "memory_limit": policy.memory_limit_tokens,
            "exemplar_limit": policy.exemplar_limit_tokens, "evidence_limit": policy.evidence_limit_tokens,
        },
        "wall_time": WALL_TIME, "attempts": attempts,
    }


def _sources_with_passages(sent_sources: list[TurnSource]) -> list[dict[str, Any]]:
    """Each source once (as the conversation view lists them), with the passage text sent under each alias."""
    views = source_views([(s.alias, s.passage) for s in sent_sources])
    by_source: dict[tuple[str, bool], list[dict[str, Any]]] = {}
    for s in sent_sources:
        by_source.setdefault((s.passage.url, s.passage.snippet), []).append(
            {"alias": s.alias, "text": s.passage.text, "truncated": s.passage.truncated, "supplied": s.passage.supplied})
    firsts = list(by_source)
    return [{**view, "passages": by_source[key]} for view, key in zip(views, firsts)]


def _stored_web(turn: TurnRecord) -> dict[str, Any] | None:
    """A stored turn's web record, with its library record beside it (T21). A turn that only read the
    library has no web work, so `turn_web` holds no D9 mark for it; the library record does, and it is
    shown here as the turn's."""
    if turn.web is None:
        return None
    view = vars(turn.web)
    library = turn.library
    if library is not None and library.searched and view["from_sources"] is None:
        view = {**view, "from_sources": library.from_sources}
    attached = turn.attachment  # T27: a turn that only had a file has no web work either; its mark is the file's
    if attached is not None and view["from_sources"] is None:
        view = {**view, "from_sources": attached.from_sources}
    return {**view, "library": None if library is None else vars(library),
            "attachment": None if attached is None else vars(attached)}


def _web(pack: Pack | None) -> dict[str, Any] | None:
    if pack is None or pack.web is None:
        return None
    web = pack.web
    return {
        "mode": str(web.route.mode), "searched": web.route.search, "reason": web.route.reason,
        "query": web.route.query, "provider_host": web.provider_host, "search_status": web.search_status,
        "search_error": web.search_error, "results": web.results,
        "fetches": [vars(f) for f in web.fetches],
        "sources": source_views(sent(pack)),
        "from_sources": pack.from_sources, "no_source_reason": pack.none_reason,
        "coverage": None if pack.coverage is None else pack.coverage.to_dict(),
        "library": None if web.library is None else {**vars(web.library), "label": web.library.label()},  # T21
        "attachment": None if web.attachment is None else {  # T27
            **vars(web.attachment), "passages_sent": pack.attached_sent, "whole": pack.whole_file,
            "from_sources": bool(pack.from_sources)},
        "label": pack.web_label(), "lines": source_lines(sent(pack)), "note": sources_note(pack),
    }


def _memory(controller: Controller, item: MemoryItem) -> dict[str, Any]:
    job = None if item.status != "active" else controller.memory.written_by_job(item.id, item.revision)
    saved_by = controller.feedback.for_memory(item.id)
    source = None if item.source_conversation_id is None else controller.store.get_conversation(
        item.source_conversation_id)
    return {**vars(item), "aliases": list(item.aliases), "short_id": item.id[:SHORT_ID], "scope": item.scope,
            "written_by_job": job, "undoable": job is not None, "pinned": controller.memory.is_pinned(item.id),
            "source_deleted": source is not None and source.deleted_at is not None,
            "feedback": None if saved_by is None else _feedback(saved_by)}


def _pin_usage(usage: PinUsage) -> dict[str, Any]:
    """T44: characters of the scope's pinned notes' own text, counted by the store; not tokens."""
    return {"project": usage.project, "scope": usage.scope, "used": usage.used, "limit": usage.limit,
            "pinned": usage.pinned, "unit": "characters"}


def _feedback(feedback: Feedback) -> dict[str, Any]:
    return vars(feedback)


def _answer_feedback(controller: Controller, message_id: str) -> dict[str, Any]:
    """A stored answer's feedback, and why Correct or Mark good would be refused now (None: offered)."""
    store = controller.feedback
    return {"given": [_feedback(f) for f in store.for_message(message_id)],
            "correct_refused": store.refusal(message_id, "correction"),
            "mark_good_refused": store.refusal(message_id, "approval")}


def _candidate(candidate: Candidate) -> dict[str, Any]:
    return {**vars(candidate), "short_id": candidate.short_id, "scope": candidate.scope, "label": candidate.label}


def _revision(revision: MemoryRevision) -> dict[str, Any]:
    return {**vars(revision), "source": revision.source}


def _ref(ref: MemoryRef, controller: Controller) -> dict[str, Any]:
    item = controller.memory.get(ref.id)
    return {"id": ref.id, "revision": ref.revision, "label": ref.label(), "kind": None if item is None else item.kind}


def _count(count: TokenCount | None) -> dict[str, Any] | None:
    if count is None:
        return None
    return {"value": count.value, "method": count.method, "exactness": str(count.exactness), "label": count.label()}


def _error(exc: HarnessError) -> tuple[int, dict[str, Any]]:
    """A refusal's HTTP status and body, for the error handler and for a `refused` stream event (T17c)."""
    status, code = next(((s, c) for kind, s, c in _ERRORS if isinstance(exc, kind)), (400, "refused"))
    body: dict[str, Any] = {"code": code, "message": str(exc)}
    if isinstance(exc, DestinationNotGranted):
        body["host"] = exc.host
    if isinstance(exc, StartFailed):
        body.update(exit_status=exc.exit_status, log=exc.log)
    return status, body


def _sse(kind: str, data: dict[str, Any]) -> str:
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _payload(event: AttemptEvent, running: Running, controller: Controller) -> dict[str, Any]:
    if isinstance(event, TextDelta):
        return {"text": event.text}
    if isinstance(event, UsageReported):
        return {"input": _count(event.usage.input_tokens), "output": _count(event.usage.output_tokens)}
    if isinstance(event, Progress):  # T17b: the model is thinking; a count, never the text
        return {"reasoning_chars": event.reasoning_chars}
    if isinstance(event, (Completed, Failed, Cancelled)):
        result = running.stream.result
        error = result.error
        return {
            "status": str(result.status),
            "summary": attempt_summary(result, running.turn),
            "warnings": list(result.diagnostics.warnings),
            "finish_reason": None if result.finish_reason is None else str(result.finish_reason),
            "interrupted": result.interrupted,
            "answer": result.has_answer,  # False for a completion with no text (T14): the turn stays unanswered
            "error": None if error is None else {"kind": str(error.kind), "message": error.message},
            **(_checked(controller, running) if result.has_answer else {}),
        }
    return {"attempt_id": event.attempt_id}


def _checked(controller: Controller, running: Running) -> dict[str, Any]:
    """The completed attempt's D8 check and citations, as recorded with its answer."""
    store, result = controller.store, running.stream.result
    seq = store.get_turn(running.turn.turn_id).seq
    known = store.aliases(running.turn.conversation_id)
    return {"check": check_view(store.answer_check(result.attempt_id)),
            "citations": citation_views(result.text, seq, known),
            "sentences": sentence_views(result.text, seq, known)}


def _staged(controller: Controller, preparing: asyncio.Task[Turn], first: tuple[str, dict],
            stages: asyncio.Queue[tuple[str, dict]]) -> StreamingResponse:
    """The stream of a turn that reported a stage before it was admitted (T17c): its stages, then the
    attempt's events as `_stream` sends them, or `refused` when the turn was not admitted after all."""

    async def events() -> AsyncIterator[str]:
        running = None
        handed = False  # whether `Controller.start` was called: from then on it frees the conversation, once
        try:
            yield _sse("stage", {"stage": first[0], **first[1]})
            while not preparing.done():
                waiting = asyncio.create_task(stages.get())
                try:
                    await asyncio.wait({preparing, waiting}, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    if not waiting.done():
                        waiting.cancel()
                if waiting.done() and not waiting.cancelled():
                    name, detail = waiting.result()
                    yield _sse("stage", {"stage": name, **detail})
            while not stages.empty():
                name, detail = stages.get_nowait()
                yield _sse("stage", {"stage": name, **detail})
            try:
                turn = preparing.result()
            except HarnessError as exc:
                status, body = _error(exc)
                yield _sse("refused", {"status": status, "error": body})
                return
            # `start` releases the conversation itself when the dispatch raises, and `_drive` does when the
            # attempt ends; releasing it here as well could free a claim another request made meanwhile.
            handed = True
            try:
                running = controller.start(turn)
            except HarnessError as exc:  # refused at dispatch (ceiling, capability, store): already released
                status, body = _error(exc)
                yield _sse("refused", {"status": status, "error": body})
                return
            async for chunk in _events(controller, running):
                yield chunk
        finally:
            if not preparing.done():
                preparing.cancel()  # the reader went away during the web work: the turn is released, not admitted
            elif not handed and not preparing.cancelled() and preparing.exception() is None:
                controller.release(preparing.result())  # admitted, never started: free the conversation

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


def _stream(controller: Controller, running: Running) -> StreamingResponse:
    return StreamingResponse(_events(controller, running), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})


async def _events(controller: Controller, running: Running) -> AsyncIterator[str]:
    turn = running.turn
    try:
        yield _sse("turn", {
            "conversation_id": turn.conversation_id, "turn_id": turn.turn_id, "attempt_id": running.attempt_id,
            "attempt": turn.attempts_used, "max_attempts": turn.budget.max_attempts,
            "binding": turn.binding.name, "model_id": turn.binding.model.model_id,
            "model": _model_on_record(ModelOnRecord.of(turn.model_identity)), "notices": turn.notices,
            "destination": destination_of(turn.binding).label,
            "answered_by": turn.answered_by,  # T25: the controller computes this attempt; no model is called
            "context": None if turn.context is None else turn.context.label(),
            "input": None if turn.context is None else _count(turn.context.input_count),
            "memory": None if turn.context is None else {
                "used": [_ref(r, controller) for r in turn.context.memory], "label": turn.context.memory_label(),
                "exemplars": [_ref(r, controller) for r in turn.context.exemplars],
                "exemplar_label": turn.context.exemplar_label(),
            },
            "web": _web(turn.context),
            # T44: the pinned notes sent, why none was (label), and what the block added to the request.
            "pinned": None if turn.context is None else {
                "sent": [_ref(r, controller) for r in turn.context.pins], "label": turn.context.pins_label(),
                "tokens": _count(turn.context.pins_tokens),
            },
            "notes": controller.notes(turn.binding.name),
        })
        while (event := await running.events.get()) is not None:
            yield _sse(event.kind, _payload(event, running, controller))
        if running.error is not None:
            yield _sse("error", {"message": f"the attempt's outcome was not recorded: {running.error}"})
    finally:
        if not running.stream.finished:
            running.cancel()  # the reader went away: stop the attempt
