"""Human-readable lines shared by the CLI and the API: a binding's header and an attempt's summary."""

from __future__ import annotations

from typing import Sequence

from chat_harness.context import Pack
from chat_harness.domain import AttemptResult, AttemptStatus, ContextPolicy, Usage
from chat_harness.grounding import Check
from chat_harness.policy import destination_of
from chat_harness.providers.base import ChatAdapter
from chat_harness.search.passages import Passage
from chat_harness.search.pipeline import NO_PASSAGE_FIT, WebSearch, source_dates
from chat_harness.storage.store import ConversationRecord
from chat_harness.turn import Turn


def header(adapter: ChatAdapter, policy: ContextPolicy) -> str:
    report = adapter.capabilities()
    caps = ", ".join(f"{cap}={support}" for cap, support in report.capabilities.items())
    soft = "" if policy.soft_limit_tokens is None else f" · soft {policy.soft_limit_tokens}"
    identity = getattr(adapter, "identity", None)  # a detecting llama-server binding's loaded model (T13a)
    if adapter.binding.mlx is not None:
        identity = None  # an MLX folder's capacity is configured; its prepare notes name the folder (T47a)
    detected = "" if identity is None else (
        f"model file: {identity.file_name} · capacity {identity.capacity}, read from llama-server at "
        f"{identity.read_at}\n")
    basis = getattr(adapter, "counting_basis", None) if identity is not None else None
    return (
        f"binding: {report.binding_name} · model: {report.model_id} · endpoint: {report.endpoint} · "
        f"destination: {destination_of(adapter.binding).label}\n"
        f"{detected}"
        f"input counting: {report.input_counting}{'' if basis is None else f' ({basis})'} · capabilities: {caps}\n"
        f"context: capacity {report.context_limit_tokens} · working {policy.working_limit_tokens}{soft} · "
        f"output reserve {policy.reserve_tokens} · margin {policy.safety_margin_tokens} · "
        f"input allowance {policy.hard_input_allowance}\n"
    )


def memory_header(conversation: ConversationRecord, policy: ContextPolicy, synthetic: bool) -> str:
    scope = "General" + (f" + project {conversation.project}" if conversation.project else "")
    if not conversation.memory_enabled:
        line = f"memory: off for this conversation (Remember across chats) · scope {scope}"
    else:
        allowance = "none" if policy.memory_limit_tokens is None else str(policy.memory_limit_tokens)
        examples = "none" if policy.exemplar_limit_tokens is None else str(policy.exemplar_limit_tokens)
        line = f"memory: on · scope {scope} · memory allowance {allowance} · exemplar allowance {examples}"
    if synthetic:
        line += "\nstore: synthetic (fixtures only): its memory may go to hosted bindings"
    return line + "\n"


def web_header(conversation: ConversationRecord, policy: ContextPolicy, web: WebSearch | None) -> str:
    line = f"web: {conversation.web_mode}"
    if web is None:
        return line + " · search is not configured (no [web] section)\n"
    allowance = "none (not searched)" if policy.evidence_limit_tokens is None else str(policy.evidence_limit_tokens)
    return (f"{line} · queries go to {web.client.host} · pages are fetched from their own hosts · "
            f"evidence allowance {allowance}\n")


def sent(pack: Pack | None) -> list[tuple[str, Passage]]:
    """The passages a pack sent, with their aliases."""
    return [] if pack is None else [(f"S{number}", passage) for number, passage in enumerate(pack.evidence, 1)]


def grouped(passages: Sequence[tuple[str, Passage]]) -> list[tuple[list[str], Passage]]:
    """One entry per source (a page, or a snippet), with the aliases of its passages, in first-use order."""
    groups: dict[tuple[str, bool], tuple[list[str], Passage]] = {}
    for alias, passage in passages:
        groups.setdefault((passage.url, passage.snippet), ([], passage))[0].append(alias)
    return list(groups.values())


def source_lines(passages: Sequence[tuple[str, Passage]]) -> list[str]:
    """The sources a turn sent, once each, with their aliases and what is known about their dates."""
    return [
        f"{', '.join(aliases)} {passage.title or '(untitled)'} — {passage.url} · {source_dates(passage)}"
        for aliases, passage in grouped(passages)
    ]


def check_lines(text: str, check: Check | None) -> list[str]:
    """D8's counts, then each flagged span of the answer and why."""
    if check is None:
        return []
    lines = [check.label()]
    for flag in check.flags:
        excerpt = " ".join(text[flag.start:flag.end].split())
        excerpt = excerpt if len(excerpt) <= 120 else excerpt[:119] + "…"
        lines.append(f"{flag.kind.replace('_', ' ')}: {excerpt!r} — {flag.detail}")
    return lines


def sources_note(pack: Pack | None) -> str | None:
    """D9: the controller's mark on an answer that had no sources to draw on, or whose sources were sent
    with a stated boundary (trigger 2's "boundary" form, D29)."""
    if pack is None or pack.from_sources is None:
        return None
    if pack.trigger is not None:
        if pack.trigger.form == "no_passages":
            return f"answer not from sources: {pack.trigger.reason}; the passages were withheld (D9 trigger 2)"
        return f"{pack.trigger.reason}; the passages were sent with that stated (D9 trigger 2)"
    if pack.from_sources:
        return None
    if pack.evidence_none == NO_PASSAGE_FIT:
        return f"answer not from sources: retrieved material was excluded by the evidence budget ({pack.evidence_none})"
    return f"answer not from sources: {pack.evidence_none}"


def attempt_summary(result: AttemptResult, turn: Turn) -> str:
    attempt = f"attempt {turn.attempts_used}/{turn.budget.max_attempts}"
    if turn.context is not None:
        attempt = f"{turn.context.label()} · {attempt}"
    if result.status is AttemptStatus.COMPLETED:
        server = server_label(result)
        empty = "" if result.has_answer else "no answer text · "
        return f"completed · {empty}finish: {result.finish_reason} · {usage_label(result.usage)}{server} · {attempt}"
    kept = "partial answer not kept" if result.interrupted else "no answer text"
    if result.status is AttemptStatus.CANCELLED:
        remote = "provider had already finished" if result.remote_stopped else "remote stop unknown"
        return f"cancelled · {kept} · {remote} · {attempt}"
    error = result.error
    return f"failed: {error.kind}: {error.message} · {kept} · {attempt}"


def server_label(result: AttemptResult) -> str:
    d = result.diagnostics
    if d.server_prompt_tokens is None and d.server_cached_tokens is None:
        return ""
    known = lambda n: "unknown" if n is None else str(n)
    return f" · server: {known(d.server_prompt_tokens)} new + {known(d.server_cached_tokens)} cached prompt tokens"


def usage_label(usage: Usage | None) -> str:
    if usage is None:
        return "usage: unknown"
    parts = []
    for name, count in (("input", usage.input_tokens), ("output", usage.output_tokens)):
        parts.append(f"{name} {count.label()}" if count is not None else f"{name} unknown")
    return "usage: " + ", ".join(parts)
