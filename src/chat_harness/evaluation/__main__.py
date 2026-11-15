"""python -m chat_harness.evaluation row | run | judge | report | flags | recheck | compare | probe |
probe-report | coverage-report"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import errno
import sys
from pathlib import Path
from typing import Any

from chat_harness.cli import open_store
from chat_harness.config import load_config
from chat_harness.domain import ConfigError, HarnessError, new_id
from chat_harness.evaluation.coverage_report import coverage_rows, render_coverage
from chat_harness.evaluation.flags import (
    LABELS_SUFFIX, REVIEW_SUFFIX, carried_labels, labels_skeleton, load_labels, review,
)
from chat_harness.evaluation.probe import PROBE_SIZES
from chat_harness.evaluation.questions import Question, gold_oldest, load_question_set
from chat_harness.evaluation.records import JsonlWriter, read_jsonl
from chat_harness.evaluation.report import EVIDENCE_DEFAULTS, render, render_comparison, render_probe
from chat_harness.evaluation.row import (
    RowOptions, RowStopped, _stem, also_context, also_web, find_model, row_records, run_row,
)
from chat_harness.evaluation.sent import answer_text_sent
from chat_harness.evaluation.run import ARM_BARE, ARM_LIBRARY, ARMS
from chat_harness.evaluation.steps import bare_step, harness_step, item_progress, judge_step, probe_step
from chat_harness.grounding import RULES
from chat_harness.local_models import LocalModels
from chat_harness.providers import make_adapter
from chat_harness.providers.openai_chat import OpenAIChatAdapter
from chat_harness.policy import destination_of
from chat_harness.search.pipeline import WebSearch
from chat_harness.storage.store import default_db_path
from chat_harness.views import check_view

REPO_ROOT = Path(__file__).resolve().parents[3]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m chat_harness.evaluation")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run one arm (bare, web_auto, web_on) on confirmed questions")
    run.add_argument("--set", type=Path, default=Path("evals/factual/questions.toml"))
    run.add_argument("--binding", required=True)
    run.add_argument("--arm", choices=ARMS, default=ARM_BARE)
    run.add_argument("--config", default="config.local.toml")
    run.add_argument("--out-dir", type=Path, default=Path("evals/runs"))
    run.add_argument("--max-gold-age-days", type=int, metavar="DAYS",
                     help="refuse to start when the oldest dated gold answer was checked longer ago (T38)")
    run.add_argument("--dry-run", action="store_true",
                     help="say what the run would do (model from /props, trigger setting, output path) and stop")

    judge = commands.add_parser("judge", help="label a run's answers with a judge binding")
    judge.add_argument("run_file", type=Path)
    judge.add_argument("--judge-binding", default="strong_hosted")
    judge.add_argument("--config", default="config.local.toml")

    report = commands.add_parser("report", help="write a markdown summary of a judged run")
    report.add_argument("judged_file", type=Path)

    flags = commands.add_parser("flags", help="write a harness run's D8 flag labels file and its review file")
    flags.add_argument("run_file", type=Path)

    recheck = commands.add_parser("recheck", help="rerun D8 under the current rules on a harness run's stored answers")
    recheck.add_argument("run_file", type=Path)
    recheck.add_argument("--corroboration", choices=("off", "check"), default=None,
                         help="run the single-source rule (rules 6, T22) over the stored passages; "
                              "default: on when the run's own [web] corroboration was not off")

    recheck.add_argument("--entities", choices=("off", "check"), default=None,
                         help="run the name rule (rules 7, T24) over the stored answers and passages; "
                              "default: on when the run's own [web] entity_check was on")

    compare = commands.add_parser("compare", help="compare judged runs of the same question set")
    compare.add_argument("judged_files", type=Path, nargs="*")
    compare.add_argument("--out", type=Path, help="default: beside the first run")
    compare.add_argument("--all-rows", action="store_true",
                         help="one table across the latest row file of every model in --measurements-dir")
    compare.add_argument("--measurements-dir", type=Path, default=Path("measurements"))

    probe = commands.add_parser("probe", help="measure history packing on a binding's counter (T15); no generation")
    probe.add_argument("--binding", required=True)
    probe.add_argument("--config", default="config.local.toml")
    probe.add_argument("--out-dir", type=Path, default=Path("evals/runs"))
    probe.add_argument("--sizes", type=int, nargs="+", default=list(PROBE_SIZES), help="exchanges of history")

    probe_report = commands.add_parser("probe-report", help="write a markdown table of a probe run")
    probe_report.add_argument("probe_file", type=Path)

    coverage_report = commands.add_parser(
        "coverage-report", help="key-term coverage of a harness run's sent passages, per category (T19); no model call")
    coverage_report.add_argument("run_file", type=Path, help="a harness-arm run file, or its judged file for labels")

    row = commands.add_parser("row", help="one model's whole row: load it, probe, every arm, judge, reports (plan step 2)")
    row.add_argument("--model", "--models", dest="models", nargs="+", required=True, metavar="MODEL",
                     help="GGUF files under local_models.folders, by path or file name; rows run in this order")
    row.add_argument("--config", default="config.local.toml")
    row.add_argument("--set", type=Path, default=Path("evals/factual/questions.toml"))
    row.add_argument("--out-dir", type=Path, default=Path("evals/runs"))
    row.add_argument("--measurements-dir", type=Path, default=Path("measurements"))
    row.add_argument("--data-dir", type=Path, help="where the launcher keeps llama-server.log and its record "
                     "(default: the conversation store's folder, as serve uses)")
    row.add_argument("--judge-binding", default="strong_hosted")
    row.add_argument("--no-judge", action="store_true", help="write the runs and reports; judge later")
    row.add_argument("--also-boundary", action="store_true", help="also Web Auto with coverage_trigger = boundary")
    row.add_argument("--also-web-on", action="store_true", help="also a Web On arm (trigger off)")
    row.add_argument("--also-web", action="append", default=[], metavar="KEY=VALUE",
                     help="also a Web Auto arm (trigger off) with this one [web] setting changed, e.g. "
                          "unread_page=next_result; may be given more than once (T38)")
    row.add_argument("--also-context", action="append", default=[], metavar="KEY=VALUE",
                     help="also a Web Auto arm (trigger off) with this one [context] setting changed from its "
                          "default, e.g. evidence_fit=pass_over (T39)")
    row.add_argument("--max-gold-age-days", type=int, metavar="DAYS",
                     help="refuse to start when the oldest dated gold answer was checked longer ago (T38)")
    row.add_argument("--repeat", type=int, default=1, metavar="N",
                     help="run the baseline arm (Web Auto, trigger off) until it has N runs under the same "
                          "settings, and report how far they differ; complete baseline runs already in the "
                          "output folder count (default 1: the row as it was)")
    row.add_argument("--replace", action="store_true",
                     help="stop a llama-server an earlier chat-harness run started, if one serves another model")

    args = parser.parse_args(argv)
    try:
        if args.command == "row":
            return _row(args)
        if args.command == "run":
            return _run(args)
        if args.command == "probe":
            return _probe(args)
        if args.command == "probe-report":
            return _probe_report(args)
        if args.command == "coverage-report":
            return _coverage_report(args)
        if args.command == "judge":
            return _judge(args)
        if args.command == "flags":
            return _flags(args)
        if args.command == "recheck":
            return _recheck(args)
        if args.command == "compare":
            return _compare(args)
        return _report(args)
    except HarnessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except FileExistsError as exc:
        print(f"error: refusing to overwrite existing results: {exc.filename}", file=sys.stderr)
        return 2


def _questions(args: argparse.Namespace) -> tuple[list[Question], str, dict[str, Any]]:
    """The questions to run today, the set's sha256, and what the run header records about dates (T38): the
    oldest date a gold answer was checked, and the confirmed questions past their `valid_until`. Says both;
    `--max-gold-age-days` refuses a set whose oldest dated gold is older."""
    question_set, sha256 = load_question_set(args.set)
    today = dt.date.today()
    questions, expired = question_set.runnable(today)
    for q in expired:
        print(f"not run: {q.id} is past its valid_until ({q.valid_until})")
    if not questions:
        raise ConfigError(f"no confirmed questions in {args.set}; Angel confirms gold answers first (D12)")
    dated: dict[str, Any] = {}
    oldest = gold_oldest(questions)
    if oldest is not None:
        age = (today - oldest).days
        print(f"gold: the oldest dated answer was checked {oldest} ({age} days ago)")
        limit = args.max_gold_age_days
        if limit is not None and age > limit:
            raise ConfigError(f"the oldest dated gold answer was checked {oldest}, {age} days ago, and "
                              f"--max-gold-age-days is {limit}; check those answers again and set gold_as_of")
        dated["gold_oldest_as_of"] = oldest.isoformat()
    if expired:
        dated["expired"] = [{"id": q.id, "valid_until": q.valid_until.isoformat()} for q in expired]
    return questions, sha256, dated


def _sent(run: dict[str, Any], items: list[dict], near: Path) -> dict[str, bool] | None:
    """T38: which items' answer text was in what their turn sent, from the run's database (looked for where the
    header says, then beside `near`). None for the bare arm or when the database is not there."""
    if run.get("arm") == ARM_BARE or not run.get("database"):
        return None
    database = Path(run["database"])
    if not database.exists():
        database = near.with_name(database.name)
    return answer_text_sent(items, database)


def _run(args: argparse.Namespace) -> int:
    questions, sha256, dated = _questions(args)
    config = load_config(args.config)
    binding = config.binding(args.binding)
    # T15 (D26): a detecting binding runs on whatever llama-server serves; the header and every item record
    # the model that was read, and the arm stops if it changes. A binding that names its model records that.
    run_id = new_id("evalrun")
    date = dt.date.today().isoformat()
    path = args.out_dir / f"{date}-{binding.name}-{args.arm}-{run_id[-8:]}.jsonl"
    if args.dry_run:
        return _dry_run(args, config, binding, len(questions), sha256, path)
    header = dict(run_id=run_id, set_path=args.set, set_sha256=sha256, questions=len(questions),
                  repo_root=REPO_ROOT, arm=args.arm, **dated)
    stopped: list[dict] = []
    progress = item_progress(len(questions), stopped, print, _warn)

    if args.arm == ARM_BARE:
        adapter = make_adapter(binding) if binding.detects else OpenAIChatAdapter(binding)

        async def go(out: JsonlWriter) -> None:
            await bare_step(out, adapter, binding, questions, header, progress)

        return _write_run(path, go, stopped)

    if config.web is None:
        raise ConfigError("the harness arms need a [web] section in the config")
    if binding.execution.evidence_limit_tokens is None:
        raise ConfigError(f"binding {binding.name!r} has no evidence_limit_tokens, so its turns are never searched")
    binding.check_limits()  # refuses a binding without context limits before anything is created
    if args.arm == ARM_LIBRARY:  # T21: refused before anything is created, since every turn would read nothing
        if not config.web.local_roots:
            raise ConfigError("the library arm needs [web] local_roots in the config")
        if not destination_of(binding).local:
            raise ConfigError(f"the library arm runs on a local binding only; {binding.name!r} is hosted")
        if WebSearch(config.web).library.built_at() is None:
            raise ConfigError("the library has no index; run `python -m chat_harness library index` first")
    database = path.with_suffix(".db")
    if database.exists():
        raise FileExistsError(errno.EEXIST, "exists", str(database))
    path.parent.mkdir(parents=True, exist_ok=True)

    async def go_harness(out: JsonlWriter) -> None:
        with open_store(database) as store:
            await harness_step(out, store, binding, WebSearch(config.web), args.arm, questions, header, progress,
                               database=database)

    return _write_run(path, go_harness, stopped)


def _dry_run(args: argparse.Namespace, config, binding, questions: int, sha256: str, path: Path) -> int:
    """Plan step 1.3: what `run` would do, before a long run rather than after judging it. Reads /props for a
    detecting binding (no generation); writes nothing."""
    if binding.detects:
        adapter = make_adapter(binding)

        async def read():
            await adapter.prepare()
            return adapter.identity

        identity = asyncio.run(read())
        slots = "not reported" if identity.slots is None else identity.slots
        model = (f"{identity.file_name} (read from /props: build {identity.build or 'not reported'}, slot context "
                 f"{identity.capacity}, slots {slots})")
    else:
        model = f"{binding.model.model_id} (named in {args.config})"
    lines = ["dry run: nothing is written and no question is sent",
             f"binding: {binding.name}; model {model}",
             f"arm: {args.arm}; {questions} confirmed questions from {args.set} (sha256 {sha256[:12]})"]
    harness = args.arm != ARM_BARE
    if not harness:
        lines.append("coverage trigger: not used (the bare arm sends each question alone)")
    elif config.web is None:
        lines.append("web: the config has no [web] section, so this arm would refuse to run")
    else:
        lines.append(f"coverage trigger: {config.web.coverage_trigger} ([web] coverage_trigger in {args.config})")
        lines.append(f"corroboration: {config.web.corroboration} ([web] corroboration in {args.config})")
        lines.append("evidence settings: " + "; ".join(
            f"{name} {getattr(config.web, name)}" for name in EVIDENCE_DEFAULTS) + f" ([web] in {args.config})")
    lines.append(f"would write: {path}" + (f" and {path.with_suffix('.db')}" if harness else ""))
    print("\n".join(lines))
    return 0


def _row(args: argparse.Namespace) -> int:
    """Plan 2026-11-08 step 2: each model's row in one command. Angel runs it; it is the overnight command."""
    questions, sha256, dated = _questions(args)
    config = load_config(args.config)
    extra = also_web(config.web, args.also_web)  # T38: checked before a model is loaded
    extra_context = also_context(args.also_context)  # T39
    if args.repeat < 1:
        raise ConfigError("--repeat counts the baseline's runs in all, so it is 1 or more")
    if config.local_models is None:
        raise ConfigError("row starts llama-server with each model file, so the config needs [local_models]")
    binding = config.binding(config.local_models.binding)
    models = LocalModels(config.local_models, binding, data_dir=args.data_dir or default_db_path().parent)
    chosen = [find_model(models, wanted) for wanted in args.models]  # every name checked before anything starts
    options = RowOptions(set_path=args.set, set_sha256=sha256, out_dir=args.out_dir,
                         measurements_dir=args.measurements_dir, repo_root=REPO_ROOT,
                         judge_binding=None if args.no_judge else args.judge_binding,
                         also_boundary=args.also_boundary, also_web_on=args.also_web_on, replace=args.replace,
                         also_web=extra, also_context=extra_context, dated=dated, repeat=args.repeat,
                         corroboration="off" if config.web is None else config.web.corroboration,
                         evidence=dict(EVIDENCE_DEFAULTS) if config.web is None else {
                             name: getattr(config.web, name) for name in EVIDENCE_DEFAULTS})

    async def go() -> list[Path]:
        written = []
        try:
            for model in chosen:
                written.append(await run_row(config, binding, models, model, questions, options))
        finally:
            await models.shutdown()
        return written

    try:
        written = asyncio.run(go())
    except RowStopped as exc:
        print(f"row stopped: {exc}. Finished runs are kept; the next row command reuses them.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted; finished runs are kept, and the next row command reuses them", file=sys.stderr)
        return 130
    print("rows written: " + ", ".join(str(p) for p in written))
    return 0


def _compare_rows(args: argparse.Namespace) -> int:
    """Plan step 2.2: the nightly table. One comparison across the judged runs of the latest row of every model
    (one column per model file and arm; nothing is averaged across models), listing the row files it read."""
    if args.judged_files:
        raise ConfigError("compare --all-rows reads the row files; give no run files with it")
    rows = row_records(args.measurements_dir)
    if not rows:
        raise ConfigError(f"no row files in {args.measurements_dir}; `evaluation row` writes them")
    judged, missing = [], []
    for path, record in rows:
        for run in record["runs"]:
            if run["judged"] and Path(run["judged"]).exists():
                judged.append(Path(run["judged"]))
            else:
                missing.append(f"{path.name}: {run['step']}")
    if len(judged) < 2:
        raise ConfigError("fewer than two judged runs across the row files; judge them first")
    lines = ["# All rows", "", "Row files read (the latest of each model):", *(f"- {p.name}" for p, _ in rows)]
    if missing:
        lines += ["", "Left out, not judged or not found:", *(f"- {m}" for m in missing)]
    text = "\n".join(lines) + "\n\n" + render_comparison([_judged(p) for p in judged])
    out = args.out
    if out is None:
        stem = f"{dt.date.today().isoformat()}-all-rows"
        out = next(args.measurements_dir / f"{stem}{'' if n == 1 else f'-{n}'}.md" for n in range(1, 100)
                   if not (args.measurements_dir / f"{stem}{'' if n == 1 else f'-{n}'}.md").exists())
    with out.open("x", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {out}")
    return 0


def _warn(line: str) -> None:
    print(line, file=sys.stderr)


def _write_run(path: Path, go, stopped: list[dict] | None = None) -> int:
    with JsonlWriter(path) as out:
        try:
            asyncio.run(go(out))
        except KeyboardInterrupt:
            print(f"interrupted; partial run kept at {path}", file=sys.stderr)
            return 130
        except HarnessError:
            if path.stat().st_size == 0:  # refused before a header was written: leave no empty results file
                out.close()
                path.unlink()
            raise
    if stopped:
        print(f"stopped; partial run kept at {path}", file=sys.stderr)
        return 2
    print(f"wrote {path}")
    return 0


def _probe(args: argparse.Namespace) -> int:
    """T15: history packing cost on the binding's counter, with no generation and no search."""
    binding = load_config(args.config).binding(args.binding)
    binding.check_limits()
    adapter = make_adapter(binding)
    run_id = new_id("probe")
    path = args.out_dir / f"{dt.date.today().isoformat()}-{binding.name}-probe-{run_id[-8:]}.jsonl"

    async def go(out: JsonlWriter) -> None:
        await probe_step(out, adapter, binding, run_id=run_id, sizes=args.sizes, repo_root=REPO_ROOT, echo=print)

    return _write_run(path, go)


def _probe_report(args: argparse.Namespace) -> int:
    records = list(read_jsonl(args.probe_file))
    if not records or records[0].get("record") != "probe_run":
        raise ConfigError(f"{args.probe_file} is not a probe run file (no probe_run header)")
    path = args.probe_file.with_name(_stem(args.probe_file) + ".report.md")
    with path.open("x", encoding="utf-8") as f:
        f.write(render_probe(records[0], records[1:]))
    print(f"wrote {path}")
    return 0


def _judge(args: argparse.Namespace) -> int:
    records = list(read_jsonl(args.run_file))
    if not records or records[0].get("record") != "run":
        raise ConfigError(f"{args.run_file} is not a run file (no run header)")
    if any(r.get("record") == "judge" for r in records[:2]):  # a judged file opens with the run's header too
        raise ConfigError(f"{args.run_file} is already a judged file; judge the run file it was made from")
    header, items = records[0], [r for r in records[1:] if r.get("record") == "item"]
    judge = load_config(args.config).binding(args.judge_binding)
    if judge.detects:
        raise ConfigError(f"judge binding {judge.name!r} detects its model; a judge must name its model (model_id)")
    adapter = OpenAIChatAdapter(judge)
    path = args.run_file.with_name(args.run_file.stem + ".judged.jsonl")

    async def go(out: JsonlWriter) -> None:
        await judge_step(out, adapter, header, items, print)

    with JsonlWriter(path) as out:
        try:
            asyncio.run(go(out))
        except KeyboardInterrupt:
            print(f"interrupted; partial judgments kept at {path}", file=sys.stderr)
            return 130
    print(f"wrote {path}")
    return 0


def _judged(path: Path) -> tuple[dict, dict, list[dict]]:
    records = list(read_jsonl(path))
    if len(records) < 2 or records[0].get("record") != "run" or records[1].get("record") != "judge":
        raise ConfigError(f"{path} is not a judged run file")
    return records[0], records[1], [r for r in records[2:] if r.get("record") == "item"]


def _report(args: argparse.Namespace) -> int:
    run, judge, items = _judged(args.judged_file)
    labels = args.judged_file.with_name(_stem(args.judged_file) + LABELS_SUFFIX)
    verdicts = load_labels(labels, run, items) if labels.exists() else None
    path = args.judged_file.with_name(_stem(args.judged_file) + ".report.md")
    with path.open("x", encoding="utf-8") as f:
        f.write(render(run, judge, items, verdicts, _sent(run, items, args.judged_file)))
    print(f"wrote {path}" + (f" (verdicts from {labels})" if verdicts is not None else ""))
    return 0


def _harness_run(run_file: Path, purpose: str) -> tuple[dict, list[dict], Path]:
    """A harness-arm run's header, items, and database (which holds its passages)."""
    records = list(read_jsonl(run_file))
    if not records or records[0].get("record") != "run":
        raise ConfigError(f"{run_file} is not a run file (no run header)")
    run = records[0]
    if run.get("arm") == ARM_BARE or not run.get("database"):
        raise ConfigError(f"{run_file} is not a harness-arm run; only those have D8 flags")
    items = [r for r in records[1:] if r.get("record") == "item"]
    database = Path(run["database"])
    if not database.exists():  # recorded relative to where the run started; also look beside the run file
        database = run_file.with_name(database.name)
    if not database.exists():
        raise ConfigError(f"the run's database {database} is missing; {purpose}")
    return run, items, database


def _coverage_report(args: argparse.Namespace) -> int:
    """T19 Stage A: the key-term coverage tables of a harness run, from its records or recomputed from its
    stored passages. No model or search call. Writes `<stem>.coverage.md` beside the run."""
    run, items, database = _harness_run(args.run_file, "the report reads the passages from it")
    path = args.run_file.with_name(_stem(args.run_file) + ".coverage.md")
    with open_store(database) as store:
        rows = coverage_rows(items, store)
    with path.open("x", encoding="utf-8") as f:
        f.write(render_coverage(run, rows))
    print(f"wrote {path}")
    return 0


def _flags(args: argparse.Namespace) -> int:
    run, items, database = _harness_run(args.run_file, "the review reads the passages from it")
    labels = args.run_file.with_name(_stem(args.run_file) + LABELS_SUFFIX)
    review_path = args.run_file.with_name(_stem(args.run_file) + REVIEW_SUFFIX)
    carried = None
    if run.get("rechecked_from"):  # a recheck: identical flags keep the source run's verdicts
        source = args.run_file.with_name(_stem(Path(run["rechecked_file"])) + LABELS_SUFFIX)
        carried = carried_labels(source, run["rechecked_from"]) if source.exists() else None
    with open_store(database) as store:
        text = review(run, items, store)
    with labels.open("x", encoding="utf-8") as f:
        f.write(labels_skeleton(run, items, carried))
    with review_path.open("x", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {labels} (set each verdict) and {review_path} (gitignored: contains page text)")
    return 0


def _recheck(args: argparse.Namespace) -> int:
    """D8 under the current rules on a harness run's stored answers and passages (T8b). No model or search
    call. Writes a new run file, and a new judged file when the run was judged, since the answers are the
    same; only each item's `harness.check` changes. Never edits the source files."""
    run, items, database = _harness_run(args.run_file, "the recheck reads the passages from it")
    stem = _stem(args.run_file) + f".d8r{RULES}"
    judged_in = args.run_file.with_name(_stem(args.run_file) + ".judged.jsonl")
    outputs = [args.run_file.with_name(stem + ".jsonl")]
    if judged_in.exists():
        outputs.append(args.run_file.with_name(stem + ".judged.jsonl"))
    for path in outputs:
        if path.exists():
            raise FileExistsError(errno.EEXIST, "exists", str(path))
    ran = (run.get("web") or {}).get("corroboration", "off")
    corroborate = (ran != "off") if args.corroboration is None else args.corroboration == "check"
    entities = bool((run.get("web") or {}).get("entity_check")) if args.entities is None else args.entities == "check"
    header = {**run, "run_id": new_id("evalrun"), "d8_rules": RULES, "rechecked_from": run["run_id"],
              "rechecked_file": args.run_file.name,
              # The single-source rule as this recheck applied it (T22). The run's own `web` record is kept
              # as it was: it says what the model was sent.
              "rechecked_corroboration": "check" if corroborate else "off",
              "rechecked_entities": "check" if entities else "off",  # the name rule as this recheck applied it (T24)
              "rechecked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    checks: dict[str, dict | None] = {}
    with open_store(database) as store:
        for item in items:
            turn_id = (item.get("harness") or {}).get("turn_id")
            if item["status"] == "completed" and turn_id is not None:
                checks[item["question"]["id"]] = check_view(
                    store.recheck_answer(turn_id, item["text"], corroborate=corroborate, entities=entities))

    def rechecked(item: dict) -> dict:
        qid = item["question"]["id"]
        return {**item, "harness": {**item["harness"], "check": checks[qid]}} if qid in checks else item

    with JsonlWriter(outputs[0]) as out:
        out.write(header)
        for item in items:
            out.write(rechecked(item))
    if len(outputs) == 2:
        _, judge, judged_items = _judged(judged_in)
        with JsonlWriter(outputs[1]) as out:
            out.write(header)
            out.write(judge)
            for item in judged_items:
                out.write(rechecked(item))
    print(f"wrote {', '.join(str(p) for p in outputs)} (D8 rules {RULES}, single-source rule "
          f"{'on' if corroborate else 'off'}, name rule {'on' if entities else 'off'}, from run {run['run_id']})")
    return 0


def _compare(args: argparse.Namespace) -> int:
    if args.all_rows:
        return _compare_rows(args)
    if len(args.judged_files) < 2:
        raise ConfigError("compare needs at least two judged runs")
    runs = [_judged(path) for path in args.judged_files]
    text = render_comparison(runs, [_sent(run, items, path) for (run, _, items), path in zip(runs, args.judged_files)])
    first = args.judged_files[0]
    ids = "-".join(run["run_id"][-8:] for run, _, _ in runs)
    path = args.out or first.with_name(f"{dt.date.today().isoformat()}-{runs[0][0]['binding']}-compare-{ids}.md")
    with path.open("x", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
