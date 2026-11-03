"""Input-token estimates that need no tokenizer."""

from __future__ import annotations

from typing import Sequence

from chat_harness.domain import Exactness, Message, TokenCount

UTF8_BYTES = "utf8_bytes"


def utf8_bytes_estimate(messages: Sequence[Message]) -> TokenCount:
    """UTF-8 bytes of every message's role and content, labeled an estimate."""
    # UNVERIFIED: with a byte-level BPE tokenizer every token covers at least one
    # byte, so content tokens should not exceed this; chat-template tokens and
    # text normalization are not covered. Checked per binding by comparing with
    # provider-reported prompt tokens, which every attempt stores next to it.
    total = sum(len(m.role.value.encode("utf-8")) + len(m.content.encode("utf-8")) for m in messages)
    return TokenCount(total, UTF8_BYTES, Exactness.ESTIMATE)
