"""Local, user-approved prose jobs. One client action can spend at most one dispatch."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from sqlite3 import Row
from typing import TYPE_CHECKING

from chat_harness.config import ExecutionProfile
from chat_harness.context import Pack, require_fit
from chat_harness.continuation import base_fingerprint, digest
from chat_harness.domain import (
    ContextPolicy,
    ContextRefused,
    ContinueTarget,
    DocumentTarget,
    Message,
    Role,
)
from chat_harness.policy import destination_of
from chat_harness.storage.documents import (
    REPEATED_HEADING,
    DocumentRefused,
    section_problem,
)

if TYPE_CHECKING:
    from chat_harness.controller import Controller
    from chat_harness.providers.base import ChatAdapter
    from chat_harness.turn import Turn


_OUTLINE_INSTRUCTION = (
    "Plan a prose document in the language requested. Return only two to four lines, one per "
    "section, each in this exact format: Title | one-line purpose. Follow any requested titles."
)

_HEADING_RETRY = (
    "\n\nThe previous draft was rejected because it printed a section title. "
    "The editor has already inserted every heading in the document. "
    "Return only the replacement paragraph. Start its first line with the words of a complete prose sentence."
)


def launch_id(controller: Controller, name: str) -> str | None:
    launcher = controller.local_models
    binding = controller.bindings.get(name)
    if not launcher or not binding or not binding.llama_server or not destination_of(binding).local:
        return None
    launch = launcher.managed_launch(binding, controller.identity(name))
    return digest([*launch, launcher.loaded_gguf]) if launch else None


async def create(controller: Controller, name: str | None, task: str) -> str:
    binding = controller.binding(name)
    launcher = controller.local_models
    if (not binding.execution.max_document_attempts_per_job or launcher is None or not binding.llama_server
            or not destination_of(binding).local or launcher.binding_name != binding.name or not launcher.running()
            or not launcher.launch_options_known):
        raise DocumentRefused("New document needs an enabled, app-loaded local GGUF.")
    if not task.strip():
        raise DocumentRefused("A document needs a task and an identified local model.")
    await controller.prepare(binding.name)
    launch = launch_id(controller, binding.name)
    if not launch:
        raise DocumentRefused("A document needs a task and an identified local model.")
    binding = controller.adapter(binding.name).binding
    return controller.store.create_conversation(
        memory_enabled=False, web_mode="off", document=(task.strip(), binding, launch)
    ).id


def _ordered_section_request(task: str, parts: Sequence[Row], position: int) -> tuple[str, str, str]:
    """Keep the full plan visible while making one approved purpose the writing assignment."""
    outline = []
    for part in parts[1:]:
        index = part["position"]
        if index == position:
            status = "Write now"
        elif index < position:
            status = "Already written"
        else:
            status = "Later"
        outline.append(f"{index}. [{status}] {part['title']} | {part['purpose']}")
    instruction = (
        "An editor has already printed the section heading. Write its body in the requested language. "
        "Use the brief as the source of facts and the approved purposes to decide where each fact belongs. "
        "In a procedure, give a prerequisite before telling the reader to perform its dependent action. "
        "When the prerequisite belongs to a later section, leave the action for that section too."
    )
    content = f"Document brief\n{task}\n\nApproved outline in reading order\n" + "\n".join(outline)
    assignment = f"\n\nWrite only this purpose: {parts[position]['purpose']}"
    if position == len(parts) - 1:
        assignment += (
            " End at the outcome requested in the brief. Finishing the document or procedure does not "
            "imply any additional action on people, places or objects."
        )
    assignment += (
        " Use the brief's wording where possible. One sentence can suffice. "
        "Write the paragraph beneath the current heading now. Begin with its first sentence. "
        "Omit the heading, labels and introductory remarks."
    )
    return instruction, content, assignment


def _entry_section_request(task: str, parts: Sequence[Row], position: int) -> tuple[str, str, str]:
    """Place completed excerpts before the authoritative brief and the current writing assignment."""
    instruction, brief_and_outline, assignment = _ordered_section_request(task, parts, position)
    instruction += (
        " In a procedure, record only the information the brief explicitly asks the reader to enter. "
        "Use the supplied value and destination for that entry, even when defined in a separate sentence."
    )
    context = "Any earlier section excerpts below are finished prose, supplied only for continuity of wording."
    if position == len(parts) - 1:
        brief_and_outline += (
            "\n\nFor a handoff, include the item and its recipient from the brief in the same sentence."
        )
    return instruction, context, "\n\n" + brief_and_outline + assignment


def _action_section_request(task: str, parts: Sequence[Row], position: int) -> tuple[str, str, str]:
    instruction, before_excerpts, after_excerpts = _entry_section_request(task, parts, position)
    instruction += (
        " Leave later actions and their results to their assigned sections. "
        "Include a check in the current section only when the brief explicitly requests that check here. "
        "A result to be produced by a later step is not a condition to verify now."
    )
    return instruction, before_excerpts, after_excerpts


def _prose_section_request(task: str, parts: Sequence[Row], position: int) -> tuple[str, str, str]:
    instruction = (
        "Write one paragraph under an already printed heading. The reference describes the whole document. "
        "Use only the supplied facts needed for the current purpose. State each action once in its assigned section. "
        "Combine an action and its details in one statement, rather than restating the action to add its details. "
        "Leave other sections' actions and results to them. Preserve the required order. "
        "Include a check only when requested here. Record only requested fields with their supplied values and destinations. "
        "For procedural instructions, address the reader with imperative verbs in the requested language. "
        "Follow an explicitly requested narrative voice when the brief asks for one."
    )
    _, reference, _ = _ordered_section_request(task, parts, position)
    after_excerpts = (
        f"\n\n<reference>\n{reference}\n</reference>\n\nWrite only this purpose: {parts[position]['purpose']}"
    )
    if position == len(parts) - 1:
        after_excerpts += (
            " For a handoff, include the item and its recipient from the brief in that same statement. "
            "End at the outcome requested in the brief. Finishing the procedure implies no additional action."
        )
    after_excerpts += (
        " Write the paragraph's first sentence now. Omit the heading, labels and introductory remarks."
    )
    return instruction, "Earlier excerpts are supplied only for continuity of wording.", after_excerpts


def _section_request(task: str, parts: Sequence[Row], position: int) -> tuple[str, str, str]:
    instruction = (
        f"Write only this purpose: {parts[position]['purpose']}\n\n"
        "Write one body paragraph in the requested language under an already printed heading. "
        "The reference describes the whole document. Use only its details needed for this purpose, then stop. "
        "Leave other sections' actions and results to them. Do not preview or summarize them, even in future tense. "
        "Include a check, reason or requirement only when the brief requests it for this purpose. "
        "A resource's name or location does not establish its contents or an authorization rule. "
        "Record only requested fields with their supplied values and destinations. Preserve the required order. "
        "State each action once in its assigned section. Combine an action and its details in one statement. "
        "For procedural instructions, address the reader with imperative verbs in the requested language. "
        "Follow an explicitly requested narrative voice when the brief asks for one."
    )
    _, reference, _ = _ordered_section_request(task, parts, position)
    after_excerpts = f"\n\n<reference>\n{reference}\n</reference>"
    instruction += (
        "\n\nExamples of scope, using unrelated facts:\n"
        "Brief: Put tools in the basket. Log the batch before shipping. Give the seal to the courier.\n"
        "Purpose: Receive the tools.\n"
        "Body: Put the tools in the basket.\n"
        "Purpose: Record the batch before shipping.\n"
        "Body: Log the batch before shipping.\n"
        "Purpose: Hand over the seal.\n"
        "Body: Give the seal to the courier.\n\n"
        "Brief: La lista de equipos está en el armario gris. Anota el código después.\n"
        "Purpose: Localizar la lista.\n"
        "Body: Localiza la lista de equipos en el armario gris.\n\n"
        "Use only the actual reference's facts in your answer."
    )
    if position == len(parts) - 1:
        after_excerpts += (
            "\n\nFor a handoff, include the item and its recipient from the brief in the same statement. "
            "End at the outcome requested in the brief. Finishing the procedure implies no additional action."
        )
    after_excerpts += (
        f"\n\nCurrent purpose: {parts[position]['purpose']}\n"
        "Write only that paragraph now. One sentence is enough when it completes the purpose. "
        "Omit the heading, labels and introductory remarks."
    )
    return instruction, "Earlier excerpts are supplied only for continuity of wording.", after_excerpts


def _previous_section_request(task: str, parts: Sequence[Row], position: int) -> tuple[str, str, str]:
    """Reconstruct an existing T51c cutoff only when its saved fingerprint identifies this wording."""
    instruction = (
        "An editor is assembling a document one section at a time. The brief describes the whole "
        "document. The editor has already printed the current heading. Write its body in the "
        "requested language, using only the facts needed for its purpose. Leave the other "
        "steps to their listed sections. Do not introduce procedures or requirements."
    )
    outline = "\n".join(f"{p['position']}. {p['title']} | {p['purpose']}" for p in parts[1:])
    content = (
        f"Task\n{task}\n\nApproved outline\n{outline}\n\nCurrent section {position}: {parts[position]['title']}"
    )
    body_request = (
        "\n\nWrite the paragraph beneath the current heading now. Begin with its first "
        "sentence. Omit the heading, labels and introductory remarks."
    )
    return instruction, content, body_request


async def pack_section(
    adapter: ChatAdapter,
    policy: ContextPolicy,
    task: str,
    parts: Sequence[Row],
    position: int,
    *,
    parent_base: str | None = None,
    heading_retry: bool = False,
) -> Pack:
    excerpts = []
    if position == 0:
        requests = [(_OUTLINE_INSTRUCTION, task, "")]
    else:
        ordinary = _section_request(task, parts, position)
        system, before_excerpts, after_excerpts = ordinary
        corrected = (system, before_excerpts, after_excerpts + _HEADING_RETRY)
        if parent_base is not None:
            # A cutoff can be from an ordinary request, a corrected retry, or an earlier release.
            old_system, old_before, old_after = _entry_section_request(task, parts, position)
            action_system, action_before, action_after = _action_section_request(task, parts, position)
            prose_system, prose_before, prose_after = _prose_section_request(task, parts, position)
            requests = [
                ordinary,
                corrected,
                (prose_system, prose_before, prose_after),
                (prose_system, prose_before, prose_after + _HEADING_RETRY),
                (action_system, action_before, action_after),
                (action_system, action_before, action_after + _HEADING_RETRY),
                (old_system, old_before, old_after),
                (old_system, old_before, old_after + _HEADING_RETRY),
                _ordered_section_request(task, parts, position),
                _previous_section_request(task, parts, position),
            ]
        else:
            requests = [corrected if heading_retry else ordinary]
        for part in parts[1:position]:
            body = part["body"]
            excerpts.append(part["title"] + "\n" + ("[…]" if len(body) > 240 else "") + body[-240:])
    for begin in range(len(excerpts) + 1):
        prior = "\n\nEarlier section excerpts\n" + "\n\n".join(excerpts[begin:]) if begin < len(excerpts) else ""
        for instruction, before_excerpts, after_excerpts in requests:
            messages = (
                Message(Role.SYSTEM, instruction),
                Message(Role.USER, before_excerpts + prior + after_excerpts),
            )
            if parent_base is not None and base_fingerprint(messages) != parent_base:
                continue
            try:
                count = await require_fit(adapter.count_input, policy, messages)
            except ContextRefused as exc:
                if parent_base is not None or begin == len(excerpts):
                    raise ContextRefused(
                        f"Required document task and outline could not be admitted. {exc}"
                    ) from None
                continue
            return Pack(
                messages,
                count,
                policy,
                0,
                0,
                memory_excluded="Document uses its brief and outline only.",
                exemplars_excluded="Document uses its brief and outline only.",
            )

    raise DocumentRefused("The document base differs from the kept cutoff.")


async def prepare_part(controller: Controller, cid: str, revision: int, action: str) -> Turn:
    store = controller.store
    docs = store.documents
    job = docs.writable(cid, revision)
    name = job["binding"]
    binding = controller.binding(name)
    if not launch_id(controller, name):
        raise DocumentRefused("Load the local GGUF that started this document.")
    await controller._claim(cid, binding)
    try:
        await controller.prepare(name)
        child = controller.local_models.process

        verify_continuation = None

        def guard():
            if controller.local_models.process is not child or launch_id(controller, name) != job["launch"]:
                raise DocumentRefused("The document needs the original model and launch.")
            if verify_continuation is not None:
                verify_continuation()

        guard()
        binding = controller.adapter(name).binding.model_copy(
            update={"execution": ExecutionProfile.model_validate_json(job["limits"])}
        )
        policy = binding.context_policy()
        if policy.working_limit_tokens > controller.identity(name).capacity:
            raise DocumentRefused("The loaded context cannot fit the frozen document limits.")
        with store._tx(read_only=True):
            job = docs.writable(cid, revision)
            parts = docs.parts(cid)
            part = docs.current(job, parts)
            if part is None:
                raise DocumentRefused("This document is complete.")
            target = DocumentTarget(revision, part["position"], job["launch"])
            docs.authorize(cid, target)
            record = store.get_turn(part["turn_id"]) if part["turn_id"] else None
        used = record.attempts if record else 0
        if (action == "resume") != (used == 0):
            raise DocumentRefused("Resume starts an unwritten part. Use Retry or Continue after an attempt.")
        if record and used >= record.budget.max_attempts:
            raise DocumentRefused("The frozen turn attempt ceiling has been reached.")
        adapter = controller.adapter(name)
        continuation = None
        parent_base = None
        if action == "continue":
            continuation = ContinueTarget(record.answer_message_id, record.answer_attempt_id)
            parent, verify_continuation = controller._continuation_guard(record, continuation)
            parent_base = parent.base_messages_fingerprint
        heading_retry = (
            action == "retry"
            and target.position > 0
            and record.answer_text is not None
            and section_problem(record.answer_text, [p["title"] for p in parts[1:]]) == REPEATED_HEADING
        )
        pack = await pack_section(
            adapter,
            policy,
            job["task"],
            parts,
            target.position,
            parent_base=parent_base,
            heading_retry=heading_retry,
        )
        if continuation is not None:
            messages = (*pack.messages, Message(Role.ASSISTANT, record.answer_text))
            count = await require_fit(adapter.count_continuation, policy, messages)
            pack = replace(pack, messages=messages, input_count=count)
        await controller.prepare(name)
        guard()
        if record is None:
            record = store.admit_turn(
                cid,
                job["task"] if not target.position else part["title"],
                binding,
                context=policy,
                identity=controller.identity(name),
                document=target,
            )
        return controller._turn(
            binding,
            record,
            pack,
            prior_attempts=used,
            document=target,
            continuation=continuation,
            check_launch=guard,
        )
    except BaseException:
        controller._release(cid)
        raise


def view(controller: Controller, cid: str) -> dict:
    store = controller.store
    docs = store.documents
    with store._tx(read_only=True):
        job = docs.get(cid)
        parts = docs.parts(cid)
        used, running = docs.usage(cid)
        current = docs.current(job, parts)
        record = store.get_turn(current["turn_id"]) if current and current["turn_id"] else None
        attempts = store.attempts(record.id) if record else []
        actions = []
        ready = launch_id(controller, job["binding"]) == job["launch"]
        blocked = None
        if current and not running:
            if job["archived_at"]:
                blocked = "Unarchive this document to resume."
            elif used >= job["ceiling"]:
                blocked = "The document has spent its frozen attempt allowance."
            elif record and record.attempts >= record.budget.max_attempts:
                blocked = "This part has spent its frozen turn allowance."
            elif not ready:
                blocked = "Load the model and launch that started this document, then refresh."
            elif not attempts:
                actions.append("resume")
            else:
                actions.append("retry")
                if controller.can_continue(record, attempts):
                    actions.append("continue")
        sections = [{k: p[k] for k in ("position", "title", "purpose", "body")} for p in parts[1:]]
        text = "\n\n".join(f"## {p['title']}\n\n{p['body']}" for p in sections if p["body"] is not None)
        pending = record.answer_text if record else None
        return {
            "id": cid,
            "task": job["task"],
            "state": job["state"],
            "revision": job["revision"],
            "draft": job["draft"],
            "sections": sections,
            "markdown": text,
            "used": used,
            "ceiling": job["ceiling"],
            "position": current["position"] if current else None,
            "actions": actions,
            "pending": pending,
            "running": bool(running),
            "last_outcome": (attempts[-1].finish_reason or attempts[-1].status) if attempts else None,
            "problem": section_problem(pending, [p["title"] for p in sections]) if pending and sections else None,
            "blocked": blocked,
        }
