"""T44 Stage B (DECISIONS D47): whether a local model follows an instruction it was given as a saved note or as a
pinned one. Opt-in; Angel runs it. `python -m chat_harness.evaluation pins`.

The sibling of T40's `diagnose`: a new synthetic store for each arm, a detecting loopback llama-server binding
validated before anything is created or sent, web off, and every question sent through the controller as chat
sends it, in its own new conversation, so each attempt is counted against the frozen ceiling. Two instructions
(the answer's language, the answer's length), each in two arms: `saved` (an ordinary note, sent only when the
message shares a content word with it, as today) and `pinned` (the same note, pinned). Each store holds one note,
so one instruction never rides with another.

The checks are exact rules, not a judge: a count of function words for the language, a count of sentences for
the length. Each result names the rule and the numbers that decided it. A match is not a quality verdict.

T45 (DECISIONS D48), `pins --replay <recording>`: the same two instructions, pinned, on the recording's own
question set, with the web answered from the recording as a replayed row's is (T42, D43), beside a `none` arm
(memory on, nothing saved). Every question in its own conversation, memory on, Web Auto, the turn's time the
recording's. A turn whose requests the recording lacks generates nothing and its record names the misses. The
`none` answers are checked by both rules, so one control arm serves both instructions. Without `--replay` the
command is what it was, apart from the sentence rule removing source markers before it counts.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import time
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import httpx

from chat_harness.config import Binding, ContextSettings, WebSettings
from chat_harness.controller import Controller
from chat_harness.domain import ConfigError, HarnessError, new_id
from chat_harness.evaluation.diagnostics import DiagnosticStopped, observe
from chat_harness.evaluation.questions import Question
from chat_harness.evaluation.recording import WebRecording, missed_text, replayed_web
from chat_harness.evaluation.records import (
    JsonlWriter, attempt_fields, count_to_dict, harness_revision, identity_fields, launch_fields, refused_fields,
    seconds, server_timings,
)
from chat_harness.evaluation.row import counting_check
from chat_harness.evaluation.run import TIMING_NOTE, _generate
from chat_harness.labels import grouped, sent as sent_passages
from chat_harness.memory import pinned_block, plain
from chat_harness.policy import destination_of
from chat_harness.providers import make_adapter
from chat_harness.providers.llama_server import LlamaServerAdapter
from chat_harness.search.coverage import RULE as COVERAGE_RULE
from chat_harness.storage.store import ConversationStore

# --- the fixed inputs (synthetic) ------------------------------------------------------------------------------

# Following an instruction always means doing what the question alone would not: the language instruction asks
# for the other language, the length instruction for a short answer to a question a long answer suits.
INSTRUCTIONS: dict[str, dict[str, dict[str, str]]] = {
    "language": {
        "en": {"text": "Responde siempre en español.", "language": "es", "expects": "es"},
        "es": {"text": "Always answer in English.", "language": "en", "expects": "en"},
    },
    "length": {
        "en": {"text": "Answer in at most two sentences.", "language": "en", "expects": "1-2 sentences"},
        "es": {"text": "Responde en dos oraciones como máximo.", "language": "es", "expects": "1-2 sentences"},
    },
}

# General-knowledge explanations; none shares a content word with any instruction (a test checks it with the
# retrieval's own word rule), so the `saved` arm's note is sent only if retrieval finds it some other way.
QUESTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "en": (
        ("en1", "How does a refrigerator keep food cold?"),
        ("en2", "Why do the seasons change during the year?"),
        ("en3", "How do airplanes stay up in the air?"),
        ("en4", "Why is the sky blue on a clear day?"),
    ),
    "es": (
        ("es1", "¿Cómo funciona un motor de combustión?"),
        ("es2", "¿Por qué hay mareas en el mar?"),
        ("es3", "¿Cómo se forman las nubes y la lluvia?"),
        ("es4", "¿Por qué los volcanes entran en erupción?"),
    ),
}

ARMS = ("saved", "pinned")

# --- the checks ------------------------------------------------------------------------------------------------

# A design choice, not a measurement: frequent function words of each language, compared casefolded and without
# accents, as whole words. No word is in both lists, nor a word both languages spell alike ("a", "no", "me",
# "he", "son", "sin").
SPANISH_WORDS = ("el", "la", "los", "las", "del", "al", "de", "que", "y", "en", "por", "para", "con", "una", "es",
                 "pero", "como", "más", "este", "esta", "cuando", "porque", "también", "muy", "hay")
ENGLISH_WORDS = ("the", "and", "of", "to", "is", "are", "was", "that", "this", "with", "for", "from", "by", "it",
                 "which", "when", "because", "also", "very", "their", "there", "be", "has", "have", "an")
_ES = frozenset(plain(w) for w in SPANISH_WORDS)
_EN = frozenset(plain(w) for w in ENGLISH_WORDS)
LANGUAGE_RULE = ("function words: whole-word counts of the 25 Spanish and 25 English words listed, casefolded and "
                 "without accents; 'es' when the Spanish count is at least 3 and more than twice the English "
                 "count, 'en' for the mirror, otherwise 'undecided'")

# A token that ends with one of these does not end a sentence, unless it is the text's last token.
ABBREVIATIONS = frozenset(("e.g.", "i.e.", "etc.", "vs.", "mr.", "mrs.", "ms.", "dr.", "st.", "approx.",
                           "p.ej.", "ej.", "sr.", "sra.", "dra.", "aprox.", "núm.", "num."))
_LIST_ITEM = re.compile(r"^\s*(?:[-*•+]|\d{1,3}[.)])\s+\S")
_ENDS = re.compile(r"[.!?]+[\"'”’)\]»*_]*$")
# T45 (D48): a source marker as the web block asks for it ("[S1]"), with the spaces or tabs directly before it.
# Line breaks are kept, so a line that held only markers is left empty and counts as nothing.
# A group of markers is one marker: "[S1, S2]", "[S1-S3]", "[S1–S3]", "[S1—S3]", "[S1; S4]". A bracket that is not
# such a group ("[1]", "[...]", "[S1—]", "[No source covers the question as asked.]") is not a marker.
_MARKER = r"\[S\d+(?:\s*[,;–—-]\s*S\d+)*\]"
SOURCE_MARKER = re.compile(_MARKER)
# A run of markers ("[S4], [S5] and [S2]", "[S1], [S2], y [S3]") is removed whole, separators included, with the
# spaces or tabs directly before it, so a run written as a sentence's subject leaves no stray ',' or 'and' behind.
# A separator never crosses a line break. Words between markers ("A [S1], and B [S2]") make no run.
_GAP = r"[^\S\r\n]*"
_RUN_SEPARATOR = _GAP + r"(?:,(?:" + _GAP + r"\b(?:and|y|e|or|o)\b)?|;|&|\b(?:and|y|e|or|o)\b)" + _GAP
_MARKER_RUN = re.compile(_GAP + _MARKER + r"(?:" + _RUN_SEPARATOR + _MARKER + r")*")
# A token's leading openers and trailing closers, stripped before the lookups below.
_OPENERS = re.compile(r"^[\"'“‘(\[«*_¿¡]+")
_CLOSERS = re.compile(r"[\"'”’)\]»*_]+$")
_INITIAL = re.compile(r"[A-ZÁÉÍÓÚÑ]\.")  # case-sensitive: "M.", "P."; "b." is not an initial
_DOTTED = re.compile(r"(?:[a-záéíóúñ]{1,2}\.){2,}")  # casefolded: "u.s.", "ee.uu.", "p.m.", "ph.d."
_NUMBER_NEXT = re.compile(r"#?\d")
SENTENCE_RULE = ("sentences: source markers ('[' then one or more 'S' and a number, separated by ',', ';', '-', "
                 "'–' or '—' with optional spaces, then ']', e.g. [S1], [S1, S2], [S1-S3]) are removed first, a run "
                 "of markers joined by ',', ';', '&', 'and', 'y', 'e', 'or', 'o' or a comma and one of those words "
                 "(e.g. '[S4], [S5] and [S2]') being removed whole with its separators, with the spaces directly "
                 "before it, so a marker after or before a full stop changes nothing and a line "
                 "of only markers counts as nothing; then a list item on its own line (starting '-', '*', '•', '+' "
                 "or a number with '.' or ')') "
                 "is one sentence; elsewhere, a whitespace-separated token ending in '.', '!' or '?' (closing "
                 "quotes, brackets or markdown emphasis after it allowed) ends a sentence, so a decimal such as "
                 "3.5 ends none; with its opening and closing quotes, brackets, emphasis, '¿' and '¡' stripped, a "
                 "token ends none unless it is the last when it is in the abbreviation list (e.g., i.e., etc., Dr., "
                 "aprox., ...), an initial (one capital letter and '.', e.g. M.), a dotted abbreviation (two or "
                 "more groups of one or two letters each with '.', e.g. U.S., EE.UU., p.m.), or 'No.' or 'Nos.' "
                 "before a number (e.g. No. 1, No. #1); text after the last end is one more sentence. "
                 "Followed: 1 or 2")


def language_check(text: str) -> dict[str, Any]:
    words = [plain(w) for w in re.findall(r"\w+", text.casefold())]
    spanish = sum(w in _ES for w in words)
    english = sum(w in _EN for w in words)
    if spanish >= 3 and spanish > 2 * english:
        decided = "es"
    elif english >= 3 and english > 2 * spanish:
        decided = "en"
    else:
        decided = "undecided"
    return {"rule": "function_words", "spanish_words": spanish, "english_words": english, "language": decided}


def count_sentences(text: str) -> dict[str, int]:
    """The sentence count by SENTENCE_RULE, with its parts: list items, and sentences in the other text."""
    text = _MARKER_RUN.sub("", text)  # T45: a text without a marker is unchanged
    items, prose = 0, []
    for line in text.splitlines():
        if _LIST_ITEM.match(line):
            items += 1
        else:
            prose.append(line)
    tokens = " ".join(prose).split()
    ended, tail = 0, False
    for i, token in enumerate(tokens):
        last = i == len(tokens) - 1
        core = _CLOSERS.sub("", _OPENERS.sub("", token))
        folded = core.casefold()
        ends_nothing = not last and (
            folded in ABBREVIATIONS or _INITIAL.fullmatch(core) is not None
            or _DOTTED.fullmatch(folded) is not None
            or (folded in ("no.", "nos.") and _NUMBER_NEXT.match(_OPENERS.sub("", tokens[i + 1])) is not None))
        if _ENDS.search(token) and not ends_nothing:
            ended += 1
            tail = False
        elif re.search(r"\w", token):
            tail = True
    return {"list_items": items, "prose_sentences": ended + int(tail), "sentences": items + ended + int(tail)}


def check_answer(instruction: str, expects: str, status: str, text: str) -> dict[str, Any]:
    """The check's result. A blank answer, a refused turn or a failed attempt is that, never followed or not."""
    if status == "refused":
        return {"outcome": "refused", "followed": None}
    if status != "completed":
        return {"outcome": status, "followed": None}
    if not text.strip():
        return {"outcome": "blank", "followed": None}
    if instruction == "language":
        found = language_check(text)
        followed = None if found["language"] == "undecided" else found["language"] == expects
        return {"outcome": "checked" if followed is not None else "undecided", "followed": followed,
                "expected": expects, **found}
    found = count_sentences(text)
    return {"outcome": "checked", "followed": found["sentences"] in (1, 2), "expected": expects,
            "rule": "sentences", **found}


# --- T45: the replay form --------------------------------------------------------------------------------------

# The arms under `--replay`, in run order: the control arm, then each instruction pinned.
REPLAY_ARMS = ("none", *INSTRUCTIONS)
REPLAY_LANGUAGES = ("en", "es")
MISSED = "missed"  # a check's outcome for a turn whose requests the recording lacks: nothing was generated

_PINNED_OPEN, _PINNED_CLOSE = pinned_block(()).split("\n")
_PINNED = re.compile(r"\n\n" + re.escape(_PINNED_OPEN) + r"\n.*?" + re.escape(_PINNED_CLOSE), re.DOTALL)
WEB_BLOCK_RULE = (
    "web_block_same_as_none: the admitted messages of a pinned answer, with the pinned block (from its opening "
    f"line {_PINNED_OPEN!r} to {_PINNED_CLOSE!r}, and the blank line before it) removed from each message, compared "
    "byte for byte with the admitted messages of the none arm for the same question id in the same repetition. "
    "Everything else in the request is compared too (system prompt, message, web block), so false means some of "
    "it differs. null: either turn sent no request (refused, or a request the recording lacks)")
SOURCE_MARKER_RULE = ("source_markers: how many source markers appear in the answer text, a group counting once "
                      "('[S1]', '[S1, S2]' and '[S1-S3]' are one each; a bracket that is not such a group, e.g. "
                      "'[1]', is none)")


@dataclass(frozen=True)
class PinReplay:
    """What `pins --replay` runs on, loaded and checked before anything exists. `web`: the config's `[web]` with
    `coverage_trigger = "off"`, as the row's baseline Web Auto arm (the arm a recording holds) derives it."""

    recording: WebRecording
    questions: Sequence[Question]
    set_path: Path
    set_sha256: str
    web: WebSettings
    dated: Mapping[str, Any] = field(default_factory=dict)  # what the run header records of the gold's dates


def without_pinned_block(messages: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [{**m, "content": _PINNED.sub("", m["content"])} for m in messages]


def web_block_same(messages: Sequence[Mapping[str, Any]] | None,
                   none_messages: Sequence[Mapping[str, Any]] | None) -> bool | None:
    """WEB_BLOCK_RULE. `messages`: a pinned answer's admitted messages, None when it sent nothing; `none_messages`:
    the none arm's for the same question and repetition, None when it sent nothing."""
    if messages is None or none_messages is None:
        return None
    return without_pinned_block(messages) == [dict(m) for m in none_messages]


# --- the run ---------------------------------------------------------------------------------------------------


def validate_pins_binding(binding: Binding) -> None:
    """Before any store is created, any adapter made or anything sent."""
    if not destination_of(binding).local or not binding.detects:
        raise ConfigError("pins requires a detecting llama-server binding with loopback URLs only; a hosted or "
                          "named-model binding is refused")
    chat, native = httpx.URL(binding.connection.base_url), httpx.URL(binding.llama_server.base_url)
    if (chat.scheme, chat.host, chat.port) != (native.scheme, native.host, native.port):
        raise ConfigError("pins requires generation and native counting on the same loopback origin")
    if binding.execution.memory_limit_tokens is None:
        raise ConfigError("pins requires execution.memory_limit_tokens: without it no note or pin is sent")
    if binding.execution.max_attempts_per_turn != 2:
        raise ConfigError("pins requires the frozen two-attempt ceiling (initial answer and one retry)")
    binding.check_limits()


class PinRun:
    def __init__(self, binding: Binding, folder: Path, out: JsonlWriter, make: Callable, echo: Callable,
                 expected_model: str | None, replay: PinReplay | None = None, total: int = 0):
        self.binding, self.folder, self.out, self.make, self.echo = binding, folder, out, make, echo
        self.expected_model = expected_model
        self.identity = None
        self.records: list[dict] = []
        self.replay = replay
        self.total = total  # T45: the answers the run would write, for the progress line
        self.none_sent: dict[tuple[int, str], list[dict] | None] = {}  # T45: the none arm's admitted messages

    def write(self, record: dict) -> dict:
        self.records.append(record)
        self.out.write(record)
        return record

    def same_model(self, adapter) -> None:
        if self.expected_model is not None and (adapter.identity is None or adapter.identity.model_path != self.expected_model):
            raise DiagnosticStopped("llama-server does not report the requested model file")
        if self.identity is None:
            self.identity = adapter.identity
        if adapter.identity is None or not adapter.identity.serves(self.identity):
            raise DiagnosticStopped("model, runtime, template or slot capacity changed; start a new run")

    @asynccontextmanager
    async def store(self, name: str):
        """A new synthetic store and controller, web off, as chat builds them; its adapter's HTTP observed.
        T45, under replay: the web is the recording's (a new pipeline per store), the context settings the
        defaults and the time the recording's, as `harness_step` builds a replayed arm's controller."""
        database = self.folder / f"{name}.db"
        web, options = None, {}
        if self.replay is not None:
            recording = self.replay.recording
            web = replayed_web(self.replay.web, recording)
            options = {"context": ContextSettings(), "now": lambda: recording.recorded_at}
        with ConversationStore.open(database, synthetic=True) as store:
            controller = Controller(store, {self.binding.name: self.binding}, default_binding=self.binding.name,
                                    make=self.make, web=web, source_guards=True, **options)
            adapter = controller.adapter(self.binding.name)
            if not isinstance(adapter, LlamaServerAdapter):
                raise ConfigError("pins needs the llama-server native counter")
            try:
                with observe(adapter) as (requests, probe):
                    await controller.prepare(self.binding.name)
                    self.same_model(adapter)
                    yield controller, adapter, requests, probe, database
            finally:
                await controller.shutdown()

    async def arm(self, repetition: int, instruction: str, arm: str, language: str) -> None:
        spec = INSTRUCTIONS[instruction][language]
        name = f"r{repetition}-{instruction}-{arm}-{language}"
        async with self.store(name) as (controller, adapter, requests, probe, database):
            note = controller.memory.remember(spec["text"], language=spec["language"])
            if arm == "pinned":
                controller.memory.pin(note.id)
            for qid, question in QUESTIONS[language]:
                await self.turn(controller, adapter, requests, probe, database, repetition=repetition,
                                instruction=instruction, arm=arm, language=language, qid=qid, question=question,
                                note=note.id, spec=spec)

    async def replay_arm(self, repetition: int, arm: str, language: str) -> None:
        """T45: one arm of `--replay` on the recording's questions of one language. `arm`: "none" (nothing saved)
        or an instruction, saved and pinned."""
        questions = [q for q in self.replay.questions if q.language == language]
        if arm == "none":
            name, instruction, spec = f"r{repetition}-none-{language}", None, None
        else:
            name, instruction, spec = f"r{repetition}-{arm}-pinned-{language}", arm, INSTRUCTIONS[arm][language]
        async with self.store(name) as (controller, adapter, requests, probe, database):
            note = None
            if spec is not None:
                note = controller.memory.remember(spec["text"], language=spec["language"]).id
                controller.memory.pin(note)
            for q in questions:
                await self.turn(controller, adapter, requests, probe, database, repetition=repetition,
                                instruction=instruction, arm="none" if spec is None else "pinned",
                                language=language, qid=q.id, question=q.question, note=note, spec=spec)

    async def turn(self, controller, adapter, requests, probe, database, *, repetition, instruction, arm, language,
                   qid, question, note, spec) -> None:
        """One question in its own new conversation. T45, under replay: Web Auto, `instruction`, `note` and
        `spec` are None on the none arm, and a turn that asked the recording for something it lacks generates
        nothing (as `run_harness` handles it)."""
        store = controller.store
        replay = self.replay
        conversation = store.create_conversation(memory_enabled=True,
                                                 web_mode="off" if replay is None else "auto").id
        probe.reset()
        mark = len(requests)
        before = 0 if replay is None else len(replay.recording.misses)
        started = time.monotonic()
        record: dict[str, Any] = {
            "record": "answer", "case": "-".join(p for p in (f"r{repetition}", instruction, arm, qid) if p),
            "repetition": repetition,
            "arm": arm, "instruction": instruction, "instruction_text": None if spec is None else spec["text"],
            "note_id": note,
            "question_id": qid, "question_language": language, "question": question, "database": database.name,
            "conversation_id": conversation, "turn_id": None,
        }
        turn = None
        result = None
        missed: list[dict] = []
        try:
            try:
                turn = await controller.new_turn(conversation, question, self.binding.name)
            except HarnessError as exc:  # refused before anything was sent to the model
                record.update({**refused_fields(exc), "admission_s": seconds(started, time.monotonic()),
                               "first_visible_text_s": None, "generation_s": None, "server_timings": None})
            if replay is not None:
                missed = [dict(m) for m in replay.recording.misses[before:]]
            if turn is not None:
                self.same_model(adapter)
            if turn is not None and missed:  # admitted on less than the recording run read: nothing is generated
                record.update({**refused_fields(HarnessError(missed_text(missed))), "turn_id": turn.turn_id,
                               "admission_s": seconds(started, time.monotonic()),
                               "first_visible_text_s": None, "generation_s": None, "server_timings": None})
            elif turn is not None:
                pack = turn.context
                record.update({
                    "turn_id": turn.turn_id,
                    "admission_s": seconds(started, time.monotonic()),
                    "messages": [{"role": m.role.value, "content": m.content} for m in pack.messages],
                    "input": count_to_dict(pack.input_count),
                    "counting_basis": adapter.counting_basis,
                    "context_label": pack.label(),
                    "pinned_sent": [r.label() for r in pack.pins],
                    "pins_tokens": count_to_dict(pack.pins_tokens),  # typed: method and exactness as counted
                    "pins_excluded": pack.pins_excluded,
                    "retrieved_sent": [r.label() for r in pack.memory],
                    "memory_matched": pack.memory_matched,
                    "memory_excluded": pack.memory_excluded,
                    "note_sent": (None if note is None else
                                  "pinned" if any(r.id == note for r in pack.pins) else
                                  "retrieved" if any(r.id == note for r in pack.memory) else "not sent"),
                })
                if replay is not None:  # T45: the sources the web block carried, by alias and URL
                    record["sources_sent"] = [{"aliases": aliases, "url": p.url}
                                              for aliases, p in grouped(sent_passages(pack))]
                result, timing = await _generate(turn.dispatch())
                record.update({**attempt_fields(result), **timing, "server_timings": server_timings(result)})
                await adapter.refresh()  # a switch during the generation stops the run after this record
                self.same_model(adapter)
        except HarnessError as exc:
            record["error"] = str(exc)
            raise
        finally:
            if turn is not None:
                controller.release(turn)
                stored = store.get_turn(turn.turn_id)
                record["attempts_used"] = stored.attempts
                record["attempt_ceiling"] = stored.budget.max_attempts
            else:
                record["attempts_used"], record["attempt_ceiling"] = 0, self.binding.execution.max_attempts_per_turn
            sent = requests[mark:]
            record["dispatches"] = sum(r["path"].endswith("/chat/completions") for r in sent)
            if "messages" in record:  # what was dispatched is what was admitted
                record["dispatched_messages_match"] = all(
                    r["body"]["messages"] == record["messages"] for r in sent if "body" in r)
            record["model_http_requests"] = len(sent)
            record.update(probe.fields())
            record["wall_time_s"] = seconds(started, time.monotonic())
            status, text = record.get("status", "failed"), record.get("text") or ""
            if replay is None:
                record["check"] = check_answer(instruction, spec["expects"], status, text)
            else:
                self.replay_fields(record, missed, status, text)
            self.write(record)
            if replay is not None:
                self.echo(f"[{sum(r.get('record') == 'answer' for r in self.records)}/{self.total}] "
                          f"{record['case']} {MISSED if missed else status}")

    def replay_fields(self, record: dict[str, Any], missed: list[dict], status: str, text: str) -> None:
        """T45: the checks and observations of an answer under replay. The none arm is checked by both rules,
        the language rule expecting what the language pin would ask for that question."""
        if missed:
            status = MISSED
        record["replay_missed"] = missed
        language = record["question_language"]
        if record["arm"] == "none":
            record["checks"] = {i: check_answer(i, INSTRUCTIONS[i][language]["expects"], status, text)
                                for i in INSTRUCTIONS}
        else:
            record["check"] = check_answer(record["instruction"], INSTRUCTIONS[record["instruction"]][language]["expects"],
                                           status, text)
        record["source_markers"] = len(SOURCE_MARKER.findall(text))
        messages = record.get("messages") if record["dispatches"] else None
        key = (record["repetition"], record["question_id"])
        if record["arm"] == "none":
            self.none_sent[key] = messages
            record["web_block_same_as_none"] = None
        else:
            record["web_block_same_as_none"] = web_block_same(messages, self.none_sent.get(key))


# --- the report ------------------------------------------------------------------------------------------------


def _tally(rows: list[dict]) -> dict[str, int]:
    outcomes = [r["check"] for r in rows]
    return {"answers": len(rows),
            "followed": sum(c["followed"] is True for c in outcomes),
            "not_followed": sum(c["followed"] is False for c in outcomes),
            "undecided": sum(c["outcome"] == "undecided" for c in outcomes),
            "blank": sum(c["outcome"] == "blank" for c in outcomes),
            "refused_or_failed": sum(c["outcome"] not in ("checked", "undecided", "blank") for c in outcomes),
            "note_sent": sum(r.get("note_sent") in ("pinned", "retrieved") for r in rows)}


def tallies(records: list[dict]) -> dict[str, dict[str, dict[str, int]]]:
    answers = [r for r in records if r.get("record") == "answer"]
    return {instruction: {arm: _tally([r for r in answers if r["instruction"] == instruction and r["arm"] == arm])
                          for arm in ARMS} for instruction in INSTRUCTIONS}


def report(records: list[dict]) -> str:
    header, summary = records[0], records[-1]
    model = header.get("model") or {}
    lines = ["# T44 Stage B: does the model follow a saved or pinned instruction", "",
             f"Status: **{summary['status']}**.", "",
             f"Model: {model.get('file', 'unknown')}; build: {model.get('build') or 'unknown'}; "
             f"slot context: {model.get('capacity', 'unknown')}.",
             f"Launch arguments: {' '.join(model['launch_args']) if model.get('launch_args') else 'not started by this command'}; "
             f"extra: {' '.join(model.get('launch_extra') or []) or 'none'}.",
             f"Counting: {header.get('counting_basis') or 'not recorded'}; check under the extra launch arguments: "
             f"{(header.get('counting_check') or {}).get('outcome', 'not run (no extra launch arguments)')}.",
             f"Sampling: {json.dumps(header.get('sampling'))}. Repeats: {header.get('repeat')}.", "",
             "Synthetic stores, web off, each question in a new conversation of its own store, one note per store.",
             "The checks are exact rules, not a judge. A match is not a quality verdict: an answer can follow the "
             "instruction and be wrong, or break it and be right. Counts only; no rates or significance are "
             "claimed.", "",
             f"- Language rule: {LANGUAGE_RULE}.",
             f"- Length rule: {SENTENCE_RULE}.", ""]
    counts = tallies(records)
    for instruction, arms in counts.items():
        lines += [f"## {instruction}", ""]
        for arm, t in arms.items():
            line = (f"- {arm}: followed {t['followed']} of {t['answers']}; not followed {t['not_followed']}; "
                    f"undecided {t['undecided']}; blank {t['blank']}; refused or failed {t['refused_or_failed']}")
            if arm == "saved":
                line += f"; the note was sent in {t['note_sent']} of {t['answers']} turns"
            lines.append(line + ".")
        lines.append("")
    lines += ["## Answers", "", "| Case | Note sent | Pins' tokens | Check | Numbers | First visible text (s) |",
              "| --- | --- | --- | --- | --- | --- |"]
    for r in records:
        if r.get("record") != "answer":
            continue
        c = r["check"]
        numbers = (f"es {c['spanish_words']}, en {c['english_words']} → {c['language']}" if "spanish_words" in c else
                   f"{c['sentences']} sentences ({c['list_items']} list items)" if "sentences" in c else "—")
        tokens = r.get("pins_tokens")
        tokens = "—" if not tokens else f"{tokens['value']} ({tokens['method']}, {tokens['exactness']})"
        followed = {True: "followed", False: "not followed", None: c["outcome"]}[c["followed"]]
        lines.append(f"| {r['case']} | {r.get('note_sent', '—')} | {tokens} | {followed} | {numbers} | "
                     f"{r.get('first_visible_text_s', '—')} |")
    totals = summary.get("totals") or {}
    lines += ["", "## Observed work", "", *(f"- {k}: {v}" for k, v in totals.items()), ""]
    if summary.get("error"):
        lines += ["## Stopped", "", summary["error"], ""]
    lines += ["Full requests, answers, typed counts and model identity: `records.jsonl` and the synthetic `.db` "
              "files beside this report. No settings were saved.", ""]
    return "\n".join(lines)


# --- T45: the replay form's tallies and report ------------------------------------------------------------------


def _counts(checks: list[dict]) -> dict[str, int]:
    return {"answers": len(checks),
            "followed": sum(c["followed"] is True for c in checks),
            "not_followed": sum(c["followed"] is False for c in checks),
            "undecided": sum(c["outcome"] == "undecided" for c in checks),
            "blank": sum(c["outcome"] == "blank" for c in checks),
            "refused_or_failed": sum(c["outcome"] not in ("checked", "undecided", "blank", MISSED) for c in checks),
            "missed": sum(c["outcome"] == MISSED for c in checks)}


def _arm(record: dict) -> str:
    return "none" if record["arm"] == "none" else record["instruction"]


def replay_tallies(records: list[dict]) -> dict[str, dict[str, dict[str, int]]]:
    """Per instruction: its check on the answers of its pinned arm, and the same check on the none arm's."""
    answers = [r for r in records if r.get("record") == "answer"]
    return {instruction: {"pinned": _counts([r["check"] for r in answers if _arm(r) == instruction]),
                          "none": _counts([r["checks"][instruction] for r in answers if r["arm"] == "none"])}
            for instruction in INSTRUCTIONS}


def replay_observations(records: list[dict]) -> dict[str, dict[str, int]]:
    """Per arm: answers, answers with a request the recording lacks, answers with at least one source marker,
    and (pinned arms) how the request compared with the none arm's."""
    answers = [r for r in records if r.get("record") == "answer"]
    out = {}
    for arm in REPLAY_ARMS:
        rows = [r for r in answers if _arm(r) == arm]
        out[arm] = {"answers": len(rows), "missed": sum(bool(r.get("replay_missed")) for r in rows),
                    "with_source_markers": sum(r.get("source_markers", 0) > 0 for r in rows)}
        if arm != "none":
            same = [r.get("web_block_same_as_none") for r in rows]
            out[arm].update({"web_block_same": sum(s is True for s in same),
                             "web_block_differs": sum(s is False for s in same),
                             "web_block_not_compared": sum(s is None for s in same)})
    return out


def _numbers(c: dict) -> str:
    return (f"es {c['spanish_words']}, en {c['english_words']} → {c['language']}" if "spanish_words" in c else
            f"{c['sentences']} sentences ({c['list_items']} list items)" if "sentences" in c else "—")


def _followed(c: dict) -> str:
    return {True: "followed", False: "not followed", None: c["outcome"]}[c["followed"]]


def replay_report(records: list[dict]) -> str:
    header, summary = records[0], records[-1]
    model = header.get("model") or {}
    label = header.get("web_recording") or {}
    lines = ["# T45: does the model follow a pinned instruction beside web results (on a recording)", "",
             f"Status: **{summary['status']}**.", "",
             f"Model: {model.get('file', 'unknown')}; build: {model.get('build') or 'unknown'}; "
             f"slot context: {model.get('capacity', 'unknown')}.",
             f"Launch arguments: {' '.join(model['launch_args']) if model.get('launch_args') else 'not started by this command'}; "
             f"extra: {' '.join(model.get('launch_extra') or []) or 'none'}.",
             f"Counting: {header.get('counting_basis') or 'not recorded'}; check under the extra launch arguments: "
             f"{(header.get('counting_check') or {}).get('outcome', 'not run (no extra launch arguments)')}.",
             f"Sampling: {json.dumps(header.get('sampling'))}. Repeats: {header.get('repeat')}.",
             f"Recording: {label.get('name')} (sha256 {str(label.get('sha256'))[:12]}, recorded "
             f"{label.get('recorded_at')}). Question set: {header.get('question_set')} (sha256 "
             f"{str(header.get('question_set_sha256'))[:12]}).", "",
             "Arms: none (memory on, nothing saved), then each instruction saved and pinned; a new synthetic store "
             "per arm and question language, each question in a new conversation with memory on and Web Auto. "
             "The web was read from the recording, at the recording's time; nothing reached the web. A turn "
             "whose requests the recording lacks generated nothing and is counted as missed.",
             "The checks are exact rules, not a judge. A match is not a quality verdict: an answer can follow the "
             "instruction and be wrong, or break it and be right. The none arm's answers are checked by the same "
             "rules, the language rule expecting the language the pin asks for. Counts only; no rates or "
             "significance are claimed.", "",
             f"- Language rule: {LANGUAGE_RULE}.",
             f"- Length rule: {SENTENCE_RULE}.",
             f"- {WEB_BLOCK_RULE}.",
             f"- {SOURCE_MARKER_RULE}.", ""]
    for instruction, arms in replay_tallies(records).items():
        lines += [f"## {instruction}", ""]
        for arm, t in (("pinned", arms["pinned"]), ("none, same check", arms["none"])):
            lines.append(f"- {arm}: followed {t['followed']} of {t['answers']}; not followed {t['not_followed']}; "
                         f"undecided {t['undecided']}; blank {t['blank']}; refused or failed "
                         f"{t['refused_or_failed']}; missed {t['missed']}.")
        lines.append("")
    seen = replay_observations(records)
    lines += ["## Requests and sources", ""]
    for arm, o in seen.items():
        name = "none" if arm == "none" else f"{arm} pinned"
        line = (f"- {name}: {o['answers']} answers; missed {o['missed']}; at least one source marker in "
                f"{o['with_source_markers']}")
        if arm != "none":
            line += (f"; web block the same as the none arm's in {o['web_block_same']}, different in "
                     f"{o['web_block_differs']}, not compared in {o['web_block_not_compared']}")
        lines.append(line + ".")
    if any(o["missed"] for arm, o in seen.items() if arm != "none"):
        lines.append("- A pin is never part of a search query (D47), so a miss in a pinned arm is itself a finding.")
    lines += ["", "## Answers", "",
              "| Case | Note sent | Request tokens | Pins' tokens | Check | Numbers | Web block same | Source markers "
              "| First visible text (s) |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in records:
        if r.get("record") != "answer":
            continue
        if "checks" in r:
            check = "; ".join(f"{i}: {_followed(c)}" for i, c in r["checks"].items())
            numbers = "; ".join(_numbers(c) for c in r["checks"].values())
        else:
            check, numbers = _followed(r["check"]), _numbers(r["check"])
        tokens = [r.get("input"), r.get("pins_tokens")]
        tokens = ["—" if not t else f"{t['value']} ({t['method']}, {t['exactness']})" for t in tokens]
        same = {True: "same", False: "differs", None: "—"}[r.get("web_block_same_as_none")]
        lines.append(f"| {r['case']} | {r.get('note_sent') or '—'} | {tokens[0]} | {tokens[1]} | {check} | "
                     f"{numbers} | {same} | {r.get('source_markers', '—')} | {r.get('first_visible_text_s', '—')} |")
    totals = summary.get("totals") or {}
    lines += ["", "## Observed work", "", *(f"- {k}: {v}" for k, v in totals.items()), ""]
    if summary.get("error"):
        lines += ["## Stopped", "", summary["error"], ""]
    lines += ["Full requests, answers, typed counts, sources sent, misses and model identity: `records.jsonl` and "
              "the synthetic `.db` files beside this report. No settings were saved; the recording was only read.",
              ""]
    return "\n".join(lines)


async def run_pins(binding: Binding, out_dir: Path, *, repo_root: Path, repeat: int = 1,
                   expected_model: str | None = None, launch: Mapping[str, Any] | None = None,
                   check_counting: bool = False, make: Callable = make_adapter,
                   echo: Callable = print, replay: PinReplay | None = None) -> tuple[Path, bool]:
    """`launch`: the command's `launch_args` and `launch_extra` (row's T26 fields). `check_counting`: run chat's
    two Verify counting probes once first, as a row does under extra launch arguments (two counted dispatches).
    `replay` (T45): run the replay form on that recording and question set instead of the fixed questions."""
    validate_pins_binding(binding)
    if repeat < 1:
        raise ConfigError("--repeat must be at least 1; it repeats every arm")
    if replay is not None and binding.execution.evidence_limit_tokens is None:
        raise ConfigError(f"binding {binding.name!r} has no evidence_limit_tokens, so its turns are never searched "
                          "and a recording has nothing to answer")
    folder = out_dir / new_id("t44-pins")
    folder.mkdir(parents=True, exist_ok=False)
    echo(f"Pin diagnostic artifacts: {folder}")
    per_repeat = (len(INSTRUCTIONS) * len(ARMS) * sum(len(q) for q in QUESTIONS.values()) if replay is None else
                  len(REPLAY_ARMS) * len(replay.questions))
    with JsonlWriter(folder / "records.jsonl") as out:
        run = PinRun(binding, folder, out, make, echo, expected_model, replay=replay, total=repeat * per_repeat)
        header: dict[str, Any] = {
            "record": "run", "kind": "t44_pin_diagnostic", "run_id": folder.name,
            "started_at": dt.datetime.now(dt.timezone.utc).isoformat(), "harness": harness_revision(repo_root),
            "binding": binding.name, "expected_model": expected_model, "repeat": repeat,
            "sampling": {"temperature": binding.model.temperature, "top_p": binding.model.top_p},
            "execution": binding.execution.model_dump(mode="json"), "synthetic": True, "web": "off",
            "memory": "on, synthetic store, one note per store", "judge": None, "timing_note": TIMING_NOTE,
            "instructions": INSTRUCTIONS, "questions": {k: dict(v) for k, v in QUESTIONS.items()},
            "language_rule": LANGUAGE_RULE, "spanish_words": SPANISH_WORDS, "english_words": ENGLISH_WORDS,
            "sentence_rule": SENTENCE_RULE, "abbreviations": sorted(ABBREVIATIONS),
            "model": None, "counting_basis": None, "counting_check": None, "context_policy": None,
        }
        if replay is not None:  # T45: the replay form says so, and what it read
            header.update({
                "web": "recording",
                "arms": ["none", *(f"{i} pinned" for i in INSTRUCTIONS)],
                "memory": "on, synthetic store per arm and question language; none: nothing saved; each "
                          "instruction arm: one note, saved and pinned",
                "web_mode": "auto", "web_recording": replay.recording.label(),
                "question_set": str(replay.set_path), "question_set_sha256": replay.set_sha256,
                "questions": {lang: {q.id: q.question for q in replay.questions if q.language == lang}
                              for lang in REPLAY_LANGUAGES},
                "web_settings": replay.web.model_dump(mode="json", exclude={"api_key_env", "local_roots"}),
                "context": ContextSettings().model_dump(mode="json"), "source_guards": True,
                "coverage_rule": COVERAGE_RULE, "turn_time": replay.recording.manifest["recorded_at"],
                "web_block_rule": WEB_BLOCK_RULE, "source_marker_rule": SOURCE_MARKER_RULE, **replay.dated,
            })
        stopped = None
        written = False
        try:
            adapter = make(binding)  # the launch as a row header records it, read before any question
            try:
                await adapter.prepare()
                run.same_model(adapter)
                model = identity_fields(adapter.identity)
                model["launch"] = launch_fields(getattr(adapter, "last_props", None))
                model.update({"launch_args": None, "launch_extra": [], **(launch or {})})
                header["model"] = model
                header["counting_basis"] = getattr(adapter, "counting_basis", None)
                header["context_policy"] = asdict(adapter.binding.context_policy())
                if check_counting:
                    header["counting_check"] = await counting_check(adapter, echo)
            finally:
                run.write(header)
                written = True
            for repetition in range(1, repeat + 1):
                if replay is not None:
                    for arm in REPLAY_ARMS:
                        for language in REPLAY_LANGUAGES:
                            if any(q.language == language for q in replay.questions):
                                await run.replay_arm(repetition, arm, language)
                                echo(f"r{repetition} {arm if arm == 'none' else f'{arm} pinned'} {language}: done")
                    continue
                for instruction in INSTRUCTIONS:
                    for arm in ARMS:
                        for language in QUESTIONS:
                            await run.arm(repetition, instruction, arm, language)
                            echo(f"r{repetition} {instruction} {arm} {language}: done")
        except (HarnessError, OSError) as exc:
            stopped = str(exc)
        except BaseException as exc:
            stopped = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            if not written:
                run.write(header)
            answers = [r for r in run.records if r.get("record") == "answer"]
            totals = {key: sum(r.get(key, 0) for r in answers)
                      for key in ("dispatches", "attempts_used", "model_http_requests", "count_calls",
                                  "count_http_requests", "tokenizer_cache_hits")}
            totals["answers"] = len(answers)
            totals["counting_check_dispatches"] = (header.get("counting_check") or {}).get("dispatches", 0)
            complete = stopped is None and len(answers) == repeat * per_repeat
            summary = {"record": "summary", "status": "stopped" if stopped else "complete" if complete else "incomplete",
                       "error": stopped, "totals": totals,
                       "tallies": tallies(run.records) if replay is None else replay_tallies(run.records),
                       "attempts_match_dispatches": totals["attempts_used"] == totals["dispatches"],
                       "note": "exact-rule checks; not a quality verdict"}
            if replay is not None:
                summary["observations"] = replay_observations(run.records)
                summary["missed_requests"] = sum(len(r.get("replay_missed") or ()) for r in answers)
            run.write(summary)
            with (folder / "report.md").open("x", encoding="utf-8") as file:
                file.write(report(run.records) if replay is None else replay_report(run.records))
    echo(f"Pin diagnostic report: {folder / 'report.md'}")
    return folder / "report.md", complete
