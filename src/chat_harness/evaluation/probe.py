"""The packing probe (T15): what history packing costs as a conversation grows, with no generation.

`pack_context` needs only a counter and a policy, so the probe calls it with
the binding's real `count_input` and synthetic histories of N exchanges, for
each N in PROBE_SIZES, and records how many counts it made and how long they
took. The D12 arms cannot show this: every question there is a fresh
conversation, so the history loop never runs.

Once per run, at the largest N whose history did not all fit (or the largest
N), the pre-T14 linear loop runs with the same counter and its k is recorded
beside the binary search's. That is the live check of T14's `# UNVERIFIED:`
assumption that counts do not decrease as exchanges are added; disagreement
is a result to report, not a failure.

Zero generative dispatches and zero search requests. The texts are synthetic
and fixed; nothing personal, and no web.
"""

from __future__ import annotations

import datetime as dt
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, AsyncIterator, Mapping, Sequence

from chat_harness.context import Counter, Exchange, pack_context
from chat_harness.domain import ConfigError, ContextPolicy, Exactness, Message, ModelIdentity, Role
from chat_harness.evaluation.counting import CountingProbe
from chat_harness.evaluation.records import count_to_dict, harness_revision, identity_fields, launch_fields
from chat_harness.providers.base import ChatAdapter

PROBE_SIZES = (0, 5, 10, 20, 40, 80)  # exchanges of history; a policy choice, not a measurement
CURRENT = "Given everything above, what would you check first, and why?"
# Fixed synthetic exchanges, English and Spanish, about forty words each. They cycle to fill a history.
_EXCHANGES = (
    ("How do I keep a sourdough starter active through a cold week without feeding it twice a day?",
     "Keep it in the refrigerator and feed it once, with equal weights of flour and water, after letting it warm "
     "for an hour. Expect slower rising and a sharper smell; a gray liquid on top is normal and can be stirred in."),
    ("¿Cómo preparo el huerto antes de las lluvias de temporada sin perder la capa superior del suelo?",
     "Cubre las camas con hojas secas o paja, siembra una cobertura de leguminosas en las zonas vacías y evita "
     "voltear la tierra. Los canales poco profundos entre camas desvían el exceso de agua sin arrastrar el suelo."),
    ("What is a sensible way to label jars so I can still read them after a year in the pantry?",
     "Write the contents and the month on masking tape with a pencil, then cover the tape with clear packing tape. "
     "Pencil does not fade or smear, and the second layer keeps steam and oil off the label."),
    ("¿Qué revisión mensual le haría a una bicicleta que uso para ir al trabajo bajo lluvia?",
     "Limpia y lubrica la cadena, revisa el desgaste de las pastillas de freno, comprueba la presión de las ruedas "
     "y aprieta los tornillos del portaequipajes. Cada tres meses, revisa también los cables y las fundas."),
)


def synthetic_history(n: int) -> list[Exchange]:
    """N exchanges of the fixed synthetic texts, numbered so no two are identical."""
    history = []
    for i in range(n):
        question, answer = _EXCHANGES[i % len(_EXCHANGES)]
        history.append((Message(Role.USER, f"({i + 1}) {question}"), Message(Role.ASSISTANT, answer)))
    return history


async def linear_k(count: Counter, policy: ContextPolicy, history: Sequence[Exchange], current: str) -> int:
    """The pre-T14 history loop: count k = 1, 2, ... exchanges in full until the first that does not fit."""
    tail = (Message(Role.USER, current),)
    kept = 0
    for k in range(1, len(history) + 1):
        candidate = tuple(m for exchange in history[-k:] for m in exchange) + tail
        if (await count(candidate)).value > policy.soft_input_allowance:
            break
        kept = k
    return kept


def probe_header(
    adapter: ChatAdapter, *, run_id: str, repo_root: Path, identity: ModelIdentity | None, counting: dict[str, Any],
    sizes: Sequence[int], model_launch: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    binding = adapter.binding
    model = identity_fields(identity)
    if model is not None:  # plan step 1.2, as in a run header
        model["launch"] = launch_fields(getattr(adapter, "last_props", None))
        model.update(model_launch or {})  # T26: a row's launch arguments, as in a run header
    return {
        "record": "probe_run",
        "kind": "packing",
        "run_id": run_id,
        "binding": binding.name,
        "model_id": binding.model.model_id,
        "model": model,
        "endpoint": adapter.capabilities().endpoint,
        "context_policy": asdict(binding.context_policy()),
        "counting": counting,
        "sizes": list(sizes),
        "harness": harness_revision(repo_root),
        "started_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "note": ("packing_s and counting_s are client-side monotonic-clock differences. Counter calls and counting "
                 "HTTP requests are recorded separately. The tokenizer cache is left in place, so preflight and "
                 "earlier passes can supply hits to later passes. Preflight requests are outside the table. "
                 "The probe makes zero generative dispatches and zero search requests."),
    }


async def check_counting(adapter: ChatAdapter) -> dict[str, Any]:
    """One count of the current message: the method and exactness the probe will run under. Refuses a binding
    whose counting is unavailable."""
    count = await adapter.count_input((Message(Role.USER, CURRENT),))
    if count.exactness is Exactness.UNAVAILABLE or count.value is None:
        raise ConfigError(f"binding {adapter.binding.name!r}: input counting is unavailable ({count.method}); "
                          "the probe measures counting, so there is nothing to run")
    return {"method": count.method, "exactness": str(count.exactness)}


async def run_probe(
    adapter: ChatAdapter, *, sizes: Sequence[int] = PROBE_SIZES, current: str = CURRENT,
) -> AsyncIterator[dict[str, Any]]:
    policy = adapter.binding.context_policy()
    counter = CountingProbe(adapter)
    kept_at: dict[int, int] = {}
    left_out_at: dict[int, int] = {}
    for n in sizes:
        history = synthetic_history(n)
        counter.reset()
        started = time.monotonic()
        pack = await pack_context(counter, policy, system=None, history=history, current=current)
        elapsed = time.monotonic() - started
        kept_at[n], left_out_at[n] = pack.exchanges, pack.left_out
        yield {
            "record": "probe",
            "exchanges": n,
            "packing_s": round(elapsed, 3),
            **counter.fields(),
            "exchanges_kept": pack.exchanges,
            "left_out": pack.left_out,
            "input_count": count_to_dict(pack.input_count),
            "soft_input_allowance": policy.soft_input_allowance,
            "hard_input_allowance": policy.hard_input_allowance,
        }
    if not sizes:
        return
    # The monotonicity check: where the history did not all fit, the linear loop's k must equal the search's.
    at = max((n for n in sizes if left_out_at[n]), default=max(sizes))
    counter.reset()
    started = time.monotonic()
    linear = await linear_k(counter, policy, synthetic_history(at), current)
    yield {
        "record": "monotonicity",
        "exchanges": at,
        "binary_k": kept_at[at],
        "linear_k": linear,
        "agree": linear == kept_at[at],
        **{f"linear_{key}": value for key, value in counter.counts().items()},
        "linear_s": round(time.monotonic() - started, 3),
        "note": ("linear_k is the pre-T14 loop's result with the same counter; a disagreement means the count was "
                 "not non-decreasing in k for this tokenizer, and the search stopped at a smaller k that fits"),
    }
