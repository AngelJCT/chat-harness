"""D8 flag labels for a harness-arm run (E2): the input to the digits-only false-flag rate.

`flags` writes two files beside the run:
- `<run>.flags.toml`, meant to be committed: one entry per unsupported or
  uncited flag. Its verdict stays "unlabeled" until Angel sets "correct_flag"
  or "false_flag". It holds the answer's own sentence and the flag's detail,
  never passage text.
- `<run>.flags-review.md`, gitignored: each flag with the whole answer and the
  text the model saw for each source the sentence cites, read from the run's
  database.

Unknown-citation flags are not labeled: they state a fact (the alias was not
sent). The report refuses a labels file that does not match its run.

For a run made by `recheck` (T8b), a flag with the same question, kind, and
sentence as a labeled flag of the source run starts with that verdict, and its
note says it was carried over.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any, Iterator, Sequence

from chat_harness.domain import ConfigError
from chat_harness.storage.evidence import seen
from chat_harness.storage.store import ConversationStore

LABELED_KINDS = ("unsupported", "uncited")
VERDICTS = ("unlabeled", "correct_flag", "false_flag")
LABELS_SUFFIX = ".flags.toml"
REVIEW_SUFFIX = ".flags-review.md"


def flags_of(items: Sequence[dict[str, Any]]) -> Iterator[tuple[str, dict[str, Any], dict[str, Any]]]:
    """(flag id, item, flag) for every labeled-kind flag; the id is `<question id>#<flag number in its check>`."""
    for item in items:
        check = (item.get("harness") or {}).get("check")
        if check is None or item["status"] != "completed":
            continue
        for number, flag in enumerate(check["flags"], 1):
            if flag["kind"] in LABELED_KINDS:
                yield f"{item['question']['id']}#{number}", item, flag


def sentence(item: dict[str, Any], flag: dict[str, Any]) -> str:
    return item["text"][flag["start"]:flag["end"]]


def cited(item: dict[str, Any], flag: dict[str, Any]) -> list[dict[str, Any]]:
    """The citations inside a flagged span."""
    return [c for c in item["harness"]["citations"] if flag["start"] <= c["start"] < flag["end"]]


def _toml_string(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)  # a JSON string is a valid TOML basic string


Carried = dict[tuple[str, str, str], tuple[str, str]]  # (question id, kind, sentence) -> (verdict, note)


def carried_labels(path: Path, run_id: str) -> Carried:
    """The labeled flags of a rechecked run's source (T8b), keyed so an identical flag keeps its verdict."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if data.get("run_id") != run_id:
        raise ConfigError(f"{path} labels run {data.get('run_id')!r}, not the source run {run_id!r}")
    return {(e["id"].rsplit("#", 1)[0], e["kind"], e["sentence"]): (e["verdict"], e.get("note", ""))
            for e in data.get("flag", []) if e.get("verdict") in VERDICTS[1:]}


def labels_skeleton(run: dict[str, Any], items: Sequence[dict[str, Any]], carried: Carried | None = None) -> str:
    lines = [
        f"# D8 flag labels for run {run['run_id']} ({run['arm']} arm, {run['binding']}).",
        '# Set each verdict to "correct_flag" (the flag is right) or "false_flag": for unsupported, the',
        "# cited text does support the sentence's numbers; for uncited, the sentence is not really uncited",
        f"# (the splitter cut it wrongly). The passages are in the gitignored review file ending {REVIEW_SUFFIX}.",
        f"run_id = {_toml_string(run['run_id'])}",
        "",
    ]
    for flag_id, item, flag in flags_of(items):
        text = sentence(item, flag)
        verdict, note = "unlabeled", ""
        if carried and (kept := carried.get((item["question"]["id"], flag["kind"], text))):
            verdict, note = kept[0], f"carried over from run {run['rechecked_from']}: {kept[1]}".rstrip(": ")
        lines += [
            "[[flag]]",
            f"id = {_toml_string(flag_id)}",
            f"kind = {_toml_string(flag['kind'])}",
            f"sentence = {_toml_string(text)}",
            f"detail = {_toml_string(flag['detail'])}",
            f"verdict = {_toml_string(verdict)}",
            f"note = {_toml_string(note)}",
            "",
        ]
    return "\n".join(lines)


def review(run: dict[str, Any], items: Sequence[dict[str, Any]], store: ConversationStore) -> str:
    """Each flag with its answer and the text the model saw for the current-turn sources it cites."""
    lines = [f"# D8 flag review — run {run['run_id']}", "",
             "Contains fetched page text. Gitignored; do not commit.", ""]
    for flag_id, item, flag in flags_of(items):
        h = item["harness"]
        lines += [f"## {flag_id} — {flag['kind']}", "", f"Question: {item['question']['question']}", "",
                  f"Flagged: {sentence(item, flag)}", "", f"Detail: {flag['detail']}", "", "Answer:", "",
                  *(f"> {line}" for line in item["text"].splitlines()), ""]
        stored = {s.alias: s for s in store.turn_sources(h["turn_id"])}
        for citation in cited(item, flag):
            label = citation["alias"] if citation["status"] == "current" else f"t{citation['turn']}:{citation['alias']}"
            source = stored.get(citation["alias"]) if citation["status"] == "current" else None
            if source is None:
                lines += [f"### {label} — {citation['status']}: not in this turn's prompt", ""]
                continue
            lines += [f"### {label} — {source.passage.url}", "", "```", seen(source.passage), "```", ""]
    return "\n".join(lines)


def load_labels(path: Path, run: dict[str, Any], items: Sequence[dict[str, Any]]) -> dict[str, str]:
    """Verdict per flag id. Refuses a file that does not match this run's flags."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    if data.get("run_id") != run["run_id"]:
        raise ConfigError(f"{path} labels run {data.get('run_id')!r}, not {run['run_id']!r}")
    expected = {flag_id: (flag["kind"], sentence(item, flag)) for flag_id, item, flag in flags_of(items)}
    verdicts: dict[str, str] = {}
    for entry in data.get("flag", []):
        flag_id = entry.get("id")
        if flag_id not in expected or (entry.get("kind"), entry.get("sentence")) != expected[flag_id]:
            raise ConfigError(f"{path}: flag {flag_id!r} does not match a flag of this run")
        if entry.get("verdict") not in VERDICTS:
            raise ConfigError(f"{path}: flag {flag_id!r} has verdict {entry.get('verdict')!r}; use one of {VERDICTS}")
        verdicts[flag_id] = entry["verdict"]
    if missing := sorted(set(expected) - set(verdicts)):
        raise ConfigError(f"{path} has no entry for {', '.join(missing)}")
    return verdicts
