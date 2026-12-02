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
selection. When no passage fits, the attachment explains that retrieved
material was excluded by the evidence budget (T41). History then fills what is left.

Under `[context] evidence_fit = "pass_over"` (T39, DECISIONS D41) a passage
that does not fit is passed over and the next candidate is tried: one count
per candidate, the same cost as when every candidate fits. The passages sent
keep their rank order and are numbered as sent, so a lower-ranked passage
can be sent while a higher-ranked one is not; the pack says how many were
passed over. Memory and examples still stop at the first miss.

A turn with no web block can carry the fixed no-lookup note instead (T18,
DECISIONS D28), in the same place: after the message, before any memory. The
caller says whether it applies (the controller: an earlier answer of the
conversation cites a stored source); the default leaves it out, so other
callers pack as before. When sent, it is required and counted like the web
block, and a request that cannot fit it is refused.

Pinned notes (T44, D47) ride in their own block after any web block or
no-lookup note and before the saved notes. Like the web block's envelope they
are required: counted with the message before evidence, notes and history
are fitted, so the evidence and memory allowances are measured without them.
A message that cannot fit with its pins is refused, and the refusal states
what the pins add (the request counted with and without them).

Exemplars (T12a) come after the notes, at most two, in their own block of
the same attachment: what they add stays within the turn's exemplar
allowance (measured against the request with the chosen notes), what is left
of the memory allowance, and the soft input allowance. The first that does
not fit ends the selection, so an exemplar never displaces a note.

T29 (plan 2026-11-08 step 8.2), both off unless the caller asks. The order
above already keeps what changes per turn last: system prompt, history, then
the message with its attachment. What still moves the start of the request
is the history window once exchanges are being left out: under "fit" it
starts one exchange later on most turns. `history_window = "stepped"` starts
it at a multiple of `history_step` exchanges, and never earlier than the
previous turn's start (`history_floor`), so the text before the new message
is the same from turn to turn until the next step. It can send up to
`history_step - 1` fewer exchanges than fit. `history_digest`: when exchanges
are left out, the attachment ends with the opening words of the user's
left-out messages, at most DIGEST_MESSAGES of them and DIGEST_CHARS each,
written by the controller from the stored text. History is then fitted with
the digest in place, so the digest can displace the oldest exchanges that
would have fit without it; when the digest alone does not fit, none is sent.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Awaitable, Callable, Sequence

from chat_harness.code_edit import code_continuation_block, compact_truncated_history, compact_workspace_history, workspace_file_block
from chat_harness.domain import ContextPolicy, ContextRefused, Exactness, Message, Role, TokenCount
from chat_harness.memory import MAX_EXEMPLARS, MemoryItem, MemoryRef, attachment, pinned_block
from chat_harness.search.coverage import RULE, Coverage, Trigger, coverage, fires, reason
from chat_harness.search.passages import Passage, is_attached, origins
from chat_harness.search.pipeline import NO_PASSAGE_FIT, REASON_LIMIT, WebTurn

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
# T27: an attached file is tried whole only when its passages' UTF-8 bytes are at most this many times the
# evidence allowance in tokens. A guard against counting a very large file that could not fit, not a
# measurement; a file it wrongly excludes is selected against the message instead of sent whole.
WHOLE_FILE_BYTES_PER_TOKEN = 16
DIGEST_MESSAGES = 12  # left-out user messages a digest lists, the most recent of them (T29); a policy value
DIGEST_CHARS = 160  # characters of each; a policy value, not a measurement


def digest(left_out: Sequence[Exchange], listed: int) -> str:
    """The history digest (T29): the opening words of the last `listed` left-out user messages, oldest first."""
    lines = [f"[Earlier in this conversation: {len(left_out)} exchange{'s' if len(left_out) != 1 else ''} "
             "not shown above. The user's messages in them began as follows; the answers are not shown.]"]
    for user, _ in left_out[-listed:]:
        text = " ".join(user.content.split())
        if len(text) > DIGEST_CHARS:
            text = (text[: DIGEST_CHARS + 1].rsplit(" ", 1)[0] or text[:DIGEST_CHARS]) + "…"
        lines.append(f"- {text}")
    lines.append("[End of earlier messages]")
    return "\n".join(lines)


@dataclass(frozen=True)
class Pack:
    messages: tuple[Message, ...]
    input_count: TokenCount
    policy: ContextPolicy
    exchanges: int  # history exchanges included
    left_out: int  # older exchanges that did not fit
    memory: tuple[MemoryRef, ...] = ()  # memory revisions sent, in rank order
    memory_matched: int = 0  # memories retrieval found
    memory_excluded: str | None = None  # why sending notes was ruled out for this attempt
    exemplars: tuple[MemoryRef, ...] = ()  # exemplar revisions sent, in rank order (T12a)
    exemplars_matched: int = 0  # exemplars whose phrase the message covers
    exemplars_excluded: str | None = None  # why sending examples was ruled out for this attempt
    web: WebTurn | None = None  # this turn's routing and web work; None when web was not considered
    evidence: tuple[Passage, ...] = ()  # passages sent, as S1, S2, ... in this order
    evidence_none: str | None = None  # why no passage was sent, on a turn that did web work
    coverage: Coverage | None = None  # which of the message's key terms the sent passages contain (T19)
    no_lookup_note: bool = False  # the no-lookup note was sent (T18)
    digest: int = 0  # left-out user messages listed in the history digest (T29); 0: no digest was sent
    stepped: int = 0  # exchanges that fit and were left out to keep the window's start in place (T29)
    whole_file: bool = False  # T27: every passage of the attached file was sent, in file order
    passed_over: int = 0  # T39: candidates tried that did not fit, under "pass_over"; 0 under "stop"
    pins: tuple[MemoryRef, ...] = ()  # T44: pinned notes sent, in block order (each ref marked pinned)
    pins_excluded: str | None = None  # why pinned notes in scope were not sent; None when sent or there were none
    pins_tokens: TokenCount | None = None  # what the pinned block adds to the request; None when none was sent

    @property
    def attached_sent(self) -> int:
        """Passages of the attached file among those sent (T27)."""
        return sum(1 for p in self.evidence if is_attached(p.url))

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
            if self.stepped:
                text += f" ({self.stepped} of them to keep the start of the request unchanged)"
            if self.digest:
                text += f", the opening words of {self.digest} earlier message{'s' if self.digest != 1 else ''} listed"
        pinned = self.pins_label()
        if pinned is not None:  # T44: said only when the conversation's scope has pinned notes
            text += f" · pinned: {pinned}"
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
                return f"no source passages sent ({self.evidence_none}) · answer not from sources · no new search"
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
            read = sum(1 for f in web.fetches if f.status not in ("failed", "refused") and f.reason != "no_text")
            parts.append(f"{read}/{len(web.fetches)} page{'s' if len(web.fetches) != 1 else ''} read")
        if web.attachment is not None:  # T27
            a, n = web.attachment, self.attached_sent
            parts.append(f"file {a.name}: " + (f"sent whole ({n} passage{'s' if n != 1 else ''})" if self.whole_file
                                               else f"{n} of its {a.passages} passages sent"))
        if self.evidence:
            sources = len({p.url for p in self.evidence})
            sent = (f"{len(self.evidence)} passage{'s' if len(self.evidence) != 1 else ''} from {sources} "
                    f"source{'s' if sources != 1 else ''} sent")
            unused = len(web.candidates) - len(self.evidence)
            if self.passed_over:  # T39: each was tried; whatever else is unsent, the coverage trigger removed
                more = unused - self.passed_over
                parts.append(f"{sent} ({self.passed_over} passed over: too large for the room left"
                             + (f"; {more} more not sent" if more > 0 else "") + ")")
            else:
                parts.append(sent + (f" ({unused} more did not fit)" if unused else ""))
            if self.coverage is not None and self.coverage.sites is not None:  # T22; absent on older turns
                n = len(self.coverage.sites)
                parts.append(f"{n} site{'s' if n != 1 else ''}")
            if self.trigger is not None:  # the "boundary" form (D29)
                parts.append(f"{self.trigger.reason}: boundary stated")
        elif self.trigger is not None:  # the "no_passages" form: the fitted passages were withheld
            parts.append(f"{self.trigger.reason}: {self.coverage.passages} withheld · answer not from sources")
        else:
            parts.append(f"no source passages sent ({self.evidence_none}) · answer not from sources")
        if web.library is not None:  # T21
            parts.append(web.library.label())
        return " · ".join(parts)

    def pins_label(self) -> str | None:
        """T44: the pinned notes sent and what they add to the request, why none was sent, or None when the
        scope has none."""
        if self.pins_excluded is not None:
            return self.pins_excluded
        if not self.pins:
            return None
        used = ", ".join(ref.label() for ref in self.pins)
        return used if self.pins_tokens is None else f"{used} ({_tokens(self.pins_tokens)})"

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
    pins: Sequence[MemoryItem] = (),
    pins_excluded: str | None = None,
    web: WebTurn | None = None,
    no_lookup_note: bool = False,
    coverage_trigger: str = "off",
    corroboration: str = "off",
    history_window: str = "fit",
    history_step: int = 4,
    history_floor: int = 0,
    history_digest: bool = False,
    evidence_fit: str = "stop",
    workspace_file: tuple[str, int, str] | None = None,
    code_continuation: tuple[str, str] | None = None,
) -> Pack:
    """`no_lookup_note`: send the no-lookup note when the turn attaches no web block (T18).
    `evidence_fit`: T39's form (D41). "pass_over" tries every candidate; "stop" ends at the first miss.
    `coverage_trigger`: D9 trigger 2's form (D29) — "off", "no_passages" or "boundary"; the controller passes
    the `[web]` setting, and the default leaves evaluation callers as they were.
    `corroboration`: T22's form (D31) — "instruct" and "search" change the request, by one or two sentences
    in the block's instruction, counted with the passages they come with ("search" also sent a second query,
    before this, in `WebSearch.run`). In every form the turn's coverage records the origins of the passages
    sent.
    `history_window`, `history_step`, `history_floor`, `history_digest`: T29, in the module's text.
    `history_floor` is how many exchanges the previous turn left out.
    `pins` (T44): pinned notes, sent in their own block after any web block and before the saved notes. The
    block is required content, counted before evidence, notes and history; a message that cannot fit with it
    is refused, naming the pins. The caller leaves pinned notes out of `memory`."""
    if workspace_file is not None:
        history = compact_workspace_history(history, name=workspace_file[0], revision=workspace_file[1])
    if code_continuation is not None:
        history = compact_truncated_history(history)
    head = (Message(Role.SYSTEM, system),) if system else ()
    working = web is not None and web.runs
    note = no_lookup_note and not working
    none = None
    boundary = None
    if working:
        none = web.why_none() if not web.candidates else NO_PASSAGE_FIT

    # T30: a turn whose query names a pronoun's subject counts its terms over that query, so the name is an
    # anchor of the turn and the next pronoun turn finds it in the record.
    subject = web.route.subject if working else None
    asked = web.route.query if subject and web.route.query else current

    pinned = pinned_block(pins) if pins else None

    def user(
        passages: Sequence[Passage], items: Sequence[MemoryItem], examples: Sequence[MemoryItem] = (),
        earlier: str | None = None, *, with_pins: bool = True,
    ) -> tuple[Message, ...]:
        text = current
        if workspace_file is not None:
            text += "\n\n" + workspace_file_block(*workspace_file)
        if code_continuation is not None:
            text += "\n\n" + code_continuation_block(*code_continuation)
        if working:
            text += "\n\n" + web.block(passages, why_none=none, boundary=boundary,
                                       corroborate=corroboration in ("instruct", "search"))
        elif note:
            text += "\n\n" + NO_LOOKUP_NOTE
        if pinned is not None and with_pins:
            text += "\n\n" + pinned
        if items or examples:
            text += "\n\n" + attachment(items, examples)
        if earlier:
            text += "\n\n" + earlier
        return (Message(Role.USER, text),)

    tail = user((), ())
    pins_tokens = None
    if pinned is None:
        required = await require_fit(count, policy, head + tail)
    else:
        required, pins_tokens = await require_fit_pinned(count, policy, head + tail,
                                                         head + user((), (), with_pins=False), len(pins))
    allowance = policy.soft_input_allowance

    passages: list[Passage] = []
    with_evidence = required
    whole = False
    passed_over = 0
    if working and web.attached and policy.evidence_limit_tokens is not None:
        # T27: a file whose every passage fits goes whole, in file order, ahead of anything else the turn found.
        size = sum(len(p.text.encode("utf-8")) for p in web.attached)
        if size <= WHOLE_FILE_BYTES_PER_TOKEN * policy.evidence_limit_tokens:
            candidate_tail = user(web.attached, ())
            candidate_count = await _counted(count, head + candidate_tail)
            if (candidate_count.value - required.value <= policy.evidence_limit_tokens
                    and candidate_count.value <= allowance):
                whole = True
                passages = list(web.attached)
                tail, with_evidence = candidate_tail, candidate_count
                rest = tuple(c for c in web.candidates if not any(c is a for a in web.attached))
                web = replace(web, candidates=(*web.attached, *rest))  # the order the turn's record keeps
    if working and policy.evidence_limit_tokens is not None:
        for passage in web.candidates[len(passages):]:
            candidate_tail = user([*passages, passage], ())
            candidate_count = await _counted(count, head + candidate_tail)
            if (candidate_count.value - required.value > policy.evidence_limit_tokens
                    or candidate_count.value > allowance):
                if evidence_fit != "pass_over":
                    break
                passed_over += 1  # T39: this one does not fit beside the ones chosen; a later one may
                continue
            passages.append(passage)
            tail, with_evidence = candidate_tail, candidate_count

    # D9 trigger 2 (T19 Stage B, D29): the terms are counted over the passages that fit. When the rule fires,
    # "no_passages" withholds them and the D9 block names what none of them mentions, under the same bound the
    # pre-fit check carried (REASON_LIMIT); "boundary" keeps them and the instruction names it, dropping the
    # last passage while the longer block does not fit (the terms are counted again over what remains).
    # T27 (DECISIONS D34; Angel, 2026-11-12: "Yes, exempt them"): on a turn with an attached file the trigger
    # does not act, in either form. The user chose the file; a name in the message that the file does not
    # mention ("summarize this for Maria") is no reason to withhold it. The terms are still counted and
    # recorded. A retry is the same turn and is exempt too.
    # T43 (DECISIONS D44): a retry decides nothing again. It resends the form its turn was admitted under, with
    # the stored rule and reason, whatever the rule or the setting is now.
    found = coverage(asked, passages) if working else None
    form, rule, why = None, RULE, None
    if found is not None and web.restored:
        kept = web.stored_trigger
        if kept is not None and passages:
            form, rule, why = kept["form"], kept["rule"], kept["reason"]
    elif found is not None and coverage_trigger != "off" and fires(found) and web.attachment is None:
        form, why = coverage_trigger, reason(found, REASON_LIMIT)
    if form is not None:
        if form == "no_passages":
            found = replace(found, trigger=Trigger(rule, "no_passages", why))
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
                    found = replace(found, trigger=Trigger(rule, "boundary", why))
                    tail, with_evidence = candidate_tail, candidate_count
                    break
                boundary = None
                passages.pop()
                found = coverage(asked, passages)
                if not passages or (not web.restored and not fires(found)):
                    tail = user(passages, ())
                    with_evidence = await _counted(count, head + tail)
                    break
                if not web.restored:
                    why = reason(found, REASON_LIMIT)

    if found is not None:  # T22: which origins the passages sent come from, whatever the form
        found = replace(found, sites=tuple(dict.fromkeys(origins(passages))),
                        second_search=None if web.second is None else web.second.to_dict(), subject=subject)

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

    def window(k: int, lines: int) -> tuple[Message, ...]:
        """The request with the k most recent exchanges and, with `lines`, a digest of what that leaves out."""
        left_out = history[: len(history) - k]
        recent = tuple(m for exchange in history[len(history) - k:] for m in exchange)
        earlier = digest(left_out, min(lines, len(left_out))) if lines and left_out else None
        return head + recent + (user(passages, chosen, examples, earlier) if earlier else tail)

    # T29, the digest: when exchanges are left out, history is fitted again with the digest in place, each
    # candidate counted in full with its own digest. The digest can displace the oldest exchanges that fit
    # without it; when not even the digest alone fits, none is sent and the pack above stands.
    listed = 0
    if history_digest and kept < len(history):
        low, high, best = 0, kept, None
        while low < high:
            k = (low + high + 1) // 2
            candidate = window(k, DIGEST_MESSAGES)
            candidate_count = await _counted(count, candidate)
            if candidate_count.value > allowance:
                high = k - 1
            else:
                low, best = k, (k, candidate, candidate_count)
        if best is None:
            candidate = window(0, DIGEST_MESSAGES)
            candidate_count = await _counted(count, candidate)
            if candidate_count.value <= allowance:
                best = (0, candidate, candidate_count)
        if best is not None:
            kept, messages, input_count = best
            listed = min(DIGEST_MESSAGES, len(history) - kept)

    # T29, the stepped window: start at a multiple of the step, never earlier than the turn before.
    stepped = 0
    if history_window == "stepped":
        start = len(history) - kept  # the earliest start that fits
        aligned = -(-start // history_step) * history_step
        start = min(max(aligned, history_floor), len(history))
        fewer = len(history) - start
        if fewer < kept:
            candidate = window(fewer, DIGEST_MESSAGES if listed else 0)
            candidate_count = await _counted(count, candidate)
            if candidate_count.value <= allowance:  # fewer exchanges; refused only by a count that is not monotonic
                messages, input_count, stepped, kept = candidate, candidate_count, kept - fewer, fewer
                listed = min(DIGEST_MESSAGES, len(history) - kept) if listed else 0
    return Pack(
        messages, input_count, policy, exchanges=kept, left_out=len(history) - kept,
        memory=tuple(item.ref for item in chosen), memory_matched=len(memory), memory_excluded=memory_excluded,
        exemplars=tuple(item.ref for item in examples), exemplars_matched=len(exemplars),
        exemplars_excluded=exemplars_excluded, web=web, evidence=tuple(passages), evidence_none=None if passages else none,
        coverage=found, passed_over=passed_over,
        pins=tuple(MemoryRef(item.id, item.revision, pinned=True) for item in pins), pins_excluded=pins_excluded,
        pins_tokens=pins_tokens,
        no_lookup_note=note, digest=listed, stepped=stepped, whole_file=(whole and sum(1 for p in passages if is_attached(p.url)) == len(web.attached))
        # A retry resends the stored passages; it is whole again when all of the file's are still sent.
        or (working and web.restored and web.attached_whole and web.attachment is not None
            and sum(1 for p in passages if is_attached(p.url)) == web.attachment.passages),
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


async def require_fit_pinned(
    count: Counter, policy: ContextPolicy, messages: tuple[Message, ...], without: tuple[Message, ...], pins: int,
) -> tuple[TokenCount, TokenCount]:
    """T44: count the required messages with the pinned block (`messages`) and without it (`without`); refuse,
    naming the pins, when the required messages with them cannot fit. Returns the required count and what the
    block adds to it."""
    required = await _counted(count, messages)
    bare = await _counted(count, without)
    added = pinned_tokens(required, bare)
    if required.value > policy.hard_input_allowance:
        notes = f"{pins} pinned note{'s' if pins != 1 else ''}"
        raise ContextRefused(
            f"this message with its {notes} needs {required.label()} with the system prompt, over the input "
            f"allowance of {policy.hard_input_allowance} (working limit {policy.working_limit_tokens} - output "
            f"reserve {policy.reserve_tokens} - margin {policy.safety_margin_tokens}). The {notes} add "
            f"{_tokens(added)}; without them the message needs {bare.label()}. Unpin a note or shorten one "
            "(the memory panel, or /unpin <id> in chat), or shorten the message. Nothing was sent."
        )
    return required, added


def pinned_tokens(with_pins: TokenCount, without: TokenCount) -> TokenCount:
    """What the pinned block adds to a request: the full count with it minus the full count without it. Exact
    only when both counts are exact by the same method; otherwise an estimate."""
    added = with_pins.value - without.value
    if added < 0:
        return TokenCount.unavailable("the request counted fewer tokens with the pinned notes than without them")
    exact = (with_pins.exactness is Exactness.EXACT and without.exactness is Exactness.EXACT
             and with_pins.method == without.method)
    return TokenCount(added, f"{with_pins.method}, with minus without the pinned block",
                      Exactness.EXACT if exact else Exactness.ESTIMATE)


def _tokens(count: TokenCount) -> str:
    if count.exactness is Exactness.UNAVAILABLE:
        return f"token count unavailable: {count.method}"
    return f"{count.value} tokens ({count.method}, {count.exactness})"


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
