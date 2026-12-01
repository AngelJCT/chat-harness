"""`python -m chat_harness.evaluation row`: one model's whole row, unattended (plan 2026-11-08, step 2).

For each model file: start llama-server with it through the Models launcher (`[local_models]`, with the launch
flags in the config), unless `/props` already reports that file. Then, in order: the packing probe, the bare
arm, Web Auto with the coverage trigger off (the baseline), Web Auto with it on (`no_passages`), and, when asked,
the `boundary` form and a Web On arm, and with `--repeat N` the baseline again until it has N runs. Each run is judged with the judge binding, unless the judge cannot run
(no key, `--no-judge`), in which case the files say "not judged". Then the probe report, a coverage report per
harness run, one comparison across the row's judged runs, and `measurements/<date>-row-<model file stem>.md`,
written from those records only. The row stops the server it started and never deletes anything.

Resuming: a step whose complete run file already exists in the output folder for the same model (path, size,
modification time, build, template, slot context and launch as `/props` reported them), arm, trigger setting,
D8 rules and question set is reused, not run again. A judged file that already exists is reused when complete,
except that its judgments which never reached the judge (connect, timeout, broken stream) are judged again by the
same judge: the old file and the reports built from it are renamed `*.unreached-<n>.*`, never overwritten.

T26 (DECISIONS D45): `--extra-args` adds launch flags for this command's launches only, and the row then uses
only a server it started; each header's `model` records `launch_args` and `launch_extra`, and the reuse test
compares `launch_extra` (missing: none). Under extra flags, `chat`'s two Verify counting probes run once and
their outcome is in each harness run's header (`counting_check`). `--arms baseline` runs the probe, the baseline
and its repeats only.

A model change during the row stops it (`RowStopped`): the files already written stay, and no row file is
written. Nothing here measures anything by itself; the numbers in the row file are the records'.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import re
import shlex
import sys
import tomllib
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from chat_harness.config import Binding, ContextSettings, HarnessConfig, LocalModelsSettings, WebSettings
from pydantic import ValidationError

from chat_harness.domain import ConfigError, ErrorKind, HarnessError, new_id
from chat_harness.evaluation.coverage_report import coverage_rows, reads_store, render_coverage
from chat_harness.evaluation.judge import judge_header
from chat_harness.evaluation.probe import PROBE_SIZES
from chat_harness.evaluation.questions import Question
from chat_harness.evaluation.recording import (
    Recorder,
    RecordingTransport,
    WebRecording,
    recording_folder,
    replayed_web,
)
from chat_harness.evaluation.records import JsonlWriter, harness_revision, identity_fields, launch_fields, read_jsonl
from chat_harness.evaluation.report import EVIDENCE_DEFAULTS, render_comparison, render_probe, render_repeats
from chat_harness.evaluation.run import ARM_BARE, ARM_WEB_AUTO, ARM_WEB_ON, library_header
from chat_harness.evaluation.sent import answer_text_sent
from chat_harness.evaluation.steps import bare_step, harness_step, item_progress, judge_step, probe_step, rejudge_step
from chat_harness.evaluation.stored import read_copy
from chat_harness.grounding import RULES
from chat_harness.local_models import LoadRefused, LocalModel, LocalModels
from chat_harness.providers import make_adapter
from chat_harness.providers.base import ChatAdapter
from chat_harness.providers.llama_server import VerificationIncomplete
from chat_harness.providers.openai_chat import OpenAIChatAdapter
from chat_harness.search.coverage import RULE as COVERAGE_RULE
from chat_harness.search.pipeline import STALE_GUIDANCE_VERSION, WebSearch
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
    changed: tuple[tuple[str, Any], ...] = ()  # T38: the one `[web]` setting an `--also-web` arm changes
    context: tuple[tuple[str, Any], ...] = ()  # T39: the one `[context]` setting an `--also-context` arm changes
    repeat: int = 1  # `--repeat`: which run of the baseline this is; 1 is the baseline itself


# T38 (DECISIONS D40): the `[web]` settings `row --also-web KEY=VALUE` may change, one per extra arm. The
# coverage trigger is not among them: the row has arms of its own for it.
ALSO_WEB = frozenset({"corroboration", "query_form", "selection", "min_passage_words", "entity_check",
                      "pronoun_subject", "unread_page", "fresh_pages", "result_dates", "max_results",
                      "max_pages", "max_passages"})


def also_web(web: WebSettings | None, raw: Sequence[str]) -> tuple[tuple[str, Any], ...]:
    """`--also-web KEY=VALUE` as checked settings. Refused before anything runs: an unknown key, a value the
    setting does not take, and the value the config already has (that arm would repeat the baseline)."""
    if raw and web is None:
        raise ConfigError("--also-web changes a [web] setting, so the config needs a [web] section")
    return _also("--also-web", raw, web, ALSO_WEB, "",
                 "the config already has that value, so the arm would repeat the baseline")


def _also(flag: str, raw: Sequence[str], base: WebSettings | ContextSettings | None, allowed: frozenset[str],
          hint: str, same: str) -> tuple[tuple[str, Any], ...]:
    """Each `KEY=VALUE` of one `--also-...` flag, checked against the settings the baseline runs under."""
    out: list[tuple[str, Any]] = []
    for item in raw:
        key, sep, text = item.partition("=")
        if not sep or key not in allowed:
            raise ConfigError(f"{flag} {item!r}: expected KEY=VALUE with KEY one of {', '.join(sorted(allowed))}{hint}")
        try:
            value = tomllib.loads(f"v = {text}")["v"]
        except tomllib.TOMLDecodeError:
            value = text  # a bare word, as on a command line: next_result
        try:
            checked = type(base).model_validate({**base.model_dump(), key: value})
        except ValidationError as exc:
            raise ConfigError(f"{flag} {item!r}: {exc.errors()[0]['msg']}") from None
        if getattr(checked, key) == getattr(base, key):
            raise ConfigError(f"{flag} {item!r}: {same}")
        out.append((key, getattr(checked, key)))
    return tuple(out)


# T39 (DECISIONS D41): the `[context]` settings `row --also-context KEY=VALUE` may change. The history settings
# are not among them: every question of a set is its own conversation of one message, so they change nothing.
ALSO_CONTEXT = frozenset({"evidence_fit"})


def also_context(raw: Sequence[str]) -> tuple[tuple[str, Any], ...]:
    """`--also-context KEY=VALUE` as checked settings, against the `[context]` defaults: every row arm runs
    under those, whatever the config's `[context]` says. Refused before anything runs: an unknown key, a value
    the setting does not take, and the default itself (that arm would repeat the baseline)."""
    return _also("--also-context", raw, ContextSettings(), ALSO_CONTEXT,
                 " (the history settings change nothing on questions of one message)",
                 "that is the value every arm already runs under, so the arm would repeat the baseline")


# T42 (DECISIONS D43): the `[web]` settings an `--also-web` arm may change on a recording. Each acts after the
# requests, so the arm asks for what the recording holds. Any other changes what is requested.
REPLAYABLE_WEB = frozenset({"selection", "min_passage_words", "entity_check", "max_passages"})


def replay_refusals(changed: Sequence[tuple[str, Any]], *, also_web_on: bool = False) -> None:
    """Refuse, before anything runs, an arm of a replayed row that would ask for what its recording does not
    hold. `corroboration = "search"` sends a second search; `check` and `instruct` send nothing more."""
    if also_web_on:
        raise ConfigError("--also-web-on searches questions Web Auto did not, and a recording holds only what "
                          "its own run requested; run that arm on a live row")
    for key, value in changed:
        if key in REPLAYABLE_WEB or (key == "corroboration" and value in ("check", "instruct")):
            continue
        raise ConfigError(f"--also-web {key}={value} changes what is requested, and a recording holds only what "
                          "its own run requested; run that arm on a live row. On a recording: "
                          f"{', '.join(sorted(REPLAYABLE_WEB))}, corroboration=check, corroboration=instruct")


def is_baseline(step: Step) -> bool:
    """The row's first Web Auto arm, trigger off: the arm `--record` records."""
    return (step.arm == ARM_WEB_AUTO and step.trigger == "off" and not step.changed and not step.context
            and step.repeat == 1)


def step_context(step: Step) -> ContextSettings:
    """The `[context]` settings a harness step runs under: the defaults, with the step's change."""
    return ContextSettings().model_copy(update=dict(step.context))


def step_web(step: Step, web: WebSettings) -> WebSettings:
    """The `[web]` settings a harness step runs under: the config's, with the step's trigger and its change."""
    return web.model_copy(update={"coverage_trigger": step.trigger, **dict(step.changed)})


# T26 (DECISIONS D45): `row --arms baseline` runs the probe, the baseline and its repeats, and leaves these out.
ARMS_BASELINE = "baseline"
LEFT_OUT_BY_BASELINE = ("bare", "Web Auto, trigger no_passages")


# T26: flags `--extra-args` may not carry. The model is the row's to choose, and the server must answer where the
# binding looks for it.
_NOT_EXTRA = frozenset({"--host", "--port"})


def extra_launch_args(settings: LocalModelsSettings, raw: str | None) -> tuple[tuple[str, ...], LocalModelsSettings]:
    """`--extra-args "<flags>"` split as a shell would, and a copy of `[local_models]` with them after its `args`.
    The settings given are not changed. Refused before anything starts: flags that choose the model, `--host`
    and `--port`."""
    extra = tuple(shlex.split(raw or ""))
    if not extra:
        return (), settings
    named = sorted({a.split("=", 1)[0] for a in extra if a.startswith("-")} & _NOT_EXTRA)
    if named:
        raise ConfigError(f"--extra-args may not set {', '.join(named)}: the binding reaches the server there")
    try:
        copy = LocalModelsSettings.model_validate({**settings.model_dump(), "args": [*settings.args, *extra]})
    except ValidationError as exc:
        raise ConfigError(f"--extra-args {raw!r}: {exc.errors()[0]['msg']}") from None
    return extra, copy


def arms_refusals(arms: str | None, *, also_boundary: bool = False, also_web_on: bool = False,
                  also_web: Sequence[Any] = (), also_context: Sequence[Any] = ()) -> None:
    """Refuse, before anything runs, `--arms baseline` with an `--also-...` arm it would silently drop."""
    if arms is None:
        return
    if arms != ARMS_BASELINE:
        raise ConfigError(f"--arms {arms!r}: the only value is {ARMS_BASELINE!r}")
    given = [flag for flag, on in (("--also-boundary", also_boundary), ("--also-web-on", also_web_on),
                                   ("--also-web", bool(also_web)), ("--also-context", bool(also_context))) if on]
    if given:
        raise ConfigError(f"--arms baseline runs the probe, the baseline and its repeats only, so {', '.join(given)} "
                          "would not run; give one or the other")


def row_steps(*, also_boundary: bool = False, also_web_on: bool = False,
              also_web: Sequence[tuple[str, Any]] = (), also_context: Sequence[tuple[str, Any]] = (),
              repeat: int = 1, arms: str | None = None) -> list[Step]:
    if arms == ARMS_BASELINE:  # T26: the probe, the baseline and its repeats; nothing else is run or looked for
        return [Step("packing probe", None), Step("Web Auto, trigger off (baseline)", ARM_WEB_AUTO, "off"),
                *(Step(f"Web Auto, trigger off (baseline), repeat {n}", ARM_WEB_AUTO, "off", repeat=n)
                  for n in range(2, repeat + 1))]
    steps = [Step("packing probe", None), Step("bare", ARM_BARE),
             Step("Web Auto, trigger off (baseline)", ARM_WEB_AUTO, "off"),
             Step("Web Auto, trigger no_passages", ARM_WEB_AUTO, "no_passages")]
    if also_boundary:
        steps.append(Step("Web Auto, trigger boundary", ARM_WEB_AUTO, "boundary"))
    if also_web_on:
        steps.append(Step("Web On, trigger off", ARM_WEB_ON, "off"))
    for key, value in also_web:  # against the baseline arm, one setting changed
        steps.append(Step(f"Web Auto, trigger off, {key} = {value}", ARM_WEB_AUTO, "off", ((key, value),)))
    for key, value in also_context:  # T39: the same, for one `[context]` setting
        steps.append(Step(f"Web Auto, trigger off, [context] {key} = {value}", ARM_WEB_AUTO, "off",
                          context=((key, value),)))
    # `--repeat N`: the baseline again, under the same settings, until it has N runs. Last, so an interrupted
    # row has every other arm first.
    for n in range(2, repeat + 1):
        steps.append(Step(f"Web Auto, trigger off (baseline), repeat {n}", ARM_WEB_AUTO, "off", repeat=n))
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
    also_web: tuple[tuple[str, Any], ...] = ()  # T38: one extra Web Auto arm per changed `[web]` setting
    also_context: tuple[tuple[str, Any], ...] = ()  # T39: the same, per changed `[context]` setting
    dated: Mapping[str, Any] = dataclasses.field(default_factory=dict)  # T38: what the header records of dates
    repeat: int = 1  # how many runs of the baseline the row has in all; 1 is the row as it always was
    replace: bool = False
    sizes: tuple[int, ...] = tuple(PROBE_SIZES)
    corroboration: str = "off"  # the config's `[web] corroboration` (T22): a run under another form is not reused
    # The config's evidence settings (T23): a run made under other ones is not reused.
    evidence: Mapping[str, Any] = dataclasses.field(default_factory=lambda: dict(EVIDENCE_DEFAULTS))
    record: bool = False  # T42: the baseline arm records the search and page responses it receives
    replay: WebRecording | None = None  # T42: every harness arm reads this recording and nothing else
    # T26: launch arguments added to `[local_models] args` for this row's launches (the launcher it is given
    # already carries them); a run made under other ones is not reused.
    extra_args: tuple[str, ...] = ()
    arms: str | None = None  # T26: "baseline" runs the probe, the baseline and its repeats only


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
    # Judged again in this pass: (judgments judged again, judgments in all, the earlier judged file's new name)
    judged_again: tuple[int, int, str] | None = None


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


def _started_with_more(models: LocalModels, model: LocalModel) -> list[str] | None:
    """T26: the arguments past the configured ones that an earlier chat-harness run started `model` with, as its
    record (`llama-server.json`) gives its command line. None when there is no such record, or the record's
    command is not the configured launch with arguments added."""
    record = models.earlier
    if record is None or record.model != model.path:
        return None
    argv, base = list(record.argv), models.launch_args()
    if argv[1:3] != ["-m", model.path] or argv[3:3 + len(base)] != base or len(argv) <= 3 + len(base):
        return None
    return argv[3 + len(base):]


async def ensure_loaded(models: LocalModels, model: LocalModel, *, replace: bool, echo,
                        extra: Sequence[str] = ()) -> bool:
    """Load `model` unless the server already reports it. True when this row started the server (and so stops
    it). Another loaded model is refused, unless `replace` and an earlier chat-harness run started that server;
    a server nothing here started is never stopped.

    T26: with `extra` launch arguments (the launcher's settings already carry them), a server this command did
    not start is refused even when it serves `model`, since nothing says it was started with them; `replace`
    stops one an earlier chat-harness run started, and the row starts its own. Without them, a server an
    earlier chat-harness run started with arguments past the configured ones is refused the same way."""
    answering, props = await models.probe()
    serving = (props or {}).get("model_path")
    if serving == model.path:
        if extra and not models.running():
            if not (replace and models.earlier is not None):
                raise LoadRefused(f"llama-server already serves {model.name} at "
                                  f"{models.binding.llama_server.base_url}, and this row has --extra-args: it cannot "
                                  "tell with which arguments that server was started. Stop it first, or pass "
                                  "--replace when an earlier chat-harness run started it")
        elif not extra and (more := _started_with_more(models, model)) is not None:
            if not replace:
                raise LoadRefused(f"llama-server serves {model.name}, started by an earlier chat-harness run with "
                                  f"the extra arguments {' '.join(more)}; this row has none. Stop it first, or pass "
                                  "--replace when an earlier chat-harness run started it")
        else:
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
    key = {f: model.get(f) for f in fields}
    # T26: the launch arguments a row added; a header without the field was made with none.
    key["launch_extra"] = list(model.get("launch_extra") or [])
    return json.dumps(key, sort_keys=True)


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


def expected_header(step: Step, config: HarnessConfig, fitted: Binding, library: Any,
                    replay: WebRecording | None = None) -> dict[str, Any]:
    """What a run of this step would record now for everything that changes what it measures and that the
    reuse test did not already compare: the limits, the output cap, the sampling, the attempt deadline, the
    web bounds, the library, and where the web came from (T42: a run on a recording is not a live run, nor a
    run on another recording). D12 tests one variable at a time, so a run made under any other value of these
    is another run, not this one."""
    if step.arm is None:
        return {"context_policy": dataclasses.asdict(fitted.context_policy())}
    out: dict[str, Any] = {
        "sampling": {"temperature": fitted.model.temperature, "top_p": fitted.model.top_p},
        "max_output_tokens": fitted.execution.max_output_tokens,
        "attempt_deadline_s": fitted.execution.attempt_deadline_s,
    }
    if step.arm != ARM_BARE:
        out["stale_web_guidance"] = STALE_GUIDANCE_VERSION
        out["context_policy"] = dataclasses.asdict(fitted.context_policy())
        out["web"] = step_web(step, config.web).model_dump(mode="json", exclude={"api_key_env", "local_roots"})
        out["context"] = step_context(step).model_dump(mode="json")  # T39
        out["library"] = library_header(library)
        # A live run's header has neither field, which is what None matches.
        out["web_source"] = None if replay is None else "recording"
        out["web_recording"] = None if replay is None else replay.label()
    return out


def _same(header: Mapping[str, Any], expected: Mapping[str, Any]) -> bool:
    """Whether a stored header was made under the values a run would record now. A `[web]` or `[context]`
    value the header does not have (the setting is newer than the run, or the run is from before headers
    recorded `[context]`) counts as that setting's default, which is what ran."""
    settings = {"web": WebSettings, "context": ContextSettings}
    for name, value in expected.items():
        if name not in settings:
            if header.get(name) != value:
                return False
            continue
        recorded = header.get(name) or {}
        for setting, now in value.items():
            field = settings[name].model_fields.get(setting)
            default = None if field is None or field.is_required() else field.default
            if recorded.get(setting, default) != now:
                return False
    return True


def _has_replayable_recording(run: Path, warn: Callable[[str], None]) -> bool:
    folder = recording_folder(run)
    if not folder.is_dir():  # an ordinary baseline without --record
        return False
    try:
        WebRecording.load(folder)
    except ConfigError as exc:
        warn(f"Skipping baseline {run.name}: {exc}")
        return False
    return True


def reusable(out_dir: Path, step: Step, key: str, binding: str, options: RowOptions,
             expected: Mapping[str, Any] | None = None, taken: frozenset[Path] | set[Path] = frozenset(),
             accept: Callable[[Path], bool] | None = None) -> Path | None:
    """A complete run file of this step on this model, set, and rules, if one exists. With `expected`
    (`expected_header`), also made under the limits, sampling, web bounds and library a run would have now.
    `accept` (T42): one more test of the file; `--record` reuses a baseline only with its recording.
    `taken`: files another step of this row already has. A repeat of the baseline matches the baseline's own
    file, and must be another run. Of several that match, the one started first: the run a row called its
    baseline stays its baseline when repeats are added beside it."""
    if not out_dir.is_dir():
        return None
    found: list[tuple[tuple[str, int, str], Path, dict[str, Any]]] = []
    for path in sorted(out_dir.glob("*.jsonl")):
        if path.name.endswith(".judged.jsonl") or ".d8r" in path.name or path in taken:
            continue
        header = _first(path)
        if header is None or header.get("binding") != binding or model_key(header.get("model")) != key:
            continue
        # Started in the same second (only fixtures are that fast): the file written first.
        found.append(((str(header.get("started_at") or ""), path.stat().st_mtime_ns, path.name), path, header))
    for _, path, header in sorted(found, key=lambda f: f[0]):
        if step.arm is None:
            match = header.get("record") == "probe_run"
        else:
            match = (header.get("record") == "run" and header.get("arm") == step.arm
                     and header.get("question_set_sha256") == options.set_sha256)
            if match and step.arm != ARM_BARE:
                web = header.get("web") or {}
                changed = dict(step.changed)  # T38: an `--also-web` arm is expected under its own value
                match = (header.get("source_guards") is True and header.get("d8_rules") == RULES
                         and web.get("coverage_trigger") == step.trigger
                         # T43 (D44): a trigger arm is reused only under the rule in force; a header without
                         # the field is r1. A trigger-off run is sent the same under either rule.
                         and (step.trigger == "off" or header.get("coverage_rule", "r1") == COVERAGE_RULE)
                         and web.get("corroboration", "off") == changed.get("corroboration", options.corroboration)
                         and all(web.get(name, default) == changed.get(name, options.evidence.get(name, default))
                                 for name, default in EVIDENCE_DEFAULTS.items()))
        if match and expected is not None and not _same(header, expected):
            continue
        if match and complete(path, step, options.sizes) and (accept is None or accept(path)):
            return path
    return None


async def run_row(config: HarnessConfig, binding: Binding, models: LocalModels, model: LocalModel,
                  questions: Sequence[Question], options: RowOptions, deps: Deps | None = None) -> Path:
    """One model's row. Returns the row file's path. Raises RowStopped when the model changes."""
    deps = deps or Deps()
    if config.web is None:
        raise ConfigError("a row runs Web Auto arms, so the config needs a [web] section")
    # Refused before an overnight row of failed searches. A replayed row searches nothing, so it needs no key.
    if options.replay is None and not deps.environ.get(config.web.api_key_env):
        raise ConfigError(f"{config.web.api_key_env} is not set, so the Web Auto arms could not search; load the "
                          "keys first (set -a; . ./.env; set +a), or start the command with "
                          "`uv run --env-file .env`. A terminal opened before a change to your shell profile "
                          "does not have it: open a new one")
    arms_refusals(options.arms, also_boundary=options.also_boundary, also_web_on=options.also_web_on,
                  also_web=options.also_web, also_context=options.also_context)
    binding.check_limits()
    started = await ensure_loaded(models, model, replace=options.replace, echo=deps.echo, extra=options.extra_args)
    try:
        adapter = deps.make(binding)
        await adapter.prepare()
        identity = adapter.identity
        if identity is None or identity.model_path != model.path:
            raise RowStopped(f"llama-server does not report {model.name}, so the row did not start")
        model_header = identity_fields(identity)
        model_header["launch"] = launch_fields(getattr(adapter, "last_props", None))
        launch = {"launch_args": _launch_args(models, model), "launch_extra": list(options.extra_args)}
        model_header.update(launch)
        key = model_key(model_header)
        # T26: under extra arguments, the two Verify counting probes, once, before any step.
        check = await counting_check(adapter, deps.echo) if options.extra_args else None
        done: list[Done] = []
        library = deps.web(config.web).library  # the library an arm would read now, for the reuse test
        for step in row_steps(also_boundary=options.also_boundary, also_web_on=options.also_web_on,
                              also_web=options.also_web, also_context=options.also_context, repeat=options.repeat,
                              arms=options.arms):
            await _still(models, model)
            recorded = options.record and is_baseline(step)  # T42: reused only with its finished recording
            found = reusable(options.out_dir, step, key, binding.name, options,
                             expected_header(step, config, adapter.binding, library, options.replay),
                             {d.path for d in done},
                             (lambda p: _has_replayable_recording(p, deps.warn)) if recorded else None)
            if found is not None:
                deps.echo(f"{step.name}: reusing {found}")
                done.append(Done(step, found, _first(found), reused=True))
                continue
            deps.echo(f"{step.name}: running")
            path = await _run(step, config, binding, questions, options, deps, launch, check)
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


def _launch_args(models: LocalModels, model: LocalModel) -> list[str] | None:
    """T26: every argument this command passed to the server it started with `model`, without the executable
    and `-m <file>`. None when the row uses a server it did not start."""
    record = models.started
    if not models.running() or record is None or record.model != model.path:
        return None
    return list(record.argv[3:])


async def counting_check(adapter: ChatAdapter, echo: Callable[[str], None]) -> dict[str, Any]:
    """T26 item 6: `chat`'s two Verify counting probes on the loaded model, under this row's launch: whether the
    native count equals what the server reports processing. The outcome is recorded in the run headers and
    stored nowhere else, so it makes no count exact. Each probe is one generative dispatch, counted here."""
    verify = getattr(adapter, "verify_counting", None)
    if verify is None:
        return {"outcome": "not run", "detail": "the binding's adapter has no Verify counting", "dispatches": 0}
    try:
        probes, dispatches = await verify()
    except VerificationIncomplete as exc:
        result = {"outcome": "incomplete", "detail": str(exc), "dispatches": exc.dispatches}
    except HarnessError as exc:
        result = {"outcome": "not run", "detail": str(exc), "dispatches": 0}
    else:
        result = {"outcome": "match" if all(p.matches for p in probes) else "mismatch",
                  "probes": [{**dataclasses.asdict(p), "matches": p.matches} for p in probes],
                  "dispatches": dispatches}
    echo(f"counting under the extra launch arguments: {result['outcome']} ({result['dispatches']} dispatches)")
    return result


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
               deps: Deps, launch: Mapping[str, Any] | None = None, check: Mapping[str, Any] | None = None) -> Path:
    """`launch` (T26): the row's `launch_args` and `launch_extra`, for each header's `model`; `check`: the
    counting check under extra launch arguments, for each harness run's header (None: none was run)."""
    today = deps.today()
    if step.arm is None:
        run_id = new_id("probe")
        path = options.out_dir / f"{today}-{binding.name}-probe-{run_id[-8:]}.jsonl"
        with JsonlWriter(path) as out:
            await probe_step(out, deps.make(binding), binding, run_id=run_id, sizes=options.sizes,
                             repo_root=options.repo_root, echo=deps.echo, model_launch=launch)
        return path
    run_id = new_id("evalrun")
    path = options.out_dir / f"{today}-{binding.name}-{step.arm}-{run_id[-8:]}.jsonl"
    header = dict(run_id=run_id, set_path=options.set_path, set_sha256=options.set_sha256, questions=len(questions),
                  repo_root=options.repo_root, arm=step.arm, model_launch=launch, **options.dated)
    stopped: list[dict] = []
    progress = item_progress(len(questions), stopped, deps.echo, deps.warn)
    recorder: Recorder | None = None
    with JsonlWriter(path) as out:
        if step.arm == ARM_BARE:
            await bare_step(out, deps.make(binding), binding, questions, header, progress)
        else:
            database = path.with_suffix(".db")
            settings = step_web(step, config.web)
            replay, more = options.replay, {}
            if replay is not None:  # T42: the recording answers; nothing here can reach a host
                web = replayed_web(settings, replay)
                more = {"now": lambda: replay.recorded_at, "misses": lambda: replay.misses,
                        "extra": {"web_source": "recording", "web_recording": replay.label()}}
            else:
                web = deps.web(settings)
                if options.record and is_baseline(step):
                    recorder = Recorder(recording_folder(path),
                                        secrets=[deps.environ.get(config.web.api_key_env) or ""])
                    web.wrap_transports(lambda inner: RecordingTransport(inner, recorder))
                    more = {"extra": {"web_recorded": recorder.folder.name}}
            if check is not None:  # T26
                more["extra"] = {**more.get("extra", {}), "counting_check": dict(check)}
            try:
                with ConversationStore.open(database) as store:
                    await harness_step(out, store, binding, web, step.arm, questions, header, progress,
                                       database=database, make=deps.make, context=step_context(step), **more)
            finally:
                if recorder is not None:
                    recorder.close()  # no manifest yet: an arm that did not finish leaves none
    if stopped:
        raise RowStopped(f"{step.name} stopped: {stopped[0]['detail']}; partial run kept at {path}")
    if recorder is not None:
        manifest = recorder.finish(
            run_id=run_id, question_set=str(options.set_path), question_set_sha256=options.set_sha256,
            web=settings.model_dump(mode="json", exclude={"api_key_env", "local_roots"}),
            harness=harness_revision(options.repo_root))
        deps.echo(f"{step.name}: recorded {manifest['entries']} responses to {recorder.folder}")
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
            records = _records(judged)
            have = [r for r in records[2:] if r.get("record") == "item"]
            if len(have) != len(items):
                d.not_judged = f"not judged: {judged.name} is incomplete; move it away to judge this run again"
                continue
            d.judged = judged
            redo = [i for i, r in enumerate(have) if unreached(r)]
            if not redo:
                continue
            what = f"{d.step.name}: {len(redo)} judgments in {judged.name} did not reach the judge"
            if judge is None:
                deps.echo(f"{what}; not judging them again ({why_not.removeprefix('not judged: ')})")
                continue
            adapter = deps.judge(judge)
            old, now = records[1], judge_header(adapter, d.header)
            if any(old.get(f) != now[f] for f in _SAME_JUDGE):
                deps.echo(f"{what}, but it was judged by {_judge_name(old)} and the judge is now {_judge_name(now)}; "
                          "move it away to judge the run again")
                continue
            for report in _reports_of(d.path, d.header["run_id"][-8:]):
                report.rename(_aside(report))
            aside = _aside(judged)
            judged.rename(aside)
            deps.echo(f"judging again {len(redo)} of {len(items)} answers of {d.step.name} with {judge.name}: they "
                      f"did not reach the judge ({aside.name} keeps the earlier judgments)")
            carried_from = {"file": aside.name, "judged_at": old.get("judged_at"),
                            "carried": len(items) - len(redo), "judged_again": len(redo)}
            with JsonlWriter(judged) as out:
                await rejudge_step(out, adapter, d.header, items, have, set(redo), carried_from, deps.echo)
            d.judged_again = (len(redo), len(items), aside.name)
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


# A judgment whose request never got an answer from the judge: the row judges it again (see `_judge_all`).
_UNREACHED = frozenset(str(k) for k in (ErrorKind.CONNECT, ErrorKind.TIMEOUT, ErrorKind.STREAM_BROKEN))
_SAME_JUDGE = ("judge_binding", "judge_model_id", "judge_sampling")
_REPORT_NAME = re.compile(r"^.+-(?:compare|repeats)-(?P<ids>[^.]+)\.md$")
_ASIDE_SUFFIXES = (".judged.jsonl", ".coverage.md", ".report.md", ".md")


def unreached(record: Mapping[str, Any]) -> bool:
    """A judged item whose judge request failed before the judge answered (connect, timeout, broken stream).
    Any other shape, from an older file or another failure, is not."""
    judge = record.get("judge")
    if not isinstance(judge, dict) or judge.get("status") != "failed":
        return False
    error = judge.get("error")
    return isinstance(error, dict) and error.get("kind") in _UNREACHED


def _judge_name(header: Mapping[str, Any]) -> str:
    return f"{header.get('judge_binding')} `{header.get('judge_model_id')}` {header.get('judge_sampling')}"


def _reports_of(run: Path, tail: str) -> list[Path]:
    """The reports built from a run's judged file: its coverage and report, and every comparison or repeats
    table in its folder whose run ids include this run's."""
    stem = _stem(run)
    found = [p for p in (run.with_name(stem + ".coverage.md"), run.with_name(stem + ".report.md")) if p.exists()]
    for path in sorted(run.parent.glob("*.md")):
        match = _REPORT_NAME.match(path.name)
        if match is not None and tail in match["ids"].split("-"):
            found.append(path)
    return found


def _aside(path: Path) -> Path:
    """Where a file built from judgments that did not reach the judge is set aside: `X.unreached-<n><suffix>`,
    the lowest n free. A judged file keeps `.judged.jsonl`, so nothing takes it for a run."""
    suffix = next(s for s in _ASIDE_SUFFIXES if path.name.endswith(s))
    base = path.name.removesuffix(suffix)
    n = 1
    while (target := path.with_name(f"{base}.unreached-{n}{suffix}")).exists():
        n += 1
    return target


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


def _web_lines(done: Sequence[Done], options: RowOptions) -> list[str]:
    """T42: where the row's web came from, when it was not simply the live web."""
    if options.replay is not None:
        label = options.replay.label()
        return [f"- Web: every harness arm read the recording {label['name']} (sha256 {label['sha256'][:12]}, "
                f"recorded {label['recorded_at']}); no search or page request was made. The time in each "
                "request is the recording's"]
    recorded = [d.header["web_recorded"] for d in done if is_baseline(d.step) and d.header.get("web_recorded")]
    return [f"- Web: live; the baseline's search and page responses are recorded in {name}" for name in recorded]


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
            if not any(reads_store(i) for i in items):  # every item recorded its coverage: nothing to read
                return render_coverage(d.header, coverage_rows(items, None))
            with read_copy(d.path.with_suffix(".db")) as store:  # a stored run is read, never changed
                return render_coverage(d.header, coverage_rows(items, store))

        coverage.append((d.step, _write_once(d.path.with_name(_stem(d.path) + ".coverage.md"), render)))
    runs = [d for d in done if d.step.arm is not None]
    compare_text = None
    if len(runs) > 1 and all(d.judged is not None for d in runs):  # T26: `--arms baseline` may leave one run
        judged = [_judged_run(d.judged) for d in runs]
        ids = "-".join(d.header["run_id"][-8:] for d in runs)
        # T38: per harness run, whether each answer's text was in what its turn sent (read-only, no model).
        sent = [None if d.step.arm == ARM_BARE else answer_text_sent(items, d.path.with_suffix(".db"))
                for d, (_, _, items) in zip(runs, judged)]
        compare_text = _write_once(runs[0].path.with_name(f"{today}-{runs[0].header['binding']}-compare-{ids}.md"),
                                   lambda: render_comparison(judged, sent))
    # `--repeat`: the baseline's runs side by side, written beside them like the other reports.
    repeats = [d for d in runs if d.step.arm == ARM_WEB_AUTO and d.step.trigger == "off"
               and not d.step.changed and not d.step.context]
    repeats_text = None
    if len(repeats) > 1 and all(d.judged is not None for d in repeats):
        ids = "-".join(d.header["run_id"][-8:] for d in repeats)
        repeats_text = _write_once(
            repeats[0].path.with_name(f"{today}-{repeats[0].header['binding']}-repeats-{ids}.md"),
            lambda: render_repeats([_judged_run(d.judged) for d in repeats]))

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
    if model_header.get("launch_extra"):  # T26
        lines.append(f"| Extra launch arguments | {' '.join(model_header['launch_extra'])} |")
    lines += ["", "## Harness", "",
              f"- Commit {harness.get('commit') or 'not recorded'} (uncommitted changes: "
              f"{'not recorded' if harness.get('dirty') is None else harness.get('dirty')})",
              f"- D8 rules {RULES}; harness arms ran with the source guards on, as chat does",
              f"- Corroboration (T22): {options.corroboration}",
              "- Evidence settings (T23): " + "; ".join(
                  f"{name} {options.evidence.get(name, default)}" for name, default in EVIDENCE_DEFAULTS.items()),
              f"- Question set {options.set_path} sha256 {options.set_sha256[:12]}",
              *_web_lines(done, options),
              "", "## Runs", "", "| Step | Run id | Run file | Judged |", "| --- | --- | --- | --- |"]
    for d in done:
        judged = "—" if d.step.arm is None else (d.judged.name if d.judged else d.not_judged)
        lines.append(f"| {d.step.name}{' (reused)' if d.reused else ''} | {d.header['run_id']} | {d.path.name} "
                     f"| {judged} |")
    again = [d for d in done if d.judged_again is not None]
    if again:
        lines.append("")
    for d in again:
        n, total, aside = d.judged_again
        lines.append(f"- {d.step.name}: {n} of {total} judgments judged again because they had not reached the judge; "
                     f"the earlier judgments are in {aside}")
    if options.arms == ARMS_BASELINE:  # T26
        lines += ["", f"Left out by `--arms baseline` (not run, not looked for): {', '.join(LEFT_OUT_BY_BASELINE)}."]
    lines += ["", "## Comparison", ""]
    if compare_text is None and len(runs) < 2:
        lines += [f"No comparison: the row has {len(runs)} run{'s' if len(runs) != 1 else ''} to compare "
                  f"({'--arms baseline without --repeat' if options.arms == ARMS_BASELINE else 'one arm'}).", ""]
    elif compare_text is None:
        reasons = sorted({d.not_judged for d in runs if d.not_judged})
        lines += [f"No comparison: {'; '.join(reasons)}. Judge each run file, then run `compare` on the judged files.",
                  ""]
    else:
        lines += [*_demoted(compare_text), ""]
    if len(repeats) > 1:
        lines += ["## Repeats of the baseline", ""]
        if repeats_text is None:
            reasons = sorted({d.not_judged for d in repeats if d.not_judged})
            lines += [f"No table: {'; '.join(reasons)}.", ""]
        else:
            lines += [*_demoted(repeats_text), ""]
    lines += ["## Packing probe", "", *_demoted(probe_text), "", "## Key-term coverage", ""]
    for step, text in coverage:
        lines += [f"### {step.name}", "", *_demoted(text, 3), ""]
    lines += [SPOT_CHECKS, "", "_Angel fills this section: answers read by hand, and anything the tables do not show._",
              "", ROW_RECORD.format(json.dumps({
                  "model": {f: model_header.get(f) for f in ("file", "path", "size_bytes", "modified", "build")},
                  "runs": [{"step": d.step.name, "arm": d.step.arm, "trigger": d.step.trigger, "run": str(d.path),
                            "judged": None if d.judged is None else str(d.judged),
                            **({"repeat": d.step.repeat} if d.step.repeat > 1 else {}),
                            **({"changed": dict(d.step.changed)} if d.step.changed else {}),
                            **({"context": dict(d.step.context)} if d.step.context else {})}
                           for d in done if d.step.arm]},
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
