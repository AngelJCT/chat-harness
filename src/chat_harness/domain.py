"""Provider-neutral contracts: requests, attempt events, token counts, usage.

Adapters translate these to and from a wire protocol. Nothing here knows a
provider's JSON shape, and provider request objects never become stored
conversation records (plan §4).
"""

from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass, field
from typing import Any, ClassVar, Mapping


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


# --- Token accounting -------------------------------------------------------


class Exactness(enum.StrEnum):
    EXACT = "exact"
    ESTIMATE = "estimate"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class TokenCount:
    """A token count that always states how it was obtained."""

    value: int | None
    method: str
    exactness: Exactness

    def __post_init__(self) -> None:
        if self.exactness is Exactness.UNAVAILABLE:
            if self.value is not None:
                raise ValueError("an unavailable count carries no value")
        elif not isinstance(self.value, int) or isinstance(self.value, bool) or self.value < 0:
            raise ValueError("an exact or estimated count needs a non-negative integer")

    @classmethod
    def unavailable(cls, method: str) -> TokenCount:
        return cls(None, method, Exactness.UNAVAILABLE)

    def label(self) -> str:
        if self.exactness is Exactness.UNAVAILABLE:
            return f"unavailable ({self.method})"
        return f"{self.value} ({self.method}, {self.exactness})"


@dataclass(frozen=True)
class Usage:
    """Provider-reported usage. A field is None when the provider did not report it.

    Missing usage is unknown, never zero.
    """

    input_tokens: TokenCount | None = None
    output_tokens: TokenCount | None = None
    cached_input_tokens: TokenCount | None = None
    reasoning_tokens: TokenCount | None = None


# --- Capabilities -----------------------------------------------------------


class Support(enum.StrEnum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    UNVERIFIED = "unverified"


class Capability(enum.StrEnum):
    STREAM_USAGE = "stream_usage"
    STRUCTURED_OUTPUT = "structured_output"
    THINKING_CONTROL = "thinking_control"
    NATIVE_TOOLS = "native_tools"


@dataclass(frozen=True)
class CapabilityReport:
    binding_name: str
    model_id: str
    endpoint: str
    capabilities: Mapping[Capability, Support]
    input_counting: Exactness
    context_limit_tokens: int | None
    max_output_tokens_limit: int | None


# --- Requests ---------------------------------------------------------------


class Role(enum.StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class CallRole(enum.StrEnum):
    """Which harness role a call serves. The planner is not a separate call (T7)."""

    ANSWER = "answer"
    MAINTENANCE = "maintenance"  # T10a: derived note text, one note per call
    VERIFICATION = "verification"  # T13a: a fixed synthetic probe of llama-server's counting


class ResponseShape(enum.StrEnum):
    TEXT = "text"


class Thinking(enum.StrEnum):
    ON = "on"
    OFF = "off"


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True)
class ExecutionBudget:
    """Resolved at turn admission and frozen for the turn."""

    max_attempts: int
    max_output_tokens: int
    attempt_deadline_s: float
    max_continuations: int = 0


@dataclass(frozen=True)
class ContextPolicy:
    """Context admission limits, resolved at turn admission and frozen for the turn.

    Admission rule: counted input + reserve + margin <= working limit. The
    reserve is the turn's max_output_tokens.
    """

    working_limit_tokens: int
    soft_limit_tokens: int | None
    safety_margin_tokens: int
    reserve_tokens: int
    memory_limit_tokens: int | None = None  # retrieved memory's share of the input (T9); None: no memory
    evidence_limit_tokens: int | None = None  # web evidence's share of the input (T7); None: no search
    exemplar_limit_tokens: int | None = None  # exemplars' share, inside memory's (T12a); None: no exemplars

    @property
    def hard_input_allowance(self) -> int:
        return self.working_limit_tokens - self.reserve_tokens - self.safety_margin_tokens

    @property
    def soft_input_allowance(self) -> int:
        if self.soft_limit_tokens is None:
            return self.hard_input_allowance
        return self.soft_limit_tokens - self.reserve_tokens - self.safety_margin_tokens


@dataclass(frozen=True)
class ModelIdentity:
    """The model served by a detecting llama-server binding or an MLX folder binding.

    Counting verification follows the file or folder, its metadata, the server build, the chat template
    and, on MLX, the tokenizer assets. Capacity determines how much input fits.
    """

    model_path: str
    request_model: str  # what requests send as `model`
    capacity: int  # the slot context (n_ctx) the server reported
    read_at: str  # UTC, when /props was read
    file_size: int | None = None  # None: the file is not readable on this machine
    file_mtime: str | None = None
    build: str | None = None
    template_sha256: str | None = None
    slots: int | None = None
    tokenizer_sha256: str | None = None  # MLX counting files, independent of the chat template

    @property
    def file_name(self) -> str:
        return self.model_path.replace("\\", "/").rsplit("/", 1)[-1]

    @property
    def name(self) -> str:
        """A readable name for records and labels: the alias llama-server was started with, or the file name.
        Without --alias, b11669 reports the model's full path as its alias (seen 2026-10-31)."""
        return self.file_name if self.request_model in ("", self.model_path) else self.request_model

    @property
    def key(self) -> tuple[str, int | None, str | None, str | None, str | None, str | None]:
        return (self.model_path, self.file_size, self.file_mtime, self.build, self.template_sha256,
                self.tokenizer_sha256)

    def serves(self, other: ModelIdentity) -> bool:
        """Whether `other` is the same loaded model, under the same slot context."""
        return self.key == other.key and (self.capacity, self.slots) == (other.capacity, other.slots)

    def change_from(self, before: ModelIdentity) -> str:
        """A notice line for what changed since `before`."""
        if self.key != before.key:
            if self.file_name != before.file_name:
                return f"llama-server now serves {self.file_name} (was {before.file_name})"
            changed = [name for name, now, then in (
                ("file", self.key[:3], before.key[:3]), ("build", self.build, before.build),
                ("chat template", self.template_sha256, before.template_sha256),
                ("tokenizer", self.tokenizer_sha256, before.tokenizer_sha256)) if now != then]
            return f"llama-server serves {self.file_name} again, with a changed {', '.join(changed)}"
        return (f"llama-server now reports a slot context of {self.capacity} tokens and {self.slots} slot(s) "
                f"(was {before.capacity} and {before.slots})")


@dataclass(frozen=True)
class DocumentTarget:
    revision: int
    position: int
    launch: str


@dataclass(frozen=True)
class ContinueTarget:
    answer_message_id: str
    attempt_id: str


@dataclass(frozen=True)
class ChatRequest:
    conversation_id: str
    turn_id: str
    attempt_id: str
    call_role: CallRole
    binding_name: str
    model_id: str
    messages: tuple[Message, ...]
    budget: ExecutionBudget
    response_shape: ResponseShape = ResponseShape.TEXT
    structured_output_schema: Mapping[str, Any] | None = None
    thinking: Thinking | None = None
    tools: tuple[Mapping[str, Any], ...] | None = None  # native tools deferred (D3)
    admitted_input: TokenCount | None = None  # the count context admission used (T6)
    model_identity: ModelIdentity | None = None  # what a detecting llama-server binding served (T13a)
    # T25: "controller:<kind>" when the controller computes this attempt's answer and no model is sent the
    # request; None for every attempt a model answers.
    answered_by: str | None = None

    runtime: str | None = None  # persisted dispatch provenance; never sent to the provider
    document: DocumentTarget | None = None
    continuation: ContinueTarget | None = None
    producing_gguf: str | None = None

    def requested_capabilities(self) -> frozenset[Capability]:
        requested = set()
        if self.structured_output_schema is not None:
            requested.add(Capability.STRUCTURED_OUTPUT)
        if self.thinking is not None:
            requested.add(Capability.THINKING_CONTROL)
        if self.tools is not None:
            requested.add(Capability.NATIVE_TOOLS)
        return frozenset(requested)


# --- Attempt events ---------------------------------------------------------


class FinishReason(enum.StrEnum):
    STOP = "stop"
    LENGTH = "length"
    CONTENT_FILTER = "content_filter"
    TOOL_CALLS = "tool_calls"
    OTHER = "other"
    NOT_REPORTED = "not_reported"


class ErrorKind(enum.StrEnum):
    CONNECT = "connect"
    HTTP_STATUS = "http_status"
    NOT_STREAMING = "not_streaming"
    TIMEOUT = "timeout"
    STREAM_BROKEN = "stream_broken"
    STREAM_TRUNCATED = "stream_truncated"
    MALFORMED_STREAM = "malformed_stream"
    PROVIDER_ERROR = "provider_error"
    INTERNAL = "internal"


@dataclass(frozen=True)
class AttemptError:
    kind: ErrorKind
    message: str
    http_status: int | None = None


@dataclass(frozen=True)
class Started:
    kind: ClassVar[str] = "started"
    attempt_id: str


@dataclass(frozen=True)
class TextDelta:
    kind: ClassVar[str] = "text_delta"
    attempt_id: str
    text: str


@dataclass(frozen=True)
class UsageReported:
    kind: ClassVar[str] = "usage"
    attempt_id: str
    usage: Usage


@dataclass(frozen=True)
class Completed:
    kind: ClassVar[str] = "completed"
    attempt_id: str
    finish_reason: FinishReason
    raw_finish_reason: str | None


@dataclass(frozen=True)
class Failed:
    """remote_stopped is None when the client cannot know whether generation stopped."""

    kind: ClassVar[str] = "failed"
    attempt_id: str
    error: AttemptError
    client_closed: bool
    remote_stopped: bool | None


@dataclass(frozen=True)
class Cancelled:
    kind: ClassVar[str] = "cancelled"
    attempt_id: str
    client_closed: bool
    remote_stopped: bool | None


@dataclass(frozen=True)
class Progress:
    """How much separate reasoning text the attempt has produced so far (T17b). A count, never the text;
    it changes nothing in the result, whose `diagnostics.reasoning_chars` is the final count."""

    kind: ClassVar[str] = "progress"
    attempt_id: str
    reasoning_chars: int


AttemptEvent = Started | TextDelta | UsageReported | Progress | Completed | Failed | Cancelled


# --- Attempt results --------------------------------------------------------


class AttemptStatus(enum.StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class ProviderDiagnostics:
    """Provider-specific details, kept apart from the normalized fields."""

    response_id: str | None = None
    reported_model: str | None = None
    http_status: int | None = None
    reasoning_chars: int = 0
    raw_usage: Mapping[str, Any] | None = None
    provider_message: str | None = None
    done_marker: bool = False
    stream_ended: bool = False
    # Server-reported prompt processing (llama-server `timings`); None when not reported.
    server_prompt_tokens: int | None = None  # newly processed prompt tokens
    server_cached_tokens: int | None = None  # reused prompt-prefix tokens
    server_generated_tokens: int | None = None
    extra: Mapping[str, Any] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class AttemptResult:
    """The outcome of one dispatch.

    `text` is complete only when status is COMPLETED. Otherwise it is the text
    delivered before the attempt ended, and `interrupted` is True when any was
    delivered. Interrupted text is never merged with another attempt's text.
    """

    attempt_id: str
    status: AttemptStatus
    text: str
    interrupted: bool
    finish_reason: FinishReason | None
    usage: Usage | None
    error: AttemptError | None
    client_closed: bool
    remote_stopped: bool | None
    diagnostics: ProviderDiagnostics

    @property
    def has_answer(self) -> bool:
        """A completed attempt with text that is not blank. A completion with no text (seen live: reasoning used
        the whole output cap) is a finished attempt, not an answer (T14)."""
        return self.status is AttemptStatus.COMPLETED and bool(self.text.strip())


# --- Errors -----------------------------------------------------------------


class HarnessError(Exception):
    pass


class ContinueRefused(HarnessError):
    pass


class ConfigError(HarnessError):
    pass


class CapabilityError(HarnessError):
    def __init__(self, capability: Capability, message: str) -> None:
        super().__init__(message)
        self.capability = capability


class AttemptCeilingReached(HarnessError):
    pass


class ContextRefused(HarnessError):
    """The required input cannot be admitted; nothing was stored or sent."""
