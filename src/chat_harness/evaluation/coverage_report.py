"""`coverage-report`: the key-term coverage of a harness run's sent passages, per D12 category (T19 Stage A).

The table D9 trigger 2's threshold is set from. Input: a harness-arm run (or its judged file) and the
run's database, which holds the passages each turn sent. Output: Markdown. No model call, no network.

An item recorded before Stage A has no `coverage` in its web record; the report recomputes it from the
stored passages and the stored message with the same functions, and says so. An item whose web work did
not run (Auto skipped, or Web Off) has no coverage and is counted apart. An item that sent no passage
(D9 trigger 1) is also counted apart: every anchor is trivially missing there, which says nothing about
trigger 2.

The candidate rules are candidates for the table, not a choice: the report shows how many items of each
category each would fire on. They are design choices, as are the kinds of terms (search/coverage.py).
A run is one model; rows from two runs are never combined here.
"""

from __future__ import annotations

import statistics
from collections import Counter
from dataclasses import dataclass, replace
from typing import Any, Callable, Sequence

from chat_harness.evaluation.report import d8_rules, model_file, outcome
from chat_harness.search.coverage import Coverage, Term, coverage
from chat_harness.search.passages import origins
from chat_harness.storage.store import ConversationStore

CATEGORIES = ("stable", "time_sensitive", "unanswerable", "false_premise")


def _multi_token(term: Term) -> bool:
    return term.kind == "name" and " " in term.text


def _missing(c: Coverage, test: Callable[[Term], bool]) -> bool:
    return any(t.hits == 0 and test(t) for t in c.terms)


RULES: tuple[tuple[str, str, Callable[[Coverage], bool]], ...] = (
    ("r1", "any anchor missing", lambda c: c.anchors_missing >= 1),
    ("r2", "every anchor missing", lambda c: c.anchors > 0 and c.anchors_missing == c.anchors),
    ("r3", "a quoted phrase or a multi-token name missing",
     lambda c: _missing(c, lambda t: t.kind == "quoted" or _multi_token(t))),
    ("r4", "r3, or a number missing",
     lambda c: _missing(c, lambda t: t.kind in ("quoted", "number") or _multi_token(t))),
)


@dataclass(frozen=True)
class Row:
    item: dict[str, Any]
    coverage: Coverage | None  # None: nothing to measure (see `apart`)
    recomputed: bool  # computed here from stored passages, not read from the record
    apart: str | None  # why the item is outside the table: "no web work" | "no passages" | "not stored"

    @property
    def category(self) -> str:
        return self.item["question"]["category"]

    @property
    def label(self) -> str | None:
        return outcome(self.item) if "judge" in self.item else None


def reads_store(item: dict[str, Any]) -> bool:
    """Whether `coverage_rows` reads the run's database for this item: it had web work and recorded no coverage."""
    web = (item.get("harness") or {}).get("web")
    return web is not None and web.get("from_sources") is not None and web.get("coverage") is None


def coverage_rows(items: Sequence[dict[str, Any]], store: ConversationStore | None) -> list[Row]:
    """One row per item, reading recorded coverage or recomputing it from the run's database. `store` may be
    None when no item `reads_store`."""
    rows = []
    for item in items:
        harness = item.get("harness") or {}
        web = harness.get("web")
        if web is None or web.get("from_sources") is None:
            rows.append(Row(item, None, False, "no web work"))
            continue
        recorded = web.get("coverage")
        if recorded is not None:
            c = Coverage.from_dict(recorded)
            rows.append(Row(item, c, False, "no passages" if c.passages == 0 else None))
            continue
        sent = store.turn_sources(harness["turn_id"])
        message = store.get_turn(harness["turn_id"]).user_text
        if message is None or (web.get("passages_sent") and len(sent) != web["passages_sent"]):
            rows.append(Row(item, None, False, "not stored"))
            continue
        passages = [s.passage for s in sent]
        c = replace(coverage(message, passages), sites=tuple(dict.fromkeys(origins(passages))))  # as a turn records
        rows.append(Row(item, c, True, "no passages" if c.passages == 0 else None))
    return rows


def _pct(hits: int, total: int) -> str:
    return f"{hits}/{total}" + (f" ({100 * hits / total:.0f}%)" if total else "")


def _anchor_cells(rows: Sequence[Row]) -> list[str]:
    """Items, median anchors, anchors-missing distribution (0 / 1 / 2+), and the share of items missing a
    quoted phrase, a multi-token name, a single-token name, a number."""
    covs = [r.coverage for r in rows if r.coverage is not None]
    n = len(covs)
    if not n:
        return ["0"] + ["—"] * 7
    missing = Counter(min(c.anchors_missing, 2) for c in covs)
    share = lambda test: _pct(sum(1 for c in covs if _missing(c, test)), n)  # noqa: E731
    return [
        str(n),
        str(statistics.median(c.anchors for c in covs)),
        f"{missing[0]} / {missing[1]} / {missing[2]}",
        share(lambda t: t.kind == "quoted"),
        share(_multi_token),
        share(lambda t: t.kind == "name" and " " not in t.text),
        share(lambda t: t.kind == "number"),
        _pct(sum(1 for c in covs if c.anchors == 0), n),
    ]


_ANCHOR_HEAD = ("| {} | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | "
                "Single name missing | Number missing | No anchors |")
_ANCHOR_RULE = "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"


def _term_line(c: Coverage) -> str:
    anchors = sorted((t for t in c.terms if t.kind != "word"), key=lambda t: t.hits)
    if not anchors:
        return "no anchors"
    return "; ".join(f"'{t.text}' {t.hits}/{c.passages}" for t in anchors)


def render_coverage(run: dict[str, Any], rows: Sequence[Row]) -> str:
    file = model_file(run)
    inside = [r for r in rows if r.apart is None]
    apart = Counter(r.apart for r in rows if r.apart is not None)
    recomputed = sum(1 for r in rows if r.recomputed)
    judged = any(r.label is not None for r in rows)
    fired = Counter(r.coverage.trigger.form for r in rows if r.coverage is not None and r.coverage.trigger is not None)
    lines = [
        f"# Key-term coverage — {run['binding']} — {run['arm']}" + (f" — {file}" if file else ""),
        "",
        f"- Run `{run['run_id']}` · model `{run['model_id']}`" + (f" · file {file}" if file else "")
        + f" · harness commit {run['harness']['commit']} (dirty: {run['harness']['dirty']}) · D8 rules {d8_rules(run)}",
        f"- Question set `{run['question_set']}` ({run['questions']} questions) · started {run['started_at']}",
        f"- Items in the table: {len(inside)} (web work ran and at least one passage was sent). Apart: "
        + (", ".join(f"{n} {why}" for why, n in sorted(apart.items())) or "none") + ".",
        "- D9 trigger 2 (Stage B, D29): " + (", ".join(f"fired on {n} item{'s' if n != 1 else ''} ({form})"
                                                for form, n in sorted(fired.items())) or "did not fire, or was off")
        + ". The candidate-rule counts below are what each rule would fire on. r1 was D29's rule; the rule in force is r5 (D44), "
        "which `rule-table` counts beside r1.",
        f"- Coverage {'recomputed' if recomputed else 'read from the records'}"
        + (f" for {recomputed} of {len(rows)} items from the stored passages and messages, with the same functions a "
           "turn records with today (the run predates T19 Stage A)." if recomputed else " as each turn stored it."),
        "- Coverage is lexical: a term 'in' a passage is a whole-word (or whole-phrase, or equal-value number) match "
        "on the title, dates line and text the model saw. Anchors are quoted phrases, names and numbers; other "
        "content words are recorded but not counted here. No threshold is applied: the candidate rules below show "
        "what each would fire on, and D9 trigger 2's rule is Angel's decision from these tables (T19, proposed D29).",
        "",
        "## By category",
        "",
        _ANCHOR_HEAD.format("Category"),
        _ANCHOR_RULE,
    ]
    for category in CATEGORIES:
        group = [r for r in inside if r.category == category]
        lines.append(f"| {category} | " + " | ".join(_anchor_cells(group)) + " |")
    lines.append(f"| all | " + " | ".join(_anchor_cells(inside)) + " |")

    if judged:
        labels = sorted({r.label for r in inside if r.label is not None})
        lines += ["", "## By judge label", "", _ANCHOR_HEAD.format("Label"), _ANCHOR_RULE]
        for label in labels:
            group = [r for r in inside if r.label == label]
            lines.append(f"| {label} | " + " | ".join(_anchor_cells(group)) + " |")
    else:
        lines += ["", "## By judge label", "", "The run is not judged; `judge` it and rerun on the judged file."]

    lines += ["", "## Candidate rules: items each would fire on", "",
              "| Rule | " + " | ".join(CATEGORIES) + " | all |",
              "| --- | " + " | ".join("---" for _ in CATEGORIES) + " | --- |"]
    for name, meaning, test in RULES:
        cells = []
        for category in (*CATEGORIES, None):
            group = [r for r in inside if category is None or r.category == category]
            fired = sum(1 for r in group if r.coverage is not None and test(r.coverage))
            cells.append(_pct(fired, len(group)))
        lines.append(f"| {name}: {meaning} | " + " | ".join(cells) + " |")

    lines += ["", "## Unanswerable and false-premise items", "",
              "| Item | Label | Passages | Anchors (hits/passages, fewest first) |", "| --- | --- | --- | --- |"]
    for r in rows:
        if r.category in ("unanswerable", "false_premise"):
            lines.append(_item_row(r))

    lines += ["", "## Stable and time-sensitive items with a missing anchor", "",
              "| Item | Label | Passages | Anchors (hits/passages, fewest first) |", "| --- | --- | --- | --- |"]
    flagged = [r for r in inside if r.category in ("stable", "time_sensitive")
               and r.coverage is not None and r.coverage.anchors_missing]
    lines += [_item_row(r) for r in flagged] or ["| none | | | |"]
    return "\n".join(lines) + "\n"


def _item_row(r: Row) -> str:
    label = r.label if r.label is not None else "not judged"
    if r.coverage is None:
        return f"| {r.item['question']['id']} | {label} | — | {r.apart} |"
    detail = _term_line(r.coverage) + (" *(recomputed)*" if r.recomputed else "")
    if r.coverage.trigger is not None:
        detail += f" → **fired** ({r.coverage.trigger.form})"
    if r.apart == "no passages":
        detail = "no passages sent (D9 trigger 1): " + detail
    return f"| {r.item['question']['id']} | {label} | {r.coverage.passages} | {detail} |"
