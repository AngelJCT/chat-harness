"""The one local generation pool (D3: no pools beyond one local semaphore).

An answer holds it for its whole turn; a second answer is refused at once
(Busy). Maintenance (T10a) holds it for one call at a time, and takes it only
while no answer holds it or waits for it. An answer that arrives during a
maintenance call waits for that call to end, then takes the pool before
maintenance can start another. Verify counting (T13a) holds it for its two
probes, only when nothing else holds it or waits for it, and refuses
otherwise; while it holds the pool, an answer is refused at once and
maintenance starts no call. Loading a model (T13b) holds it the same way,
from stopping the old server until the new one reports its model.

With `[web] release_model` (T28, plan 2026-11-08 step 8.1) an answer lends
the pool while its turn searches and reads: another conversation's answer may
take it, and the first takes it back, waiting if it must, before its context
is fitted. While it is lent, maintenance starts no call and Verify counting
and a model load are refused, so the lender never waits for work that
started because of the loan, and the model it was prepared for is not
replaced by this process.

Coordinated within one process only: two processes on the same llama-server
do not see each other's pool.
"""

from __future__ import annotations

import asyncio
from typing import Callable

from chat_harness.domain import HarnessError


class Busy(HarnessError):
    pass


class LocalPool:
    def __init__(self) -> None:
        self.answer: str | None = None  # the conversation whose answer holds the pool
        self._maintenance: asyncio.Future[None] | None = None  # set while a maintenance call holds it
        self._waiting = 0  # answers waiting for a maintenance call to end
        self._on_free: list[Callable[[], None]] = []
        self.verifying: str | None = None  # the binding whose counting is being verified
        self.loading: str | None = None  # what a model load is doing, e.g. "loading B.gguf"
        self._lent: set[str] = set()  # conversations whose turn lent the pool for its web work (T28)
        self._returning: list[asyncio.Future[None]] = []  # lenders waiting to take the pool back

    @property
    def maintenance_holds(self) -> bool:
        return self._maintenance is not None

    @property
    def answers_waiting(self) -> int:
        return self._waiting

    def on_free(self, callback: Callable[[], None]) -> None:
        """Called whenever the pool may have become free for maintenance."""
        self._on_free.append(callback)

    async def claim_answer(self, conversation_id: str) -> None:
        """Hold the pool for an answer, after the current maintenance call if one runs."""
        self._refuse_if_answering()
        if self._returning:  # T28: a turn back from its web work is next
            raise Busy("the local generation pool is busy: a turn that finished its web search is next")
        while self._maintenance is not None:
            self._waiting += 1
            try:
                await asyncio.shield(self._maintenance)
            finally:
                self._waiting -= 1
            self._refuse_if_answering()  # another answer that waited took it first
        self.answer = conversation_id

    def release_answer(self, conversation_id: str) -> None:
        lent = conversation_id in self._lent
        self._lent.discard(conversation_id)  # a turn refused or cancelled during its web work
        if self.answer == conversation_id:
            self.answer = None
            self._notify()
        elif lent:
            self._notify()

    @property
    def lent(self) -> bool:
        return bool(self._lent)

    def lend(self, conversation_id: str) -> None:
        """The answer that holds the pool gives it up for its turn's web work (T28)."""
        if self.answer != conversation_id:
            return
        self._lent.add(conversation_id)
        self.answer = None
        self._notify()  # another answer may take it; maintenance may not (`try_maintenance`)

    async def take_back(self, conversation_id: str, waiting: Callable[[], None] | None = None) -> bool:
        """The lender holds the pool again, after whatever took it meanwhile. Returns whether it waited;
        `waiting` is called once before the first wait."""
        if conversation_id not in self._lent:
            return False
        waited = False
        while self.answer is not None or self._maintenance is not None or self.verifying or self.loading:
            if not waited and waiting is not None:
                waiting()
            waited = True
            again = asyncio.get_running_loop().create_future()
            self._returning.append(again)
            try:
                await again
            finally:
                if again in self._returning:
                    self._returning.remove(again)
        self._lent.discard(conversation_id)
        self.answer = conversation_id
        return waited

    def try_maintenance(self) -> bool:
        """Hold the pool for one maintenance call, only if no answer holds it or waits for it."""
        if (self.answer is not None or self._waiting or self._maintenance is not None or self.verifying
                or self.loading or self._lent):
            return False
        self._maintenance = asyncio.get_running_loop().create_future()
        return True

    def release_maintenance(self) -> None:
        done, self._maintenance = self._maintenance, None
        if done is not None and not done.done():
            done.set_result(None)
        self._notify()

    def claim_verification(self, binding_name: str) -> None:
        """Hold the pool for Verify counting, refused while anything holds it or waits for it."""
        if self.verifying is not None:
            raise Busy(f"the local generation pool is busy verifying counting on {self.verifying}")
        self._refuse_if_answering()
        self._refuse_if_lent()
        if self._maintenance is not None or self._waiting:
            raise Busy("the local generation pool is busy with a maintenance call")
        self.verifying = binding_name

    def release_verification(self) -> None:
        if self.verifying is not None:
            self.verifying = None
            self._notify()

    def claim_load(self, what: str) -> None:
        """Hold the pool to load a model (or stop a server), refused while anything holds it or waits for it."""
        self._refuse_if_answering()
        self._refuse_if_lent()
        if self._maintenance is not None or self._waiting:
            raise Busy("the local generation pool is busy with a maintenance call")
        self.loading = what

    def release_load(self) -> None:
        if self.loading is not None:
            self.loading = None
            self._notify()

    def _refuse_if_answering(self) -> None:
        if self.answer is not None:
            raise Busy(f"the local generation pool is busy with conversation {self.answer}")
        if self.verifying is not None:
            raise Busy(f"the local generation pool is busy verifying counting on {self.verifying}")
        if self.loading is not None:
            raise Busy(f"the local generation pool is busy {self.loading}")

    def _refuse_if_lent(self) -> None:
        if self._lent:
            raise Busy("the local generation pool is waiting for a turn that is searching the web "
                       f"(conversation {sorted(self._lent)[0]})")

    def _notify(self) -> None:
        for again in self._returning:
            if not again.done():
                again.set_result(None)
        for callback in self._on_free:
            callback()
