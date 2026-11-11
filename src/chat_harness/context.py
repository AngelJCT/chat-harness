"""Context admission (T6, estimate path): pack canonical history into a request.

Before dispatch:

    counted input + reserved output + safety margin <= working limit <= capacity

The count comes from the destination adapter, so a pack belongs to one binding
and its counter; another binding or counter means packing again. Order follows
blueprint §10: system prompt, recent history in original order, then the
current request. The system prompt and the current request are required and
never truncated. History is optional and leaves oldest first, one whole
exchange at a time; the number of recent exchanges that fit is found by
binary search (T14), so a long conversation costs O(log N) counts, not N.
Every candidate is counted in full, because token counts of separate pieces
do not add up to the count of their concatenation.

Web evidence (T7) and retrieved memories (T9) ride in an attachment after
the current request, evidence first. On a turn that did web work, the
attachment always carries the temporal envelope and an instruction, so they
count as required. Candidate passages are added in rank order while the whole
request's count stays within the turn's evidence allowance (measured against
the request without them) and the soft input allowance; memories follow the
same way within the memory allowance, measured against the request with the
chosen evidence. In both, the first item that does not fit ends the
selection. When no passage fits, the attachment keeps the D9 instruction
(nothing usable was found). History then fills what is left.

A turn with no web block can carry the fixed no-lookup note instead (T18,
DECISIONS D28), in the same place: after the message, before any memory. The
caller says whether it applies (the controller: an earlier answer of the
conversation cites a stored source); the default leaves it out, so other
callers pack as before. When sent, it is required and counted like the web
block, and a request that cannot fit it is refused.

Exemplars (T12a) come after the notes, at most two, in their own block of
the same attachment: what they add stays within the turn's exemplar
allowance (measured against the request with the chosen notes), what is left
of the memory allowance, and the soft input allowance. The first that does
not fit ends the selection, so an exemplar never displaces a note.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Awaitable, Callable, Sequence

from chat_harness.domain import ContextPolicy, ContextRefused, Exactness, Message, Role, TokenCount
from chat_harness.memory import MAX_EXEMPLARS, MemoryItem, MemoryRef, attachment
from chat_harness.search.coverage import RULE, Coverage, Trigger, coverage, fires, reason
from chat_harness.search.passages import Passage, origins
from chat_harness.search.pipeline import REASON_LIMIT, WebTurn

Counter = Callable[[Sequence[Message]], Awaitable[TokenCount]]

# Fixed text: no routing reason (advice written for the user) and no user data (D28).
NO_LOOKUP_NOTE = "\n".join((
    "[No web lookup for the message above]",
    "No web lookup ran for this message. Earlier answers may list sources by id, title and link; their passages "
    "are not in this request.",
    "Do not write a source id, link or fetch date that this conversation does not show. If you answer from "
    "earlier answers or general knowledge, say so.",
    "[End of note]",
))
Exchange = tuple[Message, Message]  # a user message and its answer


@dataclass(frozen=True)
class Pack:
    messages: tuple[Message, ...]
    input_count: TokenCount
    policy: ContextPolicy
    exchanges: int  # history exchanges included
    left_out: int  # older exchanges that did not fit
    memory: tuple[MemoryRef, ...] = ()  # memory revisions sent, in rank order
    memory_matched: int = 0  # memories retrieval found
    memory_excluded: str | None = None  # why retrieval did not run, when it did not
    exemplars: tuple[MemoryRef, ...] = ()  # exemplar revisions sent, in rank order (T12a)
    exemplars_matched: int = 0  # exemplars whose phrase the message covers
    exemplars_excluded: str | None = None  # why exemplars were not considered, when they were not
    web: WebTurn | None = None  # this turn's routing and web work; None when web was not considered
    evidence: tuple[Passage, ...] = ()  # passages sent, as S1, S2, ... in this order
    evidence_none: str | None = None  # why no passage was sent, on a turn that did web work
    coverage: Coverage | None = None  # which of the message's key terms the sent passages contain (T19)
    no_lookup_note: bool = False  # the no-lookup note was sent (T18)

    @property
    def trigger(self) -> Trigger | None:
        """D9 trigger 2, when it fired on this turn (T19 Stage B, D29)."""
        return None if self.coverage is None else self.coverage.trigger

    @property
    def from_sources(self) -> bool | None:
        """Whether the answer had sources to draw on; None when the turn did no web work.
        False is D9's "not from sources", set here by the controller, never by the model: no passage was
        sent — including trigger 2's "no_passages" form, which withholds them (D29). The "boundary" form
        sends the passages, so it stays True; its trigger is recorded and labeled."""
        if self.web is None or not self.web.runs:
            return None
        return bool(self.evidence)

    @property
    def none_reason(self) -> str | None:
        """Why the answer is "not from sources"; None when it is not so marked."""
        return self.evidence_none if self.from_sources is False else None

    def label(self) -> str:
        text = f"context {self.input_count.label()} of {self.policy.hard_input_allowance} input allowance"
        if self.left_out:
            text += f", {self.left_out} older exchange{'s' if self.left_out != 1 else ''} left out"
        text += f" · memory: {self.memory_label()}"
        if self.exemplars_excluded is None or self.exemplars_excluded != self.memory_excluded:
            text += f" · examples: {self.exemplar_label()}"
        return text if self.web is None else f"{text} · web: {self.web_label()}"

    def web_label(self) -> str:
        web = self.web
        if web is None:
            return "not considered"
        if not web.runs:
            text = f"not searched: {web.route.reason}"
            return text if web.library is None else f"{text} · {web.library.label()}"  # T21: why it was not read
        if web.restored:
            if not self.evidence:
                return f"no usable source ({self.evidence_none}) · answer not from sources · no new search"
            n = len(self.evidence)
            boundary = "" if self.trigger is None else f" · {self.trigger.reason}: boundary stated"
            return f"resent the {n} passage{'s' if n != 1 else ''} stored at admission{boundary} · no new search"
        parts = []
        if web.route.search:
            searched = f"searched {web.route.query!r} on {web.provider_host}"
            if web.search_status == "failed":
                parts.append(f"{searched}: failed")
            else:
                cached = ", reused from the search cache" if web.search_cached else ""
                parts.append(f"{searched}: {web.results} result{'s' if web.results != 1 else ''}{cached}")
                if web.second is not None:  # T22
                    parts.append(web.second.label())
        else:
            parts.append(f"not searched: {web.route.reason}")
        if web.fetches:
            read = sum(1 for f in web.fetches if f.status not in ("failed", "refused"))
            parts.append(f"{read}/{len(web.fetches)} page{'s' if len(web.fetches) != 1 else ''} read")
        if self.evidence:
            sources = len({p.url for p in self.evidence})
            sent = (f"{len(self.evidence)} passage{'s' if len(self.evidence) != 1 else ''} from {sources} "
                    f"source{'s' if sources != 1 else ''} sent")
            unused = len(web.candidates) - len(self.evidence)
            parts.append(sent + (f" ({unused} more did not fit)" if unused else ""))
            if self.coverage is not None and self.coverage.sites is not None:  # T22; absent on older turns
                n = len(self.coverage.sites)
                parts.append(f"{n} site{'s' if n != 1 else ''}")
            if self.trigger is not None:  # the "boundary" form (D29)
                parts.append(f"{self.trigger.reason}: boundary stated")
        elif self.trigger is not None:  # the "no_passages" form: the fitted passages were withheld
            parts.append(f"{self.trigger.reason}: {self.coverage.passages} withheld · answer not from sources")
        else:
            parts.append(f"no usable source ({self.evidence_none}) · answer not from sources")
        if web.library is not None:  # T21
            parts.append(web.library.label())
        return " · ".join(parts)

    def memory_label(self) -> str:
        if self.memory_excluded is not None:
            return self.memory_excluded
        if not self.memory_matched:
            return "none matched"
        if not self.memory:
            return f"{self.memory_matched} matched, none fit the memory allowance"
        used = ", ".join(ref.label() for ref in self.memory)
        unused = self.memory_matched - len(self.memory)
        return used + (f" ({unused} more matched but did not fit)" if unused else "")

    def exemplar_label(self) -> str:
        if self.exemplars_excluded is not None:
            return self.exemplars_excluded
        if not self.exemplars_matched:
            return "none matched"
        if not self.exemplars:
            return f"{self.exemplars_matched} matched, none fit the room left for examples"
        used = ", ".join(ref.label() for ref in self.exemplars)
        unused = self.exemplars_matched - len(self.exemplars)
        if not unused:
            return used
        why = f"at most {MAX_EXEMPLARS} per turn" if len(self.exemplars) == MAX_EXEMPLARS else "did not fit"
        return f"{used} ({unused} more matched: {why})"


async def pack_context(
    count: Counter,
    policy: ContextPolicy,
    *,
    system: str | None,
    history: Sequence[Exchange],
    current: str,
    memory: Sequence[MemoryItem] = (),
    memory_excluded: str | None = None,
    exemplars: Sequence[MemoryItem] = (),
    exemplars_excluded: str | None = None,
    web: WebTurn | None = None,
    no_lookup_note: bool = False,
    coverage_trigger: str = "off",
    corroboration: str = "off",
) -> Pack:
    """`no_lookup_note`: send the no-lookup note when the turn attaches no web block (T18).
    `coverage_trigger`: D9 trigger 2's form (D29) — "off", "no_passages" or "boundary"; the controller passes
    the `[web]` setting, and the default leaves evaluation callers as they were.
    `corroboration`: T22's form (D31) — "instruct" and "search" change the request, by one or two sentences
    in the block's instruction, counted with the passages they come with ("search" also sent a second query,
    before this, in `WebSearch.run`). In every form the turn's coverage records the origins of the passages
    sent."""
    head = (Message(Role.SYSTEM, system),) if system else ()
    working = web is not None and web.runs
    note = no_lookup_note and not working
    none = None
    boundary = None
    if working:
        none = web.why_none() if not web.candidates else "no passage fit the evidence allowance"

    def user(
        passages: Sequence[Passage], items: Sequence[MemoryItem], examples: Sequence[MemoryItem] = ()
    ) -> tuple[Message, ...]:
        text = current
        if working:
            text += "\n\n" + web.block(passages, why_none=none, boundary=boundary,
                                       corroborate=corroboration in ("instruct", "search"))
        elif note:
            text += "\n\n" + NO_LOOKUP_NOTE
        if items or examples:
            text += "\n\n" + attachment(items, examples)
        return (Message(Role.USER, text),)

    tail = user((), ())
    required = await require_fit(count, policy, head + tail)
    allowance = policy.soft_input_allowance

    passages: list[Passage] = []
    with_evidence = required
    if working and policy.evidence_limit_tokens is not None:
        for passage in web.candidates:
            candidate_tail = user([*passages, passage], ())
            candidate_count = await _counted(count, head + candidate_tail)
            if (candidate_count.value - required.value > policy.evidence_limit_tokens
                    or candidate_count.value > allowance):
                break
            passages.append(passage)
            tail, with_evidence = candidate_tail, candidate_count

    # D9 trigger 2 (T19 Stage B, D29): the terms are counted over the passages that fit. When the rule fires,
    # "no_passages" withholds them and the D9 block names what none of them mentions, under the same bound the
    # pre-fit check carried (REASON_LIMIT); "boundary" keeps them and the instruction names it, dropping the
    # last passage while the longer block does not fit (the terms are counted again over what remains).
    found = coverage(current, passages) if working else None
    if found is not None and coverage_trigger != "off" and fires(found):
        why = reason(found, REASON_LIMIT)
        if coverage_trigger == "no_passages":
            found = replace(found, trigger=Trigger(RULE, "no_passages", why))
            none, passages = why, []
            tail = user((), ())
            with_evidence = await _counted(count, head + tail)
        else:
            while passages:
                boundary = why
                candidate_tail = user(passages, ())
                candidate_count = await _counted(count, head + candidate_tail)
                if (candidate_count.value - required.value <= policy.evidence_limit_tokens
                        and candidate_count.value <= allowance):
                    found = replace(found, trigger=Trigger(RULE, "boundary", why))
                    tail, with_evidence = candidate_tail, candidate_count
                    break
                boundary = None
                passages.pop()
                found = coverage(current, passages)
                if not passages or not fires(found):
                    tail = user(passages, ())
                    with_evidence = await _counted(count, head + tail)
                    break
                why = reason(found, REASON_LIMIT)

    if found is not None:  # T22: which origins the passages sent come from, whatever the form
        found = replace(found, sites=tuple(dict.fromkeys(origins(passages))),
                        second_search=None if web.second is None else web.second.to_dict())

    chosen: list[MemoryItem] = []
    with_memory = with_evidence
    if memory and policy.memory_limit_tokens is not None:
        for item in memory:
            candidate_tail = user(passages, [*chosen, item])
            candidate_count = await _counted(count, head + candidate_tail)
            if (candidate_count.value - with_evidence.value > policy.memory_limit_tokens
                    or candidate_count.value > allowance):
                break
            chosen.append(item)
            tail, with_memory = candidate_tail, candidate_count

    examples: list[MemoryItem] = []
    with_examples = with_memory
    if exemplars and policy.exemplar_limit_tokens is not None and policy.memory_limit_tokens is not None:
        for item in exemplars[:MAX_EXEMPLARS]:
            candidate_tail = user(passages, chosen, [*examples, item])
            candidate_count = await _counted(count, head + candidate_tail)
            if (candidate_count.value - with_memory.value > policy.exemplar_limit_tokens
                    or candidate_count.value - with_evidence.value > policy.memory_limit_tokens
                    or candidate_count.value > allowance):
                break
            examples.append(item)
            tail, with_examples = candidate_tail, candidate_count

    messages, input_count, kept = head + tail, with_examples, 0
    # The most recent k exchanges that fit, by binary search over k (T14): O(log N) full counts instead of N.
    # The chosen k's own full count is the admitted count, never a sum or an interpolation.
    # UNVERIFIED: the count is taken as non-decreasing in k. A tokenizer that merges across a message
    # boundary could break that; the search would then stop at a smaller k that fits, never admit one
    # whose own count did not.
    low, high = 0, len(history)
    while low < high:
        k = (low + high + 1) // 2
        recent = tuple(m for exchange in history[-k:] for m in exchange)
        candidate = head + recent + tail
        candidate_count = await _counted(count, candidate)
        if candidate_count.value > allowance:
            high = k - 1
        else:
            low, messages, input_count, kept = k, candidate, candidate_count, k
    return Pack(
        messages, input_count, policy, exchanges=kept, left_out=len(history) - kept,
        memory=tuple(item.ref for item in chosen), memory_matched=len(memory), memory_excluded=memory_excluded,
        exemplars=tuple(item.ref for item in examples), exemplars_matched=len(exemplars),
        exemplars_excluded=exemplars_excluded, web=web, evidence=tuple(passages), evidence_none=None if passages else none,
        coverage=found,
        no_lookup_note=note,
    )


async def require_fit(count: Counter, policy: ContextPolicy, messages: tuple[Message, ...]) -> TokenCount:
    """Count the required messages (system prompt and current request); refuse when they cannot fit."""
    required = await _counted(count, messages)
    if required.value > policy.hard_input_allowance:
        raise ContextRefused(
            f"this message needs {required.label()} with the system prompt, over the input allowance of "
            f"{policy.hard_input_allowance} (working limit {policy.working_limit_tokens} - output reserve "
            f"{policy.reserve_tokens} - margin {policy.safety_margin_tokens}). Shorten it, or raise "
            "execution.working_limit_tokens for new turns."
        )
    return required


def reconcile(admitted: TokenCount | None, reported_total: int | None) -> str | None:
    """Compare the admitted input count with the input total the server reported.

    Returns a warning when the report contradicts an exact count, or shows that
    an estimate undercounted (so admission was not conservative). None otherwise,
    including when either side is unknown.
    """
    if admitted is None or admitted.value is None or reported_total is None:
        return None
    if admitted.exactness is Exactness.EXACT and reported_total != admitted.value:
        return (
            f"input was admitted as {admitted.label()}, but the server reported {reported_total} input tokens; "
            "later counts this session are labeled estimate"
        )
    if admitted.exactness is Exactness.ESTIMATE and reported_total > admitted.value:
        return (
            f"the input estimate {admitted.label()} was below the {reported_total} input tokens the server "
            "reported, so admission was not conservative for this model"
        )
    return None


async def _counted(count: Counter, messages: tuple[Message, ...]) -> TokenCount:
    result = await count(messages)
    if result.exactness is Exactness.UNAVAILABLE or result.value is None:
        raise ContextRefused(f"input counting is unavailable ({result.method}), so the request cannot be admitted")
    return result
