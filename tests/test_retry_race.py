"""Separate processes contend for a stored turn's last attempt.

The pipes force both controllers to prepare from the same attempt count before
either dispatches. No sleeps or network server are needed. The transport is a
fixture by default; --binding=<name> opts into the configured live provider.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
import pytest

from chat_harness.config import Binding, load_config
from chat_harness.controller import Busy, Controller
from chat_harness.domain import AttemptCeilingReached
from chat_harness.providers import make_adapter
from chat_harness.storage.store import ConversationStore
from support import CountingTransport, fake_chat_server, make_binding


def controller(store, binding, live, *, fail=False):
    handler = (lambda r: httpx.Response(503, json={"error": {"message": "synthetic failure"}})) if fail else fake_chat_server()
    inner = httpx.AsyncHTTPTransport(retries=0) if live else httpx.MockTransport(handler)
    wire = CountingTransport(inner)
    ctl = Controller(store, {binding.name: binding}, make=lambda b: make_adapter(
        b, transport=wire, environ=None if live else {},
    ))
    return ctl, wire, inner


async def worker():
    options = json.loads(sys.stdin.readline())
    binding = Binding.model_validate(options["binding"])
    with ConversationStore.open(options["db"]) as store:
        ctl, wire, inner = controller(store, binding, options["live"])
        try:
            turn = await ctl.retry_turn(options["conversation"])
            print(json.dumps({"pid": os.getpid(), "prior": turn.attempts_used,
                              "ceiling": turn.budget.max_attempts}), flush=True)
            assert sys.stdin.readline().strip() == "dispatch"
            running = None
            try:
                running = ctl.start(turn)
                outcome = "accepted"
            except AttemptCeilingReached:
                outcome = "attempt_ceiling_reached"
            except Busy:
                outcome = "busy"
            print(json.dumps({"outcome": outcome}), flush=True)
            # Keep the successful reservation's owner alive until the other
            # process has attempted its dispatch. No provider request starts yet.
            assert sys.stdin.readline().strip() == "finish"
            if running is not None:
                await running.task
                assert running.error is None, running.error
            print(json.dumps({"outcome": outcome, "requests": wire.count,
                              "claimed": bool(ctl._claimed), "local_claim": ctl.pool.answer}), flush=True)
        finally:
            await ctl.shutdown()
            await inner.aclose()


@pytest.mark.anyio
@pytest.mark.parametrize("ceiling,refusal", [
    (2, "attempt_ceiling_reached"),
    pytest.param(3, "busy", marks=pytest.mark.skipif(os.name != "posix", reason="POSIX process liveness check")),
])
async def test_concurrent_retries_reserve_attempts_across_processes(tmp_path, request, ceiling, refusal):
    name = request.config.getoption("--binding")
    live = name is not None
    binding = (load_config(request.config.getoption("--harness-config")).binding(name)
               if live else make_binding())
    binding = binding.model_copy(update={"execution": binding.execution.model_copy(
        update={"max_attempts_per_turn": ceiling},
    )})
    path = tmp_path / "synthetic.db"
    with ConversationStore.open(path, synthetic=True) as store:
        cid = store.create_conversation(memory_enabled=False, web_mode="off").id
        ctl, wire, inner = controller(store, binding, live, fail=True)
        try:
            first = ctl.start(await ctl.new_turn(cid, "Reply with the word Blue.", binding.name))
            await first.task
            assert first.error is None, first.error
            record = store.last_turn(cid)
            assert record.attempts == wire.count == 1
        finally:
            await ctl.shutdown()
            await inner.aclose()

    # Changing the current profile must not raise this turn's frozen ceiling.
    binding = binding.model_copy(update={"execution": binding.execution.model_copy(
        update={"max_attempts_per_turn": 5},
    )})
    options = json.dumps({"db": str(path), "conversation": cid, "live": live,
                          "binding": binding.model_dump(mode="json")}).encode() + b"\n"
    timeout = max(30, binding.execution.attempt_deadline_s + 15)
    processes = []

    async def read(process):
        line = await asyncio.wait_for(process.stdout.readline(), timeout)
        assert line, (await process.stderr.read()).decode()
        return json.loads(line)

    try:
        for _ in range(2):
            process = await asyncio.create_subprocess_exec(
                sys.executable, str(Path(__file__).resolve()), "worker",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            processes.append(process)
            process.stdin.write(options)
            await process.stdin.drain()
        prepared = await asyncio.gather(*(read(p) for p in processes))
        assert len({p["pid"] for p in prepared} | {os.getpid()}) == 3
        assert [(p["prior"], p["ceiling"]) for p in prepared] == [(1, ceiling)] * 2

        for process in processes:
            process.stdin.write(b"dispatch\n")
            await process.stdin.drain()
        admissions = await asyncio.gather(*(read(p) for p in processes))
        finished = await asyncio.wait_for(asyncio.gather(
            *(p.communicate(b"finish\n") for p in processes),
        ), timeout)
        results = []
        for process, (out, err) in zip(processes, finished):
            assert process.returncode == 0, err.decode()
            results.append(json.loads(out))

        assert sorted(r["outcome"] for r in admissions) == ["accepted", refusal]
        assert sorted(r["requests"] for r in results) == [0, 1]
        assert all(not r["claimed"] and r["local_claim"] is None for r in results)
    finally:
        for process in processes:
            if process.returncode is None:
                process.kill()
        await asyncio.gather(*(p.wait() for p in processes))

    with ConversationStore.open(path) as store:
        final = store.get_turn(record.id)
        attempts = store.attempts(record.id)
        assert final.budget.max_attempts == ceiling
        assert final.attempts == len(attempts) == 2
        assert [a.seq for a in attempts] == [1, 2]
        assert all(a.status != "dispatched" for a in attempts)
        if not live:
            assert [a.status for a in attempts] == ["failed", "completed"]


if __name__ == "__main__":
    assert sys.argv[1:] == ["worker"]
    asyncio.run(worker())
