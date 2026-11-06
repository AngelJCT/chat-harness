"""Small in-process LRU caches with explicit retained-payload bounds.

The byte budget is supplied by the caller and counts retained payload, not
Python object overhead or process RSS. The entry bound also limits overhead.
There are no awaits: callers on the event loop update both bounds together.
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Callable, Generic, TypeVar

K = TypeVar("K")
V = TypeVar("V")


def text_bytes(*values: str | None) -> int:
    return sum(len(value.encode("utf-8")) for value in values if value is not None)


class BoundedCache(Generic[K, V]):
    def __init__(self, *, max_entries: int, max_bytes: int) -> None:
        if max_entries < 0 or max_bytes < 0:
            raise ValueError("cache bounds must be nonnegative")
        self.max_entries, self.max_bytes = max_entries, max_bytes
        self.payload_bytes = 0
        self._items: OrderedDict[K, tuple[V, int]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._items)

    def get(self, key: K) -> V | None:
        item = self._items.get(key)
        if item is None:
            return None
        self._items.move_to_end(key)
        return item[0]

    def put(self, key: K, value: V, *, size: int) -> None:
        if size < 0:
            raise ValueError("cache payload size must be nonnegative")
        self.discard(key)
        # The caller still owns the current result. An oversized replacement
        # must not leave an older version cached or evict unrelated entries.
        if not self.max_entries or not self.max_bytes or size > self.max_bytes:
            return
        while self._items and (len(self._items) >= self.max_entries
                               or self.payload_bytes + size > self.max_bytes):
            _, (_, removed) = self._items.popitem(last=False)
            self.payload_bytes -= removed
        self._items[key] = (value, size)
        self.payload_bytes += size

    def discard(self, key: K) -> None:
        item = self._items.pop(key, None)
        if item is not None:
            self.payload_bytes -= item[1]

    def prune(self, expired: Callable[[V], bool]) -> None:
        for key, (value, _) in list(self._items.items()):
            if expired(value):
                self.discard(key)
