"""python -m chat_harness.evaluation run | judge | report | flags | recheck | compare | probe | probe-report |
coverage-report"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import errno
import sys
from pathlib import Path

from chat_harness.cli import open_store
from chat_harness.config import load_config
from chat_harness.controller import Controller
from chat_harness.domain import ConfigError, HarnessError, new_id
from chat_harness.evaluation.coverage_report import coverage_rows, render_coverage
from chat_harness.evaluation.flags import (
    LABELS_SUFFIX, REVIEW_SUFFIX, carried_labels, labels_skeleton, load_labels, review,
)
from chat_harness.evaluation.judge import judge_header, judge_items
from chat_harness.evaluation.probe import PROBE_SIZES, check_counting, probe_header, run_probe
from chat_harness.evaluation.questions import load_question_set
from chat_harness.evaluation.records import JsonlWriter, read_jsonl
from chat_harness.evaluation.report import outcome, render, render_comparison, render_probe
from chat_harness.evaluation.run import ARM_BARE, ARMS, harness_header, run_bare, run_harness, run_header
from chat_harness.grounding import RULES
from chat_harness.providers import make_adapter
from chat_harness.providers.openai_chat import OpenAIChatAdapter
from chat_harness.search.pipeline import WebSearch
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

    compare = commands.add_parser("compare", help="compare judged runs of the same question set")
    compare.add_argument("judged_files", type=Path, nargs="+")
    compare.add_argument("--out", type=Path, help="default: beside the first run")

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

    args = parser.parse_args(argv)
    try:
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


def _run(args: argparse.Namespace) -> int:
    question_set, sha256 = load_question_set(args.set)
    questions = question_set.confirmed()
    if not questions:
        raise ConfigError(f"no confirmed questions in {args.set}; Angel confirms gold answers first (D12)")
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
                  repo_root=REPO_ROOT, arm=args.arm)
    stopped: list[dict] = []

    def progress(done: int, record: dict) -> None:
        if record.get("record") == "stopped":
            stopped.append(record)
            print(f"stopped after {record['items_done']} items: {record['detail']}", file=sys.stderr)
            return
        print(f"[{done}/{len(questions)}] {record['question']['id']} {record['status']} {record['wall_time_s']}s")

    if args.arm == ARM_BARE:
        adapter = make_adapter(binding) if binding.detects else OpenAIChatAdapter(binding)

        async def go(out: JsonlWriter) -> None:
            identity = None
            if binding.detects:
                await adapter.prepare()
                identity = adapter.identity
            out.write(run_header(adapter, **header, identity=identity))
            done = 0
            async for record in run_bare(adapter, questions, run_id=run_id, identity=identity):
                out.write(record)
                done += record.get("record") == "item"
                progress(done, record)

        return _write_run(path, go, stopped)

    if config.web is None:
        raise ConfigError("the harness arms need a [web] section in the config")
    if binding.execution.evidence_limit_tokens is None:
        raise ConfigError(f"binding {binding.name!r} has no evidence_limit_tokens, so its turns are never searched")
    binding.check_limits()  # refuses a binding without context limits before anything is created
    database = path.with_suffix(".db")
    if database.exists():
        raise FileExistsError(errno.EEXIST, "exists", str(database))
    path.parent.mkdir(parents=True, exist_ok=True)

    async def go_harness(out: JsonlWriter) -> None:
        with open_store(database) as store:
            controller = Controller(store, {binding.name: binding}, web=WebSearch(config.web))
            try:
                identity = None
                if binding.detects:
                    await controller.prepare(binding.name)
                    identity = controller.identity(binding.name)
                adapter = controller.adapter(binding.name)
                out.write({**run_header(adapter, **header, identity=identity),
                           **harness_header(adapter.binding, config.web, database)})
                done = 0
                async for record in run_harness(controller, binding.name, args.arm, questions, identity=identity):
                    out.write(record)
                    done += record.get("record") == "item"
                    progress(done, record)
            finally:
                await controller.shutdown()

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
    lines.append(f"would write: {path}" + (f" and {path.with_suffix('.db')}" if harness else ""))
    print("\n".join(lines))
    return 0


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
        await adapter.prepare()
        identity = adapter.identity if binding.detects else None
        counting = await check_counting(adapter)
        out.write(probe_header(adapter, run_id=run_id, repo_root=REPO_ROOT, identity=identity, counting=counting,
                               sizes=args.sizes))
        async for record in run_probe(adapter, sizes=args.sizes):
            out.write(record)
            if record["record"] == "probe":
                print(f"[{record['exchanges']} exchanges] {record['count_calls']} counter calls, {record['packing_s']}s, "
                      f"kept {record['exchanges_kept']}")
            else:
                print(f"[monotonicity at {record['exchanges']}] binary {record['binary_k']} linear {record['linear_k']}"
                      f" ({'agree' if record['agree'] else 'DISAGREE'})")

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
    header, items = records[0], [r for r in records[1:] if r.get("record") == "item"]
    judge = load_config(args.config).binding(args.judge_binding)
    if judge.detects:
        raise ConfigError(f"judge binding {judge.name!r} detects its model; a judge must name its model (model_id)")
    adapter = OpenAIChatAdapter(judge)
    path = args.run_file.with_name(args.run_file.stem + ".judged.jsonl")

    async def go(out: JsonlWriter) -> None:
        out.write(header)
        out.write(judge_header(adapter, header))
        done = 0
        async for record in judge_items(adapter, items, run_id=header["run_id"]):
            out.write(record)
            done += 1
            print(f"[{done}/{len(items)}] {record['question']['id']} {outcome(record)}")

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


def _stem(path: Path) -> str:
    return path.name.removesuffix(".judged.jsonl").removesuffix(".jsonl")


def _report(args: argparse.Namespace) -> int:
    run, judge, items = _judged(args.judged_file)
    labels = args.judged_file.with_name(_stem(args.judged_file) + LABELS_SUFFIX)
    verdicts = load_labels(labels, run, items) if labels.exists() else None
    path = args.judged_file.with_name(_stem(args.judged_file) + ".report.md")
    with path.open("x", encoding="utf-8") as f:
        f.write(render(run, judge, items, verdicts))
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
    header = {**run, "run_id": new_id("evalrun"), "d8_rules": RULES, "rechecked_from": run["run_id"],
              "rechecked_file": args.run_file.name,
              "rechecked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    checks: dict[str, dict | None] = {}
    with open_store(database) as store:
        for item in items:
            turn_id = (item.get("harness") or {}).get("turn_id")
            if item["status"] == "completed" and turn_id is not None:
                checks[item["question"]["id"]] = check_view(store.recheck_answer(turn_id, item["text"]))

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
    print(f"wrote {', '.join(str(p) for p in outputs)} (D8 rules {RULES}, from run {run['run_id']})")
    return 0


def _compare(args: argparse.Namespace) -> int:
    if len(args.judged_files) < 2:
        raise ConfigError("compare needs at least two judged runs")
    runs = [_judged(path) for path in args.judged_files]
    text = render_comparison(runs)
    first = args.judged_files[0]
    ids = "-".join(run["run_id"][-8:] for run, _, _ in runs)
    path = args.out or first.with_name(f"{dt.date.today().isoformat()}-{runs[0][0]['binding']}-compare-{ids}.md")
    with path.open("x", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
