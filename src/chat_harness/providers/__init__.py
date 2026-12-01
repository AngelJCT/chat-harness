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
    """The OpenAI-shaped adapter, with the llama-server extension or the MLX one (T47a) when the binding
    enables it."""
    from chat_harness.providers.llama_server import LlamaServerAdapter
    from chat_harness.providers.mlx_server import MlxServerAdapter
    from chat_harness.providers.openai_chat import OpenAIChatAdapter

    if binding.runtime == "lamq":
        from chat_harness.providers.lamq import LamqAdapter
        return LamqAdapter(binding, transport=transport, environ=environ)
    if binding.mlx is not None:
        cls = MlxServerAdapter
    else:
        cls = LlamaServerAdapter if binding.llama_server is not None else OpenAIChatAdapter
    return cls(binding, transport=transport, environ=environ)
