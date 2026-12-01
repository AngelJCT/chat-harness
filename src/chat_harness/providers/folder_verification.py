"""Synthetic folder-runtime verification against OpenAI-shaped stream usage."""

from collections.abc import Sequence

from chat_harness.domain import AttemptResult, AttemptStatus, CallRole, ChatRequest, Message, ModelIdentity, Usage, new_id
from chat_harness.providers.llama_server import Probe, VerificationIncomplete
from chat_harness.providers.openai_chat import OpenAIChatAdapter


async def dispatch_probe(adapter: OpenAIChatAdapter, identity: ModelIdentity, messages: Sequence[Message],
                         n: int) -> AttemptResult:
    request = ChatRequest(
        conversation_id="verify-counting", turn_id=new_id("verify"), attempt_id=new_id("vatt"),
        call_role=CallRole.VERIFICATION, binding_name=adapter.binding.name,
        model_id=adapter.binding.model.model_id, messages=messages, budget=adapter.binding.execution.budget(),
        model_identity=identity,
    )
    stream = adapter.start(request)
    async for _ in stream:
        pass
    result = stream.result
    if result.status is not AttemptStatus.COMPLETED:
        detail = "" if result.error is None else f": {result.error.kind}: {result.error.message}"
        raise VerificationIncomplete(f"probe {n} {result.status}{detail}", n)
    return result


def reported_probe(native: int, usage: Usage | None, n: int) -> Probe:
    total = None if usage is None or usage.input_tokens is None else usage.input_tokens.value
    if total is None:
        raise VerificationIncomplete(f"probe {n}: the stream reported no input total (usage.prompt_tokens)", n)
    if usage.cached_input_tokens is None:
        raise VerificationIncomplete(f"probe {n}: the stream reported no cached token count", n)
    cached = usage.cached_input_tokens.value
    if cached > total:
        raise VerificationIncomplete(f"probe {n}: the server reported more reused tokens ({cached}) than its "
                                     f"input total ({total})", n)
    # prompt_n is the reported total minus the reused part: a difference, not a number the server
    # reports. prompt_n + cache_n is the server's reported input total.
    return Probe(native, total - cached, cached)
