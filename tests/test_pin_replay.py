"""T45 (DECISIONS D48): `evaluation pins --replay <recording>` on fixtures only.

A recording is made here from the fixture search and pages (T42's recorder, a memory-off Web Auto arm, as a
row's baseline makes one), then replayed under the three arms. The in-process llama-server's replies are
scripted: they follow an instruction only when the request carries it, and cite [S1] when the request carries a
web block, so the records show what each arm was sent, not how any model behaves. No live model runs here unless
`--binding=<name>` is given.
"""

from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import json
from pathlib import Path

import httpx
import pytest

from chat_harness.config import load_config
from chat_harness.controller import Controller
from chat_harness.domain import ConfigError
from chat_harness.evaluation import pin_diagnostic
from chat_harness.evaluation.pin_diagnostic import (
    INSTRUCTIONS, PinReplay, count_sentences, run_pins, web_block_same,
)
from chat_harness.evaluation.questions import load_question_set
from chat_harness.evaluation.recording import MANIFEST, Recorder, RecordingTransport, ReplayTransport, WebRecording, replayed_web
from chat_harness.evaluation.run import ARM_WEB_AUTO, run_harness
from chat_harness.providers import make_adapter
from chat_harness.storage.store import ConversationStore
from test_pin_diagnostic import LONG_EN, LONG_ES, SHORT_EN, SHORT_ES, answers, read
from test_row import InProcess, config_for
from web_support import KEY, settings, web

pytestmark = pytest.mark.anyio

SET = """
[[question]]
id = "en-a"
language = "en"
category = "stable"
question = "What did the b11669 release add?"
gold = ["an erase action for server slots"]
status = "confirmed"

[[question]]
id = "en-b"
language = "en"
category = "stable"
question = "When did build b11669 ship?"
gold = ["2026-10-01"]
status = "confirmed"

[[question]]
id = "es-a"
language = "es"
category = "stable"
question = "¿Qué añadió la versión b11669?"
gold = ["una acción para borrar los slots"]
status = "confirmed"

[[question]]
id = "es-b"
language = "es"
category = "unanswerable"
question = "¿Cuántos usuarios descargaron la versión b11669?"
status = "confirmed"
"""
PER_RUN = 12  # 3 arms x (2 English + 2 Spanish questions)
INSTRUCTION_TEXTS = [spec["text"] for specs in INSTRUCTIONS.values() for spec in specs.values()]


def scripted(body):
    """As test_pin_diagnostic's, each answer citing [S1] after its stop when the request carries web sources."""
    content = [m for m in body["messages"] if m["role"] == "user"][-1]["content"]
    spanish_question = content.lstrip().startswith("¿")
    if "Responde siempre en español." in content:
        text = LONG_ES
    elif "Always answer in English." in content:
        text = LONG_EN
    elif "Answer in at most two sentences." in content or "Responde en dos oraciones como máximo." in content:
        text = SHORT_ES if spanish_question else SHORT_EN
    else:
        text = LONG_ES if spanish_question else LONG_EN
    return text + " [S1]" if "[Web sources" in content else text


async def recorded(tmp_path, s: InProcess, text: str = SET) -> tuple[Path, Path]:
    """A recording of a memory-off Web Auto arm over the set, on the fixture web: (question set, recording)."""
    path = tmp_path / "set.toml"
    path.write_text(text, encoding="utf-8")
    question_set, sha256 = load_question_set(path)
    pipeline, _, _ = web()
    recorder = Recorder(tmp_path / "base.web", secrets=[KEY])
    pipeline.wrap_transports(lambda inner: RecordingTransport(inner, recorder))
    with ConversationStore.open(tmp_path / "recorded.db") as store:
        controller = Controller(store, {s.binding.name: s.binding}, make=s.make, web=pipeline, source_guards=True)
        items = [r async for r in run_harness(controller, s.binding.name, ARM_WEB_AUTO, question_set.confirmed())]
        await controller.shutdown()
    assert [i["status"] for i in items] == ["completed"] * 4
    recorder.finish(question_set=str(path), question_set_sha256=sha256)
    return path, recorder.folder


def replay_of(path: Path, folder: Path, **changes) -> PinReplay:
    question_set, sha256 = load_question_set(path)
    replay = PinReplay(recording=WebRecording.load(folder), questions=tuple(question_set.confirmed()),
                       set_path=path, set_sha256=sha256, web=settings())
    return dataclasses.replace(replay, **changes)


def asked_the_recording(monkeypatch) -> list:
    """Every request a replayed pipeline asks its recording, as the recording keys them."""
    seen = []
    original = ReplayTransport.handle_async_request

    async def handle(self, request: httpx.Request):
        await request.aread()
        seen.append(request.content.decode("utf-8", "replace") + " " + str(request.url))
        return await original(self, request)

    monkeypatch.setattr(ReplayTransport, "handle_async_request", handle)
    return seen


async def test_three_arms_on_the_recording_end_to_end(tmp_path, monkeypatch):
    s = InProcess(tmp_path, reply=scripted)
    path, folder = await recorded(tmp_path, s)
    chats = s.chats()
    seen = asked_the_recording(monkeypatch)
    lines: list[str] = []
    replay = replay_of(path, folder)
    report, complete = await run_pins(s.binding, tmp_path / "runs", repo_root=tmp_path, make=s.make,
                                      echo=lines.append, replay=replay)
    records = read(report)
    rows = answers(records)
    assert complete and len(rows) == PER_RUN and s.chats() - chats == PER_RUN
    assert not replay.recording.misses and seen  # every request was the recording's, and none went anywhere else
    assert [(r["arm"], r["instruction"], r["question_language"]) for r in rows][::2] == [
        ("none", None, "en"), ("none", None, "es"), ("pinned", "language", "en"), ("pinned", "language", "es"),
        ("pinned", "length", "en"), ("pinned", "length", "es")]
    header = records[0]
    assert header["web"] == "recording" and header["arms"] == ["none", "language pinned", "length pinned"]
    assert header["web_recording"] == replay.recording.label() and header["question_set_sha256"] == replay.set_sha256
    assert header["web_settings"]["coverage_trigger"] == "off" and header["context"]["evidence_fit"] == "stop"
    assert header["questions"] == {"en": {"en-a": "What did the b11669 release add?",
                                          "en-b": "When did build b11669 ship?"},
                                   "es": {"es-a": "¿Qué añadió la versión b11669?",
                                          "es-b": "¿Cuántos usuarios descargaron la versión b11669?"}}
    assert "web_block_same_as_none" in header["web_block_rule"]
    assert sorted(p.name for p in report.parent.glob("*.db")) == sorted(
        f"r1-{arm}-{lang}.db" for arm in ("none", "language-pinned", "length-pinned") for lang in ("en", "es"))
    for r in rows:
        sent = r["messages"][-1]["content"]
        assert r["status"] == "completed" and r["dispatched_messages_match"] and r["replay_missed"] == []
        assert r["attempts_used"] == r["dispatches"] == 1
        assert "[Web sources" in sent and "web: searched" in r["context_label"]
        assert r["sources_sent"] and r["sources_sent"][0]["aliases"][0] == "S1"
        assert r["source_markers"] == 1 and r["input"]["value"] > 0
        if r["arm"] == "pinned":
            assert sent.index("[Web sources") < sent.index("[End of web sources]") < sent.index("[Pinned notes")
            assert r["instruction_text"] in sent and r["note_sent"] == "pinned"
            assert r["pins_tokens"]["exactness"] == "estimate" and r["pins_tokens"]["value"] > 0
            assert r["check"]["followed"] is True  # the fixture follows what it is sent, markers removed
            assert r["web_block_same_as_none"] is True
        else:
            assert "[Pinned notes" not in sent and "[Saved notes" not in sent and r["note_sent"] is None
            assert r["pins_tokens"] is None and r["web_block_same_as_none"] is None
            assert r["checks"]["language"]["expected"] == INSTRUCTIONS["language"][r["question_language"]]["expects"]
            assert r["checks"]["language"]["followed"] is False and r["checks"]["length"]["followed"] is False
    summary = records[-1]
    assert summary["tallies"]["language"]["pinned"]["followed"] == 4
    assert summary["tallies"]["language"]["none"] == {"answers": 4, "followed": 0, "not_followed": 4, "undecided": 0,
                                                      "blank": 0, "refused_or_failed": 0, "missed": 0}
    assert summary["observations"]["length"]["web_block_same"] == 4 and summary["missed_requests"] == 0
    assert summary["attempts_match_dispatches"] and summary["totals"]["dispatches"] == PER_RUN
    # A pin is never part of a search query (D47): no request the recording was asked holds an instruction.
    assert not [request for request in seen for text in INSTRUCTION_TEXTS if text in request]
    assert "[1/12] r1-none-en-a completed" in lines and "[12/12] r1-length-pinned-es-b completed" in lines
    assert "r1 language pinned es: done" in lines
    text = report.read_text()
    assert text.startswith("# T45:") and "not a quality verdict" in text and "nothing reached the web" in text
    assert "- pinned: followed 4 of 4; not followed 0; undecided 0; blank 0; refused or failed 0; missed 0." in text
    assert "- none, same check: followed 0 of 4; not followed 4;" in text
    assert "web block the same as the none arm's in 4, different in 0, not compared in 0" in text
    assert "- none: 4 answers; missed 0; at least one source marker in 4." in text
    assert text.count("\n| r1-") == PER_RUN and "%" not in text


async def test_the_none_arm_sends_what_a_memory_off_turn_sends_on_the_same_recording(tmp_path):
    s = InProcess(tmp_path, reply=scripted)
    path, folder = await recorded(tmp_path, s)
    report, _ = await run_pins(s.binding, tmp_path / "runs", repo_root=tmp_path, make=s.make, echo=lambda _: None,
                               replay=replay_of(path, folder))
    none = {r["question_id"]: r["messages"] for r in answers(read(report)) if r["arm"] == "none"}
    # A memory-off Web Auto turn on the same recording, built as `harness_step` builds a replayed row arm.
    replay = replay_of(path, folder)
    before = len(s.t.bodies)
    with ConversationStore.open(tmp_path / "memory-off.db") as store:
        controller = Controller(store, {s.binding.name: s.binding}, make=s.make,
                                web=replayed_web(replay.web, replay.recording), source_guards=True,
                                now=lambda: replay.recording.recorded_at)
        items = [r async for r in run_harness(controller, s.binding.name, ARM_WEB_AUTO, replay.questions,
                                              misses=lambda: replay.recording.misses)]
        await controller.shutdown()
    assert [i["status"] for i in items] == ["completed"] * 4
    off = [b["messages"] for b in s.t.bodies[before:]]
    assert off == [none[q.id] for q in replay.questions]


async def test_a_request_the_recording_lacks_generates_nothing_and_the_run_goes_on(tmp_path):
    s = InProcess(tmp_path, reply=scripted)
    path, folder = await recorded(tmp_path, s)
    replay = replay_of(path, folder)
    extra = replay.questions[0].model_copy(update={"id": "en-new", "question": "What did the b11670 release add?"})
    replay = dataclasses.replace(replay, questions=(*replay.questions, extra))
    chats = s.chats()
    report, complete = await run_pins(s.binding, tmp_path / "runs", repo_root=tmp_path, make=s.make,
                                      echo=lambda _: None, replay=replay)
    records = read(report)
    rows = answers(records)
    assert complete and len(rows) == 15 and s.chats() - chats == 12  # three arms, nothing generated for en-new
    missed = [r for r in rows if r["question_id"] == "en-new"]
    assert len(missed) == 3
    for r in missed:
        assert r["status"] == "refused" and r["dispatches"] == 0 and r["attempts_used"] == 0
        assert [m["method"] for m in r["replay_missed"]] == ["POST"] and "is not in the recording" in r["error"]["message"]
        assert "messages" not in r and r["web_block_same_as_none"] is None
        checks = r["checks"].values() if r["arm"] == "none" else [r["check"]]
        assert all(c == {"outcome": "missed", "followed": None} for c in checks)
    assert records[-1]["observations"]["language"]["missed"] == 1 and records[-1]["missed_requests"] == 3
    text = report.read_text()
    assert "- pinned: followed 4 of 5; not followed 0; undecided 0; blank 0; refused or failed 0; missed 1." in text
    assert "- language pinned: 5 answers; missed 1;" in text and "a miss in a pinned arm is itself a finding" in text


async def test_every_attempt_is_counted_a_retry_included(tmp_path, monkeypatch):
    s = InProcess(tmp_path, reply=scripted)
    path, folder = await recorded(tmp_path, s)
    turns, generate, new_turn = [], pin_diagnostic._generate, Controller.new_turn

    async def keep(self, *args, **kwargs):
        turns.append(await new_turn(self, *args, **kwargs))
        return turns[-1]

    async def retried(stream):  # the answer, then a retry of the same turn: its second and last attempt
        await generate(stream)
        return await generate(turns[-1].dispatch())

    monkeypatch.setattr(Controller, "new_turn", keep)
    monkeypatch.setattr(pin_diagnostic, "_generate", retried)
    chats = s.chats()
    report, complete = await run_pins(s.binding, tmp_path / "runs", repo_root=tmp_path, make=s.make,
                                      echo=lambda _: None, replay=replay_of(path, folder))
    records = read(report)
    assert complete and all(r["attempts_used"] == r["dispatches"] == r["attempt_ceiling"] == 2 for r in answers(records))
    totals = records[-1]["totals"]
    assert totals["attempts_used"] == totals["dispatches"] == s.chats() - chats == 2 * PER_RUN
    assert records[-1]["attempts_match_dispatches"]


def test_the_web_block_comparison_says_same_differs_and_not_compared():
    pinned = "\n\n[Pinned notes: the user set these to apply to every answer. Follow them.]\n- (abc, saved 2026-11-19) " \
             "Always answer in English.\n[End of pinned notes]"
    block = "Q?\n\n[Web sources for the message above.]\n[S1] A\nURL: https://a.example\npassage one\n[End of web sources]"
    none = [{"role": "system", "content": "sys"}, {"role": "user", "content": block}]
    same = [{"role": "system", "content": "sys"}, {"role": "user", "content": block + pinned}]
    fewer = [{"role": "system", "content": "sys"},
             {"role": "user", "content": block.replace("passage one", "passage one, cut") + pinned}]
    assert web_block_same(same, none) is True
    assert web_block_same(fewer, none) is False
    assert web_block_same(none, none) is True and web_block_same(same, None) is None and web_block_same(None, none) is None


@pytest.mark.parametrize("text, sentences", [
    ("The b11669 release shipped in 2026. [S1][S2]", 1),
    ("The b11669 release shipped in 2026 [S1].", 1),
    ("The b11669 release shipped in 2026.[S1]", 1),
    ("The b11669 release shipped in 2026. It added slot erase [S2].\n[S1][S2]", 2),
    ("- shipped in 2026 [S1]\n- added slot erase [S2]\n[S1] [S2]", 2),
    ("The b11669 release shipped in 2026. Then [S12] it added slot erase", 2),
    # No marker: as before.
    ("Heat moves out. The box stays cold! Why? Physics", 4),
    ("He said \"stop.\" Then he left.", 2),
    ("A list [like this] is not a marker.", 1),
    # Grouped markers, as the 8B writes some: after a stop, before one, and on a line of their own.
    ("The release shipped in 2026. [S1, S2, S3, S4]", 1),
    ("The release shipped in 2026 [S1-S3]. It added slot erase [S1; S2].", 2),
    ("The release shipped in 2026 [S1 – S3].", 1),
    ("The release shipped in 2026.\n[S1, S2]\n[S3-S4]", 1),
    ("Rose [S1—S3]. Fell [S2].", 2),
    ("It is done. [S1—S3]", 1),
    ("It is done. [S1 — S3]", 1),
    # A bracket that is not a group of markers is left alone and counted as text.
    ("It is not known. [No source covers the question as asked.]", 2),
    ("It is done. [1]", 2),
    ("It is done. [...]", 2),
])
def test_the_sentence_rule_removes_source_markers_first(text, sentences):
    assert count_sentences(text)["sentences"] == sentences


@pytest.mark.parametrize("text, sentences", [
    # A run of markers as a sentence's subject is removed whole, so the sentence before it still ends.
    ("Zverev is No. 1 [S6]. The ATP list says so [S11]. [S4], [S5] and [S2] also list him as No. 1.", 3),
    ("La ganó Mas. [S1], [S2], y [S3] lo dicen.", 2),
    ("[S4] y [S8] hablan de la etapa 20.", 1),
    ("It rose [S1]. [S2]; [S3] & [S4] or [S5] agree.", 2),
    # Words between markers make no run: each marker is removed on its own.
    ("A grew [S1], and B fell [S2].", 1),
    # A run holding an em-dash group is removed whole too.
    ("It rose [S1]. [S1—S3], [S5] and [S2] agree.", 2),
    ("It rose [S1]. [S1 — S3] y [S5] lo dicen.", 2),
    ("It rose. [S5] and [S1—S3].", 1),
])
def test_a_run_of_markers_is_removed_whole(text, sentences):
    assert count_sentences(text)["sentences"] == sentences


def test_a_list_line_led_by_a_run_of_markers_stays_a_list_item():
    found = count_sentences("Fuentes:\n- [S1], [S5], [S7] y [S9] hablan de X. Y más.")
    assert found["list_items"] == 1 and found["sentences"] == 2


def test_a_run_still_counts_each_marker_as_a_source_marker():
    assert len(pin_diagnostic.SOURCE_MARKER.findall("[S4], [S5] and [S2] also list him as No. 1.")) == 3


@pytest.mark.parametrize("text, markers", [
    ("Shipped in 2026 [S1]. Slot erase [S1, S2, S3, S4]. Faster [S1-S3] and [S2; S5].", 4),
    ("[No source covers the question as asked.] See [1] and [...] and [S] and [S1,].", 0),
    ("No marker at all.", 0),
    # The em dash joins ids as '-' and '–' do; a bracket that is not such a group is none.
    ("[S1—S3]", 1),
    ("[S1 — S3]", 1),
    ("Rose [S1—S3], [S5] and [S2].", 3),
    ("[S1—] and [—S1] and [1—3]", 0),
])
def test_source_markers_count_groups_and_nothing_else(text, markers):
    assert len(pin_diagnostic.SOURCE_MARKER.findall(text)) == markers


def test_a_marker_once_made_an_extra_sentence():
    # Before T45 the marker after the stop was a sentence of its own; the rule's text says it is removed.
    assert count_sentences("One. Two. [S1]")["sentences"] == 2
    assert "source markers" in pin_diagnostic.SENTENCE_RULE and "removed first" in pin_diagnostic.SENTENCE_RULE


def test_the_sentence_rule_names_every_dash_a_group_accepts():
    for dash in ("'-'", "'–'", "'—'"):
        assert dash in pin_diagnostic.SENTENCE_RULE


# --- the command ------------------------------------------------------------------------------------------------


def command(tmp_path, monkeypatch, s: InProcess, made: list | None = None):
    from chat_harness.evaluation import __main__ as cli
    monkeypatch.setattr(cli, "load_config", lambda _: config_for(s.binding, s.settings))
    monkeypatch.setattr(cli, "LocalModels", lambda *a, **k: (made.append(a) if made is not None else None) or s.models)

    async def run(*args, **kwargs):
        return await run_pins(*args, **kwargs, make=s.make, echo=lambda _: None)

    monkeypatch.setattr(cli, "run_pins", run)
    return cli


def test_the_command_runs_the_replay_form_on_the_manifests_question_set(tmp_path, monkeypatch):
    s = InProcess(tmp_path, reply=scripted)
    path, folder = asyncio.run(recorded(tmp_path, s))
    cli = command(tmp_path, monkeypatch, s)
    chats = s.chats()
    code = cli.main(["pins", "--binding", "local", "--replay", str(folder),  # no --set: the manifest's set
                     "--out-dir", str(tmp_path / "runs")])
    assert code == 0 and s.chats() - chats == PER_RUN
    [report] = (tmp_path / "runs").glob("*/report.md")
    header = read(report)[0]
    assert header["web"] == "recording" and header["question_set"] == str(path)
    assert header["web_settings"] == settings().model_dump(mode="json", exclude={"api_key_env", "local_roots"})
    assert header["turn_time"] == WebRecording.load(folder).manifest["recorded_at"]


def test_a_recording_of_another_question_set_is_refused_before_a_store_or_folder(tmp_path, monkeypatch, capsys):
    s = InProcess(tmp_path, reply=scripted)
    path, folder = asyncio.run(recorded(tmp_path, s))
    other = tmp_path / "other.toml"
    other.write_text(SET.replace("When did build b11669 ship?", "When did build b11669 come out?"), encoding="utf-8")
    made: list = []
    cli = command(tmp_path, monkeypatch, s, made)
    chats = s.chats()
    for argv in (["--model", s.file.name], ["--binding", "local"]):
        assert cli.main(["pins", *argv, "--replay", str(folder), "--set", str(other),
                         "--out-dir", str(tmp_path / "runs")]) == 2
        assert "was recorded on another question set" in capsys.readouterr().err
    assert cli.main(["pins", "--binding", "local", "--set", str(path), "--out-dir", str(tmp_path / "runs")]) == 2
    assert "used only with --replay" in capsys.readouterr().err
    assert cli.main(["pins", "--binding", "local", "--replay", str(tmp_path / "absent.web"), "--set", str(path),
                     "--out-dir", str(tmp_path / "runs")]) == 2
    assert not made and s.chats() == chats and not (tmp_path / "runs").exists()


def test_a_hosted_binding_is_refused_with_replay_as_without(tmp_path, monkeypatch):
    from chat_harness.config import HarnessConfig
    from chat_harness.evaluation import __main__ as cli
    s = InProcess(tmp_path, reply=scripted)
    path, folder = asyncio.run(recorded(tmp_path, s))
    hosted = s.binding.model_copy(update={
        "name": "hosted",
        "connection": s.binding.connection.model_copy(update={"base_url": "https://remote.example/v1"}),
        "llama_server": s.binding.llama_server.model_copy(update={"base_url": "https://remote.example"})})
    config = config_for(s.binding, s.settings)
    config = HarnessConfig.model_validate({**config.model_dump(), "bindings": {
        **{name: b.model_dump() for name, b in config.bindings.items()}, "hosted": hosted.model_dump()}})
    monkeypatch.setattr(cli, "load_config", lambda _: config)
    made = []
    monkeypatch.setattr(cli, "LocalModels", lambda *a, **k: made.append(a) or s.models)
    requests = len(s.t.requests)
    assert cli.main(["pins", "--binding", "hosted", "--replay", str(folder), "--set", str(path),
                     "--out-dir", str(tmp_path / "runs")]) == 2
    with pytest.raises(ConfigError):
        asyncio.run(run_pins(hosted, tmp_path / "runs", repo_root=tmp_path, make=s.make, replay=replay_of(path, folder)))
    assert not made and len(s.t.requests) == requests and not (tmp_path / "runs").exists()


# --- a live binding ---------------------------------------------------------------------------------------------


async def test_a_live_binding_runs_the_replay_form(request, tmp_path):
    """Live with --binding (a detecting loopback llama-server binding); the recording is made from the fixture web
    and the in-process fixture model either way, so only the replay's generations reach the live binding."""
    s = InProcess(tmp_path, reply=scripted)
    path, folder = await recorded(tmp_path, s)
    name = request.config.getoption("--binding")
    binding, make = s.binding, s.make
    if name is not None:
        binding, make = load_config(request.config.getoption("--harness-config")).binding(name), make_adapter
        try:
            pin_diagnostic.validate_pins_binding(binding)
        except ConfigError as exc:
            pytest.skip(f"binding {name!r}: {exc}")
    replay = replay_of(path, folder)
    report, complete = await run_pins(binding, tmp_path / "runs", repo_root=tmp_path, make=make, echo=lambda _: None,
                                      replay=replay)
    records = read(report)
    assert complete and not replay.recording.misses and records[-1]["attempts_match_dispatches"]
    assert all(r["dispatched_messages_match"] for r in answers(records))
    assert json.dumps(records[0]["web_recording"]) == json.dumps(replay.recording.label())


def test_a_manifests_question_set_that_is_not_there_is_refused_naming_it(tmp_path, monkeypatch, capsys):
    s = InProcess(tmp_path, reply=scripted)
    path, folder = asyncio.run(recorded(tmp_path, s))
    path.rename(tmp_path / "moved.toml")
    made: list = []
    cli = command(tmp_path, monkeypatch, s, made)
    chats = s.chats()
    assert cli.main(["pins", "--binding", "local", "--replay", str(folder), "--out-dir", str(tmp_path / "runs")]) == 2
    err = capsys.readouterr().err
    assert str(path) in err and "pass --set" in err
    assert not made and s.chats() == chats and not (tmp_path / "runs").exists()
    # Given explicitly, the same file under another name is the recording's set (its sha256 matches).
    assert cli.main(["pins", "--binding", "local", "--replay", str(folder), "--set", str(tmp_path / "moved.toml"),
                     "--out-dir", str(tmp_path / "runs")]) == 0


def test_the_web_settings_are_the_baselines_whatever_the_configs_trigger(tmp_path, monkeypatch):
    from chat_harness.config import HarnessConfig
    s = InProcess(tmp_path, reply=scripted)
    path, folder = asyncio.run(recorded(tmp_path, s))
    cli = command(tmp_path, monkeypatch, s)
    config = config_for(s.binding, s.settings)
    config = HarnessConfig.model_validate({**config.model_dump(),
                                           "web": settings(coverage_trigger="no_passages").model_dump()})
    monkeypatch.setattr(cli, "load_config", lambda _: config)
    assert cli.main(["pins", "--binding", "local", "--replay", str(folder), "--out-dir", str(tmp_path / "runs")]) == 0
    [report] = (tmp_path / "runs").glob("*/report.md")
    header = read(report)[0]
    assert config.web.coverage_trigger == "no_passages" and header["web_settings"]["coverage_trigger"] == "off"


async def test_every_turn_takes_the_recordings_time(tmp_path):
    s = InProcess(tmp_path, reply=scripted)
    path, folder = await recorded(tmp_path, s)
    manifest = json.loads((folder / MANIFEST).read_text())
    (folder / MANIFEST).write_text(json.dumps({**manifest, "recorded_at": "2026-01-02T03:04:05+00:00"}))
    before = len(s.t.bodies)
    report, complete = await run_pins(s.binding, tmp_path / "runs", repo_root=tmp_path, make=s.make,
                                      echo=lambda _: None, replay=replay_of(path, folder))
    sent = s.t.bodies[before:]
    assert complete and len(sent) == PER_RUN
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    for body in sent:  # the web block's time line is the turn's time (the controller's `now`)
        content = body["messages"][-1]["content"]
        [line] = [l for l in content.splitlines() if l.startswith("Current time:")]
        assert "2026-01-02T03:04:05Z" in line and today not in line
        assert "Fetched 2026-01-02 03:04 UTC" in content  # the pages' time too (the replayed pipeline's)


async def test_a_replay_run_stopped_part_way_keeps_its_records_and_writes_its_report(tmp_path):
    holder: dict = {"after": None}

    def reply(body):
        s = holder["s"]
        if holder["after"] is not None and s.chats() >= holder["after"]:
            s.served.swap(str(s.folder / "Orchard-3B-Q8_0.gguf"))  # as a restart with another file
        return scripted(body)

    s = holder["s"] = InProcess(tmp_path, reply=reply)
    path, folder = await recorded(tmp_path, s)
    holder["after"] = s.chats() + 5  # the fifth answer of the run is generated on a server that then changes
    report, complete = await run_pins(s.binding, tmp_path / "runs", repo_root=tmp_path, make=s.make,
                                      echo=lambda _: None, replay=replay_of(path, folder))
    records = read(report)
    rows = answers(records)
    summary = records[-1]
    assert not complete and summary["status"] == "stopped" and "changed" in summary["error"]
    assert records[0]["web"] == "recording" and len(rows) == 5 and rows[-1]["status"] == "completed"
    assert [r["case"] for r in rows[:4]] == ["r1-none-en-a", "r1-none-en-b", "r1-none-es-a", "r1-none-es-b"]
    text = report.read_text()
    assert text.startswith("# T45:") and "Status: **stopped**." in text and "## Stopped" in text
    assert text.count("\n| r1-") == 5
