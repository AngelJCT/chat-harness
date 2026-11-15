"""The evaluation commands' work as async steps.

`run`, `probe` and `judge` each run one step in its own event loop; `row` runs a whole model's row in one
loop, while the llama-server it started keeps running. Both go through these functions, so a row's files are
the files the single commands write.

Harness arms run with the source guards on (T18's no-lookup note and unsent-link rule), as chat and serve do
(plan 2026-11-08: one turn path), and the header says so. Runs written before this have no `source_guards`
field; they ran with the guards off.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Sequence

from chat_harness.config import Binding, ContextSettings
from chat_harness.controller import Controller
from chat_harness.domain import ModelIdentity
from chat_harness.evaluation.judge import judge_header, judge_items
from chat_harness.evaluation.probe import check_counting, probe_header, run_probe
from chat_harness.evaluation.questions import Question
from chat_harness.evaluation.records import JsonlWriter
from chat_harness.evaluation.report import outcome
from chat_harness.evaluation.run import harness_header, run_bare, run_harness, run_header
from chat_harness.providers.base import ChatAdapter
from chat_harness.search.pipeline import WebSearch
from chat_harness.storage.store import ConversationStore

Progress = Callable[[int, dict[str, Any]], None]
Echo = Callable[[str], None]


def item_progress(total: int, stopped: list[dict], echo: Echo, warn: Echo) -> Progress:
    """The per-item line `run` prints; a `stopped` record is kept in `stopped` and reported."""

    def progress(done: int, record: dict[str, Any]) -> None:
        if record.get("record") == "stopped":
            stopped.append(record)
            warn(f"stopped after {record['items_done']} items: {record['detail']}")
            return
        echo(f"[{done}/{total}] {record['question']['id']} {record['status']} {record['wall_time_s']}s")

    return progress


async def probe_step(out: JsonlWriter, adapter: ChatAdapter, binding: Binding, *, run_id: str, sizes: Sequence[int],
                     repo_root: Path, echo: Echo) -> None:
    """T15: history packing cost on the binding's counter, with no generation and no search."""
    await adapter.prepare()
    identity = adapter.identity if binding.detects else None
    counting = await check_counting(adapter)
    out.write(probe_header(adapter, run_id=run_id, repo_root=repo_root, identity=identity, counting=counting,
                           sizes=list(sizes)))
    async for record in run_probe(adapter, sizes=list(sizes)):
        out.write(record)
        if record["record"] == "probe":
            echo(f"[{record['exchanges']} exchanges] {record['count_calls']} counter calls, {record['packing_s']}s, "
                 f"kept {record['exchanges_kept']}")
        else:
            echo(f"[monotonicity at {record['exchanges']}] binary {record['binary_k']} linear {record['linear_k']}"
                 f" ({'agree' if record['agree'] else 'DISAGREE'})")


async def bare_step(out: JsonlWriter, adapter: ChatAdapter, binding: Binding, questions: Sequence[Question],
                    header: dict[str, Any], progress: Progress) -> ModelIdentity | None:
    """The bare arm: each question alone. Returns the model it ran on (a detecting binding's)."""
    identity = None
    if binding.detects:
        await adapter.prepare()
        identity = adapter.identity
    out.write(run_header(adapter, **header, identity=identity))
    done = 0
    async for record in run_bare(adapter, questions, run_id=header["run_id"], identity=identity):
        out.write(record)
        done += record.get("record") == "item"
        progress(done, record)
    return identity


async def harness_step(out: JsonlWriter, store: ConversationStore, binding: Binding, web: WebSearch, arm: str,
                       questions: Sequence[Question], header: dict[str, Any], progress: Progress, *,
                       database: Path, make: Callable[[Binding], ChatAdapter] | None = None,
                       context: ContextSettings | None = None) -> ModelIdentity | None:
    """A harness arm through the controller, as chat sends a message (guards on). Returns the model it ran on.
    `context`: the `[context]` settings the arm runs under (T39's row arm); None is the defaults, which is what
    every arm ran under before. The header records them."""
    options: dict[str, Any] = {} if make is None else {"make": make}
    context = context or ContextSettings()
    controller = Controller(store, {binding.name: binding}, web=web, source_guards=True, context=context, **options)
    try:
        identity = None
        if binding.detects:
            await controller.prepare(binding.name)
            identity = controller.identity(binding.name)
        adapter = controller.adapter(binding.name)
        out.write({**run_header(adapter, **header, identity=identity),
                   **harness_header(adapter.binding, web.settings, database, web.library),
                   "context": context.model_dump(mode="json")})
        done = 0
        async for record in run_harness(controller, binding.name, arm, questions, identity=identity):
            out.write(record)
            done += record.get("record") == "item"
            progress(done, record)
        return identity
    finally:
        await controller.shutdown()


async def judge_step(out: JsonlWriter, adapter: ChatAdapter, header: dict[str, Any], items: Sequence[dict[str, Any]],
                     echo: Echo) -> None:
    out.write(header)
    out.write(judge_header(adapter, header))
    done = 0
    async for record in judge_items(adapter, items, run_id=header["run_id"]):
        out.write(record)
        done += 1
        echo(f"[{done}/{len(items)}] {record['question']['id']} {outcome(record)}")
