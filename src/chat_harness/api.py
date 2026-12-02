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

T13b/T47c: `GET /api/local-models` lists GGUF files and MLX folders with
the ownership and status of each configured server. `POST /api/local-models/load`
switches to a listed model and returns the resulting binding after the runtime
identifies the selection. `POST /api/local-models/stop` stops the recorded
child of an earlier run. A failed start reports its status and log tail.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import secrets
from contextlib import asynccontextmanager
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote, unquote
from typing import Any, AsyncIterator, Literal

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator

from chat_harness.attachment import AttachmentRefused
from chat_harness.code_edit import suggest_filename
from chat_harness.blocks import fenced_blocks
from chat_harness.storage.combined_files import BODY_LIMIT, SOURCE_LIMIT, FileRefused
from chat_harness.thinking import ThinkingChoice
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
from chat_harness.config import PreviewSettings
from chat_harness import documents
from chat_harness.storage.documents import DocumentRefused
from chat_harness.domain import (
    ContinueRefused,
    ContinueTarget,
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
from chat_harness.local_models import LoadRefused, StartFailed, packed_notice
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
from chat_harness.preview import ALLOWED as PREVIEW_ALLOWED, clean
from chat_harness.interactive_preview import InteractivePreviewServer, prepare_interactive
from chat_harness.providers.llama_server import LlamaServerAdapter, LlamaServerError, VerificationIncomplete
from chat_harness.providers.lamq import LamqAdapter, LamqServerError
from chat_harness.providers.mlx_server import MlxServerAdapter, MlxServerError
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


class AnswerReplaced(HarnessError):
    """A save named an answer that is no longer the one kept for its turn (T51a: a stale view, e.g. another tab)."""


class PreviewOff(HarnessError):
    """No Step 0 record in config allows the preview (T51a, D57)."""


class PreviewBrowser(HarnessError):
    """The request does not come from the browser the preview is offered to (Chrome, D57)."""


class PreviewRefused(HarnessError):
    """The preview was asked for outside its frame: direct navigation, or missing or unexpected frame headers."""


class NoSuchBlock(HarnessError):
    """The answer has no HTML block at that index."""


_ERRORS: tuple[tuple[type[HarnessError], int, str], ...] = (
    (FileRefused, 409, "file_refused"),
    (UnknownConversation, 404, "unknown_conversation"),
    (ConversationDeleted, 410, "conversation_deleted"),
    (UnknownTurn, 404, "unknown_turn"),
    (AnswerReplaced, 409, "answer_replaced"),
    (PreviewOff, 403, "preview_off"),
    (PreviewBrowser, 403, "preview_browser"),
    (PreviewRefused, 403, "preview_refused"),
    (NoSuchBlock, 404, "no_such_block"),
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
    (ContinueRefused, 409, "continue_refused"),
    (DocumentRefused, 409, "document_refused"),
    (ContextRefused, 422, "context_refused"),
    (VerificationIncomplete, 502, "verification_incomplete"),
    (LoadRefused, 409, "load_refused"),
    (StartFailed, 502, "start_failed"),
    (LlamaServerError, 503, "runtime_unavailable"),
    (MlxServerError, 503, "runtime_unavailable"),
    (LamqServerError, 503, "runtime_unavailable"),
    (ConfigError, 400, "binding_not_ready"),
    (StoreError, 500, "store_error"),
)

# The interface loads nothing from another host; links to sources are ordinary navigation, sent without a referrer.
APP_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; "
           "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; frame-src 'self'")
_APP_HEADERS = {"Content-Security-Policy": APP_CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-cache"}
# A previewed block (T51a, decision 12a): sandboxed with no allowance, no script, nothing loaded but data: URLs.
PREVIEW_CSP = ("sandbox; default-src 'none'; script-src 'none'; style-src 'unsafe-inline'; img-src data:; "
               "font-src data:; media-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; "
               "frame-ancestors 'self'")
_PREVIEW_HEADERS = {"Content-Type": "text/html; charset=utf-8", "X-Content-Type-Options": "nosniff",
                    "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
                    "Content-Security-Policy": PREVIEW_CSP}
_BRAND = re.compile(r'"([^"]*)"\s*;\s*v\s*=\s*"[^"]*"')


_ASSET_TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png",
                ".woff2": "font/woff2", ".map": "application/json"}
WALL_TIME = "wall seconds between the attempt's stored start and finish, by this machine's clock"
SERVER_COUNTS = "as llama-server reported them"
MLX_SERVER_COUNTS = "as the MLX server reported them"  # T47a: only the reused count is reported


class NewConversation(BaseModel):
    attachment_upload: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9-]+$")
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
    model_config = {"extra": "forbid"}
    failed_upload: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9-]+$")
    forget_memory: bool = False  # also forget the notes and examples saved from it (T16)

    @field_validator("failed_upload")
    @classmethod
    def _explicit_owner(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("cleanup of a failed upload requires its operation id")
        return value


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


class NewDocument(BaseModel):
    task: str
    binding: str | None = None


class DocumentOutline(BaseModel):
    revision: int
    draft: str
    approve: bool = False


class DocumentStep(BaseModel):
    revision: int
    action: Literal["resume", "retry", "continue"]


class ContinueAnswer(BaseModel):
    answer_message_id: str
    attempt_id: str


class ContinueCode(BaseModel):
    turn_id: str
    answer_message_id: str
    binding: str | None = None


class NewMessage(BaseModel):
    text: str
    binding: str | None = None
    edit_file_id: str | None = None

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


class ServerStop(BaseModel):
    binding: str | None = None
    pid: int | None = Field(default=None, gt=0, strict=True)


class ModelLoad(BaseModel):
    path: str = Field(min_length=1)  # as the model list gives it
    thinking: ThinkingChoice = Field(default_factory=ThinkingChoice)


class FileSource(BaseModel):
    model_config = {"extra": "forbid"}
    turn_id: str = Field(min_length=1, max_length=256)
    answer_message_id: str = Field(min_length=1, max_length=256)
    block_index: int = Field(ge=0, strict=True)


class CombineFile(BaseModel):
    model_config = {"extra": "forbid"}
    name: str = Field(min_length=1, max_length=160)
    sources: list[FileSource] = Field(min_length=2, max_length=SOURCE_LIMIT)
    join: Literal["newline", "exact"] = "newline"


class EditFile(BaseModel):
    model_config = {"extra": "forbid"}
    revision: int = Field(gt=0, strict=True)
    name: str = Field(min_length=1, max_length=160)
    body: str = Field(max_length=BODY_LIMIT)


class CreateFromBlock(BaseModel):
    model_config = {"extra": "forbid"}
    name: str | None = None
    source: FileSource


class SetActiveFile(BaseModel):
    model_config = {"extra": "forbid"}
    file_id: str | None = None


class RestoreFile(BaseModel):
    model_config = {"extra": "forbid"}
    revision: int = Field(gt=0, strict=True)
    expected_revision: int | None = Field(default=None, gt=0, strict=True)


class InteractiveSessionStart(BaseModel):
    model_config = {"extra": "forbid"}
    kind: Literal["block", "file"]
    turn_id: str | None = None
    answer_message_id: str | None = None
    block_index: int | None = Field(default=None, ge=0, strict=True)
    conversation_id: str | None = None
    file_id: str | None = None
    revision: int | None = Field(default=None, gt=0, strict=True)


def create_app(controller: Controller, *, port: int, preview: PreviewSettings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        controller.maintenance.start()
        yield
        await controller.shutdown()

    app = FastAPI(title="chat-harness", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
    origins = {f"http://{h}" for h in hosts}
    app.add_middleware(_LoopbackOnly, hosts=hosts)
    store = controller.store
    interactive_server = InteractivePreviewServer(hosts) if preview is not None else None
    if interactive_server is not None:
        controller.add_preview_revoke_hook(interactive_server.revoke_for_conversation)
        controller.add_shutdown_hook(interactive_server.close)
    app_headers = (_APP_HEADERS if interactive_server is None else {
        **_APP_HEADERS, "Content-Security-Policy": APP_CSP.replace(
            "frame-src 'self'", f"frame-src 'self' {interactive_server.origin}")})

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
        return HTMLResponse(index_html, headers=app_headers)

    @app.get("/assets/{name}")
    async def asset(name: str) -> Response:
        if name not in bundle:  # only files the bundle has; a name is never joined into a path
            return JSONResponse({"error": {"code": "not_found", "message": f"no asset {name!r}"}}, status_code=404)
        suffix = name[name.rfind("."):] if "." in name else ""
        return Response(bundle[name], media_type=_ASSET_TYPES.get(suffix, "application/octet-stream"),
                        headers=app_headers)

    # T51a: whether the page may show a Preview action; true exactly when config named a Step 0 record.
    offered = {"preview": {"offered": preview is not None}}

    @app.get("/api/settings")
    async def settings() -> dict[str, Any]:
        """What this process runs under that the page cannot see otherwise: offline, the library, the optional
        checks. Read-only; the settings themselves are in the config file."""
        return {**await _settings_view(controller), **offered}

    @app.patch("/api/settings")
    async def change_settings(body: SettingsChange) -> dict[str, Any]:
        """Change switchable values for this process only (T31); the config file is not written. Refused
        while an answer is in progress."""
        controller.change_settings(web=body.web, computed=body.computed, context=body.context)
        return {**await _settings_view(controller), **offered}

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
        model, lines, problem = await controller.load_model(body.path, thinking=body.thinking)
        name = controller.launchers[model.runtime].binding_name
        return {"loaded": model.path, "lines": lines, "binding": _binding(controller, name, problem),
                "local_models": await _local_models(controller)}

    @app.post("/api/local-models/unload")
    async def unload_model(body: ServerStop | None = None) -> dict[str, Any]:
        lines = await controller.unload_model(body.binding if body else None)
        return {"lines": lines, "local_models": await _local_models(controller)}

    @app.post("/api/local-models/stop")
    async def stop_earlier_server(body: ServerStop | None = None) -> dict[str, Any]:
        lines = await controller.stop_earlier_server(body.binding if body else None)
        return {"lines": lines, "local_models": await _local_models(controller)}

    @app.post("/api/local-models/stop-external")
    async def stop_external_server(body: ServerStop | None = None) -> dict[str, Any]:
        lines = await controller.stop_external_server(
            body.binding if body else None,
            expected_pid=body.pid if body else None,
        )
        return {"lines": lines, "local_models": await _local_models(controller)}

    @app.post("/api/bindings/{name}/reset-cache")
    async def reset_cache(name: str) -> dict[str, Any]:
        return {"lines": await controller.reset_cache(name)}

    @app.post("/api/documents", status_code=201)
    async def new_document(body: NewDocument) -> dict:
        cid = await documents.create(controller, body.binding, body.task)
        return documents.view(controller, cid)

    @app.get("/api/documents/{cid}")
    async def document(cid: str) -> dict:
        return documents.view(controller, cid)

    @app.put("/api/documents/{cid}/outline")
    async def edit_outline(cid: str, body: DocumentOutline) -> dict:
        store.documents.edit(cid, body.revision, body.draft, body.approve)
        return documents.view(controller, cid)

    @app.post("/api/documents/{cid}/step")
    async def document_step(cid: str, body: DocumentStep) -> StreamingResponse:
        part = await documents.prepare_part(controller, cid, body.revision, body.action)
        return _stream(controller, controller.start(part))

    @app.get("/api/documents/{cid}/export/{revision}")
    async def export_document(cid: str, revision: int) -> Response:
        doc = documents.view(controller, cid)
        if doc["state"] != "complete" or doc["revision"] != revision:
            raise DocumentRefused("Open the completed revision to export this document.")
        return Response(doc["markdown"], media_type="text/markdown", headers={
            "Content-Disposition": f'attachment; filename="document-{cid}-r{revision}.md"', "Cache-Control": "no-store"})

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
                                           memory_enabled=body.memory_enabled, web_mode=body.web_mode,
                                           cleanup_upload=body.attachment_upload)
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
            store.require_regular_chat(conversation_id)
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
            conversation_id, forget_memory=body is not None and body.forget_memory,
            failed_upload=None if body is None else body.failed_upload)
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
        owner = request.headers.get("x-attachment-upload", "")
        token = controller.begin_upload(conversation_id, owner)
        try:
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
            return {"attachment": _attachment(controller.hold(conversation_id, attachment, token))}
        except AttachmentRefused:
            if owner:
                store.mark_upload_refused(conversation_id, owner)
            raise
        finally:
            controller.finish_upload(conversation_id, token)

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
            conversation_id, body.text, body.binding, on_stage=lambda name, detail: stages.put_nowait((name, detail)), edit_file_id=body.edit_file_id, auto_workspace=body.edit_file_id is None,
            attachment=None if store.get_conversation(conversation_id) is None else controller.attachment(conversation_id)))
        first = asyncio.create_task(stages.get())
        try:
            await asyncio.wait({preparing, first}, return_when=asyncio.FIRST_COMPLETED)
        except BaseException:
            if not preparing.done():
                preparing.cancel()
            elif not preparing.cancelled() and preparing.exception() is None:
                controller.release(preparing.result())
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

    @app.post("/api/conversations/{conversation_id}/continue")
    async def continue_answer(conversation_id: str, body: ContinueAnswer) -> StreamingResponse:
        target = ContinueTarget(body.answer_message_id, body.attempt_id)
        turn = await controller.retry_turn(conversation_id, continuation=target)
        return _stream(controller, controller.start(turn))

    @app.post("/api/conversations/{conversation_id}/continue-code")
    async def continue_code(conversation_id: str, body: ContinueCode) -> StreamingResponse:
        turn = await controller.continue_code_turn(conversation_id, body.turn_id, body.answer_message_id, body.binding)
        return _stream(controller, controller.start(turn))

    @app.get("/api/turns/{turn_id}/diagnostics")
    async def diagnostics(turn_id: str) -> dict[str, Any]:
        return _diagnostics(controller, turn_id)

    @app.get("/api/turns/{turn_id}/sources")
    async def turn_sources(turn_id: str) -> dict[str, Any]:
        _stored_turn(controller, turn_id)
        return {"turn_id": turn_id, "sources": _sources_with_passages(store.turn_sources(turn_id))}

    @app.get("/api/turns/{turn_id}/answers/{answer_message_id}/export")
    async def answer_export(turn_id: str, answer_message_id: str) -> Response:
        """The kept answer's stored text, byte for byte, as a Markdown download (T51a). Only the answer the view
        names: a turn whose kept answer has since changed refuses, so a stale view cannot save the new one."""
        turn = _stored_turn(controller, turn_id)
        if turn.answer_message_id is None or turn.answer_message_id != answer_message_id or turn.answer_text is None:
            raise AnswerReplaced("this answer is no longer the one kept for its turn; reload the conversation")
        return Response(turn.answer_text.encode("utf-8"), media_type="text/markdown; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="answer-{turn.answer_message_id}.md"',
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    def require_preview(request: Request, *, framed: bool) -> None:
        if preview is None:
            raise PreviewOff("the preview is off: no Step 0 record in config allows it")
        if "Google Chrome" not in _BRAND.findall(request.headers.get("sec-ch-ua", "")):
            raise PreviewBrowser("the preview is offered to Google Chrome only")
        if framed and (request.headers.get("sec-fetch-dest"), request.headers.get("sec-fetch-site")) != (
                "iframe", "same-origin"):
            raise PreviewRefused("a preview is shown only in the page's own frame")

    def preview_block(request: Request, turn_id: str, answer_message_id: str, n: int, *, framed: bool) -> str:
        """Only a current kept HTML block, behind the unchanged T51a preview gate."""
        require_preview(request, framed=framed)
        turn = _stored_turn(controller, turn_id)
        if turn.answer_message_id is None or turn.answer_message_id != answer_message_id or turn.answer_text is None:
            raise AnswerReplaced("this answer is no longer the one kept for its turn; reload the conversation")
        blocks = fenced_blocks(turn.answer_text)
        if not 0 <= n < len(blocks) or blocks[n].lang != "html":
            raise NoSuchBlock(f"the answer has no HTML block {n}")
        return blocks[n].body

    @app.get("/api/turns/{turn_id}/answers/{answer_message_id}/blocks/{n}/preview")
    async def block_preview(request: Request, turn_id: str, answer_message_id: str, n: int) -> Response:
        body = preview_block(request, turn_id, answer_message_id, n, framed=True)
        return Response(clean(body).html.encode("utf-8"), headers=_PREVIEW_HEADERS)

    @app.get("/api/turns/{turn_id}/answers/{answer_message_id}/blocks/{n}/preview/check")
    async def block_preview_check(request: Request, turn_id: str, answer_message_id: str, n: int) -> JSONResponse:
        """What the preview route would draw, as text for the page's own check (decision 16a). Never HTML."""
        cleaned = clean(preview_block(request, turn_id, answer_message_id, n, framed=False))
        return JSONResponse({"cleaned": cleaned.html, "removed": cleaned.removed, "allowed": PREVIEW_ALLOWED},
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @app.get("/api/conversations/{cid}/files")
    async def combined_files(cid: str) -> dict:
        return {"files": store.combined_files.list(cid)}

    @app.post("/api/conversations/{cid}/files", status_code=201)
    async def combine_file(cid: str, body: CombineFile) -> dict:
        store.require_regular_chat(cid)
        return store.combined_files.create(cid, body.name, [s.model_dump() for s in body.sources], body.join)

    @app.get("/api/conversations/{cid}/files/{fid}")
    async def combined_file(cid: str, fid: str) -> dict:
        return store.combined_files.get(cid, fid)

    @app.put("/api/conversations/{cid}/files/{fid}")
    async def edit_combined_file(cid: str, fid: str, body: EditFile) -> dict:
        edited = store.combined_files.edit(cid, fid, body.revision, body.name, body.body)
        if interactive_server is not None:
            interactive_server.revoke(conversation_id=cid, file_id=fid)
        return edited

    @app.post("/api/conversations/{cid}/files/from-block", status_code=201)
    async def create_file_from_block(cid: str, body: CreateFromBlock) -> dict:
        store.require_regular_chat(cid)
        name = body.name.strip() if body.name and body.name.strip() else None
        if name is None:
            row = _stored_turn(controller, body.source.turn_id)
            if row.conversation_id != cid:
                raise FileRefused("A source answer changed or is unavailable in this conversation. Reopen the block selection.")
            blocks = fenced_blocks(row.answer_text or "")
            body_text = blocks[body.source.block_index].body if 0 <= body.source.block_index < len(blocks) else ""
            name = suggest_filename(body_text)
        return store.combined_files.create_from_block(cid, name, body.source.model_dump())

    @app.put("/api/conversations/{cid}/active-file")
    async def set_active_file(cid: str, body: SetActiveFile) -> dict:
        store.require_regular_chat(cid)
        return {"active_file": store.combined_files.set_active_file(cid, body.file_id)}

    @app.get("/api/conversations/{cid}/files/{fid}/revisions")
    async def file_revisions(cid: str, fid: str) -> dict:
        return {"revisions": store.combined_files.revisions(cid, fid)}

    @app.post("/api/conversations/{cid}/files/{fid}/restore")
    async def restore_file(cid: str, fid: str, body: RestoreFile) -> dict:
        restored = store.combined_files.restore(cid, fid, body.revision, expected_revision=body.expected_revision)
        if interactive_server is not None:
            interactive_server.revoke(conversation_id=cid, file_id=fid)
        return restored

    @app.get("/api/conversations/{cid}/files/{fid}/revisions/{revision}/download")
    async def download_combined_file(cid: str, fid: str, revision: int) -> Response:
        file = store.combined_files.get(cid, fid, revision)
        return Response(file['body'].encode('utf-8'), media_type='application/octet-stream', headers={
            'Content-Disposition': "attachment; filename=\"combined.html\"; filename*=UTF-8''" + quote(file['name'], safe=''),
            'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
            'Content-Security-Policy': "sandbox; default-src 'none'"})

    @app.get("/api/conversations/{cid}/files/{fid}/revisions/{revision}/preview/check")
    async def check_combined_file(request: Request, cid: str, fid: str, revision: int) -> JSONResponse:
        require_preview(request, framed=False)
        cleaned = clean(store.combined_files.get(cid, fid, revision)['body'])
        return JSONResponse({'cleaned': cleaned.html, 'removed': cleaned.removed, 'allowed': PREVIEW_ALLOWED},
                            headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})

    @app.get("/api/conversations/{cid}/files/{fid}/revisions/{revision}/preview")
    async def preview_combined_file(request: Request, cid: str, fid: str, revision: int) -> Response:
        require_preview(request, framed=True)
        cleaned = clean(store.combined_files.get(cid, fid, revision)['body'])
        return Response(cleaned.html.encode('utf-8'), headers=_PREVIEW_HEADERS)

    @app.post("/api/interactive-preview/sessions")
    async def start_interactive_preview(request: Request, body: InteractiveSessionStart) -> JSONResponse:
        require_preview(request, framed=False)
        assert interactive_server is not None
        archived_refusal = "Interactive preview requires an active conversation; archived files keep static preview and download."
        if body.kind == "block":
            if body.turn_id is None or body.answer_message_id is None or body.block_index is None:
                raise PreviewRefused("an interactive block target needs turn, answer and block identifiers")
            source = preview_block(request, body.turn_id, body.answer_message_id, body.block_index, framed=False)
            turn = _stored_turn(controller, body.turn_id); cid = turn.conversation_id; fid = None
        else:
            if body.conversation_id is None or body.file_id is None or body.revision is None:
                raise PreviewRefused("an interactive file target needs conversation, file and revision identifiers")
            cid, fid = body.conversation_id, body.file_id
            source = store.combined_files.get(cid, fid, body.revision)["body"]
            controller._require_conversation(cid)
        conv = store.get_conversation(cid)
        if conv is None or conv.archived_at is not None:
            raise PreviewRefused(archived_refusal)
        host = request.headers.get("host", "")
        origin_header = request.headers.get("origin")
        parent_origin = origin_header if origin_header in origins else f"http://{host}"
        token = secrets.token_urlsafe(24)
        prepared = prepare_interactive(source, origin=interactive_server.origin, token=token, parent_origin=parent_origin, available_assets=interactive_server.assets.keys())
        headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}
        if not prepared.ok:
            return JSONResponse({"allowed":False,"issues":prepared.issues,"mappings":prepared.mappings},headers=headers)
        assert prepared.html is not None
        real_token,url=interactive_server.start_session(prepared.html,conversation_id=cid,file_id=fid,token=token)
        return JSONResponse({"allowed":True,"token":real_token,"url":url,"origin":interactive_server.origin,
                             "mappings":prepared.mappings,"line_count":prepared.line_count,
                             "source_sha256":prepared.source_sha256},status_code=201,headers=headers)

    @app.delete("/api/interactive-preview/sessions/{token}")
    async def stop_interactive_preview(request: Request, token: str) -> dict:
        require_preview(request, framed=False)
        if interactive_server is not None:
            interactive_server.revoke(token=token)
        return {"stopped": True}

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
    if not controller.launchers:
        return {"configured": False, "binding": None, "folders": [], "problems": [], "loading": None, "server": None,
                "exited": None, "models": []}
    if controller.folder_launcher is None:
        return await controller.local_models.status(loading=controller.pool.loading)
    states = await asyncio.gather(*(m.status(loading=controller.pool.loading) for m in controller.launchers.values()))
    servers, models = [], []
    for launcher, state in zip(controller.launchers.values(), states):
        servers.append({k: state[k] for k in ("binding", "server", "exited")} | {"runtime": launcher.runtime})
        models.extend({**m, "runtime": launcher.runtime} for m in state["models"])
    packed_paths = {m["path"] for m in models if m["runtime"] == "lamq"}
    available_packs = {packed_notice(Path(path)) for path in packed_paths}
    models = [m for m in models if m["runtime"] != "mlx" or m["path"] not in packed_paths]
    active = next((s for s in states if s["server"]["started_by"]), states[0])
    return {**active, "servers": servers, "models": sorted(models, key=lambda m: (m["name"].casefold(), m["path"])),
            "folders": list(dict.fromkeys(f for s in states for f in s["folders"])),
            "problems": [p for s in states for p in s["problems"] if p not in available_packs]}


async def _read_binding(controller: Controller, name: str) -> dict[str, Any]:
    """A binding's view; a detecting binding's loaded model is read from llama-server first (T13a), and an MLX
    binding's server and folder are checked first (T47a)."""
    problem = None
    configured = controller.bindings[name]
    if configured.detects or configured.mlx is not None:
        try:
            await controller.prepare(name)
        except HarnessError as exc:
            problem = str(exc)
    return _binding(controller, name, problem)


def _binding(controller: Controller, name: str, problem: str | None = None) -> dict[str, Any]:
    configured = controller.bindings[name]
    info: dict[str, Any] = {"name": name, "model_id": configured.model.model_id, "ready": False, "problem": None,
                            "destination": None, "input_counting": None, "context": None, "notes": controller.notes(name),
                            "detects": configured.detects, "model": None, "counting_basis": None,
                            "runtime": configured.runtime}
    try:
        info["destination"] = destination_of(configured).label
        adapter = controller.adapter(name)
        detecting = controller.detecting(name)
        if detecting is not None:
            info["model"] = _identity(detecting.identity)
            if problem is not None or detecting.unfit is not None or detecting.identity is None:
                raise ConfigError(problem or detecting.unfit or "the loaded model has not been read")
        mlx = adapter if isinstance(adapter, (MlxServerAdapter, LamqAdapter)) else None
        if mlx is not None:
            info["model"] = _identity(mlx.identity)
            if problem is not None or mlx.identity is None:
                raise ConfigError(problem or "the MLX server and model folder have not been checked yet")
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
    if configured.runtime == "lamq":
        info["context"]["capacity_source"] = "lamq /v1/models context_length"
    elif mlx is not None:
        info["context"]["capacity_source"] = f"config: {configured.model.context_limit_source}"
    if configured.execution.max_document_attempts_per_job and documents.launch_id(controller, name):
        info["documents_enabled"] = True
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
    if isinstance(adapter, (MlxServerAdapter, LamqAdapter)):
        return adapter.counting_basis  # T47b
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
    # On MLX, prompt_n was derived from the total and the reused count. Keep the recorded origin.
    runtime = record.runtime or "unknown"
    return {**fields, "basis": record.basis, "runtime": runtime,
            "probes": [{"native": p.native, "prompt_n": p.prompt_n, "cache_n": p.cache_n, "matches": p.matches}
                       for p in record.probes]}


def _conversation(controller: Controller, conversation_id: str) -> dict[str, Any]:
    store = controller.store
    record = controller._require_conversation(conversation_id)
    turns = []
    known = store.aliases(conversation_id)
    records = store.turns(conversation_id)
    turn_files = store.combined_files.turn_revisions(conversation_id)
    for t in records:
        attempts = store.attempts(t.id)
        # An empty or failed retry leaves the earlier answer on display, with that attempt's notes.
        memory_attempt = t.answer_attempt_id or (attempts[-1].id if attempts else None)
        used = controller.memory.used(memory_attempt) if memory_attempt else []
        continuation = {}
        if t.budget.max_continuations:
            parents = {a.id: a.continuation_parent_id for a in attempts}
            ancestor = t.answer_attempt_id
            joins = 0
            while ancestor := parents.get(ancestor):
                joins += 1
            continuation = {"continued": joins, "answer_attempt_id": t.answer_attempt_id,
                            "can_continue": t.id == records[-1].id and controller.can_continue(t, attempts)}
        turns.append({
            "id": t.id, "seq": t.seq, "binding": t.binding_name, "model_id": t.model_id,
            **({"file_revision": turn_files[t.id]} if t.id in turn_files else {}),
            "notices": list(t.notices),
            "destination": t.destination, "user_text": t.user_text, "answer_text": t.answer_text,
            "answer_message_id": t.answer_message_id, **continuation,
            "attempts_used": t.attempts, "max_attempts": t.budget.max_attempts,
            "last_attempt_status": attempts[-1].status if attempts else None,
            # T25: "controller:<kind>" when the controller computed the stored answer; null: a model wrote it.
            "answered_by": next((x.answered_by for x in attempts if x.id == t.answer_attempt_id), None),
            # T51a: how the attempt that wrote the kept answer ended ("length": cut off), not the last attempt.
            "answer_finish_reason": next((x.finish_reason for x in attempts if x.id == t.answer_attempt_id), None),
            "max_output_tokens": t.budget.max_output_tokens,  # the cap frozen with the turn: configured, not counted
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
    document = {"document": documents.view(controller, conversation_id)} if store.documents.exists(conversation_id) else {}
    return {**vars(record), **document, "active_file": store.combined_files.active_file(conversation_id), "grants": [vars(g) for g in store.grants(conversation_id)], "turns": turns,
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
    labels = {"mlx": MLX_SERVER_COUNTS, "lamq": "as reported by lamq", "llama-server": SERVER_COUNTS}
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
                "prompt": server[0], "cached": server[1], "generated": server[2],
                "label": labels.get(a.runtime, "as reported by the server (runtime unrecorded)")},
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
            **({"workspace_update": running.workspace_update} if getattr(running, "workspace_update", None) is not None else {}),
            **(_checked(controller, running) if result.has_answer else {}),
        }
    return {"attempt_id": event.attempt_id}


def _checked(controller: Controller, running: Running) -> dict[str, Any]:
    """The completed attempt's D8 check and citations, as recorded with its answer."""
    store, result = controller.store, running.stream.result
    record = store.get_turn(running.turn.turn_id)
    seq = record.seq
    text = (running.turn.messages[-1].content + result.text) if running.turn.continuation else result.text
    known = store.aliases(running.turn.conversation_id)
    return {"check": check_view(store.answer_check(result.attempt_id)),
            "citations": citation_views(text, seq, known),
            "sentences": sentence_views(text, seq, known)}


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
