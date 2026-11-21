"""python -m chat_harness.evaluation row | run | judge | report | flags | recheck | compare | probe |
probe-report | coverage-report | rule-table | diagnose | pins"""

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
from chat_harness.evaluation.diagnostics import run_diagnostics, validate_binding
from chat_harness.evaluation.pin_diagnostic import PinReplay, run_pins, validate_pins_binding
from chat_harness.evaluation.flags import (
    LABELS_SUFFIX, REVIEW_SUFFIX, carried_labels, labels_skeleton, load_labels, review,
)
from chat_harness.evaluation.probe import PROBE_SIZES
from chat_harness.evaluation.questions import Question, gold_oldest, load_question_set
from chat_harness.evaluation.recording import WebRecording
from chat_harness.evaluation.records import JsonlWriter, read_jsonl
from chat_harness.evaluation.report import EVIDENCE_DEFAULTS, render, render_comparison, render_probe
from chat_harness.evaluation.row import (
    ARMS_BASELINE, RowOptions, RowStopped, Step, _launch_args, _stem, also_context, also_web, arms_refusals,
    ensure_loaded, extra_launch_args, find_model, replay_refusals, row_records, run_row, step_web,
)
from chat_harness.evaluation.rule_table import read_runs, render_rule_table
from chat_harness.evaluation.sent import answer_text_sent
from chat_harness.evaluation.stored import read_copy
from chat_harness.evaluation.run import ARM_BARE, ARM_LIBRARY, ARM_WEB_AUTO, ARMS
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

    rule_table = commands.add_parser(
        "rule-table", help="D9 trigger 2's rules r1 and r5 side by side over stored runs (T43); no model call")
    rule_table.add_argument("--runs-dir", type=Path, default=Path("evals/runs"),
                            help="the folder of run files and run databases (read only)")
    rule_table.add_argument("--out", type=Path, help="write the Markdown table here (default: standard output)")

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
    row.add_argument("--record", action="store_true",
                     help="T42: the baseline arm also saves each search and page response it receives, in a "
                          "folder beside its run file (<run>.web); the provider key is in no file")
    row.add_argument("--replay", type=Path, metavar="RECORDING",
                     help="T42: every harness arm reads this recording (a <run>.web folder) and nothing else: "
                          "no search, no page fetch, the recording's time. A request it does not hold is a "
                          "counted miss and that question is left out")
    row.add_argument("--extra-args", metavar="FLAGS",
                     help="T26: launch flags added to [local_models] args for this command's launches only, as one "
                          "string, e.g. \"--reasoning off\" (one flag alone: --extra-args=--jinja); the config is "
                          "not edited. A llama-server this command did not start is refused, and a run made under "
                          "other extra flags is not reused")
    row.add_argument("--arms", choices=[ARMS_BASELINE],
                     help="T26: baseline runs the packing probe, the baseline and its --repeat runs only; the bare "
                          "and no_passages arms are not run")

    diagnose = commands.add_parser("diagnose", help="T37/T39 local diagnostics: synthetic stores and controlled sources")
    target = diagnose.add_mutually_exclusive_group(required=True)
    target.add_argument("--model", help="GGUF file under local_models.folders; start it with the configured launcher")
    target.add_argument("--binding", help="use the model already loaded on this detecting loopback binding")
    diagnose.add_argument("--config", default="config.local.toml")
    diagnose.add_argument("--out-dir", type=Path, default=Path("evals/runs"))
    diagnose.add_argument("--repeat", type=int, default=1, help="repeat both primary arms in both languages (default 1)")
    diagnose.add_argument("--data-dir", type=Path, help="launcher state/log folder; no conversation store is read")
    diagnose.add_argument("--replace", action="store_true",
                          help="with --model: replace only a server an earlier chat-harness run started")

    pins = commands.add_parser("pins", help="T44 Stage B: does a local model follow a saved or a pinned instruction; "
                                            "synthetic stores, web off, exact checks, no judge")
    target = pins.add_mutually_exclusive_group(required=True)
    target.add_argument("--model", help="GGUF file under local_models.folders; start it with the configured launcher")
    target.add_argument("--binding", help="use the model already loaded on this detecting loopback binding")
    pins.add_argument("--config", default="config.local.toml")
    pins.add_argument("--out-dir", type=Path, default=Path("evals/runs"))
    pins.add_argument("--repeat", type=int, default=1, help="run every arm N times (default 1)")
    pins.add_argument("--data-dir", type=Path, help="launcher state/log folder; no conversation store is read")
    pins.add_argument("--replace", action="store_true",
                      help="with --model: replace only a server an earlier chat-harness run started")
    pins.add_argument("--extra-args", metavar="FLAGS",
                      help="with --model: launch flags added to [local_models] args for this command's launch only, "
                           "as for row (D45), e.g. \"--reasoning off\"; a llama-server this command did not start "
                           "is refused")
    pins.add_argument("--replay", type=Path, metavar="RECORDING",
                      help="T45: the two instructions pinned, beside a none arm, on this recording's own question "
                           "set (a <run>.web folder, as row --replay), the web answered from the recording only. A "
                           "request it does not hold is a counted miss and that question generates nothing")
    pins.add_argument("--set", type=Path, default=None,
                      help="with --replay: the question set the recording was made on (default: the path its manifest "
                           "names); its sha256 must be the recording's")

    args = parser.parse_args(argv)
    try:
        if args.command == "diagnose":
            return _diagnose(args)
        if args.command == "pins":
            return _pins(args)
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
        if args.command == "rule-table":
            return _rule_table(args)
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


def _diagnose(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    if args.repeat < 1:
        raise ConfigError("--repeat must be at least 1; it repeats both feature arms")
    if args.model and config.local_models is None:
        raise ConfigError("diagnose --model requires [local_models]; use --binding for an already loaded model")
    if args.binding and args.replace:
        raise ConfigError("--replace is only for --model")
    binding = config.binding(args.binding or config.local_models.binding)
    validate_binding(binding)

    async def go():
        models = None
        try:
            model = None
            if args.model:
                models = LocalModels(config.local_models, binding, data_dir=args.data_dir or default_db_path().parent)
                model = find_model(models, args.model)
                await ensure_loaded(models, model, replace=args.replace, echo=print)
            _, passed = await run_diagnostics(binding, args.out_dir, repo_root=REPO_ROOT, repeat=args.repeat,
                                              expected_model=None if model is None else model.path)
            return 0 if passed else 2
        finally:
            if models is not None:
                await models.shutdown()  # leaves a server this invocation did not start running

    try:
        return asyncio.run(go())
    except KeyboardInterrupt:
        print("interrupted; diagnostic records and synthetic stores are kept", file=sys.stderr)
        return 130


def _pins(args: argparse.Namespace) -> int:
    """T44 Stage B. A binding that is not a detecting loopback llama-server is refused before a launcher, a
    store or a request exists. `--extra-args` is row's (D45): the launcher gets a copy of the settings with
    them, a server this command did not start is refused, and the header records `launch_args` and
    `launch_extra`."""
    config = load_config(args.config)
    if args.repeat < 1:
        raise ConfigError("--repeat must be at least 1; it repeats every arm")
    if args.model and config.local_models is None:
        raise ConfigError("pins --model requires [local_models]; use --binding for an already loaded model")
    if args.binding and (args.replace or args.extra_args):
        raise ConfigError("--replace and --extra-args are only for --model: with --binding this command starts no "
                          "server, so it cannot say with which arguments the loaded one was started")
    binding = config.binding(args.binding or config.local_models.binding)
    validate_pins_binding(binding)
    replay = _pin_replay(args, config)  # T45: loaded and checked before a launcher, a store or a request exists
    launch_extra, local_models = (), None
    if args.model:
        launch_extra, local_models = extra_launch_args(config.local_models, args.extra_args)

    async def go():
        models = None
        try:
            model = None
            launch = None
            if args.model:
                models = LocalModels(local_models, binding, data_dir=args.data_dir or default_db_path().parent)
                model = find_model(models, args.model)
                await ensure_loaded(models, model, replace=args.replace, echo=print, extra=launch_extra)
                launch = {"launch_args": _launch_args(models, model), "launch_extra": list(launch_extra)}
            options = {} if replay is None else {"replay": replay}
            _, complete = await run_pins(binding, args.out_dir, repo_root=REPO_ROOT, repeat=args.repeat,
                                         expected_model=None if model is None else model.path, launch=launch,
                                         check_counting=bool(launch_extra), **options)
            return 0 if complete else 2
        finally:
            if models is not None:
                await models.shutdown()  # leaves a server this invocation did not start running

    try:
        return asyncio.run(go())
    except KeyboardInterrupt:
        print("interrupted; pin diagnostic records and synthetic stores are kept", file=sys.stderr)
        return 130


def _pin_replay(args: argparse.Namespace, config) -> PinReplay | None:
    """T45: `pins --replay`. The recording is loaded and checked against the question set as `row --replay`
    checks it, and the web settings are the row baseline's (the config's `[web]`, trigger off): the arm the
    recording holds. There is no `--record` and no live web on this command."""
    if args.replay is None:
        if args.set is not None:
            raise ConfigError("--set names the question set of a recording; it is used only with --replay")
        return None
    recording = WebRecording.load(args.replay)
    set_path = args.set
    if set_path is None:  # the recording's own question set, as its manifest names it; the sha256 check stands
        named = recording.manifest.get("question_set")
        set_path = None if not named else Path(named)
        if set_path is None or not set_path.is_file():
            raise ConfigError(f"{args.replay} was recorded on the question set {named}, which is not there; pass "
                              "--set with that set's file")
    questions, sha256, dated = _questions(argparse.Namespace(set=set_path, max_gold_age_days=None), recording.date())
    if recording.manifest.get("question_set_sha256") != sha256:
        raise ConfigError(f"{args.replay} was recorded on another question set "
                          f"({recording.manifest.get('question_set')}, sha256 "
                          f"{str(recording.manifest.get('question_set_sha256'))[:12]}); this command runs {set_path} "
                          f"(sha256 {sha256[:12]}), whose searches it does not hold")
    if config.web is None:
        raise ConfigError("pins --replay needs a [web] section in the config: the recording is read with its settings")
    web = step_web(Step("Web Auto, trigger off (baseline)", ARM_WEB_AUTO, "off"), config.web)
    print(f"replay: {args.replay} (recorded {recording.manifest['recorded_at']}, {len(recording.entries)} "
          "responses); no search or page request will be made")
    return PinReplay(recording=recording, questions=tuple(questions), set_path=set_path, set_sha256=sha256,
                     web=web, dated=dated)


def _questions(args: argparse.Namespace, as_of: dt.date | None = None) -> tuple[list[Question], str, dict[str, Any]]:
    """The questions to run today, the set's sha256, and what the run header records about dates (T38): the
    oldest date a gold answer was checked, and the confirmed questions past their `valid_until`. Says both;
    `--max-gold-age-days` refuses a set whose oldest dated gold is older. `as_of` (T42, DECISIONS D43): a
    replayed row is dated by its recording, so "today" is the day it was recorded."""
    question_set, sha256 = load_question_set(args.set)
    today = as_of or dt.date.today()
    since = "ago" if as_of is None else f"before the recording of {as_of}"
    questions, expired = question_set.runnable(today)
    for q in expired:
        print(f"not run: {q.id} is past its valid_until ({q.valid_until})"
              + ("" if as_of is None else f" on the recording's day, {as_of}"))
    if not questions:
        raise ConfigError(f"no confirmed questions in {args.set}; Angel confirms gold answers first (D12)")
    dated: dict[str, Any] = {}
    oldest = gold_oldest(questions)
    if oldest is not None:
        age = (today - oldest).days
        print(f"gold: the oldest dated answer was checked {oldest} ({age} days {since})")
        limit = args.max_gold_age_days
        if limit is not None and age > limit:
            raise ConfigError(f"the oldest dated gold answer was checked {oldest}, {age} days {since}, and "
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
    if args.record and args.replay:
        raise ConfigError("--record makes a recording from the live web and --replay reads one; give one of them")
    recording = None if args.replay is None else WebRecording.load(args.replay)  # T42: checked before anything runs
    questions, sha256, dated = _questions(args, None if recording is None else recording.date())
    if recording is not None and recording.manifest.get("question_set_sha256") != sha256:
        raise ConfigError(f"{args.replay} was recorded on another question set "
                          f"({recording.manifest.get('question_set')}, sha256 "
                          f"{str(recording.manifest.get('question_set_sha256'))[:12]}); this row runs {args.set} "
                          f"(sha256 {sha256[:12]}), whose searches it does not hold")
    arms_refusals(args.arms, also_boundary=args.also_boundary, also_web_on=args.also_web_on,
                  also_web=args.also_web, also_context=args.also_context)  # T26
    config = load_config(args.config)
    extra = also_web(config.web, args.also_web)  # T38: checked before a model is loaded
    extra_context = also_context(args.also_context)  # T39
    if recording is not None:
        replay_refusals(extra, also_web_on=args.also_web_on)
        print(f"replay: {args.replay} (recorded {recording.manifest['recorded_at']}, {len(recording.entries)} "
              "responses); no search or page request will be made")
    if args.repeat < 1:
        raise ConfigError("--repeat counts the baseline's runs in all, so it is 1 or more")
    if config.local_models is None:
        raise ConfigError("row starts llama-server with each model file, so the config needs [local_models]")
    binding = config.binding(config.local_models.binding)
    # T26: the launcher gets a copy of the settings with the extra flags; the config itself is not changed.
    launch_extra, local_models = extra_launch_args(config.local_models, args.extra_args)
    models = LocalModels(local_models, binding, data_dir=args.data_dir or default_db_path().parent)
    chosen = [find_model(models, wanted) for wanted in args.models]  # every name checked before anything starts
    options = RowOptions(set_path=args.set, set_sha256=sha256, out_dir=args.out_dir,
                         measurements_dir=args.measurements_dir, repo_root=REPO_ROOT,
                         judge_binding=None if args.no_judge else args.judge_binding,
                         also_boundary=args.also_boundary, also_web_on=args.also_web_on, replace=args.replace,
                         also_web=extra, also_context=extra_context, dated=dated, repeat=args.repeat,
                         record=args.record, replay=recording, extra_args=launch_extra, arms=args.arms,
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
    with read_copy(database) as store:
        rows = coverage_rows(items, store)
    with path.open("x", encoding="utf-8") as f:
        f.write(render_coverage(run, rows))
    print(f"wrote {path}")
    return 0


def _rule_table(args: argparse.Namespace) -> int:
    """T43: r1 and r5 over every stored harness run, from the run files and their databases, read only."""
    runs_dir = args.runs_dir
    if not runs_dir.is_dir():
        raise ConfigError(f"{runs_dir} is not a folder of runs")
    if args.out is not None and args.out.resolve().is_relative_to(runs_dir.resolve()):
        raise ConfigError("--out must be outside the runs folder: the table changes no file under it")
    runs, turns = read_runs(runs_dir)
    text = render_rule_table(runs_dir, runs, turns)
    if args.out is None:
        sys.stdout.write(text)
        return 0
    with args.out.open("x", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {args.out}")
    return 0


def _flags(args: argparse.Namespace) -> int:
    run, items, database = _harness_run(args.run_file, "the review reads the passages from it")
    labels = args.run_file.with_name(_stem(args.run_file) + LABELS_SUFFIX)
    review_path = args.run_file.with_name(_stem(args.run_file) + REVIEW_SUFFIX)
    carried = None
    if run.get("rechecked_from"):  # a recheck: identical flags keep the source run's verdicts
        source = args.run_file.with_name(_stem(Path(run["rechecked_file"])) + LABELS_SUFFIX)
        carried = carried_labels(source, run["rechecked_from"]) if source.exists() else None
    with read_copy(database) as store:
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
    with read_copy(database) as store:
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
