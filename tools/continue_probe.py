"""Continuation probe: T51b Step 0 (DECISIONS D56, D58).

Starts llama-server on one model through the app's own launcher, sends a small fixed set of synthetic requests,
and writes what the server answered, with the harness's own token counts beside the server's, to one JSON file
in measurements/. That file is a result: it is not edited (AGENTS.md).

    uv run python tools/continue_probe.py --model <name or path> --launch row|config \\
        [--config config.local.toml] [--repeat 3] [--out PATH] [--cap N] [--continue-cap N] [--data-dir DIR]

`--launch row` is the `[local_models]` launch with `--reasoning off` added, as `evaluation row --extra-args
"--reasoning off"` builds it (D46). `--launch config` is that launch as the config has it.

The steps: identity (/props), cut_off (a request capped low enough to stop at `length`), form_a (the partial
answer as the final assistant message), form_b (the partial answer in history, then a user message asking to
continue). Each dispatch goes through the binding's own adapter (`count_input`, `_body`, `start`), one request
per step, no retries. An error status, a refusal or a malformed stream is recorded and the run goes on.

It records no durations, speeds or wall times, and judges nothing about an answer but the mechanical reading of
the join described at `read_join`.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import dataclasses
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Sequence

import httpx

from chat_harness.attempt import DiagnosticsBuilder
from chat_harness.config import load_config
from chat_harness.domain import (
    AttemptStatus,
    CallRole,
    ChatRequest,
    ConfigError,
    HarnessError,
    Message,
    Role,
    new_id,
)
from chat_harness.evaluation.row import extra_launch_args, find_model
from chat_harness.local_models import LoadRefused, LocalModels
from chat_harness.providers import make_adapter
from chat_harness.providers.openai_chat import _StreamState
from chat_harness.storage.store import default_db_path

TOOL = "tools/continue_probe.py"
REPO_ROOT = Path(__file__).resolve().parent.parent

# The fixed synthetic texts.
LAST_NUMBER = 300
PROMPT = f"Count from 1 to {LAST_NUMBER}. Write one number per line, digits only, and nothing else."
CONTINUE = "Continue exactly from where your last message stopped. Do not repeat anything and do not add any other text."
FALLBACK_PARTIAL = "\n".join(str(n) for n in range(1, 13)) + "\n13"

ROW_EXTRA = "--reasoning off"  # D46: how rows are launched
# Policy values, not measurements: the output caps sent.
DEFAULT_CAP = 64
DEFAULT_CONTINUE_CAP = {"row": 96, "config": 1536}  # with reasoning on, reasoning may come first
DEFAULT_REPEAT = 3
TAIL_CHARS = 400
SKIPPED_LISTED = 100  # at most this many skipped numbers are listed; the count is always given

# A key that names a duration or a speed. Nothing under such a key is written (AGENTS.md: no timings).
_DURATION_KEY = re.compile(r"ms|per_second|duration|seconds|elapsed")
# A server setting named for a duration or a speed (`params` is not one; `t_max_predict_ms` is). The setting's
# name is written as a value, never as a key, so the record's keys stay clear of _DURATION_KEY.
_DURATION_SETTING = re.compile(r"(^|_)ms($|_)|per_second|duration|seconds|elapsed")
_INT = re.compile(r"\d+")
_REASONING_FIELDS = ("reasoning_content", "reasoning")  # as the adapter reads them (openai_chat.py)

NOT_COVERED = [
    "One run on one model and one launch, with one prompt.",
    "Sampling is the launch's own, so the joins can differ from run to run.",
    "Nothing about speed: no durations, speeds or wall times are recorded.",
    "The admission count's exactness label is what the adapter gives without the store's verification records "
    "(no Verify counting record is looked up); the bar here is numerical equality.",
]


class ProbeRefused(Exception):
    """Nothing was started or sent."""


# ---------------------------------------------------------------- the join

def read_join(partial: str, continuation: str, *, continuation_cut: bool = False) -> dict[str, Any]:
    """A mechanical reading of `partial` followed by `continuation` as numbers one per line.

    The partial's complete lines end with a newline; its last line, when it does not, is the tail the
    continuation may complete. The lines read are the tail joined with the continuation, or, when the
    continuation opens with other text (a preface), the tail and then the continuation from its first digit.
    A last line cut at the cap must be a prefix of the next number. Blank lines are counted, not read.
    `join_clean` is null when there is nothing to read or a line is not an integer."""
    parts = partial.split("\n")
    complete, tail = parts[:-1], parts[-1]
    held = [int(line.strip()) for line in complete if _INT.fullmatch(line.strip())]
    last = held[-1] if held else None  # the last complete line that is an integer

    digit = re.search(r"\d", continuation)
    before = continuation[:digit.start()] if digit else None
    preface = bool(before and before.strip())
    if preface:
        text = (tail + "\n" if tail.strip() else "") + continuation[digit.start():]
    else:
        text = tail + continuation
    lines = text.split("\n")
    unread = None
    if continuation_cut and not text.endswith("\n") and lines:
        unread = lines.pop()
    elif lines and lines[-1] == "":
        lines.pop()  # the newline terminating the last complete number
    blank = sum(1 for line in lines if not line.strip())
    values = [line.strip() for line in lines if line.strip()]
    readable = digit is not None and bool(values) and all(_INT.fullmatch(v) for v in values)
    numbers = [int(v) for v in values] if readable else []
    first = numbers[0] if numbers else None
    held_set = set(held)
    repeated = list(dict.fromkeys(n for n in numbers if n in held_set))
    skipped: list[int] = []
    skipped_count = 0
    if last is not None and first is not None and first > last + 1:
        skipped_count = first - last - 1
        skipped = list(range(last + 1, min(first, last + 1 + SKIPPED_LISTED)))
    in_sequence = all(b == a + 1 for a, b in zip(numbers, numbers[1:])) if readable else None
    previous = numbers[-1] if numbers else last
    tail_matches = None
    if unread is not None and previous is not None:
        tail_matches = previous < LAST_NUMBER and str(previous + 1).startswith(unread)
    if tail_matches is False:
        clean = False
    elif not values and tail_matches and digit is not None:
        clean = not preface and blank == 0
    elif not readable or last is None:
        clean = None
    else:
        clean = (not preface and blank == 0 and first == last + 1 and bool(in_sequence) and not repeated)
    return {
        "last_number_in_partial": last,
        "partial_ends_mid_line": not partial.endswith("\n"),
        "partial_tail": tail,
        "text_before_first_number": before,
        "preface": preface,
        "first_number_in_continuation": first,
        "repeated_numbers": repeated,
        "skipped_numbers": skipped,
        "skipped_count": skipped_count,
        "in_sequence": in_sequence,
        "blank_lines": blank,
        "unread_last_line": unread,
        "unfinished_line_matches": tail_matches,
        "readable": readable,
        "numbers_read": len(numbers),
        "join_clean": clean,
    }


# ------------------------------------------------------------- recording

def _settings(value: Any, path: str = "") -> tuple[list[dict[str, Any]], list[str]]:
    """Server settings as [{setting, value}] by dotted path, so no server key becomes a key of the record.
    A setting named for a duration or a speed is left out and its path listed."""
    rows: list[dict[str, Any]] = []
    omitted: list[str] = []
    if isinstance(value, dict):
        items = [(f"{path}.{k}" if path else str(k), str(k), v) for k, v in value.items()]
    elif isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value):
        items = [(f"{path}[{i}]", "", v) for i, v in enumerate(value)]
    else:
        return [{"setting": path, "value": value}], []
    for sub, name, v in items:
        if name and _DURATION_SETTING.search(name):
            omitted.append(sub)
            continue
        more, gone = _settings(v, sub)
        rows.extend(more)
        omitted.extend(gone)
    return rows, omitted


def strip_duration_keys(value: Any, path: str = "") -> tuple[Any, list[str]]:
    """A copy without any key that names a duration or a speed, and the paths removed."""
    if isinstance(value, dict):
        out, gone = {}, []
        for k, v in value.items():
            sub = f"{path}.{k}" if path else str(k)
            if _DURATION_KEY.search(str(k)):
                gone.append(sub)
                continue
            out[k], more = strip_duration_keys(v, sub)
            gone.extend(more)
        return out, gone
    if isinstance(value, list):
        out_list, gone = [], []
        for i, v in enumerate(value):
            item, more = strip_duration_keys(v, f"{path}[{i}]")
            out_list.append(item)
            gone.extend(more)
        return out_list, gone
    return value, []


def _error(exc: BaseException) -> dict[str, str]:
    return {"type": type(exc).__name__, "message": str(exc)}


def _count_view(count) -> dict[str, Any]:
    return {"value": count.value, "method": count.method, "exactness": str(count.exactness)}


def _file_on_disk(path: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"path": path, "size_bytes": None, "modified_utc": None}
    if not isinstance(path, str) or not path:
        out["error"] = "no model_path in /props"
        return out
    try:
        st = os.stat(path)
    except OSError as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    out["size_bytes"] = st.st_size
    out["modified_utc"] = dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc).isoformat(timespec="seconds")
    return out


# ----------------------------------------------------------------- probing

class _Capture:
    """Keeps each stream event's data, as the adapter receives it, for the attempts it is asked to watch. The
    adapter's own parsing is unchanged; it reads no reasoning text, so the text is taken from here."""

    def __init__(self, adapter: Any) -> None:
        self.adapter = adapter
        self.watched: dict[str, list[str]] = {}

    def __enter__(self) -> _Capture:
        original = self.adapter._on_data

        def on_data(request, data, state, diag):
            sink = self.watched.get(request.attempt_id)
            if sink is not None:
                sink.append(data)
            return original(request, data, state, diag)

        self.adapter._on_data = on_data
        return self

    def __exit__(self, *exc: Any) -> None:
        with contextlib.suppress(AttributeError):
            del self.adapter._on_data  # the class's method again


def _reasoning_text(events: list[str]) -> str:
    parts: list[str] = []
    for data in events:
        try:
            chunk = json.loads(data)
        except ValueError:
            continue
        if not isinstance(chunk, dict):
            continue
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") if isinstance(choice, dict) else None
            if isinstance(delta, dict):
                parts.extend(delta[k] for k in _REASONING_FIELDS if isinstance(delta.get(k), str))
    return "".join(parts)


class Prober:
    """Dispatch and count through the selected llama-server adapter, including its native authentication."""

    def __init__(self, adapter: Any) -> None:
        self.adapter = adapter
        self.capture = _Capture(adapter)

    async def _render(self, messages: Sequence[Message]) -> str:
        rendered = await self.adapter._native_json("POST", "/apply-template", self.adapter._template_body(messages))
        prompt = rendered.get("prompt")
        if not isinstance(prompt, str):
            raise HarnessError("/apply-template returned no prompt")
        return prompt

    async def _tokens(self, content: str, *, add_special: bool) -> int:
        result = await self.adapter._native_json("POST", "/tokenize", {"content": content, "add_special": add_special,
                                                  "parse_special": True, "with_pieces": False})
        tokens = result.get("tokens")
        if not isinstance(tokens, list):
            raise HarnessError("/tokenize returned no list of tokens")
        return len(tokens)

    async def _form_a_counts(self, base: Sequence[Message], partial: str) -> dict[str, Any]:
        """Form A's three counts from the server's own endpoints, each with how it was made."""
        out: dict[str, Any] = {}
        full_messages = [*base, Message(Role.ASSISTANT, partial)]
        rendered = base_rendered = None
        # UNVERIFIED: how this build's /apply-template renders a final assistant message (closed and a new turn
        # opened, or left open); the tails below show it.
        try:
            rendered = await self._render(full_messages)
            out["i_rendered_with_final_assistant"] = {
                "how": "/apply-template on the messages with the final assistant one, then /tokenize of that "
                       "rendering with add_special and parse_special (as the adapter counts)",
                "value": await self._tokens(rendered, add_special=True)}
        except (HarnessError, httpx.HTTPError) as exc:
            out["i_rendered_with_final_assistant"] = {"how": "as below; it failed", "value": None,
                                                      "error": _error(exc)}
        try:
            base_rendered = await self._render(base)
            base_n = await self._tokens(base_rendered, add_special=True)
            partial_n = await self._tokens(partial, add_special=False)
            out["ii_base_plus_partial"] = {
                "how": "/apply-template on [user PROMPT] alone, /tokenize of it with add_special and parse_special; "
                       "plus /tokenize of the partial alone without special tokens added (parse_special on)",
                "value": base_n + partial_n, "base": base_n, "partial": partial_n}
        except (HarnessError, httpx.HTTPError) as exc:
            out["ii_base_plus_partial"] = {"how": "as above; it failed", "value": None, "error": _error(exc)}
        if base_rendered is not None:
            try:
                out["iii_joined_string"] = {
                    "how": "/tokenize once of the rendering of [user PROMPT] followed directly by the partial, with "
                           "add_special and parse_special",
                    "value": await self._tokens(base_rendered + partial, add_special=True)}
            except (HarnessError, httpx.HTTPError) as exc:
                out["iii_joined_string"] = {"how": "as above; it failed", "value": None, "error": _error(exc)}
        else:
            out["iii_joined_string"] = {"how": "not made: the base rendering failed", "value": None}
        out["rendering_tail"] = None if rendered is None else rendered[-TAIL_CHARS:]
        out["base_rendering_tail"] = None if base_rendered is None else base_rendered[-TAIL_CHARS:]
        return out

    # --- one dispatch ---------------------------------------------------------

    async def dispatch(self, step: str, messages: Sequence[Message], cap: int) -> dict[str, Any]:
        adapter = self.adapter
        messages = tuple(messages)
        record: dict[str, Any] = {"step": step}
        budget = dataclasses.replace(adapter.binding.execution.budget(), max_output_tokens=cap)
        # The role is not sent. No admitted count is set on the request: the adapter would compare it with the
        # report and downgrade later labels on a mismatch; this probe compares the two itself.
        request = ChatRequest(
            conversation_id="continue-probe", turn_id=new_id("probe"), attempt_id=new_id("patt"),
            call_role=CallRole.VERIFICATION, binding_name=adapter.binding.name,
            model_id=adapter.binding.model.model_id or "", messages=messages, budget=budget,
            model_identity=getattr(adapter, "identity", None))
        body = adapter._body(request)
        record["request"] = {
            "messages": [{"role": m.role.value, "content": m.content} for m in messages],
            "max_output_tokens": cap,
            "body_other_fields": {k: v for k, v in body.items() if k != "messages"},
            "built_by": "the adapter (_body); sent by adapter.start",
        }
        try:
            count = await adapter.count_input(messages)
        except Exception as exc:  # recorded; the dispatch still goes out
            record["harness_count"] = {"value": None, "error": _error(exc)}
            harness_value = None
        else:
            record["harness_count"] = _count_view(count)
            harness_value = count.value
        if step.startswith("form_a"):
            record["server_counts"] = await self._form_a_counts(messages[:-1], messages[-1].content)

        events: list[str] = []
        self.capture.watched[request.attempt_id] = events
        try:
            stream = adapter.start(request)
            async for _ in stream:
                pass
            result = stream.result
        except Exception as exc:
            record["reported"] = {"status": "not dispatched", "error": _error(exc)}
            record["count_equals_server_total"] = None
            return record
        finally:
            self.capture.watched.pop(request.attempt_id, None)
        diagnostics = result.diagnostics
        state = _StreamState()
        state.usage = result.usage
        diag = DiagnosticsBuilder(server_prompt_tokens=diagnostics.server_prompt_tokens,
                                  server_cached_tokens=diagnostics.server_cached_tokens)
        total = adapter._reported_input_total(state, diag)  # processed plus reused, each once
        reasoning = _reasoning_text(events)
        usage, _ = strip_duration_keys(diagnostics.raw_usage) if diagnostics.raw_usage is not None else (None, [])
        record["reported"] = {
            "status": str(result.status),
            "error": None if result.error is None else {"kind": str(result.error.kind), "message": result.error.message,
                                                        "http_status": result.error.http_status},
            "http_status": diagnostics.http_status,
            "finish_reason": None if result.finish_reason is None else str(result.finish_reason),
            "answer_text": result.text,
            "reasoning_text": reasoning,
            "reasoning_chars": len(reasoning),
            "timings": {"prompt_n": diagnostics.server_prompt_tokens, "cache_n": diagnostics.server_cached_tokens,
                        "predicted_n": diagnostics.server_generated_tokens},
            "server_input_total": total,
            "usage": usage,
            "warnings": list(diagnostics.warnings),
        }
        record["count_equals_server_total"] = (None if harness_value is None or total is None
                                               else harness_value == total)
        return record

    # --- the steps --------------------------------------------------------------

    async def identity(self) -> dict[str, Any]:
        adapter = self.adapter
        out: dict[str, Any] = {"step": "identity"}
        try:
            await adapter.prepare()
        except Exception as exc:
            out["prepare_error"] = _error(exc)
        props = getattr(adapter, "last_props", None)
        if not isinstance(props, dict):
            out["error"] = "no /props read"
            return out
        identity = getattr(adapter, "identity", None)
        if identity is None:
            try:
                identity = adapter._identify(props)
            except Exception as exc:
                out["identity_error"] = _error(exc)
        out["model_identity"] = None if identity is None else dataclasses.asdict(identity)
        out["model_file"] = _file_on_disk(props.get("model_path"))
        out["build"] = props.get("build_info")
        template = props.get("chat_template")
        out["chat_template"] = ({"sha256": hashlib.sha256(template.encode("utf-8")).hexdigest(),
                                 "length_chars": len(template)} if isinstance(template, str) else None)
        settings = props.get("default_generation_settings")
        out["slot_context"] = settings.get("n_ctx") if isinstance(settings, dict) else None
        rows, omitted = _settings(settings) if settings is not None else ([], [])
        out["default_generation_settings"] = rows
        out["default_generation_settings_left_out"] = omitted  # named for a duration or a speed
        out["props_top_level_keys"] = sorted(str(k) for k in props)
        out["counting_notes"] = list(getattr(adapter, "notes", []) or [])
        return out


def _verdict(values: list[Any], *, what: str, refused: int) -> dict[str, str]:
    if not values:
        return {"verdict": "not seen", "basis": f"no {what}: the steps did not run"}
    if any(v is False for v in values):
        bad = [i + 1 for i, v in enumerate(values) if v is False]
        return {"verdict": "failed", "basis": f"{what} false in repetition(s) {bad} of {len(values)}"}
    if all(v is True for v in values):
        return {"verdict": "held", "basis": f"{what} true in all {len(values)} repetition(s)"}
    missing = [i + 1 for i, v in enumerate(values) if v is None]
    note = f"; {refused} request(s) not completed by the server" if refused else ""
    return {"verdict": "not seen", "basis": f"{what} unknown in repetition(s) {missing} of {len(values)}{note}"}


def summary_lines(cut: dict[str, Any], form_a: list[dict[str, Any]], form_b: list[dict[str, Any]]) -> list[dict]:
    lines = []
    reported = cut.get("reported") or {}
    if reported.get("status") != str(AttemptStatus.COMPLETED):
        first = {"verdict": "not seen", "basis": f"the cut-off request was not completed: {reported.get('status')}"
                 + (f" ({reported['error']})" if reported.get("error") else "")}
    elif reported.get("finish_reason") == "length" and reported.get("answer_text"):
        first = {"verdict": "held", "basis": "finish length with answer text"}
    else:
        first = {"verdict": "failed", "basis": f"finish {reported.get('finish_reason')}, answer text "
                 f"{len(reported.get('answer_text') or '')} chars"}
    lines.append({"line": "The cut-off step ended with length and left answer text.", **first})

    def refused(records: list[dict]) -> int:
        return sum(1 for r in records if (r.get("reported") or {}).get("status") != str(AttemptStatus.COMPLETED))

    for name, records in (("Form A", form_a), ("Form B", form_b)):
        counts = [r.get("count_equals_server_total") for r in records]
        joins = [(r.get("join") or {}).get("join_clean") for r in records]
        lines.append({"line": f"{name}: the harness count equals the server's input total, every repetition.",
                      **_verdict(counts, what="count_equals_server_total", refused=refused(records))})
        lines.append({"line": f"{name}: the join is clean, every repetition.",
                      **_verdict(joins, what="join_clean", refused=refused(records))})
    return lines


async def probe(adapter: Any, *, cap: int, continue_cap: int, repeat: int) -> dict[str, Any]:
    """The steps, in order; returns their part of the record."""
    prober = Prober(adapter)
    with prober.capture:
        identity = await prober.identity()
        user = Message(Role.USER, PROMPT)
        cut = await prober.dispatch("cut_off", [user], cap)
        reported = cut.get("reported") or {}
        answer = reported.get("answer_text") or ""
        if reported.get("finish_reason") == "length" and answer:
            partial, source, why = answer, "cut_off", None
        else:
            partial, source = FALLBACK_PARTIAL, "fallback"
            why = (f"the cut-off step's finish was {reported.get('finish_reason')!r} and its answer text was "
                   f"{len(answer)} chars; the fixed fallback partial is used")
        cut["partial_source"] = source
        if why:
            cut["partial_note"] = why
        partial_record = {"text": partial, "partial_source": source}
        form_a, form_b = [], []
        assistant = Message(Role.ASSISTANT, partial)
        # UNVERIFIED: that this build continues a final assistant message (a prefill) with no request field
        # added. The request is sent as the adapter builds it; a refusal is recorded.
        for n in range(1, repeat + 1):
            record = await prober.dispatch(f"form_a.{n}", [user, assistant], continue_cap)
            form_a.append(_with_join(record, partial))
        for n in range(1, repeat + 1):
            record = await prober.dispatch(f"form_b.{n}", [user, assistant, Message(Role.USER, CONTINUE)],
                                           continue_cap)
            form_b.append(_with_join(record, partial))
    return {"identity": identity, "cut_off": cut, "partial": partial_record, "form_a": form_a, "form_b": form_b,
            "lines": summary_lines(cut, form_a, form_b)}


def _with_join(record: dict[str, Any], partial: str) -> dict[str, Any]:
    reported = record.get("reported") or {}
    if reported.get("status") == str(AttemptStatus.COMPLETED):
        record["join"] = read_join(partial, reported.get("answer_text") or "",
                                   continuation_cut=reported.get("finish_reason") == "length")
    else:
        record["join"] = {"join_clean": None, "basis": "the request was not completed by the server"}
    return record


# ------------------------------------------------------------------ the file

def _git(*args: str) -> str | None:
    try:
        done = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def provenance() -> dict[str, Any]:
    head = _git("rev-parse", "HEAD")
    status = _git("status", "--porcelain")
    return {
        "tool_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "git_head": None if head is None else head.strip(),
        "git_uncommitted_changes": None if status is None else bool(status.strip()),
    }


def build_record(result: dict[str, Any], *, launch: dict[str, Any], cap: int, continue_cap: int, repeat: int,
                 today: dt.date) -> dict[str, Any]:
    record = {
        "what": "T51b Step 0: how llama-server continues a cut-off answer in two request forms, and whether the "
                "harness's admission count equals the server's input total for each request sent (D56, D58)",
        "written_by": {"tool": TOOL, "note": "written by the tool and not edited afterwards"},
        "date_utc": today.isoformat(),
        **provenance(),
        "launch": launch,
        "texts": {"prompt": PROMPT, "continue": CONTINUE, "fallback_partial": FALLBACK_PARTIAL},
        "repeat": repeat,
        "caps": {"cut_off": cap, "continue": continue_cap},
        "not_covered": NOT_COVERED,
        **result,
    }
    clean, gone = strip_duration_keys(record)
    clean["left_out_keys"] = gone  # keys named for a duration or a speed, never written
    return clean


def default_out(root: Path, model_path: str, launch: str, today: dt.date) -> Path:
    return root / "measurements" / f"{today.isoformat()}-continue-probe-{Path(model_path).stem}-{launch}.json"


def write_record(record: dict[str, Any], out: Path, *, numbered: bool) -> Path:
    """Exclusive create. With `numbered`, `-2`, `-3`, ... are tried when the name exists; otherwise an existing
    file is an error. Never overwrites."""
    text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    candidates = [out] if not numbered else [out, *(out.with_name(f"{out.stem}-{n}{out.suffix}")
                                                    for n in range(2, 1000))]
    for path in candidates:
        try:
            with path.open("x", encoding="utf-8") as handle:
                handle.write(text)
        except FileExistsError:
            continue
        return path
    raise FileExistsError(f"{out} exists" + (" and so do its numbered names" if numbered else ""))


# -------------------------------------------------------------------- launch

async def start_server(models: LocalModels, model, echo, *, peers: Sequence[LocalModels] = ()) -> None:
    """All launchers belong to this new probe. Check their endpoints under the Models panel's lock."""
    with models.switch_lock():
        for line in await models.load(model, peers=peers):
            echo(line)


async def _run(args: argparse.Namespace, out: Path | None) -> tuple[Path, dict[str, Any]]:
    config = load_config(args.config)
    if config.local_models is None:
        raise ConfigError("the probe starts llama-server through [local_models], which the config does not have")
    binding = config.binding(config.local_models.binding)
    raw_extra = ROW_EXTRA if args.launch == "row" else None
    extra, settings = extra_launch_args(config.local_models, raw_extra)
    # The measurement retains the complete command. Refuse inline credentials before the
    # launcher can log or persist it. Environment-supplied binding authentication still works.
    for arg in settings.args:
        flag = arg.partition("=")[0].replace("_", "-")
        if flag in {"--api-key", "--hf-token", "-hft"}:
            raise ProbeRefused(f"{flag} carries an inline credential; supply it through the environment")
    data_dir = args.data_dir or default_db_path().parent
    models = LocalModels(settings, binding, data_dir=data_dir)
    peers = [LocalModels(peer, config.binding(peer.binding), data_dir=data_dir)
             for peer in (config.mlx_models, config.lamq_models) if peer is not None]
    model = find_model(models, args.model)
    today = dt.datetime.now(dt.timezone.utc).date()
    target = out or default_out(REPO_ROOT, model.path, args.launch, today)
    try:
        await start_server(models, model, print, peers=peers)
        started = models.started
        launch = {
            "launch": args.launch,
            "argv": None if started is None else list(started.argv),
            "added_to_config_args": list(extra),
            "config_args": list(config.local_models.args),
            "how_established": "the command this tool's launcher (LocalModels) started llama-server with; "
                               "--launch row adds --reasoning off as `evaluation row --extra-args` does (D46)",
        }
        adapter = make_adapter(binding)  # retries off in its transport, as the app's
        result = await probe(adapter, cap=args.cap, continue_cap=args.continue_cap, repeat=args.repeat)
    finally:
        await models.shutdown()  # only the server this command started
    record = build_record(result, launch=launch, cap=args.cap, continue_cap=args.continue_cap, repeat=args.repeat,
                          today=today)
    return write_record(record, target, numbered=out is None), record


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="T51b Step 0: start llama-server on one model through the app's "
                                                 "launcher and probe how it continues a cut-off answer.")
    parser.add_argument("--model", required=True, help="GGUF file under local_models.folders, by path or file name")
    parser.add_argument("--launch", required=True, choices=("row", "config"),
                        help="row: [local_models] args plus --reasoning off (D46); config: [local_models] args as "
                             "they are")
    parser.add_argument("--config", default="config.local.toml")
    parser.add_argument("--repeat", type=int, default=DEFAULT_REPEAT,
                        help=f"repetitions of each form (default {DEFAULT_REPEAT})")
    parser.add_argument("--out", type=Path, help="the record's path; it must not exist")
    parser.add_argument("--cap", type=int, default=DEFAULT_CAP,
                        help=f"output cap of the cut-off request (default {DEFAULT_CAP})")
    parser.add_argument("--continue-cap", type=int, default=None,
                        help="output cap of each continuation (default 96 for --launch row, 1536 for --launch config)")
    parser.add_argument("--data-dir", type=Path,
                        help="where the launcher keeps llama-server.log and its record (default: the conversation "
                             "store's folder, as serve uses)")
    args = parser.parse_args(argv)
    if args.continue_cap is None:
        args.continue_cap = DEFAULT_CONTINUE_CAP[args.launch]
    if args.repeat < 1 or args.cap < 1 or args.continue_cap < 1:
        parser.error("--repeat, --cap and --continue-cap must be at least 1")
    return args


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    out = None if args.out is None else Path(os.path.expanduser(str(args.out)))
    if out is not None and out.exists():
        print(f"refused: {out} already exists; it is not overwritten", file=sys.stderr)
        return 1
    try:
        path, record = asyncio.run(_run(args, out))
    except (ProbeRefused, LoadRefused) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except FileExistsError as exc:
        print(f"refused: {exc}; nothing is overwritten", file=sys.stderr)
        return 1
    except HarnessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted; no record written", file=sys.stderr)
        return 130
    print(f"written: {path}")
    for n, line in enumerate(record["lines"], 1):
        print(f"{n}. {line['line']} {line['verdict']} ({line['basis']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
