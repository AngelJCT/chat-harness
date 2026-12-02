"""A local packed Inkling model on lamq's OpenAI-shaped loopback endpoint (T49)."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import httpx

from chat_harness.attempt import DiagnosticsBuilder
from chat_harness.config import Binding
from chat_harness.counting import utf8_bytes_estimate
from chat_harness.domain import (
    CapabilityReport, ChatRequest, ConfigError, Exactness, HarnessError, Message, ModelIdentity, TokenCount, Usage,
)
from chat_harness.providers.folder_verification import dispatch_probe, reported_probe
from chat_harness.providers.llama_server import VERIFY_PROBES, Probe, VerificationIncomplete
from chat_harness.providers.openai_chat import OpenAIChatAdapter

METHOD = "lamq_tokenize"


class LamqServerError(HarnessError):
    pass


class _UnsupportedUtility(LamqServerError):
    pass


def reported_folder(body: object, capacity: int) -> str | None:
    """The controlled --model-id is the absolute folder. lamq reports the enforced context alongside it."""
    entries = body.get("data") if isinstance(body, dict) else None
    if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
        return None
    model = entries[0]
    folder = model.get("id")
    if (model.get("owned_by") == "lamq" and type(model.get("context_length")) is int
            and model["context_length"] == capacity and isinstance(folder, str) and Path(folder).is_absolute()):
        return folder
    return None


class LamqAdapter(OpenAIChatAdapter):
    def __init__(self, binding: Binding, *, transport: httpx.AsyncBaseTransport | None = None,
                 environ: Mapping[str, str] | None = None) -> None:
        super().__init__(binding, transport=transport, environ=environ)
        if binding.mlx is None:
            raise ConfigError(f"binding {binding.name!r} has no [mlx] section for lamq")
        self.folder = str(Path(binding.mlx.model_folder).resolve())
        self.root = binding.connection.base_url.rstrip("/").removesuffix("/v1")
        self.identity: ModelIdentity | None = None
        self.same_child: Callable[[], bool] = lambda: False
        self.on_contradiction: Callable[[str, ChatRequest], None] | None = None
        self._record_id: str | None = None
        self._basis = "native counting, not verified"
        self._utility_problem: str | None = None

    @property
    def counting_basis(self) -> str:
        if self._record_id and not self.same_child():
            return "native counting, the verified server stopped"
        return self._utility_problem or self._basis

    @property
    def notes(self) -> list[str]:
        return [f"lamq serves {self.folder} with a {self.binding.model.context_limit_tokens}-token context",
                f"input counting: {self.counting_basis}"]

    def _exactness(self) -> Exactness:
        return Exactness.EXACT if self._record_id is not None and self.same_child() else Exactness.ESTIMATE

    def capabilities(self) -> CapabilityReport:
        return replace(super().capabilities(), input_counting=self._exactness())

    def set_counting_result(self, record_id: str | None, basis: str) -> None:
        self._record_id, self._basis = record_id, basis
        self._utility_problem = None

    def _json_headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    async def prepare(self) -> list[str]:
        folder, root = self.folder, self.root
        capacity = self.binding.model.context_limit_tokens
        try:
            async with self._client() as client:
                health = await client.get(root + "/health", headers=self._json_headers())
                health.raise_for_status()
                listing = await client.get(root + "/v1/models", headers=self._json_headers())
                listing.raise_for_status()
                reported = reported_folder(listing.json(), capacity)
        except httpx.HTTPStatusError as exc:
            self.identity = None
            raise LamqServerError(f"lamq {exc.request.url.path} returned HTTP {exc.response.status_code}") from None
        except (httpx.HTTPError, ValueError) as exc:
            self.identity = None
            raise LamqServerError(f"cannot confirm lamq at {root} ({type(exc).__name__}); "
                                  "load the model in Runtime → Models") from None
        if reported != folder:
            self.identity = None
            self.set_counting_result(None, "native counting, the served model changed")
            raise LamqServerError(f"lamq did not confirm {folder} with the configured {capacity}-token context")
        self.identity = ModelIdentity(folder, folder, capacity, datetime.now(timezone.utc).isoformat(timespec="seconds"))
        return self.notes

    async def _native_count(self, messages: Sequence[Message]) -> int:
        path = "/apply-template"
        try:
            async with self._client() as client:
                rendered = await client.post(self.root + path, headers=self._json_headers(),
                                             json={"messages": self._messages(messages), "add_generation_prompt": True})
                rendered.raise_for_status()
                body = rendered.json()
                prompt = body.get("prompt") if isinstance(body, dict) else None
                if not isinstance(prompt, str) or not prompt:
                    raise LamqServerError(f"{path} returned no rendered prompt")
                path = "/tokenize"
                tokenized = await client.post(self.root + path, headers=self._json_headers(),
                                              json={"content": prompt, "add_special": False})
                tokenized.raise_for_status()
                body = tokenized.json()
                tokens = body.get("tokens") if isinstance(body, dict) else None
                if not isinstance(tokens, list) or not tokens or any(type(t) is not int or t < 0 for t in tokens):
                    raise LamqServerError(f"{path} returned invalid token IDs")
                return len(tokens)
        except httpx.HTTPStatusError as exc:
            error = _UnsupportedUtility if exc.response.status_code in (404, 405, 501) else LamqServerError
            raise error(f"lamq {path} returned HTTP {exc.response.status_code}") from None
        except (httpx.HTTPError, ValueError) as exc:
            raise LamqServerError(f"lamq {path} failed ({type(exc).__name__})") from None

    async def count_input(self, messages: Sequence[Message]) -> TokenCount:
        try:
            count = await self._native_count(messages)
        except _UnsupportedUtility as exc:
            self.set_counting_result(None, "native counting, not verified")
            self._utility_problem = f"UTF-8 byte estimate ({exc})"
            return utf8_bytes_estimate(messages)
        except LamqServerError as exc:
            self._utility_problem = f"native counting unavailable ({exc})"
            return TokenCount.unavailable(f"{METHOD}: {exc}")
        self._utility_problem = None
        return TokenCount(count, METHOD, self._exactness())

    async def verify_counting(self) -> tuple[list[Probe], int]:
        identity = self.identity
        if identity is None:
            raise VerificationIncomplete("lamq has not confirmed the model folder", 0)
        self.set_counting_result(None, "native counting, not verified")
        probes = []
        for n, messages in enumerate(VERIFY_PROBES, 1):
            native = await self.count_input(messages)
            if native.method != METHOD or native.value is None:
                raise VerificationIncomplete(f"probe {n} could not use the native count ({self.counting_basis})", n - 1)
            result = await dispatch_probe(self, identity, messages, n)
            diag = result.diagnostics
            if diag.reported_model != self.folder or diag.extra.get("lamq_identity_conflict"):
                raise VerificationIncomplete(f"probe {n} did not consistently identify the expected lamq model", n)
            probes.append(reported_probe(native.value, result.usage, n))
        return probes, len(probes)

    def _on_chunk(self, request: ChatRequest, chunk: Mapping[str, Any], diag: DiagnosticsBuilder) -> None:
        model = chunk.get("model")
        if model is not None and model != self.folder and not diag.extra.get("lamq_identity_conflict"):
            diag.extra["lamq_identity_conflict"] = True
            warning = "lamq stream identified a different model folder"
            diag.warnings.append(warning)
            if request.admitted_input:
                self._count_contradicted(request, request.admitted_input, warning)

    def _count_contradicted(self, request: ChatRequest, admitted: TokenCount, warning: str) -> None:
        if admitted.exactness is Exactness.EXACT and self._record_id is not None:
            record_id = self._record_id
            self.set_counting_result(None, "native count contradicted, verify again")
            if self.on_contradiction:
                self.on_contradiction(record_id, request)

    def _usage(self, raw: Mapping[str, Any], request: ChatRequest, diag: DiagnosticsBuilder) -> Usage:
        usage = super()._usage(raw, request, diag)
        if usage.cached_input_tokens is not None:
            diag.server_cached_tokens = usage.cached_input_tokens.value
        return usage

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        body = super()._body(request)
        body["model"] = self.folder
        return body
