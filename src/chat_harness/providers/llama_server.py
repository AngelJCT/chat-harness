"""llama-server native extension of the OpenAI-shaped adapter (T2n; D1, D13).

Generation still goes through /v1/chat/completions. The native root adds:
- /props before a session: build, slot count, and slot context, checked
  against the binding;
- /apply-template, then /tokenize, to count with the server's own chat
  template and tokenizer;
- `timings` in the stream: newly processed, reused, and generated tokens;
- /slots/<id>?action=erase for /reset-cache.

All of these were exercised against llama-server b11669 (Homebrew llama.cpp
0.7.0) on 2026-10-25. Slot actions, erase included, need the server started
with --slot-save-path. UNVERIFIED for other builds: the names follow the
llama.cpp server documentation and the Phase 0 runner.

T13a (D15): a detecting binding names no model. /props is read when it is
prepared and again before each turn and each maintenance call (`refresh`):
the model file, the build, and the chat template's SHA-256 identify what is
loaded, and the slot context is the capacity. The binding's limits are cut
to that capacity (Binding.fitted). Counts are exact only while the
controller reports a passing verification record for the identity
(`set_counting_basis`); `verify_counting` runs T2n's two probes.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import os
from collections import OrderedDict
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlsplit

import httpx

from chat_harness.attempt import DiagnosticsBuilder
from chat_harness.config import Binding
from chat_harness.counting import utf8_bytes_estimate
from chat_harness.domain import (
    AttemptEvent,
    AttemptStatus,
    CallRole,
    CapabilityReport,
    ChatRequest,
    ConfigError,
    Exactness,
    HarnessError,
    Message,
    ModelIdentity,
    Role,
    TokenCount,
    new_id,
)
from chat_harness.policy import destination_of
from chat_harness.providers.openai_chat import OpenAIChatAdapter, _StreamState

METHOD = "llama_server_tokenize"
_COUNT_CACHE_ENTRIES = 256  # policy bound; only SHA-256 digests and integer lengths are retained
_PROBE = (Message(Role.USER, "counting probe"),)  # synthetic; sent only to the local server
# Verify counting (T13a): T2n's two requests, fixed and synthetic. The second carries one exchange whose
# answer is fixed too, so the probes do not depend on what the model writes.
_SYSTEM = Message(Role.SYSTEM, "You answer in one short sentence.")
VERIFY_PROBES: tuple[tuple[Message, ...], ...] = (
    (_SYSTEM, Message(Role.USER, "Name a color.")),
    (_SYSTEM, Message(Role.USER, "Name a color."), Message(Role.ASSISTANT, "Blue."),
     Message(Role.USER, "Name another one.")),
)


class LlamaServerError(HarnessError):
    pass


class VerificationIncomplete(LlamaServerError):
    """A probe did not finish with the server's timings, so nothing was compared or recorded."""

    def __init__(self, message: str, dispatches: int) -> None:
        super().__init__(f"{message}; {dispatches} probe dispatch(es) sent, nothing recorded")
        self.dispatches = dispatches


@dataclasses.dataclass(frozen=True)
class Probe:
    native: int  # /apply-template + /tokenize
    prompt_n: int  # newly processed, from the stream's timings
    cache_n: int  # reused prefix

    @property
    def matches(self) -> bool:
        return self.native == self.prompt_n + self.cache_n


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


class LlamaServerAdapter(OpenAIChatAdapter):
    def __init__(
        self,
        binding: Binding,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(binding, transport=transport, environ=environ)
        if binding.llama_server is None:
            raise ConfigError(f"binding {binding.name!r} has no [llama_server] section")
        self.configured = binding  # self.binding is this, fitted to the loaded model, for a detecting binding
        self._native = binding.llama_server
        self._native_counting = True
        self._contradicted = False
        self._total_slots: int | None = None
        self.last_props: dict[str, Any] | None = None  # the last /props read, as the server sent it
        self.identity: ModelIdentity | None = None  # a detecting binding's loaded model, once read
        self.unfit: str | None = None  # why the loaded model cannot take this binding's turns
        self._verified = False  # a passing verification record matches the identity
        self.counting_basis: str | None = None  # how the label is justified, e.g. "verified 2026-10-31"
        # For a detecting binding: given the loaded model, whether a passing verification record matches it, and
        # the basis to show. Set by the controller, which reads the store.
        self.counting_records: Callable[[ModelIdentity], tuple[bool, str]] | None = None
        self.counting_identity_of: Callable[[ModelIdentity], ModelIdentity] = lambda identity: identity
        self._admitted_counting: dict[str, ModelIdentity] = {}
        self.notes: list[str] = []  # the last prepare's notes
        # Called when a reported count contradicts an exact one for a detecting binding (the controller marks
        # the matching verification record contradicted).
        self.on_contradiction: Callable[[ChatRequest], None] | None = None
        self._token_counts: OrderedDict[bytes, int] = OrderedDict()

    def start(self, request: ChatRequest):
        stream = super().start(request)
        if self.detects and request.model_identity is not None:
            self._admitted_counting[request.attempt_id] = self.counting_identity_of(request.model_identity)
            stream.add_finish_callback(lambda _, aid=request.attempt_id: self._admitted_counting.pop(aid, None))
        return stream

    def __repr__(self) -> str:
        return f"LlamaServerAdapter(binding={self.binding.name!r})"

    @property
    def detects(self) -> bool:
        return self.configured.detects

    def _exactness(self) -> Exactness:
        if not self._native_counting or self._contradicted:
            return Exactness.ESTIMATE
        if self.detects:
            return Exactness.EXACT if self._verified else Exactness.ESTIMATE
        return Exactness(self._native.input_counting)

    def resolve_counting_basis(self, *, verified_now: bool = False) -> None:
        """For a detecting binding: look up the verification records for the loaded model again. A verification
        that just ran (`verified_now`) supersedes this session's earlier contradiction."""
        if verified_now:
            self._contradicted = False
        if self.identity is None or self.counting_records is None:
            self._verified, self.counting_basis = False, "not verified"
        else:
            self._verified, self.counting_basis = self.counting_records(self.identity)
            if self._contradicted and self._verified:
                self.counting_basis = "contradicted this session; verify again"
        if self.detects:
            self._replace_counting_line()

    def _counting_line(self) -> str:
        if self.detects:
            basis = f", {self.counting_basis}"
        else:  # a binding that names its model: a basis only once a report contradicted its exact count
            basis = ", contradicted this session" if self._contradicted else ""
        return f"input counting: {METHOD} ({self._exactness()}{basis})"

    def _replace_counting_line(self) -> None:
        """Only the counting line follows the label; every other note stays as the last prepare wrote it, and a
        session whose native counting failed has no counting line to replace. A new list, so notes already
        handed out are not changed under their holder."""
        line = self._counting_line()
        self.notes = [line if n.startswith(f"input counting: {METHOD} (") else n for n in self.notes]

    def capabilities(self) -> CapabilityReport:
        return dataclasses.replace(super().capabilities(), input_counting=self._exactness())

    # --- session start (D13) ------------------------------------------------

    async def prepare(self) -> list[str]:
        return await self._prepare_from(await self._props())

    async def refresh(self) -> str | None:
        """A detecting binding's check before each turn and maintenance call: read /props again. When another
        model (or slot context) is loaded, prepare again (new limits; counting state reset) and return a notice
        line. Raises when the server cannot be read or the new model cannot take this binding's turns."""
        if not self.detects:
            return None
        props = await self._props()
        before = self.identity
        try:
            found = self._identify(props)
        except LlamaServerError:
            self._invalidate_counts()
            raise
        if before is not None and found.serves(before) and self.unfit is None:
            self.identity = found  # the same model: only the read time moves
            self.binding = self._fit(found)
            self.resolve_counting_basis()  # another process may have verified it
            return None
        self._native_counting, self._contradicted, self._verified = True, False, False
        await self._prepare_from(props)
        return None if before is None else found.change_from(before)

    async def _props(self) -> dict[str, Any]:
        try:
            props = await self._native_json("GET", "/props")
        except LlamaServerError as exc:
            self._invalidate_counts()
            raise LlamaServerError(
                f"cannot use llama-server at {self._native.base_url}: {exc}. Start it first (DECISIONS D13)."
            ) from None
        self.last_props = props
        return props

    def _identify(self, props: Mapping[str, Any]) -> ModelIdentity:
        """What /props says is loaded. A detecting binding needs the model file and the slot context."""
        # Seen on b11669 (2026-10-31, two GGUFs): `model_path` is the -m path, and without --alias
        # `model_alias` is that same path. UNVERIFIED for other builds.
        path = props.get("model_path")
        if not isinstance(path, str) or not path:
            raise LlamaServerError("llama-server's /props reported no model_path, so the loaded model cannot be "
                                   "identified; name the model in config (model_id) instead of detecting it")
        settings = props.get("default_generation_settings")
        capacity = _count(settings.get("n_ctx")) if isinstance(settings, dict) else None
        if not capacity:
            raise LlamaServerError("llama-server's /props reported no slot context (default_generation_settings."
                                   "n_ctx), so this binding's capacity is unknown")
        template = props.get("chat_template")
        size = mtime = None
        if destination_of(self.configured).local and os.access(path, os.R_OK):
            try:
                stat = os.stat(path)
            except OSError:
                pass
            else:
                size = stat.st_size
                mtime = dt.datetime.fromtimestamp(stat.st_mtime, dt.timezone.utc).isoformat(timespec="seconds")
        identity = ModelIdentity(
            model_path=path, request_model="", capacity=capacity,
            read_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), file_size=size, file_mtime=mtime,
            build=props["build_info"] if isinstance(props.get("build_info"), str) else None,
            template_sha256=hashlib.sha256(template.encode("utf-8")).hexdigest() if isinstance(template, str) else None,
            slots=_count(props.get("total_slots")),
        )
        alias = props.get("model_alias")
        if isinstance(alias, list):  # UNVERIFIED: newer builds may report several aliases
            alias = next((a for a in alias if isinstance(a, str) and a), None)
        return dataclasses.replace(identity, request_model=alias if isinstance(alias, str) and alias
                                   else identity.file_name)

    def _fit(self, identity: ModelIdentity):
        return self.configured.fitted(model_name=identity.name, capacity=identity.capacity,
                                      read_at=identity.read_at)

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        body = super()._body(request)
        if request.model_identity is not None:
            body["model"] = request.model_identity.request_model  # the server's own name; model_id is for reading
        return body

    async def _prepare_from(self, props: Mapping[str, Any]) -> list[str]:
        self._invalidate_counts()
        settings = props.get("default_generation_settings")
        slot_context = _count(settings.get("n_ctx")) if isinstance(settings, dict) else None
        slots = _count(props.get("total_slots"))
        self._total_slots = slots
        fitted = None
        if self.detects:
            self.identity = self._identify(props)
            self.binding = self.configured  # until it fits: no capacity, so no turn is admitted
            try:
                fitted = self._fit(self.identity)
            except ConfigError as exc:
                self.unfit = str(exc)
                raise
            self.unfit = None
            self.binding = fitted
            self.resolve_counting_basis()
        capacity = self.binding.model.context_limit_tokens
        if not self.detects and slot_context is not None and capacity is not None and slot_context < capacity:
            raise ConfigError(
                f"llama-server reports a slot context of {slot_context} tokens, smaller than this binding's "
                f"context_limit_tokens {capacity}. Start it with a larger --ctx-size (and --parallel 1), or "
                "lower the configured capacity."
            )
        build = props.get("build_info") if isinstance(props.get("build_info"), str) else "not reported"
        notes = [f"llama-server: build {build} · slots {slots} · slot context {slot_context}"]
        if fitted is not None:
            execution = fitted.execution
            cut = "" if execution.working_limit_tokens == self.configured.execution.working_limit_tokens else (
                f" (cut from {self.configured.execution.working_limit_tokens})")
            notes.append(f"model: {self.identity.file_name} · capacity {self.identity.capacity}, read from "
                         f"llama-server at {self.identity.read_at} · working {execution.working_limit_tokens}{cut}"
                         + ("" if execution.soft_limit_tokens is None else f" · soft {execution.soft_limit_tokens}"))
        if slot_context is None:
            notes.append("warning: llama-server did not report its slot context; admission relies on the configured capacity")
        if slots != 1:
            notes.append(
                f"warning: llama-server reports {slots} slots, not 1; other slots or clients can share the "
                "machine and evict this conversation's cache"
            )
        try:
            await self._native_count(_PROBE)
        except LlamaServerError as exc:
            self._native_counting = False
            notes.append(f"warning: native counting unavailable ({exc}); this session counts with utf8_bytes estimates")
        else:
            notes.append(self._counting_line())
        self.notes = notes
        return notes

    # --- counting -------------------------------------------------------------

    def _invalidate_counts(self) -> None:
        # Replace the cache so a count already awaiting HTTP cannot refill the
        # new runtime's cache after a reset, failure, or model switch.
        self._token_counts = OrderedDict()

    async def count_input(self, messages: Sequence[Message]) -> TokenCount:
        if not self._native_counting:
            return utf8_bytes_estimate(messages)
        try:
            tokens = await self._native_count(messages)
        except LlamaServerError as exc:
            return TokenCount.unavailable(f"{METHOD}: {exc}")
        return TokenCount(tokens, METHOD, self._exactness())

    async def count_continuation(self, messages: Sequence[Message]) -> TokenCount:
        # D15's ordinary-chat verification does not cover a final assistant message.
        tokens = await self._native_count(messages)
        return TokenCount(tokens, METHOD, Exactness.ESTIMATE)

    def _template_body(self, messages: Sequence[Message]) -> dict[str, Any]:
        return {"messages": [{"role": m.role.value, "content": m.content} for m in messages]}

    async def _native_count(self, messages: Sequence[Message]) -> int:
        try:
            return await self._rendered_count(messages)
        except LlamaServerError:
            self._invalidate_counts()
            raise

    async def _rendered_count(self, messages: Sequence[Message]) -> int:
        identity, cache = self.identity, self._token_counts
        # Keep the live rendering even on a cache hit: templates may depend on
        # the current date or per-request options. Never cache raw user text.
        rendered = await self._native_json(
            "POST", "/apply-template", self._template_body(messages)
        )
        prompt = rendered.get("prompt")
        if not isinstance(prompt, str) or not prompt:
            raise LlamaServerError("/apply-template returned no prompt")
        key = None
        if identity is not None and identity.build and identity.template_sha256:
            key = hashlib.sha256(repr(identity.key).encode("utf-8") + b"\0" + prompt.encode("utf-8")).digest()
        if key is not None and cache is self._token_counts:
            cached = cache.get(key)
            if cached is not None:
                cache.move_to_end(key)
                return cached
        # Same tokenization options as the Phase 0 runner: the rendered prompt
        # with special tokens parsed and BOS/EOS handling of the model applied.
        result = await self._native_json(
            "POST", "/tokenize", {"content": prompt, "add_special": True, "parse_special": True, "with_pieces": False}
        )
        tokens = result.get("tokens")
        if not isinstance(tokens, list) or any(_count(t) is None for t in tokens):
            raise LlamaServerError("/tokenize returned no list of token IDs")
        count = len(tokens)
        if key is not None and cache is self._token_counts:
            cache[key] = count
            cache.move_to_end(key)
            while len(cache) > _COUNT_CACHE_ENTRIES:
                cache.popitem(last=False)
        return count

    # --- stream additions -------------------------------------------------------

    def _on_data(
        self, request: ChatRequest, data: str, state: _StreamState, diag: DiagnosticsBuilder
    ) -> list[AttemptEvent]:
        # Timings arrive in a chunk before [DONE] (or the stream's end), so they are
        # read here before the base adapter reconciles counts at completion.
        events = super()._on_data(request, data, state, diag)
        timings = diag.extra.get("timings")
        if isinstance(timings, dict):
            diag.server_prompt_tokens = _count(timings.get("prompt_n"))
            diag.server_cached_tokens = _count(timings.get("cache_n"))
            diag.server_generated_tokens = _count(timings.get("predicted_n"))
        return events

    def _reported_input_total(self, state: _StreamState, diag: DiagnosticsBuilder) -> int | None:
        # prompt_n (newly processed) + cache_n (reused) is the whole prompt: on b11669 it
        # equalled the native count, with and without a cached prefix. UNVERIFIED for other builds.
        if diag.server_prompt_tokens is not None and diag.server_cached_tokens is not None:
            return diag.server_prompt_tokens + diag.server_cached_tokens
        return super()._reported_input_total(state, diag)

    def _count_contradicted(self, request: ChatRequest, admitted: TokenCount, warning: str) -> None:
        sent_on = request.model_identity
        counted = self._admitted_counting.pop(request.attempt_id, None)
        same_model = sent_on is None or self.identity is None or sent_on.key == self.identity.key
        if same_model:
            self._invalidate_counts()
        if admitted.exactness is not Exactness.EXACT:
            return
        if same_model:
            self._contradicted = True  # a report on a model since swapped out says nothing about this one
            if not self.detects:
                self._replace_counting_line()  # a detecting binding's line follows its basis on the next prepare
        if self.detects and sent_on is not None and self.on_contradiction is not None:
            resolved = counted if counted is not None else self.counting_identity_of(sent_on)
            self.on_contradiction(dataclasses.replace(request, model_identity=resolved))

    # --- Verify counting (T13a) -------------------------------------------------

    async def verify_counting(self) -> tuple[list[Probe], int]:
        """T2n's comparison on the loaded model: for each fixed probe, the native count against what the
        stream reports processing (prompt_n + cache_n). Each probe is one dispatch under the binding's budget.
        Returns the probes and the dispatch count; raises VerificationIncomplete when a probe gives no numbers."""
        if not self.detects or self.identity is None:
            raise ConfigError(f"binding {self.binding.name!r}: Verify counting is for a detecting binding, once its "
                              "model has been read")
        if not self._native_counting:
            raise LlamaServerError("native counting is unavailable on this server (/apply-template or /tokenize), "
                                   "so there is nothing to verify")
        identity, probes, dispatches = self.identity, [], 0
        self._invalidate_counts()  # qualification must query the tokenizer afresh
        for n, messages in enumerate(VERIFY_PROBES, 1):
            try:
                native = await self._native_count(messages)
            except LlamaServerError as exc:
                if dispatches:
                    raise VerificationIncomplete(f"probe {n}: {exc}", dispatches) from None
                raise
            request = ChatRequest(
                conversation_id="verify-counting", turn_id=new_id("verify"), attempt_id=new_id("vatt"),
                call_role=CallRole.VERIFICATION, binding_name=self.binding.name,
                model_id=self.binding.model.model_id, messages=messages, budget=self.binding.execution.budget(),
                model_identity=identity,
            )
            stream = self.start(request)
            dispatches += 1
            async for _ in stream:
                pass
            result = stream.result
            if result.status is not AttemptStatus.COMPLETED:
                detail = "" if result.error is None else f": {result.error.kind}: {result.error.message}"
                raise VerificationIncomplete(f"probe {n} {result.status}{detail}", dispatches)
            prompt_n, cache_n = result.diagnostics.server_prompt_tokens, result.diagnostics.server_cached_tokens
            if prompt_n is None or cache_n is None:
                raise VerificationIncomplete(f"probe {n}: the stream reported no timings (prompt_n, cache_n)",
                                             dispatches)
            probes.append(Probe(native, prompt_n, cache_n))
        return probes, dispatches

    # --- slot reset ---------------------------------------------------------------

    async def erase_slots(self) -> list[str]:
        """Erase every slot's cache. Does not clear a RAM prompt cache (--cache-ram)."""
        self._invalidate_counts()
        lines = []
        for slot in range(self._total_slots or 1):
            try:
                answer = await self._native_json("POST", f"/slots/{slot}", params={"action": "erase"})
            except LlamaServerError as exc:
                lines.append(f"slot {slot} not erased: {exc}")
                continue
            erased = _count(answer.get("n_erased"))
            lines.append(f"slot {slot} erased" + ("" if erased is None else f" ({erased} cached tokens)"))
        return lines

    # --- native HTTP ----------------------------------------------------------------

    async def _native_json(
        self, method: str, path: str, body: Any = None, *, params: Mapping[str, str] | None = None
    ) -> dict[str, Any]:
        url = self._native.base_url.rstrip("/") + path
        host = urlsplit(url).netloc
        headers = {"Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            async with self._client() as client:
                response = await client.request(method, url, json=body, params=params, headers=headers)
        except httpx.TimeoutException:
            raise LlamaServerError(f"{path}: no answer from {host} within the timeout") from None
        except httpx.TransportError:
            raise LlamaServerError(f"{path}: could not connect to {host}") from None
        try:
            parsed = response.json()
        except ValueError:
            parsed = None
        if not 200 <= response.status_code < 300:
            # llama-server explains refusals in error.message, e.g. which flag enables /slots actions.
            error = parsed.get("error") if isinstance(parsed, dict) else None
            message = error.get("message") if isinstance(error, dict) else None
            detail = f": {self._safe(message)}" if isinstance(message, str) and message else ""
            raise LlamaServerError(f"{path} returned HTTP {response.status_code}{detail}")
        if not isinstance(parsed, dict):
            raise LlamaServerError(f"{path} did not return a JSON object")
        return parsed
