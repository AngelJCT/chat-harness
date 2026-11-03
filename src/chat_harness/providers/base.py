"""The adapter contract every provider implementation satisfies."""

from __future__ import annotations

from typing import Protocol, Sequence

from chat_harness.attempt import AttemptStream
from chat_harness.config import Binding
from chat_harness.domain import CapabilityReport, ChatRequest, Message, TokenCount


class ChatAdapter(Protocol):
    binding: Binding

    def capabilities(self) -> CapabilityReport: ...

    async def prepare(self) -> list[str]:
        """Check the server before a session. Returns notes to show; raises when it cannot be used."""
        ...

    async def count_input(self, messages: Sequence[Message]) -> TokenCount:
        """Count the assembled input. Request-level inputs that affect the count
        (schemas, tools, thinking) are refused by adapters that do not count them."""
        ...

    def start(self, request: ChatRequest) -> AttemptStream:
        """Validate and prepare one attempt. Raises CapabilityError before dispatch."""
        ...
