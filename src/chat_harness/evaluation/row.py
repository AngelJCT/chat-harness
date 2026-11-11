"""`python -m chat_harness.evaluation row`: one model's whole row, unattended (plan 2026-11-08, step 2).

For each model file: start llama-server with it through the Models launcher (`[local_models]`, with the launch
flags in the config), unless `/props` already reports that file. Then, in order: the packing probe, the bare
arm, Web Auto with the coverage trigger off (the baseline), Web Auto with it on (`no_passages`), and, when asked,
the `boundary` form and a Web On arm. Each run is judged with the judge binding, unless the judge cannot run
(no key, `--no-judge`), in which case the files say "not judged". Then the probe report, a coverage report per
harness run, one comparison across the row's judged runs, and `measurements/<date>-row-<model file stem>.md`,
written from those records only. The row stops the server it started and never deletes anything.

Resuming: a step whose complete run file already exists in the output folder for the same model (path, size,
modification time, build, template, slot context and launch as `/props` reported them), arm, trigger setting,
D8 rules and question set is reused, not run again. A judged file that already exists is reused when complete.

A model change during the row stops it (`RowStopped`): the files already written stay, and no row file is
written. Nothing here measures anything by itself; the numbers in the row file are the records'.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from chat_harness.config import Binding, HarnessConfig, WebSettings
from chat_harness.domain import ConfigError, HarnessError, new_id
from chat_harness.evaluation.coverage_report import coverage_rows, render_coverage
from chat_harness.evaluation.probe import PROBE_SIZES
from chat_harness.evaluation.questions import Question
from chat_harness.evaluation.records import JsonlWriter, identity_fields, launch_fields, read_jsonl
from chat_harness.evaluation.report import EVIDENCE_DEFAULTS, render_comparison, render_probe
from chat_harness.evaluation.run import ARM_BARE, ARM_WEB_AUTO, ARM_WEB_ON
from chat_harness.evaluation.steps import bare_step, harness_step, item_progress, judge_step, probe_step
from chat_harness.grounding import RULES
from chat_harness.local_models import LoadRefused, LocalModel, LocalModels
from chat_harness.providers import make_adapter
from chat_harness.providers.base import ChatAdapter
from chat_harness.providers.openai_chat import OpenAIChatAdapter
from chat_harness.search.pipeline import WebSearch
from chat_harness.storage.store import ConversationStore

SPOT_CHECKS = "## Spot checks (Angel)"
ROW_RECORD = "<!-- row-record {} -->"  # the row's files, for `compare --all-rows`; not shown when rendered
_ROW_FILE = re.compile(r"^(?P<date>\d{4}-\d{2}-\d{2})-row-.+?(?:-(?P<n>\d+))?\.md$")


def row_records(measurements_dir: Path) -> list[tuple[Path, dict[str, Any]]]:
    """The latest row file of each model file in `measurements_dir`, with its record, by model file name.
    Rows are told apart by the model file name they record; a later date (or a later -N) replaces an earlier."""
    latest: dict[str, tuple[tuple[str, int], Path, dict[str, Any]]] = {}
    for path in sorted(measurements_dir.glob("*-row-*.md")):
        match = _ROW_FILE.match(path.name)
        if match is None:
            continue
        found = re.search(r"<!-- row-record (\{.*\}) -->", path.read_text(encoding="utf-8"))
        if found is None:
            continue
        record = json.loads(found.group(1))
        order = (match["date"], int(match["n"] or 1))
        file = record["model"]["file"]
        if file not in latest or order > latest[file][0]:
            latest[file] = (order, path, record)
    return [(path, record) for file, (_, path, record) in sorted(latest.items(), key=lambda kv: kv[0].casefold())]


class RowStopped(HarnessError):
    """The row cannot go on with this model (it changed, or the server exited); finished files stay."""


@dataclasses.dataclass(frozen=True)
class Step:
    name: str  # as the row file names it
    arm: str | None  # None: the packing probe
    trigger: str | None = None  # the coverage trigger setting of a harness arm


def row_steps(*, also_boundary: bool = False, also_web_on: bool = False) -> list[Step]:
    steps = [Step("packing probe", None), Step("bare", ARM_BARE),
             Step("Web Auto, trigger off (baseline)", ARM_WEB_AUTO, "off"),
             Step("Web Auto, trigger no_passages", ARM_WEB_AUTO, "no_passages")]
    if also_boundary:
        steps.append(Step("Web Auto, trigger boundary", ARM_WEB_AUTO, "boundary"))
    if also_web_on:
        steps.append(Step("Web On, trigger off", ARM_WEB_ON, "off"))
    return steps


@dataclasses.dataclass(frozen=True)
class RowOptions:
    set_path: Path
    set_sha256: str
    out_dir: Path
    measurements_dir: Path
    repo_root: Path
    judge_binding: str | None  # None: --no-judge
    also_boundary: bool = False
    also_web_on: bool = False
    replace: bool = False
    sizes: tuple[int, ...] = tuple(PROBE_SIZES)
    corroboration: str = "off"  # the config's `[web] corroboration` (T22): a run under another form is not reused
    # The config's evidence settings (T23): a run made under other ones is not reused.
    evidence: Mapping[str, Any] = dataclasses.field(default_factory=lambda: dict(EVIDENCE_DEFAULTS))


@dataclasses.dataclass
class Deps:
    """What the row reaches outside itself; tests replace these with fixtures."""

    make: Callable[[Binding], ChatAdapter] = make_adapter
    web: Callable[[WebSettings], WebSearch] = WebSearch
    judge: Callable[[Binding], ChatAdapter] = OpenAIChatAdapter
    environ: Mapping[str, str] = dataclasses.field(default_factory=lambda: os.environ)
    echo: Callable[[str], None] = print
    warn: Callable[[str], None] = lambda line: print(line, file=sys.stderr)
    today: Callable[[], str] = lambda: dt.date.today().isoformat()


@dataclasses.dataclass
class Done:
    step: Step
    path: Path
    header: dict[str, Any]
    reused: bool
    judged: Path | None = None
    not_judged: str | None = None


def find_model(models: LocalModels, wanted: str) -> LocalModel:
    """A model in the launcher's list, by path, file name, or file name without `.gguf`."""
    listed, _ = models.models()
    expanded = os.path.abspath(os.path.expanduser(wanted))
    for m in listed:
        if m.path == wanted or os.path.abspath(m.path) == expanded:
            return m
    named = [m for m in listed if wanted in (m.name, m.name.removesuffix(".gguf"))]
    if len(named) == 1:
        return named[0]
    if named:
        raise ConfigError(f"{wanted!r} names {len(named)} files under local_models.folders; give the path of one: "
                          + ", ".join(m.path for m in named))
    raise ConfigError(f"{wanted!r} is not a GGUF file under local_models.folders; give its path or file name")


async def ensure_loaded(models: LocalModels, model: LocalModel, *, replace: bool, echo) -> bool:
    """Load `model` unless the server already reports it. True when this row started the server (and so stops
    it). Another loaded model is refused, unless `replace` and an earlier chat-harness run started that server;
    a server nothing here started is never stopped."""
    answering, props = await models.probe()
    serving = (props or {}).get("model_path")
    if serving == model.path:
        echo(f"{model.name} is already loaded; the row uses it and leaves that server running")
        return False
    if replace and models.earlier is not None:
        for line in await models.stop_earlier():
            echo(line)
    elif answering and not models.running():
        what = f", serving {os.path.basename(serving)}" if isinstance(serving, str) and serving else ""
        raise LoadRefused(f"a llama-server already answers at {models.binding.llama_server.base_url}{what}; stop it "
                          "first, or pass --replace when an earlier chat-harness run started it")
    for line in await models.load(model):
        echo(line)
    return True


def model_key(model: Mapping[str, Any] | None) -> str | None:
    """What makes two run files evidence about the same loaded model."""
    if not model:
        return None
    fields = ("path", "size_bytes", "modified", "build", "template_sha256", "capacity", "slots", "launch")
    return json.dumps({f: model.get(f) for f in fields}, sort_keys=True)


def _first(path: Path) -> dict[str, Any] | None:
    try:
        with path.open(encoding="utf-8") as f:
            header = json.loads(f.readline() or "null")
    except (OSError, ValueError):
        return None
    return header if isinstance(header, dict) else None


def _records(path: Path) -> list[dict[str, Any]]:
    try:
        return list(read_jsonl(path))
    except ValueError:  # a line cut off by an interrupted write: not a complete run
        return []


def complete(path: Path, step: Step, sizes: Sequence[int]) -> bool:
    records = _records(path)
    if not records or any(r.get("record") == "stopped" for r in records):
        return False
    header = records[0]
    if step.arm is None:
        return header.get("sizes") == list(sizes) and sum(r.get("record") == "probe" for r in records) == len(sizes)
    return sum(r.get("record") == "item" for r in records) == header.get("questions")


def reusable(out_dir: Path, step: Step, key: str, binding: str, options: RowOptions) -> Path | None:
    """A complete run file of this step on this model, set, and rules, if one exists."""
    if not out_dir.is_dir():
        return None
    for path in sorted(out_dir.glob("*.jsonl")):
        if path.name.endswith(".judged.jsonl") or ".d8r" in path.name:
            continue
        header = _first(path)
        if header is None or header.get("binding") != binding or model_key(header.get("model")) != key:
            continue
        if step.arm is None:
            match = header.get("record") == "probe_run"
        else:
            match = (header.get("record") == "run" and header.get("arm") == step.arm
                     and header.get("question_set_sha256") == options.set_sha256)
            if match and step.arm != ARM_BARE:
                web = header.get("web") or {}
                match = (header.get("source_guards") is True and header.get("d8_rules") == RULES
                         and web.get("coverage_trigger") == step.trigger
                         and web.get("corroboration", "off") == options.corroboration
                         and all(web.get(name, default) == options.evidence.get(name, default)
                                 for name, default in EVIDENCE_DEFAULTS.items()))
        if match and complete(path, step, options.sizes):
            return path
    return None


async def run_row(config: HarnessConfig, binding: Binding, models: LocalModels, model: LocalModel,
                  questions: Sequence[Question], options: RowOptions, deps: Deps | None = None) -> Path:
    """One model's row. Returns the row file's path. Raises RowStopped when the model changes."""
    deps = deps or Deps()
    if config.web is None:
        raise ConfigError("a row runs Web Auto arms, so the config needs a [web] section")
    if not deps.environ.get(config.web.api_key_env):  # refused before an overnight row of failed searches
        raise ConfigError(f"{config.web.api_key_env} is not set, so the Web Auto arms could not search; load the "
                          "keys first (set -a; . ./.env; set +a)")
    binding.check_limits()
    started = await ensure_loaded(models, model, replace=options.replace, echo=deps.echo)
    try:
        adapter = deps.make(binding)
        await adapter.prepare()
        identity = adapter.identity
        if identity is None or identity.model_path != model.path:
            raise RowStopped(f"llama-server does not report {model.name}, so the row did not start")
        model_header = identity_fields(identity)
        model_header["launch"] = launch_fields(getattr(adapter, "last_props", None))
        key = model_key(model_header)
        done: list[Done] = []
        for step in row_steps(also_boundary=options.also_boundary, also_web_on=options.also_web_on):
            await _still(models, model)
            found = reusable(options.out_dir, step, key, binding.name, options)
            if found is not None:
                deps.echo(f"{step.name}: reusing {found}")
                done.append(Done(step, found, _first(found), reused=True))
                continue
            deps.echo(f"{step.name}: running")
            path = await _run(step, config, binding, questions, options, deps)
            header = _first(path)
            if model_key(header.get("model")) != key:  # the header records what was loaded when the step began
                raise RowStopped(f"{step.name} ran on another model than {model.name}; kept {path}")
            done.append(Done(step, path, header, reused=False))
        await _judge_all(config, done, deps, options.judge_binding)
        return _write_row(model, model_header, done, options, deps)
    finally:
        if started:
            await models.shutdown()
            deps.echo(f"stopped the llama-server this row started ({model.name})")


async def _still(models: LocalModels, model: LocalModel) -> None:
    note = models.exit_note()
    if note is not None:
        raise RowStopped(f"the llama-server for {model.name} is gone: {note}")
    _, props = await models.probe()
    serving = (props or {}).get("model_path")
    if serving != model.path:
        now = os.path.basename(serving) if isinstance(serving, str) and serving else "nothing it can read"
        raise RowStopped(f"llama-server now serves {now}, not {model.name}; the row stopped")


async def _run(step: Step, config: HarnessConfig, binding: Binding, questions: Sequence[Question], options: RowOptions,
               deps: Deps) -> Path:
    today = deps.today()
    if step.arm is None:
        run_id = new_id("probe")
        path = options.out_dir / f"{today}-{binding.name}-probe-{run_id[-8:]}.jsonl"
        with JsonlWriter(path) as out:
            await probe_step(out, deps.make(binding), binding, run_id=run_id, sizes=options.sizes,
                             repo_root=options.repo_root, echo=deps.echo)
        return path
    run_id = new_id("evalrun")
    path = options.out_dir / f"{today}-{binding.name}-{step.arm}-{run_id[-8:]}.jsonl"
    header = dict(run_id=run_id, set_path=options.set_path, set_sha256=options.set_sha256, questions=len(questions),
                  repo_root=options.repo_root, arm=step.arm)
    stopped: list[dict] = []
    progress = item_progress(len(questions), stopped, deps.echo, deps.warn)
    with JsonlWriter(path) as out:
        if step.arm == ARM_BARE:
            await bare_step(out, deps.make(binding), binding, questions, header, progress)
        else:
            database = path.with_suffix(".db")
            web = deps.web(config.web.model_copy(update={"coverage_trigger": step.trigger}))
            with ConversationStore.open(database) as store:
                await harness_step(out, store, binding, web, step.arm, questions, header, progress,
                                   database=database, make=deps.make)
    if stopped:
        raise RowStopped(f"{step.name} stopped: {stopped[0]['detail']}; partial run kept at {path}")
    return path


def _judge_binding(config: HarnessConfig, name: str | None, environ: Mapping[str, str]) -> tuple[Binding | None, str | None]:
    if name is None:
        return None, "not judged: the row ran with --no-judge"
    try:
        judge = config.binding(name)
    except ConfigError as exc:
        return None, f"not judged: {exc}"
    if judge.detects:
        return None, f"not judged: judge binding {name!r} detects its model; a judge must name it (model_id)"
    env = judge.connection.api_key_env
    if env and not environ.get(env):
        return None, f"not judged: {env} is not set, so the judge binding {name!r} cannot run"
    return judge, None


async def _judge_all(config: HarnessConfig, done: list[Done], deps: Deps, name: str | None) -> None:
    runs = [d for d in done if d.step.arm is not None]
    judge, why_not = _judge_binding(config, name, deps.environ)
    for d in runs:
        judged = d.path.with_name(_stem(d.path) + ".judged.jsonl")
        items = [r for r in _records(d.path)[1:] if r.get("record") == "item"]
        if judged.exists():
            have = [r for r in _records(judged)[2:] if r.get("record") == "item"]
            if len(have) == len(items):
                d.judged = judged
            else:
                d.not_judged = f"not judged: {judged.name} is incomplete; move it away to judge this run again"
            continue
        if judge is None:
            d.not_judged = why_not
            continue
        deps.echo(f"judging {d.step.name} with {judge.name}")
        with JsonlWriter(judged) as out:
            await judge_step(out, deps.judge(judge), d.header, items, deps.echo)
        d.judged = judged


def _stem(path: Path) -> str:
    return path.name.removesuffix(".judged.jsonl").removesuffix(".jsonl")


def _write_once(path: Path, render: Callable[[], str]) -> str:
    """A report beside its run, written once: an existing one is read, never replaced."""
    if path.exists():
        return path.read_text(encoding="utf-8")
    text = render()
    with path.open("x", encoding="utf-8") as f:
        f.write(text)
    return text


def _demoted(text: str, levels: int = 2) -> list[str]:
    """A report's lines with its headings `levels` down, to sit inside a row file section."""
    return [("#" * levels + line) if line.startswith("#") else line for line in text.rstrip("\n").split("\n")]


def _judged_run(path: Path) -> tuple[dict, dict, list[dict]]:
    records = _records(path)
    return records[0], records[1], [r for r in records[2:] if r.get("record") == "item"]


def _write_row(model: LocalModel, model_header: dict[str, Any], done: list[Done], options: RowOptions,
               deps: Deps) -> Path:
    today = deps.today()
    probe = next(d for d in done if d.step.arm is None)
    probe_records = _records(probe.path)
    probe_text = _write_once(probe.path.with_name(_stem(probe.path) + ".report.md"),
                             lambda: render_probe(probe_records[0], probe_records[1:]))
    coverage: list[tuple[Step, str]] = []
    for d in done:
        if d.step.arm in (None, ARM_BARE):
            continue
        source = d.judged or d.path
        items = [r for r in _records(source)[1:] if r.get("record") == "item"]

        def render(d=d, items=items) -> str:
            with ConversationStore.open(d.path.with_suffix(".db")) as store:
                return render_coverage(d.header, coverage_rows(items, store))

        coverage.append((d.step, _write_once(d.path.with_name(_stem(d.path) + ".coverage.md"), render)))
    runs = [d for d in done if d.step.arm is not None]
    compare_text = None
    if all(d.judged is not None for d in runs):
        judged = [_judged_run(d.judged) for d in runs]
        ids = "-".join(d.header["run_id"][-8:] for d in runs)
        compare_text = _write_once(runs[0].path.with_name(f"{today}-{runs[0].header['binding']}-compare-{ids}.md"),
                                   lambda: render_comparison(judged))

    harness = (runs[0].header if runs else probe.header).get("harness") or {}
    lines = [f"# Row: {model_header['file']}", "",
             f"Written {today} by `python -m chat_harness.evaluation row` from the run records listed below. "
             "Every number here comes from those records; none was typed by hand.", "",
             "## Model", "", "| Field | Value |", "| --- | --- |"]
    template = model_header.get("template_sha256")
    for field, value in (("File", model_header["file"]), ("Path", model_header["path"]),
                         ("Size (bytes)", model_header["size_bytes"]), ("Modified", model_header["modified"]),
                         ("llama-server build", model_header["build"]),
                         ("Chat template sha256", template[:12] if template else None),
                         ("Slot context", model_header["capacity"]), ("Slots", model_header["slots"]),
                         ("Launch (/props)", json.dumps(model_header["launch"], sort_keys=True))):
        lines.append(f"| {field} | {'not reported' if value is None else value} |")
    lines += ["", "## Harness", "",
              f"- Commit {harness.get('commit') or 'not recorded'} (uncommitted changes: "
              f"{'not recorded' if harness.get('dirty') is None else harness.get('dirty')})",
              f"- D8 rules {RULES}; harness arms ran with the source guards on, as chat does",
              f"- Corroboration (T22): {options.corroboration}",
              "- Evidence settings (T23): " + "; ".join(
                  f"{name} {options.evidence.get(name, default)}" for name, default in EVIDENCE_DEFAULTS.items()),
              f"- Question set {options.set_path} sha256 {options.set_sha256[:12]}",
              "", "## Runs", "", "| Step | Run id | Run file | Judged |", "| --- | --- | --- | --- |"]
    for d in done:
        judged = "—" if d.step.arm is None else (d.judged.name if d.judged else d.not_judged)
        lines.append(f"| {d.step.name}{' (reused)' if d.reused else ''} | {d.header['run_id']} | {d.path.name} "
                     f"| {judged} |")
    lines += ["", "## Comparison", ""]
    if compare_text is None:
        reasons = sorted({d.not_judged for d in runs if d.not_judged})
        lines += [f"No comparison: {'; '.join(reasons)}. Judge each run file, then run `compare` on the judged files.",
                  ""]
    else:
        lines += [*_demoted(compare_text), ""]
    lines += ["## Packing probe", "", *_demoted(probe_text), "", "## Key-term coverage", ""]
    for step, text in coverage:
        lines += [f"### {step.name}", "", *_demoted(text, 3), ""]
    lines += [SPOT_CHECKS, "", "_Angel fills this section: answers read by hand, and anything the tables do not show._",
              "", ROW_RECORD.format(json.dumps({
                  "model": {f: model_header.get(f) for f in ("file", "path", "size_bytes", "modified", "build")},
                  "runs": [{"step": d.step.name, "arm": d.step.arm, "trigger": d.step.trigger, "run": str(d.path),
                            "judged": None if d.judged is None else str(d.judged)} for d in done if d.step.arm]},
                  ensure_ascii=False)), ""]
    options.measurements_dir.mkdir(parents=True, exist_ok=True)
    stem = model_header["file"].removesuffix(".gguf")
    for n in range(1, 100):
        path = options.measurements_dir / f"{today}-row-{stem}{'' if n == 1 else f'-{n}'}.md"
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write("\n".join(lines))
        except FileExistsError:
            continue
        deps.echo(f"wrote {path}")
        return path
    raise ConfigError(f"cannot choose a row file name in {options.measurements_dir}")
