"""Test helpers.

Stream bodies built here are hand-written from the documented OpenAI
chat-completions streaming format. They are not recorded provider traffic.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, AsyncIterator, Callable

import httpx

from chat_harness.attempt import AttemptStream
from chat_harness.config import Binding
from chat_harness.domain import AttemptEvent, AttemptResult, Message, Role
from chat_harness.providers import make_adapter
from chat_harness.providers.openai_chat import OpenAIChatAdapter
from chat_harness.turn import Turn

SSE = {"content-type": "text/event-stream"}


def make_binding(name: str = "fixture", **sections: dict[str, Any]) -> Binding:
    base: dict[str, dict[str, Any]] = {
        "connection": {"base_url": "http://fixture.invalid/v1", "connect_timeout_s": 5, "read_timeout_s": 5},
        # Fixture limits: synthetic configuration, not measurements of any model.
        "model": {"model_id": "fixture-model", "context_limit_tokens": 8192, "context_limit_source": "fixture"},
        "execution": {"max_attempts_per_turn": 2, "max_output_tokens": 64, "attempt_deadline_s": 5,
                      "working_limit_tokens": 4096, "safety_margin_tokens": 32},
    }
    for section, values in sections.items():
        base[section] = {**base.get(section, {}), **values}
    return Binding.model_validate({"name": name, **base})


def chunk(content: str | None = None, *, finish: str | None = None, usage: dict | None = None,
          choices: list | None = None, **delta: Any) -> dict[str, Any]:
    if content is not None:
        delta["content"] = content
    body: dict[str, Any] = {"id": "chatcmpl-fixture", "model": "fixture-model"}
    body["choices"] = choices if choices is not None else [{"index": 0, "delta": delta, "finish_reason": finish}]
    if usage is not None:
        body["usage"] = usage
    return body


def sse(*events: dict[str, Any] | str) -> bytes:
    out = []
    for event in events:
        if isinstance(event, dict):
            out.append(f"data: {json.dumps(event)}\n\n")
        elif event == "[DONE]":
            out.append("data: [DONE]\n\n")
        else:
            out.append(event)  # raw SSE text, e.g. comments
    return "".join(out).encode()


def answer_body(*pieces: str, finish: str = "stop", usage: dict | None = None) -> bytes:
    events: list[dict | str] = [chunk(p) for p in pieces]
    events.append(chunk(finish=finish))
    if usage is not None:
        events.append(chunk(usage=usage, choices=[]))
    events.append("[DONE]")
    return sse(*events)


class CountingTransport(httpx.AsyncBaseTransport):
    """Wraps a transport. `bodies` holds every generative dispatch (chat completions);
    `requests` holds every request, including llama-server native calls."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner = inner
        self.bodies: list[dict[str, Any]] = []
        self.authorization: list[str | None] = []
        self.requests: list[tuple[str, str]] = []

    @property
    def count(self) -> int:
        return len(self.bodies)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        query = f"?{request.url.query.decode()}" if request.url.query else ""
        self.requests.append((request.method, request.url.path + query))
        if request.url.path.endswith("/chat/completions"):
            self.bodies.append(json.loads(request.content))
            self.authorization.append(request.headers.get("authorization"))
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        # Each attempt's client closes its transport on exit; keep the shared
        # inner transport usable. The owning fixture closes it.
        pass


Handler = Callable[[httpx.Request], Any]


def transport(handler: Handler) -> CountingTransport:
    return CountingTransport(httpx.MockTransport(handler))


def respond(body: bytes | AsyncIterator[bytes], status: int = 200, headers: dict | None = None) -> httpx.Response:
    return httpx.Response(status, headers=SSE if headers is None else headers, content=body)


def streamed(*parts: bytes, then: BaseException | None = None, hang: float | None = None,
             closed: list[bool] | None = None) -> Callable[[], AsyncIterator[bytes]]:
    """A body factory: yields parts, then optionally raises or hangs."""

    async def gen() -> AsyncIterator[bytes]:
        try:
            for part in parts:
                yield part
                await asyncio.sleep(0)
            if then is not None:
                raise then
            if hang is not None:
                await asyncio.sleep(hang)
        finally:
            if closed is not None:
                closed.append(True)

    return gen


def fake_chat_server(delay: float = 0.0, reply: Callable[[dict], str] | None = None) -> Handler:
    """Answers "fixture reply <number of user messages>" (or `reply(body)`) and validates the request shape."""

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body.get("stream") is not True or not body.get("model") or not body.get("messages"):
            return httpx.Response(400, json={"error": {"message": "fixture: malformed request"}})
        users = sum(1 for m in body["messages"] if m["role"] == "user")
        pieces = ["fixture ", "reply ", str(users)] if reply is None else _pieces(reply(body))
        include_usage = (body.get("stream_options") or {}).get("include_usage") is True

        async def gen() -> AsyncIterator[bytes]:
            for piece in pieces:
                yield sse(chunk(piece))
                await asyncio.sleep(delay)
            yield sse(chunk(finish="stop"))
            if include_usage:
                yield sse(chunk(usage={"prompt_tokens": 11, "completion_tokens": 3}, choices=[]))
            yield sse("[DONE]")

        return respond(gen())

    return handler


def render_chatml(messages: list[dict]) -> str:
    return "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in messages) + "<|im_start|>assistant\n"


def _pieces(text: str) -> list[str]:
    """A scripted reply streamed in a few pieces, as a server would."""
    cut = max(1, len(text) // 3)
    return [text[i : i + cut] for i in range(0, len(text), cut)]


def fixture_tokens(prompt: str, add_special: bool = True) -> list[str]:
    """The fixture server's tokenizer: each whitespace-separated word, after a BOS token
    when special tokens are added (the chat endpoint always adds it)."""
    return (["<bos>"] if add_special else []) + prompt.split()


class Served:
    """What the fixture llama-server has loaded (T13a). Tests swap it mid-session, as restarting llama-server
    with another file would. Synthetic paths and contexts, not any real model's."""

    def __init__(self, path: str = "/models/fixture/A-Q4_K_M.gguf", *, n_ctx: int = 8192, alias: str | None = None,
                 build: str = "b0000-fixture", template: str = "{{ fixture }}", offset: int = 0) -> None:
        self.path, self.n_ctx, self.alias, self.build, self.template, self.offset = (
            path, n_ctx, alias, build, template, offset)
        self.up = True  # False: nothing answers on the port (T13b), as when llama-server is stopped

    def swap(self, path: str, **changes: Any) -> None:
        self.path = path
        for name, value in changes.items():
            setattr(self, name, value)

    def props(self) -> dict[str, Any]:
        # Without --alias, b11669 reports the model's path as its alias (seen 2026-10-31).
        return {"model_path": self.path, "model_alias": self.path if self.alias is None else self.alias,
                "build_info": self.build, "chat_template": self.template,
                "default_generation_settings": {"n_ctx": self.n_ctx}}


def fake_llama_server(*, props: dict | None = None, template: bool = True, offset: int = 0,
                      timings: bool = True, reply: Callable[[dict], str] | None = None,
                      served: Served | None = None, timings_more: dict | None = None) -> Handler:
    """A synthetic llama-server: native endpoints, and the chat stream with `timings`.

    Hand-written from the llama.cpp server documentation, not recorded traffic. It
    keeps the last prompt as its cache, so `cache_n` is the shared token prefix.
    `offset` makes it report processing that many more prompt tokens than it counts.
    With `served`, /props reports that model (and its offset applies); a swap
    empties the cache, as a restarted server's is. While `served.up` is False the
    connection is refused. `timings_more` (T26): more fields for the final chunk's `timings`, e.g. the
    milliseconds; synthetic values, not a measurement.
    """
    state: dict[str, Any] = {"cached": [], "path": None}
    base_props = {"build_info": "b0000-fixture", "total_slots": 1,
                  "default_generation_settings": {"n_ctx": 8192}, "chat_template": "{{ fixture }}"}

    async def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if served is not None and not served.up:
            raise httpx.ConnectError("fixture: nothing listens on this port", request=request)
        if served is not None and state["path"] != served.path:
            state["cached"], state["path"] = [], served.path
        extra = 0 if served is None else served.offset
        if path == "/props":
            return httpx.Response(200, json={**base_props, **({} if served is None else served.props()),
                                             **(props or {})})
        if path == "/apply-template":
            if not template:
                return httpx.Response(404, json={"error": {"message": "File Not Found"}})
            return httpx.Response(200, json={"prompt": render_chatml(json.loads(request.content)["messages"])})
        if path == "/tokenize":
            options = json.loads(request.content)
            tokens = fixture_tokens(options["content"], add_special=options.get("add_special") is True)
            return httpx.Response(200, json={"tokens": list(range(len(tokens)))})
        if path.startswith("/slots/") and request.url.params.get("action") == "erase":
            erased, state["cached"] = len(state["cached"]), []
            return httpx.Response(200, json={"id_slot": int(path.rsplit("/", 1)[1]), "n_erased": erased})
        if path.endswith("/chat/completions"):
            body = json.loads(request.content)
            prompt = fixture_tokens(render_chatml(body["messages"]))
            shared = 0
            while shared < min(len(prompt), len(state["cached"])) and prompt[shared] == state["cached"][shared]:
                shared += 1
            state["cached"] = prompt
            users = sum(1 for m in body["messages"] if m["role"] == "user")
            final = chunk(finish="stop")
            if timings:
                final["timings"] = {"prompt_n": len(prompt) - shared + offset + extra, "cache_n": shared,
                                    "predicted_n": 3, **(timings_more or {})}
            pieces = ["fixture ", "reply ", str(users)] if reply is None else _pieces(reply(body))
            return respond(sse(*(chunk(p) for p in pieces), final, "[DONE]"))
        return httpx.Response(404, json={"error": {"message": "File Not Found"}})

    return handler


def adapter_for(binding: Binding, transport: httpx.AsyncBaseTransport, environ: dict | None = None) -> OpenAIChatAdapter:
    return make_adapter(binding, transport=transport, environ=environ or {})


def user_turn(adapter: OpenAIChatAdapter, text: str = "hi", history: list[Message] | None = None) -> Turn:
    return Turn(adapter, [*(history or []), Message(Role.USER, text)], conversation_id="conv_test")


async def drain(stream: AttemptStream) -> list[AttemptEvent]:
    return [event async for event in stream]


def events(response: httpx.Response) -> list[tuple[str, dict]]:
    """A streamed turn's server-sent events, as (event, data) pairs."""
    assert response.status_code == 200, response.text
    out = []
    for block in response.text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((fields["event"], json.loads(fields["data"])))
    return out


def occurrences(path: Path, needle: bytes) -> int:
    """How often the bytes are in a database file and its write-ahead files."""
    files = [path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")]
    return sum(f.read_bytes().count(needle) for f in files if f.exists())


async def until(condition, timeout: float = 5.0) -> None:
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.005)


async def run_once(binding: Binding, t: CountingTransport, text: str = "hi") -> tuple[list[AttemptEvent], AttemptResult]:
    stream = user_turn(adapter_for(binding, t), text).dispatch()
    events = await drain(stream)
    return events, stream.result


_CRASH = """
import os, sys
sys.path.insert(0, sys.argv[2])
from support import adapter_for, fake_chat_server, make_binding, transport
from chat_harness.domain import Message, Role
from chat_harness.storage.store import ConversationStore, StoreRecorder
from chat_harness.turn import Turn
store = ConversationStore.open(sys.argv[1])
adapter = adapter_for(make_binding(), transport(fake_chat_server()))
conversation = store.create_conversation()
record = store.admit_turn(conversation.id, "question", adapter.binding, context=adapter.binding.context_policy())
Turn(adapter, [Message(Role.USER, "question")], conversation_id=conversation.id, turn_id=record.id,
     budget=record.budget, recorder=StoreRecorder(store)).dispatch()
os._exit(17)
"""


def crash_mid_attempt(db_path) -> None:
    """A real process admits a turn on the "fixture" binding, records a dispatch, and dies."""
    done = subprocess.run([sys.executable, "-c", _CRASH, str(db_path), str(Path(__file__).parent)], timeout=60)
    assert done.returncode == 17, "the crash script did not reach its dispatch"


def make_v1_database(db_path) -> None:
    """A database as T4 left it (schema v1): one answered turn, no context policy."""
    import sqlite3
    from contextlib import closing

    from chat_harness.storage import migrations

    with closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
        conn.executescript("BEGIN;" + migrations.V1 + """
            CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
            INSERT INTO schema_migrations VALUES (1, 'then');
            INSERT INTO conversations VALUES ('conv_v1', 'old question', NULL, 't0', 't0');
            INSERT INTO turns (id, conversation_id, seq, binding_name, model_id, max_attempts, max_output_tokens,
                               attempt_deadline_s, created_at)
                VALUES ('turn_v1', 'conv_v1', 1, 'local', 'm', 2, 64, 30, 't0');
            INSERT INTO messages (id, conversation_id, turn_id, role, content, created_at)
                VALUES ('msg_u', 'conv_v1', 'turn_v1', 'user', 'old question', 't0');
            INSERT INTO attempts (id, turn_id, seq, status, started_at, owner_host, owner_pid)
                VALUES ('att_v1', 'turn_v1', 1, 'dispatched', 't0', 'h', 1);
            UPDATE attempts SET status = 'completed' WHERE id = 'att_v1';
            INSERT INTO messages (id, conversation_id, turn_id, role, content, attempt_id, created_at)
                VALUES ('msg_a', 'conv_v1', 'turn_v1', 'assistant', 'old answer', 'att_v1', 't0');
            UPDATE turns SET answer_message_id = 'msg_a' WHERE id = 'turn_v1';
            COMMIT;""")


def finished_pid() -> int:
    """The ID of a process that has already exited."""
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid
