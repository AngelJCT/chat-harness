"""Provider adapters."""

from __future__ import annotations

from typing import Mapping

import httpx

from chat_harness.config import Binding


def make_adapter(
    binding: Binding,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    environ: Mapping[str, str] | None = None,
):
    """The OpenAI-shaped adapter, with the llama-server extension when the binding enables it."""
    from chat_harness.providers.llama_server import LlamaServerAdapter
    from chat_harness.providers.openai_chat import OpenAIChatAdapter

    cls = LlamaServerAdapter if binding.llama_server is not None else OpenAIChatAdapter
    return cls(binding, transport=transport, environ=environ)
