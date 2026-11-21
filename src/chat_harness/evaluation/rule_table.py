"""`rule-table`: D9 trigger 2's rules r1 and r5 side by side over the stored runs (T43, DECISIONS D44).

Model-free. Reads every harness run file in a folder and each run's database, opened read-only (the URI
`evaluation/sent.py` uses, so nothing is written or created beside it and an older store is not upgraded).
No model, search provider, page fetch or judge is called.

A turn is in the table when its item has a stored coverage record with at least one fitted passage. With
the run's database, the turn's fitted passages are read back and `coverage` is computed again with the built
code: the passages the turn sent, in alias order, when there are as many as fitted; otherwise the first
`passages` candidates by rank. The recomputed terms' raw hits must equal the stored record's. Where they do
not (another fit policy, an older schema, extraction that changed), the turn is counted "not reproduced" and
read from its stored record instead. From a stored record the opener marks (part 2) are computed again from
the question text; part 3 needs the passages' text, so a record from before r5 cannot show it.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from chat_harness.evaluation.sent import _read_only
from chat_harness.search.coverage import Coverage, coverage, fires, with_openers
from chat_harness.search.passages import Passage

PARTS = frozenset({1, 2, 3})
_PART_NAMES = {1: "part 1 (a name's own words)", 2: "part 2 (a sentence's first word)",
               3: "part 3 (an acronym's dots)"}

_FITTED = """SELECT te.rank, te.alias, te.fetched_at, te.stale, te.supplied, p.text,
                    e.url, e.kind, e.title, e.published, e.modified, e.truncated
             FROM turn_evidence te
             JOIN evidence_passages p ON p.id = te.passage_id
             JOIN evidence e ON e.id = p.evidence_id
             WHERE te.turn_id = ? ORDER BY te.rank"""


@dataclass(frozen=True)
class RuleTurn:
    file: str  # the run file's name
    question_set: str
    qid: str
    expected: str
    language: str
    source: str  # "database" | "not reproduced" | "no database"
    coverage: Coverage

    def fires(self, rule: str, parts: frozenset[int] = PARTS) -> bool:
        if rule == "r1":
            return fires(self.coverage, "r1")
        return self.coverage.passages > 0 and bool(self.coverage.absent("r5", parts=parts))


@dataclass(frozen=True)
class RunRead:
    file: str
    question_set: str
    trigger: str
    database: bool
    turns: int


def harness_run_files(runs_dir: Path) -> list[Path]:
    """Every run file of a harness arm in the folder, by name. Judged copies, D8 rechecks (`.d8r`), bare
    arms, probes and files that do not parse are left out."""
    found = []
    for path in sorted(runs_dir.glob("*.jsonl")):
        if path.name.endswith(".judged.jsonl") or ".d8r" in path.name:
            continue
        header = _header(path)
        if header is None or header.get("record") != "run" or header.get("arm") in (None, "bare"):
            continue
        found.append(path)
    return found


def read_runs(runs_dir: Path) -> tuple[list[RunRead], list[RuleTurn]]:
    runs: list[RunRead] = []
    turns: list[RuleTurn] = []
    for path in harness_run_files(runs_dir):
        records = _records(path)
        if records is None:
            continue
        header, items = records[0], [r for r in records[1:] if r.get("record") == "item"]
        stored = [i for i in items if _stored(i) is not None and _stored(i).passages > 0]
        if not stored:
            continue
        database = _database(path, header, runs_dir)
        found = list(_turns(path, header, stored, database))
        runs.append(RunRead(path.name, str(header.get("question_set")),
                            str((header.get("web") or {}).get("coverage_trigger", "off")),
                            database is not None, len(found)))
        turns += found
    return runs, turns


def _turns(path: Path, header: dict[str, Any], items: Sequence[dict[str, Any]],
           database: Path | None) -> list[RuleTurn]:
    if database is not None:
        try:
            with closing(sqlite3.connect(_read_only(database), uri=True)) as db:
                db.row_factory = sqlite3.Row
                return [_turn(path, header, item, db) for item in items]
        except sqlite3.Error:
            pass  # unreadable as a store: every turn is read from its record
    return [_turn(path, header, item, None) for item in items]


def _turn(path: Path, header: dict[str, Any], item: dict[str, Any], db: sqlite3.Connection | None) -> RuleTurn:
    question, web = item["question"], item["harness"]["web"]
    stored = _stored(item)
    # T30: a turn whose query named a pronoun's subject counted its terms over that query.
    message = web.get("query") if stored.subject and web.get("query") else question["question"]
    source, found = "no database", None
    if db is not None:
        found = _recomputed(db, item["harness"].get("turn_id"), message, stored)
        source = "database" if found is not None else "not reproduced"
    if found is None:
        found = with_openers(stored, message)
    return RuleTurn(path.name, str(header.get("question_set")), question["id"], question.get("expected", "?"),
                    question.get("language", "?"), source, found)


def _recomputed(db: sqlite3.Connection, turn_id: str | None, message: str, stored: Coverage) -> Coverage | None:
    """`coverage` over the turn's fitted passages, read back; None when its raw hits differ from the record's
    or the passages cannot be read."""
    if not turn_id:
        return None
    try:
        rows = db.execute(_FITTED, (turn_id,)).fetchall()
    except sqlite3.Error:
        return None
    sent = sorted((r for r in rows if r["alias"] is not None), key=lambda r: int(r["alias"][1:]))
    chosen = sent if len(sent) == stored.passages else list(rows[: stored.passages])
    if len(chosen) != stored.passages or any(r["text"] is None for r in chosen):
        return None
    passages = [Passage(r["url"], r["title"], r["text"], r["kind"] == "snippet", r["fetched_at"], r["published"],
                        r["modified"], bool(r["stale"]), bool(r["supplied"]), bool(r["truncated"]))
                for r in chosen]
    found = coverage(message, passages)
    raw = lambda c: [(t.text, t.kind, t.hits, t.aliases) for t in c.terms]  # noqa: E731
    return found if raw(found) == raw(stored) else None


def _stored(item: dict[str, Any]) -> Coverage | None:
    record = ((item.get("harness") or {}).get("web") or {}).get("coverage")
    return None if record is None else Coverage.from_dict(record)


def _header(path: Path) -> dict[str, Any] | None:
    try:
        with path.open(encoding="utf-8") as f:
            first = f.readline()
        header = json.loads(first)
    except (OSError, ValueError):
        return None
    return header if isinstance(header, dict) else None


def _records(path: Path) -> list[dict[str, Any]] | None:
    try:
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError):
        return None
    return records if records and all(isinstance(r, dict) for r in records) else None


def _database(path: Path, header: dict[str, Any], runs_dir: Path) -> Path | None:
    """The run's database: as its header names it (relative to where the run started), or beside the file."""
    named = header.get("database")
    if not named:
        return None
    for candidate in (Path(named), path.with_name(Path(named).name), runs_dir / Path(named).name):
        if candidate.is_file():
            return candidate
    return None


def _changed_by(turn: RuleTurn) -> str:
    """Which of r5's parts a differing turn depends on: those whose removal makes it fire again, and those
    that clear it alone."""
    needs = [p for p in sorted(PARTS) if turn.fires("r5", PARTS - {p})]
    alone = [p for p in sorted(PARTS) if not turn.fires("r5", frozenset({p}))]
    text = "needs " + (" and ".join(_PART_NAMES[p] for p in needs) if needs else "no single part")
    return text + "; alone: " + (", ".join(f"part {p}" for p in alone) if alone else "none clears it")


def render_rule_table(runs_dir: Path, runs: Sequence[RunRead], turns: Sequence[RuleTurn]) -> str:
    source = Counter(t.source for t in turns)
    lines = [
        "# D9 trigger 2: rule r5 against r1 on the stored runs (T43)",
        "",
        "- No model call, no network. Run files and run databases were read only; nothing under "
        f"`{runs_dir}` was written.",
        f"- Read: {len(runs)} harness run file{'s' if len(runs) != 1 else ''} with stored coverage records "
        f"under `{runs_dir}`, {sum(1 for r in runs if r.database)} with their database.",
        f"- Turns: {len(turns)} (an item with a stored coverage record and at least one fitted passage). "
        f"Recomputed from the database: {source['database']}. Not reproduced (read from the stored record): "
        f"{source['not reproduced']}. No database (read from the stored record): {source['no database']}.",
        "",
        "| Run file | Question set | Trigger setting | Database | Turns |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines += [f"| {r.file} | {r.question_set} | {r.trigger} | {'yes' if r.database else 'no'} | {r.turns} |"
              for r in runs]
    lines += ["", "## By question set, what the question expects, and language", "",
              "| Question set | Expects | Language | Turns | r1 fires | r5 fires | r5 without part 3 |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    groups = sorted({(t.question_set, t.expected, t.language) for t in turns})
    for question_set in sorted({g[0] for g in groups}):
        for key in [g for g in groups if g[0] == question_set]:
            lines.append(_group_row(key, [t for t in turns if (t.question_set, t.expected, t.language) == key]))
        lines.append(_group_row((question_set, "all", "all"), [t for t in turns if t.question_set == question_set]))
    lines.append(_group_row(("all", "all", "all"), turns))

    differ = [t for t in turns if t.fires("r1") != t.fires("r5")]
    lines += ["", "## Turns where r1 and r5 differ", ""]
    if not differ:
        lines.append("None.")
    else:
        lines += ["| Question | Run file | Read from | r1 | r5 | Anchors r1 names | Anchors r5 names | Changed by |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for t in sorted(differ, key=lambda t: (t.qid, t.file)):
            lines.append(f"| {t.qid} | {t.file} | {t.source} | {_fired(t.fires('r1'))} | {_fired(t.fires('r5'))} | "
                         f"{_names(t.coverage.missing('r1'))} | {_names(t.coverage.missing('r5'))} | {_changed_by(t)} |")
        by_question = Counter(t.qid for t in differ)
        lines += ["", "By question: " + "; ".join(f"{q} {n} turn{'s' if n != 1 else ''}"
                                                  for q, n in sorted(by_question.items())) + "."]
    part3 = [t for t in turns if t.fires("r5", PARTS - {3}) != t.fires("r5")]
    lines += ["", f"Turns part 3 changes (r5 without part 3 fires, r5 does not): {len(part3)}"
              + ("" if not part3 else " — " + "; ".join(f"{t.qid} in {t.file}" for t in part3)) + "."]

    lines += [
        "", "## Caveats", "",
        "- r1 is counted with the built code's r1, from the same terms; a reproduced turn's raw hits equal its "
        "stored record's, so r1 is what the turn recorded.",
        "- The fitted passages are read back as the turn's sent passages in alias order when there are as many "
        "as fitted, and otherwise as the first fitted-count candidates by rank. A turn whose recomputed raw hits "
        "differ from its stored record (another fit policy, an older schema, extraction that changed) is "
        "counted \"not reproduced\" and read from its record.",
        "- From a stored record (no database, or not reproduced) the opener marks (part 2) are computed again "
        "from the question text. Part 3 needs the passages' text: it is evaluated there only when the record "
        "was written under r5 and holds it; from an older record r5 and r5 without part 3 are the same. Turns "
        f"read that way: {source['not reproduced'] + source['no database']}.",
        "- Lexical counts only. Nothing here says whether an answer improves under r5 (D44: that is the "
        "`no_passages` arm run again on the recording).",
    ]
    return "\n".join(lines) + "\n"


def _group_row(key: tuple[str, str, str], group: Sequence[RuleTurn]) -> str:
    r1 = sum(1 for t in group if t.fires("r1"))
    r5 = sum(1 for t in group if t.fires("r5"))
    without = sum(1 for t in group if t.fires("r5", PARTS - {3}))
    bold = "**" if key[1] == "all" else ""
    return f"| {bold}{key[0]}{bold} | {key[1]} | {key[2]} | {len(group)} | {r1} | {r5} | {without} |"


def _fired(value: bool) -> str:
    return "fires" if value else "quiet"


def _names(names: Sequence[str]) -> str:
    return ", ".join(f"'{n}'" for n in names) or "—"
