"""Binding configuration, loaded from TOML.

A binding is one connection + model/capability profile + execution profile
(plan §2). Limits are configured values with a source note, or absent for
unknown; nothing here supplies a default context size, price, or hardware
assumption (D7). Unknown keys are rejected so a misspelled setting cannot be
silently ignored.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import tomllib
import zoneinfo
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from chat_harness.domain import Capability, ConfigError, ContextPolicy, ExecutionBudget, Support

PLACEHOLDER_MODEL_ID = "CHANGE-ME"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


_ENV_VAR = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_http_url(url: str, label: str) -> None:
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"{label} must start with http:// or https://")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise ValueError(f"{label} is not a valid HTTP URL") from None
    if not parsed.hostname:
        raise ValueError(f"{label} must include a host name")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError(f"{label} has an invalid port")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(f"{label} must not embed credentials in the URL")


def _validate_env_name(value: str | None) -> str | None:
    if value is not None and not _ENV_VAR.fullmatch(value):
        raise ValueError("api_key_env must be an environment variable name (e.g. OPENROUTER_API_KEY), not a key or empty string")
    return value


class Connection(_Frozen):
    base_url: str
    api_key_env: str | None = None
    connect_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    read_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    # UNVERIFIED: some OpenAI-shaped APIs reject max_tokens and require
    # max_completion_tokens; which one a binding needs is checked when it is qualified.
    output_limit_param: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"

    @field_validator("api_key_env")
    @classmethod
    def _env_name(cls, value: str | None) -> str | None:
        return _validate_env_name(value)

    @model_validator(mode="after")
    def _http_url(self) -> Connection:
        _validate_http_url(self.base_url, "base_url")
        return self


class ModelProfile(_Frozen):
    model_id: str | None = Field(default=None, min_length=1)
    # T13a (D15): read the model and its capacity from llama-server instead of naming them here.
    detect: bool = False
    context_limit_tokens: int | None = Field(default=None, gt=0, strict=True)
    context_limit_source: str | None = None
    max_output_tokens_limit: int | None = Field(default=None, gt=0, strict=True)
    max_output_tokens_limit_source: str | None = None
    usage_exactness: Literal["exact", "estimate"] = "estimate"
    temperature: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    top_p: float | None = Field(default=None, gt=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def _limits_have_sources(self) -> ModelProfile:
        if self.detect:
            if self.model_id is not None:
                raise ValueError("model.detect reads the model from llama-server; remove model_id")
            if self.context_limit_tokens is not None:
                raise ValueError("model.detect reads the capacity from llama-server (its slot context); "
                                 "remove context_limit_tokens")
        elif self.model_id is None:
            raise ValueError("model needs model_id, or detect = true for a llama-server binding")
        if self.context_limit_tokens is not None and not self.context_limit_source:
            raise ValueError("context_limit_tokens needs context_limit_source")
        if self.max_output_tokens_limit is not None and not self.max_output_tokens_limit_source:
            raise ValueError("max_output_tokens_limit needs max_output_tokens_limit_source")
        return self


class Capabilities(_Frozen):
    stream_usage: Support = Support.UNVERIFIED
    structured_output: Support = Support.UNVERIFIED
    thinking_control: Support = Support.UNVERIFIED
    native_tools: Support = Support.UNVERIFIED

    def get(self, capability: Capability) -> Support:
        return getattr(self, capability.value)


class ContinueQualification(_Frozen):
    """Operator's attestation of a passing Form A measurement on this exact launch."""
    form: Literal["A"]
    adapter: Literal["llama-server"]
    measurement: str = Field(min_length=1)
    model_path: str = Field(min_length=1)
    file_size: int = Field(gt=0)
    file_mtime: str = Field(min_length=1)
    build: str = Field(min_length=1)
    template_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    launch_args_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class LlamaServer(_Frozen):
    """llama-server native extension (T2n). Its presence enables it for the binding."""

    base_url: str  # native root, e.g. http://127.0.0.1:8080 (not the /v1 path)
    input_counting: Literal["exact", "estimate"] = "estimate"
    input_counting_source: str | None = None
    continuations: tuple[ContinueQualification, ...] = ()

    @model_validator(mode="after")
    def _checked(self) -> LlamaServer:
        _validate_http_url(self.base_url, "llama_server.base_url")
        if self.input_counting == "exact" and not self.input_counting_source:
            raise ValueError("input_counting = 'exact' needs input_counting_source (the qualification measurement)")
        return self


class MlxServer(_Frozen):
    """A local MLX model folder on mlx_lm.server (T47) or a packed Inkling folder on lamq serve (T49)."""

    runtime: Literal["mlx", "lamq"] = "mlx"
    model_folder: str  # an absolute path; `~` is expanded. Kept as written (normalised), not symlink-resolved.
    # Sent with every request as `chat_template_kwargs` (D53, decision 5); empty: nothing is sent.
    chat_template_args: dict[str, bool | int | float | str] = Field(default_factory=dict)

    @field_validator("model_folder")
    @classmethod
    def _absolute(cls, value: str) -> str:
        folder = os.path.expanduser(value)
        if not os.path.isabs(folder):
            raise ValueError(f"mlx.model_folder {value!r} is not an absolute path: name the model folder by its "
                             "full path (or one starting with ~/)")
        return os.path.normpath(folder)


class ExecutionProfile(_Frozen):
    max_document_attempts_per_job: int = Field(default=0, ge=0, strict=True)
    max_attempts_per_turn: int = Field(ge=1, strict=True)
    max_continuations_per_turn: int = Field(default=0, ge=0, strict=True)
    max_output_tokens: int = Field(ge=1, strict=True)
    attempt_deadline_s: float = Field(gt=0, allow_inf_nan=False)
    # Context admission (T6): policy totals, not measurements. The output
    # reserve is max_output_tokens.
    working_limit_tokens: int | None = Field(default=None, gt=0, strict=True)
    soft_limit_tokens: int | None = Field(default=None, gt=0, strict=True)
    safety_margin_tokens: int | None = Field(default=None, ge=0, strict=True)
    # Retrieved memory's share of the input (T9), a policy choice. Absent: no memory for this binding.
    memory_limit_tokens: int | None = Field(default=None, gt=0, strict=True)
    # Web evidence's share of the input (T7), a policy choice. Absent: this binding's turns are not searched.
    evidence_limit_tokens: int | None = Field(default=None, gt=0, strict=True)
    # What saved examples may add (T12a, D11's length cap), inside memory_limit_tokens; a policy choice.
    # Absent: this binding's turns send no exemplars.
    exemplar_limit_tokens: int | None = Field(default=None, gt=0, strict=True)

    @model_validator(mode="after")
    def _context_limits_fit(self) -> ExecutionProfile:
        working, soft, margin = self.working_limit_tokens, self.soft_limit_tokens, self.safety_margin_tokens
        exemplars, memory = self.exemplar_limit_tokens, self.memory_limit_tokens
        if exemplars is not None and (memory is None or exemplars > memory):
            raise ValueError(f"exemplar_limit_tokens {exemplars} must fit inside memory_limit_tokens "
                             f"({'not set' if memory is None else memory}): exemplars ride in the memory allowance")
        if working is None:
            shares = (soft, margin, self.memory_limit_tokens, self.evidence_limit_tokens)
            if any(value is not None for value in shares):
                raise ValueError(
                    "soft_limit_tokens, safety_margin_tokens, memory_limit_tokens, and evidence_limit_tokens "
                    "need working_limit_tokens"
                )
            return self
        if margin is None:
            raise ValueError("working_limit_tokens needs safety_margin_tokens")
        floor = self.max_output_tokens + margin
        for name, total in (("working_limit_tokens", working), ("soft_limit_tokens", soft)):
            if total is not None and total <= floor:
                raise ValueError(
                    f"{name} {total} leaves no input room after max_output_tokens + safety_margin_tokens ({floor})"
                )
        if soft is not None and soft > working:
            raise ValueError(f"soft_limit_tokens {soft} exceeds working_limit_tokens {working}")
        return self

    def budget(self) -> ExecutionBudget:
        return ExecutionBudget(
            max_attempts=self.max_attempts_per_turn,
            max_continuations=self.max_continuations_per_turn,
            max_output_tokens=self.max_output_tokens,
            attempt_deadline_s=self.attempt_deadline_s,
        )


class Binding(_Frozen):
    name: str
    connection: Connection
    model: ModelProfile
    capabilities: Capabilities = Capabilities()
    execution: ExecutionProfile
    llama_server: LlamaServer | None = None
    mlx: MlxServer | None = None  # T47a (D53): an MLX model folder on mlx_lm.server

    @property
    def runtime(self) -> str | None:
        if self.mlx is not None:
            return self.mlx.runtime
        return "llama-server" if self.llama_server is not None else None

    @property
    def detects(self) -> bool:
        return self.model.detect

    @model_validator(mode="after")
    def _output_cap_fits(self) -> Binding:
        if self.mlx is not None:
            self._check_mlx()
        if self.detects:
            if self.llama_server is None:
                raise ValueError("model.detect needs a [llama_server] section")
            if self.llama_server.input_counting == "exact":
                raise ValueError("model.detect labels counts exact only from a passing Verify counting record "
                                 "for the loaded model; remove input_counting = 'exact'")
        cap = self.execution.max_output_tokens
        limit = self.model.max_output_tokens_limit
        if limit is not None and cap > limit:
            raise ValueError(f"execution.max_output_tokens {cap} exceeds model.max_output_tokens_limit {limit}")
        context = self.model.context_limit_tokens
        if context is not None and cap >= context:
            raise ValueError(f"execution.max_output_tokens {cap} leaves no input room in context_limit_tokens {context}")
        # A working limit may be configured before the capacity is known (the
        # capacity is looked up once a model is chosen); context_policy() refuses
        # to admit turns until it is.
        working = self.execution.working_limit_tokens
        if working is not None and context is not None and working > context:
            raise ValueError(f"execution.working_limit_tokens {working} exceeds model.context_limit_tokens {context}")
        return self

    def _check_mlx(self) -> None:
        """An [mlx] binding (T47a, D53): a loopback server, named model and capacity, and reported usage."""
        url = urlsplit(self.connection.base_url)
        host = url.hostname or ""
        if self.runtime == "lamq" and (url.scheme != "http" or url.path.rstrip("/") != "/v1"
                                       or url.username is not None or url.query or url.fragment):
            raise ValueError("lamq requires a plain loopback HTTP /v1 endpoint")
        if not _loopback(host):
            raise ValueError(f"an [mlx] binding reaches mlx_lm.server on this Mac only: connection.base_url "
                             f"{self.connection.base_url} is not a loopback address; use 127.0.0.1, localhost, or "
                             "[::1]")
        if self.runtime == "lamq" and self.mlx.chat_template_args:
            raise ValueError("lamq uses its server chat template; remove mlx.chat_template_args")
        if self.llama_server is not None:
            raise ValueError("a binding has [mlx] or [llama_server], not both: remove one of the two sections")
        if self.detects:
            raise ValueError("an [mlx] binding names its model folder in mlx.model_folder; remove model.detect = true")
        if self.model.context_limit_tokens is None:
            raise ValueError("an [mlx] binding needs model.context_limit_tokens and context_limit_source: "
                             "mlx_lm.server reports no capacity, so it is configured")
        if self.capabilities.stream_usage is not Support.SUPPORTED:
            raise ValueError("an [mlx] binding needs capabilities.stream_usage = \"supported\": its answers are "
                             "checked against the usage mlx_lm.server reports")

    def check_limits(self) -> None:
        """Refuse a binding whose turns could not be admitted, as far as its configuration can tell. A detecting
        binding's capacity is read from the server when it is prepared."""
        if self.detects:
            if self.execution.working_limit_tokens is None or self.execution.safety_margin_tokens is None:
                raise ConfigError(f"binding {self.name!r} has no context limits: set "
                                  "execution.working_limit_tokens and execution.safety_margin_tokens")
            return
        self.context_policy()

    def fitted(self, *, model_name: str, capacity: int, read_at: str) -> Binding:
        """A detecting binding as it applies to the loaded model (T13a): the model's name, its capacity, and the
        profile's working and soft limits cut to that capacity, never raised. The output reserve, margin, and
        shares are not changed. Refused when the reserve and margin leave no input room."""
        self.check_limits()
        execution = self.execution
        working = min(execution.working_limit_tokens, capacity)
        soft = None if execution.soft_limit_tokens is None else min(execution.soft_limit_tokens, working)
        floor = execution.max_output_tokens + execution.safety_margin_tokens
        if working <= floor:
            cut = "" if working == execution.working_limit_tokens else f", cut to the slot context {capacity},"
            raise ConfigError(
                f"binding {self.name!r}: working_limit_tokens {working}{cut} leaves no input room after "
                f"max_output_tokens + safety_margin_tokens ({floor})"
            )
        model = self.model.model_copy(update={
            "model_id": model_name, "context_limit_tokens": capacity,
            "context_limit_source": f"llama-server /props slot context (n_ctx), read {read_at}",
        })
        fitted = execution.model_copy(update={"working_limit_tokens": working, "soft_limit_tokens": soft})
        return self.model_copy(update={"model": model, "execution": fitted})

    def context_policy(self) -> ContextPolicy:
        """The admission limits for a new turn. Unknown capacity is not infinity."""
        execution = self.execution
        if execution.working_limit_tokens is None or execution.safety_margin_tokens is None:
            raise ConfigError(
                f"binding {self.name!r} has no context limits: set model.context_limit_tokens (with "
                "context_limit_source), execution.working_limit_tokens, and execution.safety_margin_tokens"
            )
        if self.model.context_limit_tokens is None:
            if self.detects:
                raise ConfigError(f"binding {self.name!r} reads its capacity from llama-server, and has not read "
                                  "it yet")
            raise ConfigError(
                f"binding {self.name!r} has no known capacity: set model.context_limit_tokens and "
                "context_limit_source (for a hosted model, from the provider's model page)"
            )
        return ContextPolicy(
            working_limit_tokens=execution.working_limit_tokens,
            soft_limit_tokens=execution.soft_limit_tokens,
            safety_margin_tokens=execution.safety_margin_tokens,
            reserve_tokens=execution.max_output_tokens,
            memory_limit_tokens=execution.memory_limit_tokens,
            evidence_limit_tokens=execution.evidence_limit_tokens,
            exemplar_limit_tokens=execution.exemplar_limit_tokens,
        )


class WebSettings(_Frozen):
    """Web search (T7). Every bound is a policy value, not a measurement."""

    provider: Literal["tavily"] = "tavily"
    base_url: str = "https://api.tavily.com"
    api_key_env: str = "TAVILY_API_KEY"
    timezone: str = "America/Puerto_Rico"  # IANA name for the per-turn temporal envelope
    max_results: int = Field(ge=1, strict=True)  # search results requested per query
    max_pages: int = Field(ge=0, strict=True)  # pages fetched per turn, supplied URLs first
    concurrent_fetches: int = Field(ge=1, strict=True)
    search_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    fetch_timeout_s: float = Field(gt=0, allow_inf_nan=False)  # whole-page deadline, redirects included
    max_page_bytes: int = Field(ge=1024, strict=True)
    max_redirects: int = Field(ge=0, strict=True)
    max_query_chars: int = Field(ge=16, strict=True)
    passage_words: int = Field(ge=20, strict=True)  # passage size cap in words; prompt tokens are counted separately
    max_passages: int = Field(ge=1, strict=True)  # candidates offered to packing
    search_cache_ttl_s: float = Field(ge=0, allow_inf_nan=False)
    page_cache_ttl_s: float = Field(ge=0, allow_inf_nan=False)
    # Retained payload bytes, not total process memory. Zero disables retention.
    # Defaults are policy choices (T14), not measured hardware requirements.
    search_cache_max_entries: int = Field(default=128, ge=0, strict=True)
    search_cache_max_bytes: int = Field(default=4 * 1024 * 1024, ge=0, strict=True)
    page_cache_max_entries: int = Field(default=128, ge=0, strict=True)
    page_cache_max_bytes: int = Field(default=32 * 1024 * 1024, ge=0, strict=True)
    # D9 trigger 2 (T19 Stage B, DECISIONS D29): when a key term of the message is in none of the passages that
    # fit, the controller changes the attachment. "no_passages": the D9 no-passage block names the missing terms.
    # "boundary": the passages stay and the instruction opens by naming them. "off": the passages go as fitted.
    coverage_trigger: Literal["off", "no_passages", "boundary"] = "no_passages"
    # Independent sources (T22, DECISIONS D31). "off": nothing changes but the record of which sites a turn's
    # passages came from. "check": after the answer, a cited sentence with a number that passages of one site
    # alone carry is flagged "single_source" (D8 rules 6); the request is unchanged. "instruct": the check, and
    # the web block's instruction also asks the model to name one-source statements and disagreements.
    # "search": all of that, and when every usable passage of a searched turn comes from one site, the same
    # query goes to the provider once more with that site excluded (Angel, 2026-11-10); what it finds joins the
    # turn within the same max_pages. At most one extra search per turn.
    corroboration: Literal["off", "check", "instruct", "search"] = "off"
    # Evidence quality (T23, plan 2026-11-08 step 3). Each is off until a row on the local models shows it is
    # not worse; each is its own variable.
    # "stripped": the search query drops a leading greeting or aside and a leading request phrase ("can you
    # tell me") when what is left still names something. "message": the query is the message, as before.
    query_form: Literal["message", "stripped"] = "message"
    # "anchors": passages holding the message's names, numbers and quoted phrases come first, and passages
    # stop being added once every such term a candidate holds is in a chosen passage (max_passages becomes
    # a ceiling). "bm25": the selection as before.
    selection: Literal["bm25", "anchors"] = "bm25"
    # A passage with fewer distinct content words under its heading is not a candidate, unless it is its
    # source's only passage. 0: off. The plan's starting value is 8 (a policy value, not a measurement).
    min_passage_words: int = Field(default=0, ge=0)
    # Names in the answer (T24, D8 rules 7): after the answer, a name or quoted phrase in a cited sentence
    # that is in nothing the turn sent is flagged "unsupported_entity". The request is unchanged. Off until
    # Angel has seen its false-flag rate from `evaluation recheck --entities check`.
    entity_check: bool = False
    # A pronoun's subject (T30, plan step 3.1): when Auto would skip a message because its only subject is a
    # pronoun ("When was it released?"), and the previous turn was searched and its message named something,
    # the query carries that name in the pronoun's place. The message the model is sent is unchanged. Off:
    # such a message is not searched, as before.
    pronoun_subject: bool = False
    # Release the local model while a turn searches and reads (T28, plan step 8.1): another conversation's
    # answer may run during that time, and this turn takes the model again before its context is fitted.
    # False: a turn holds the model from its start, as before.
    release_model: bool = False
    # A local library (T21, DECISIONS D30): folders whose files are sources for a local binding, through the
    # index `python -m chat_harness library index` builds. Empty: no library, and every request is what it was.
    local_roots: tuple[Path, ...] = ()
    local_max_file_bytes: int = Field(default=256 * 1024 * 1024, ge=1024)  # a policy bound, not a measurement
    # How a code block in a library file or an attached file is read (T35, DECISIONS D37). "flat": joined
    # onto one line with the text around it, as before. "kept": a fenced block in Markdown and a <pre> in a
    # local HTML file keep their lines and indentation. Web pages are read as before either way. The library
    # index records the form it was built in; `library index` rebuilds it after a change. Not run on
    # llama-server yet.
    file_code: Literal["flat", "kept"] = "flat"
    # When the library is read (T33, DECISIONS D35). "factual": for the messages Auto's rules would search
    # (D10), as before. "procedural": also for a how-to request ("how do I", "fix", "cómo puedo"), which those
    # rules do not search; nothing leaves the machine for it. Off ("factual") until it has run on llama-server.
    library_cue: Literal["factual", "procedural"] = "factual"
    # A page that was not read (T36, DECISIONS D38). "snippet": it keeps its place and goes as its search
    # snippet, as before. "next_result": its place goes to the next result not yet requested, in one more
    # round of fetches at most; `max_pages` then bounds the pages read, and the requests are bounded by the
    # supplied URLs and the results returned. Off ("snippet") until it has run on the live provider.
    unread_page: Literal["snippet", "next_result"] = "snippet"
    # A page copy in a turn about now (T37, DECISIONS D39). "cached": a copy within `page_cache_ttl_s` is
    # used without asking the site, as before. "recheck": in a turn whose message has a recency word (the
    # ones whose search is already repeated), each copy is rechecked first, as an expired copy is. A recheck
    # that fails keeps the old copy, marked stale. Off ("cached") until it has run on the live web.
    fresh_pages: Literal["cached", "recheck"] = "cached"
    # The search provider's dates (T37, DECISIONS D39). "off": the search request is what it was.
    # "snippets": the request also sets `include_published_date`, and a result whose page was not read
    # carries the provider's date, said to be the provider's. A page that was read keeps only the dates it
    # states itself. Off until the parameter has been sent to the live provider.
    result_dates: Literal["off", "snippets"] = "off"
    # False: offline. No search and no page fetch leave the machine; the library is still read.
    enabled: bool = True

    @field_validator("api_key_env")
    @classmethod
    def _env_name(cls, value: str) -> str:
        return _validate_env_name(value) or value

    @model_validator(mode="after")
    def _checked(self) -> WebSettings:
        _validate_http_url(self.base_url, "web.base_url")
        try:
            zoneinfo.ZoneInfo(self.timezone)
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"web.timezone {self.timezone!r} is not a known IANA time zone") from None
        names = [Path(root).expanduser().name for root in self.local_roots]
        if "" in names or len(set(names)) != len(names):
            raise ValueError("web.local_roots must be folders with different names: a file is named "
                             "library:<folder name>/<path>")
        return self


class ExtractionSettings(_Frozen):
    """Candidate extraction (T10b), under the maintenance bounds. A policy value, not a measurement."""

    max_candidates_per_message: int = Field(ge=1, strict=True)  # blocks after this are dropped and counted


class MaintenanceSettings(_Frozen):
    """Background maintenance (T10a). Every bound is a policy value, not a measurement. Extraction (T10b)
    uses the same bounds, per message."""

    binding: str  # one of the configured bindings serves the maintenance role
    max_input_tokens: int = Field(ge=1, strict=True)  # per call, counted by the binding's own counter
    max_output_tokens: int = Field(ge=1, strict=True)
    attempt_deadline_s: float = Field(gt=0, allow_inf_nan=False)
    max_attempts_per_note: int = Field(ge=1, strict=True)  # every dispatch counts, retries included
    max_notes_per_job: int = Field(ge=1, strict=True)
    poll_s: float = Field(gt=0, allow_inf_nan=False)  # how often the worker looks for changes made by other processes
    extraction: ExtractionSettings | None = None  # absent: no message is queued for extraction


class _LaunchSettings(_Frozen):
    """Local discovery roots, executable and explicit process deadlines for one managed binding."""

    binding: str
    folders: list[str] = Field(min_length=1)  # scanned recursively; `~` is expanded
    executable: str = Field(min_length=1)  # a path, or a name looked up on PATH
    args: list[str]  # flags in addition to the selected file or folder
    startup_deadline_s: float = Field(gt=0, allow_inf_nan=False)  # from start until the runtime reports the selected model
    stop_deadline_s: float = Field(gt=0, allow_inf_nan=False)  # from the polite signal (SIGTERM) until the forced stop (SIGKILL)

    @property
    def host(self) -> str:
        return _flag(self.args, "--host")

    @property
    def port(self) -> int:
        return int(_flag(self.args, "--port"))


class LocalModelsSettings(_LaunchSettings):
    # T56: opt-in executable for NariQ/Trellis GGUFs; all other launch settings are shared.
    nari_executable: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _checked(self) -> LocalModelsSettings:
        flags = _flags(self.args)
        chosen = sorted(set(flags) & _MODEL_FLAGS)
        if chosen:
            raise ValueError(f"local_models.args must not choose the model ({', '.join(chosen)}): the app passes "
                             "-m with the file you load, and names it by its file")
        for flag in ("--host", "--port"):
            if flags.count(flag) > 1:
                raise ValueError(f"local_models.args must set {flag} at most once")
            if _flag(self.args, flag) is None:
                raise ValueError(f"local_models.args needs {flag} <value>, so the binding's URLs can be checked "
                                 "against it")
        host = _flag(self.args, "--host")
        if not _loopback(host):
            raise ValueError(f"local_models.args --host {host!r}: the app starts llama-server on one loopback host "
                             "only (127.0.0.1, localhost, or ::1)")
        port_raw = _flag(self.args, "--port")
        if not (port_raw.isascii() and port_raw.isdigit() and 1 <= int(port_raw) <= 65535):
            raise ValueError(f"local_models.args --port {port_raw!r} is not a port number")
        return self


class _FolderLaunchSettings(_LaunchSettings):
    def check_flags(self, section: str, allowed: set[str]) -> None:
        # argparse accepts abbreviations. Only the full, permitted value-taking flags are valid.
        seen = set()
        tokens = iter(self.args)
        for token in tokens:
            flag, equals, value = token.partition("=")
            if flag not in allowed or flag in seen:
                raise ValueError(f"{section}.args: unsupported or repeated flag {flag!r}; the app selects the model")
            seen.add(flag)
            if not equals:
                value = next(tokens, "")
            if not value or value.startswith("--"):
                raise ValueError(f"{section}.args: {flag} needs a value")
        if not {"--host", "--port"} <= seen or not _loopback(self.host):
            raise ValueError(f"{section}.args requires an explicit loopback --host and --port")
        if not _flag(self.args, "--port").isdigit() or not 1 <= self.port <= 65535:
            raise ValueError(f"{section}.args --port must be a valid port number")


class MlxModelsSettings(_FolderLaunchSettings):
    """An offline mlx_lm.server started for the folder selected in the Models panel."""

    @model_validator(mode="after")
    def _checked(self) -> MlxModelsSettings:
        allowed = {"--host", "--port", "--log-level", "--temp", "--top-p", "--top-k", "--min-p", "--max-tokens",
                   "--decode-concurrency", "--prompt-concurrency", "--prefill-step-size", "--prompt-cache-size",
                   "--prompt-cache-bytes", "--kv-bits", "--kv-group-size", "--quantized-kv-start"}
        self.check_flags("mlx_models", allowed)
        return self


class LamqModelsSettings(_FolderLaunchSettings):
    @model_validator(mode="after")
    def _checked(self) -> LamqModelsSettings:
        self.check_flags("lamq_models", {"--host", "--port", "--reasoning-effort", "--prefill-chunk"})
        return self


# llama-server's flags that pick or name a model (b11669's --help), and its multi-model router (out of scope).
_MODEL_FLAGS = {"-m", "--model", "-mu", "--model-url", "-hf", "-hfr", "--hf-repo", "-hff", "--hf-file", "-dr",
                "--docker-repo", "-a", "--alias", "--models-dir", "--models-preset"}


def _flags(args: list[str]) -> list[str]:
    return [a.split("=", 1)[0] for a in args if a.startswith("-")]


def _flag(args: list[str], name: str) -> str | None:
    """The value of `name value` or `name=value` in a launch argument list."""
    for i, arg in enumerate(args):
        if arg == name and i + 1 < len(args):
            return args[i + 1]
        if arg.startswith(name + "="):
            return arg.split("=", 1)[1]
    return None


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def check_local_models(settings: LocalModelsSettings, bindings: dict[str, Binding]) -> Binding:
    """The binding the loaded models are for: it detects its model, and its URLs reach the launch host and port."""
    binding = bindings.get(settings.binding)
    if binding is None:
        raise ValueError(f"local_models.binding {settings.binding!r} is not a configured binding")
    if not binding.detects:
        raise ValueError(f"local_models.binding {binding.name!r} must set model.detect = true: a loaded model is read "
                         "from llama-server, not named in config")
    for name, url in (("llama_server.base_url", binding.llama_server.base_url),
                      ("connection.base_url", binding.connection.base_url)):
        parts = urlsplit(url)
        if (parts.hostname, parts.port) != (settings.host.strip("[]"), settings.port):
            raise ValueError(f"{binding.name}'s {name} {url} does not match local_models.args --host "
                             f"{settings.host} --port {settings.port}")
    return binding


class ComputedSettings(_Frozen):
    """Answers the controller computes itself, with no model call (T25, plan 2026-11-08 step 7). A message is
    computed only when the whole of it is one of the listed kinds' forms; anything else goes to the model.
    Empty (the default, and what an absent section means): every message goes to the model, as before."""

    kinds: tuple[Literal["arithmetic", "dates", "recall"], ...] = ()


class ContextSettings(_Frozen):
    """How a request is fitted: history (T29, plan 2026-11-08 step 8.2) and evidence (T39). Each is off until a
    measurement on the local models shows what it does."""

    # "fit": the most recent exchanges that fit, as before; once history is being left out, the first
    # exchange sent changes on every turn, and so does everything llama-server's prompt cache could reuse.
    # "stepped": history then starts at a multiple of `history_step` exchanges, so the text before the new
    # message stays the same for up to that many turns. It sends up to `history_step - 1` fewer exchanges.
    history_window: Literal["fit", "stepped"] = "fit"
    history_step: int = Field(default=4, ge=2)  # a policy value, not a measurement
    # True: when exchanges are left out, the request lists the opening words of the user's left-out messages,
    # after the new message. The controller writes it from the stored messages; no model is called.
    history_digest: bool = False
    # A passage that does not fit the evidence allowance (T39, DECISIONS D41). "stop": it ends the selection,
    # as before; nothing ranked after it is tried. "pass_over": it is passed over and the next candidate is
    # tried, so a passage can be sent while a higher-ranked one is not. At most one count per candidate.
    evidence_fit: Literal["stop", "pass_over"] = "stop"


class PreviewSettings(_Frozen):
    """The preview of a model-written HTML block (T51a, DECISIONS D57), offered only on a Step 0 record."""

    step0_record: str  # Absolute path to a completed Chrome preview check; ~ is expanded.

    @field_validator("step0_record")
    @classmethod
    def _held(cls, value: str) -> str:
        path = os.path.expanduser(value)
        if not os.path.isabs(path):
            raise ValueError(f"preview.step0_record {value!r} is not an absolute path: name the Step 0 record by "
                             "its full path (or one starting with ~/)")
        path = os.path.normpath(path)
        try:
            record = json.loads(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ValueError(f"preview.step0_record {path} does not exist") from None
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"preview.step0_record {path} is not a readable JSON record: {exc}") from None
        lines = record.get("lines") if isinstance(record, dict) else None
        if not isinstance(lines, list):
            raise ValueError(f"preview.step0_record {path} has no list of lines")
        browser = record.get("browser")
        product = browser.get("product") if isinstance(browser, dict) else None
        writer = record.get("written_by")
        if (not isinstance(writer, str) or not writer.startswith("tools/preview_step0/driver.mjs,")
                or not isinstance(product, str) or not re.fullmatch(r"Chrome/[0-9]+(?:\.[0-9]+)*", product)):
            raise ValueError(f"preview.step0_record {path} is not a Chrome T51a Step 0 record")
        if record.get("errors") != []:
            raise ValueError(f"preview.step0_record {path} lacks a clean case-error report")
        names = json.loads(files("chat_harness").joinpath("preview_checks.json").read_text(encoding="utf-8"))
        required = set(names.values())
        seen: set[str] = set()
        for line in lines:
            name = line.get("line") if isinstance(line, dict) else None
            if not isinstance(name, str) or name not in required or name in seen:
                raise ValueError(f"preview.step0_record {path} holds an unknown or duplicate check")
            seen.add(name)
            verdict = line.get("verdict")
            if verdict != "held" and not (name == names["dns_prefetch"] and verdict == "not seen"):
                raise ValueError(f"preview.step0_record {path} has no passing result for {name}")
        if seen != required:
            raise ValueError(f"preview.step0_record {path} is missing required preview checks")
        return path


class HarnessConfig(_Frozen):
    default_binding: str | None = None
    bindings: dict[str, Binding] = Field(min_length=1)
    web: WebSettings | None = None  # absent: no conversation is searched
    maintenance: MaintenanceSettings | None = None  # absent: events are recorded, nothing runs
    local_models: LocalModelsSettings | None = None  # absent: `serve` loads no model (T13b)
    mlx_models: MlxModelsSettings | None = None
    lamq_models: LamqModelsSettings | None = None
    computed: ComputedSettings | None = None  # absent: the controller computes no answer (T25)
    context: ContextSettings | None = None  # absent: history is fitted as before (T29)
    preview: PreviewSettings | None = None  # absent: no block is previewed (T51a)

    @model_validator(mode="before")
    @classmethod
    def _name_bindings(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("bindings"), dict):
            named = {}
            for name, body in data["bindings"].items():
                named[name] = {**body, "name": name} if isinstance(body, dict) else body
            data = {**data, "bindings": named}
        return data

    @model_validator(mode="after")
    def _default_exists(self) -> HarnessConfig:
        if self.default_binding is not None and self.default_binding not in self.bindings:
            raise ValueError(f"default_binding {self.default_binding!r} is not a configured binding")
        if self.maintenance is not None:
            check_maintenance(self.maintenance, self.bindings)
        if self.local_models is not None:
            check_local_models(self.local_models, self.bindings)
        ports = {self.local_models.port} if self.local_models else set()
        for runtime, launch in (("mlx", self.mlx_models), ("lamq", self.lamq_models)):
            if launch is None:
                continue
            binding = self.bindings.get(launch.binding)
            if binding is None or binding.runtime != runtime:
                raise ValueError(f"{runtime}_models.binding must name a configured {runtime.upper()} binding")
            url = urlsplit(binding.connection.base_url)
            if (url.scheme, url.hostname, url.port, url.path.rstrip("/")) != (
                    "http", launch.host.strip("[]"), launch.port, "/v1"):
                raise ValueError(f"{runtime}_models host and port must match the binding's HTTP /v1 endpoint")
            if launch.port in ports:
                raise ValueError(f"{runtime}_models and the other local launcher need separate loopback ports")
            ports.add(launch.port)
        return self

    def binding(self, name: str | None = None) -> Binding:
        return choose_binding(self.bindings, self.default_binding, name)


def choose_binding(bindings: dict[str, Binding], default: str | None, name: str | None) -> Binding:
    """The named binding, else the default, else the only one configured."""
    chosen = name or default
    if chosen is None:
        if len(bindings) == 1:
            return next(iter(bindings.values()))
        raise ConfigError("no binding given and no default_binding configured")
    if chosen not in bindings:
        raise ConfigError(f"unknown binding {chosen!r}; configured: {', '.join(sorted(bindings))}")
    return bindings[chosen]


def check_maintenance(settings: MaintenanceSettings, bindings: dict[str, Binding]) -> Binding:
    """The maintenance binding, refused when its calls could not fit what is known of it."""
    binding = bindings.get(settings.binding)
    if binding is None:
        raise ValueError(f"maintenance.binding {settings.binding!r} is not a configured binding")
    if not binding.detects:  # a detecting binding's capacity is checked when it is read (T13a)
        check_maintenance_capacity(settings, binding)
    limit = binding.model.max_output_tokens_limit
    if limit is not None and settings.max_output_tokens > limit:
        raise ValueError(f"maintenance.max_output_tokens {settings.max_output_tokens} exceeds "
                         f"{binding.name}'s max_output_tokens_limit {limit}")
    return binding


def check_maintenance_capacity(settings: MaintenanceSettings, binding: Binding) -> None:
    """Maintenance calls must fit the binding's capacity: at load for a pinned binding, when the capacity is
    read for a detecting one."""
    model = binding.model
    if model.context_limit_tokens is None:
        raise ValueError(f"maintenance.binding {binding.name!r} has no known capacity (model.context_limit_tokens); "
                         "unknown capacity is not infinity")
    total = settings.max_input_tokens + settings.max_output_tokens
    if total > model.context_limit_tokens:
        raise ValueError(f"maintenance max_input_tokens + max_output_tokens ({total}) exceed "
                         f"{binding.name}'s context_limit_tokens {model.context_limit_tokens}")


def parse_config(data: dict[str, Any]) -> HarnessConfig:
    try:
        return HarnessConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"invalid configuration:\n{exc}") from None


def load_config(path: str | Path) -> HarnessConfig:
    path = Path(path)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {path}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"config file {path} is not valid TOML: {exc}") from None
    return parse_config(data)
