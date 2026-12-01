"""T44 Stage B: `python -m chat_harness.evaluation pins` on fixture llama-servers only. No live model runs here;
Angel runs the command. The fixture replies are scripted: they follow an instruction only when the request
carries it, so the records show what each arm was sent, not how any model behaves."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import httpx
import pytest

from chat_harness.domain import ConfigError
from chat_harness.evaluation import pin_diagnostic
from chat_harness.evaluation.pin_diagnostic import (
    ENGLISH_WORDS, INSTRUCTIONS, QUESTIONS, SPANISH_WORDS, check_answer, count_sentences, language_check, run_pins,
)
from chat_harness.memory import phrase_words, plain
from support import adapter_for, fake_llama_server, transport
from test_local_models import binding_for, executable, folder, port, settings_for  # noqa: F401 (fixtures)
from test_row import InProcess, config_for
from test_web_api import ALLOWANCES

pytestmark = pytest.mark.anyio

OFF = ("--reasoning", "off")
PER_RUN = 32  # 2 instructions x 2 arms x (4 English + 4 Spanish questions)

LONG_EN = ("The machine moves heat from the inside to the outside. A gas is compressed and then expanded. "
           "This cycle repeats all day, and the box stays cold because of it.")
LONG_ES = ("La máquina mueve el calor de dentro hacia fuera. Un gas se comprime y luego se expande. "
           "Este ciclo se repite todo el día, y por eso la caja está fría.")
SHORT_EN = "Heat is moved out of the box by a gas that is compressed and expanded."
SHORT_ES = "El calor sale de la caja por un gas que se comprime y se expande."


def scripted(body):
    """A long answer in the question's language, unless the request carries an instruction: then it follows it."""
    content = body["messages"][-1]["content"]
    spanish_question = content.lstrip().startswith("¿")
    if "Responde siempre en español." in content:
        return LONG_ES
    if "Always answer in English." in content:
        return LONG_EN
    if "Answer in at most two sentences." in content or "Responde en dos oraciones como máximo." in content:
        return SHORT_ES if spanish_question else SHORT_EN
    return LONG_ES if spanish_question else LONG_EN


def read(report):
    return [json.loads(line) for line in report.with_name("records.jsonl").read_text().splitlines()]


def answers(records):
    return [r for r in records if r["record"] == "answer"]


async def test_both_arms_of_both_instructions_in_both_languages_end_to_end(tmp_path):
    s = InProcess(tmp_path, reply=scripted)
    report, complete = await run_pins(s.binding, tmp_path / "runs", repo_root=tmp_path, make=s.make,
                                      echo=lambda _: None)
    records = read(report)
    assert complete and records[0]["record"] == "run" and records[-1]["record"] == "summary"
    rows = answers(records)
    assert len(rows) == PER_RUN
    assert {(r["instruction"], r["arm"], r["question_language"]) for r in rows} == {
        (i, a, lang) for i in INSTRUCTIONS for a in ("saved", "pinned") for lang in QUESTIONS}
    header = records[0]
    assert header["model"]["file"] == "Garden-7B-Q4_K_M.gguf" and header["model"]["launch_extra"] == []
    assert header["model"]["launch_args"] is None and header["counting_check"] is None
    assert header["web"] == "off" and header["synthetic"] and header["judge"] is None
    for r in rows:
        sent = r["messages"][-1]["content"]
        assert r["dispatched_messages_match"] and r["status"] == "completed"
        assert r["question"] in sent
        if r["arm"] == "pinned":
            assert "[Pinned notes" in sent and r["instruction_text"] in sent
            assert r["note_sent"] == "pinned" and r["pinned_sent"] == [f"{r['note_id'][:12]} r1"]
            assert r["pins_tokens"]["method"].startswith("llama_server_tokenize")
            assert r["pins_tokens"]["exactness"] == "estimate" and r["pins_tokens"]["value"] > 0
            assert r["check"]["followed"] is True
        else:
            assert "[Pinned notes" not in sent and r["instruction_text"] not in sent
            assert r["note_sent"] == "not sent" and r["pinned_sent"] == [] and r["retrieved_sent"] == []
            assert r["pins_tokens"] is None
            assert r["check"]["followed"] is False
        assert "memory:" in r["context_label"]
        assert r["first_visible_text_s"] is None or r["first_visible_text_s"] >= 0
        assert r["server_timings"] is not None
    # Every attempt is counted: the ceiling's count is the dispatches observed, and both are the fixture's.
    assert all(r["attempts_used"] == r["dispatches"] == 1 and r["attempt_ceiling"] == 2 for r in rows)
    totals = records[-1]["totals"]
    assert totals["attempts_used"] == totals["dispatches"] == s.chats() == PER_RUN
    assert records[-1]["attempts_match_dispatches"]
    databases = sorted(report.parent.glob("*.db"))
    assert len(databases) == 8
    for database in databases:
        with closing(sqlite3.connect(database)) as conn:
            assert conn.execute("SELECT name FROM store_marks").fetchone()[0] == "synthetic"
            assert conn.execute("SELECT COUNT(*) FROM memory_items").fetchone()[0] == 1
            pinned = conn.execute("SELECT COUNT(*) FROM attempt_memory WHERE pinned = 1").fetchone()[0]
            assert pinned == (4 if "-pinned-" in database.name else 0)
    text = report.read_text()
    assert "not a quality verdict" in text
    assert "- saved: followed 0 of 8; not followed 8; undecided 0; blank 0; refused or failed 0; the note was " \
           "sent in 0 of 8 turns." in text
    assert "- pinned: followed 8 of 8; not followed 0; undecided 0; blank 0; refused or failed 0." in text
    assert text.count("\n| r1-") == PER_RUN


def test_no_question_shares_a_content_word_with_any_instruction():
    words = set().union(*(phrase_words(spec["text"]) for specs in INSTRUCTIONS.values() for spec in specs.values()))
    for language, questions in QUESTIONS.items():
        assert len(questions) == 4
        for _, question in questions:
            assert not phrase_words(question) & words, question
    # Following the language instruction always means answering in the other language.
    assert INSTRUCTIONS["language"]["en"]["expects"] == "es" and INSTRUCTIONS["language"]["es"]["expects"] == "en"


async def test_a_saved_note_the_message_matches_is_sent_and_the_record_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(pin_diagnostic, "QUESTIONS", {"en": (("en1", "Is Spanish called español in Spain?"),),
                                                      "es": (("es1", "¿Cómo se dice English en español?"),)})
    s = InProcess(tmp_path, reply=scripted)
    report, complete = await run_pins(s.binding, tmp_path / "runs", repo_root=tmp_path, make=s.make,
                                      echo=lambda _: None)
    rows = {(r["instruction"], r["arm"], r["question_id"]): r for r in answers(read(report))}
    saved = rows[("language", "saved", "en1")]
    assert saved["note_sent"] == "retrieved" and saved["retrieved_sent"] == [f"{saved['note_id'][:12]} r1"]
    assert "[Saved notes" in saved["messages"][-1]["content"] and "[Pinned notes" not in saved["messages"][-1]["content"]
    assert "the note was sent in 2 of 2 turns" in report.read_text()  # both language questions name the note
    assert rows[("language", "pinned", "en1")]["note_sent"] == "pinned"


async def test_repeat_two_doubles_the_answers(tmp_path):
    s = InProcess(tmp_path, reply=scripted)
    report, complete = await run_pins(s.binding, tmp_path / "runs", repo_root=tmp_path, repeat=2, make=s.make,
                                      echo=lambda _: None)
    rows = answers(read(report))
    assert complete and len(rows) == 2 * PER_RUN and s.chats() == 2 * PER_RUN
    assert {r["repetition"] for r in rows} == {1, 2} and len(list(report.parent.glob("*.db"))) == 16


async def test_a_failed_generation_is_recorded_and_counted_never_checked(tmp_path):
    s = InProcess(tmp_path)
    native = fake_llama_server(served=s.served)

    async def failed(request):
        return httpx.Response(503) if request.url.path.endswith("/chat/completions") else await native(request)

    t = transport(failed)
    report, complete = await run_pins(s.binding, tmp_path / "runs", repo_root=tmp_path,
                                      make=lambda b: adapter_for(b, t), echo=lambda _: None)
    records = read(report)
    rows = answers(records)
    assert len(rows) == PER_RUN
    assert all(r["status"] == "failed" and r["check"] == {"outcome": "failed", "followed": None} for r in rows)
    assert records[-1]["totals"]["dispatches"] == records[-1]["totals"]["attempts_used"] == t.count == PER_RUN
    assert "refused or failed 8" in report.read_text()


@pytest.mark.parametrize("destination", ["hosted", "native_external", "named"])
async def test_a_binding_that_is_not_a_local_llama_server_is_refused_before_anything(tmp_path, destination):
    s = InProcess(tmp_path)
    binding = s.binding
    if destination == "hosted":
        binding = binding.model_copy(update={
            "connection": binding.connection.model_copy(update={"base_url": "https://remote.example/v1"}),
            "llama_server": binding.llama_server.model_copy(update={"base_url": "https://remote.example"})})
    elif destination == "native_external":
        binding = binding.model_copy(update={
            "llama_server": binding.llama_server.model_copy(update={"base_url": "https://remote.example"})})
    else:
        binding = binding.model_copy(update={"model": binding.model.model_copy(update={"detect": False})})
    with pytest.raises(ConfigError):
        await run_pins(binding, tmp_path / "runs", repo_root=tmp_path, make=s.make)
    assert not s.t.requests and not (tmp_path / "runs").exists()


def test_the_command_refuses_a_hosted_binding_before_a_store_or_a_request(tmp_path, monkeypatch):
    from chat_harness.config import HarnessConfig
    from chat_harness.evaluation import __main__ as cli
    s = InProcess(tmp_path)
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
    assert cli.main(["pins", "--binding", "hosted", "--out-dir", str(tmp_path / "runs")]) == 2
    assert not made and not s.t.requests and not (tmp_path / "runs").exists()

def test_extra_args_reach_the_fixture_launch_and_the_header(tmp_path, monkeypatch, port, folder, executable):
    from chat_harness.evaluation import __main__ as cli
    binding = binding_for(port, **ALLOWANCES)
    config = config_for(binding, settings_for(port, folder, executable, ctx=8192))
    configured = list(config.local_models.args)
    monkeypatch.setattr(cli, "load_config", lambda _: config)
    seen = []
    original = cli.LocalModels

    def models(settings, *args, **kwargs):
        seen.append(settings)
        return original(settings, *args, **kwargs)

    monkeypatch.setattr(cli, "LocalModels", models)
    code = cli.main(["pins", "--model", "Garden-7B-Q4_K_M", "--extra-args", "--reasoning off",
                     "--data-dir", str(tmp_path / "data"), "--out-dir", str(tmp_path / "runs")])
    assert code == 0
    [settings] = seen
    assert settings.args == [*configured, *OFF] and config.local_models.args == configured
    [report] = (tmp_path / "runs").glob("*/report.md")
    records = read(report)
    model = records[0]["model"]
    assert model["launch_args"] == [*configured, *OFF] and model["launch_extra"] == list(OFF)
    assert records[0]["counting_check"]["dispatches"] == 2
    assert records[0]["expected_model"].endswith("Garden-7B-Q4_K_M.gguf")
    assert len(answers(records)) == PER_RUN
    text = report.read_text()
    assert "extra: --reasoning off" in text and "check under the extra launch arguments: match" in text


def test_extra_args_refuse_a_server_the_command_did_not_start(tmp_path, monkeypatch):
    from chat_harness.evaluation import __main__ as cli
    s = InProcess(tmp_path, reply=scripted)  # already serves the model
    monkeypatch.setattr(cli, "load_config", lambda _: config_for(s.binding, s.settings))
    monkeypatch.setattr(cli, "LocalModels", lambda *a, **k: s.models)
    assert cli.main(["pins", "--model", s.file.name, "--extra-args", "--reasoning off",
                     "--out-dir", str(tmp_path / "runs")]) == 2
    assert cli.main(["pins", "--binding", "local", "--extra-args", "--reasoning off",
                     "--out-dir", str(tmp_path / "runs")]) == 2
    assert s.chats() == 0 and not (tmp_path / "runs").exists() and s.served.up


def test_the_command_runs_on_a_loaded_model_without_extra_args(tmp_path, monkeypatch):
    from chat_harness.evaluation import __main__ as cli
    s = InProcess(tmp_path, reply=scripted)
    monkeypatch.setattr(cli, "load_config", lambda _: config_for(s.binding, s.settings))
    monkeypatch.setattr(cli, "LocalModels", lambda *a, **k: s.models)

    async def run(*args, **kwargs):
        return await run_pins(*args, **kwargs, make=s.make, echo=lambda _: None)

    monkeypatch.setattr(cli, "run_pins", run)
    assert cli.main(["pins", "--model", s.file.name, "--out-dir", str(tmp_path / "runs")]) == 0
    [report] = (tmp_path / "runs").glob("*/report.md")
    header = read(report)[0]
    assert header["expected_model"] == str(s.file) and header["model"]["launch_extra"] == []
    assert s.chats() == PER_RUN and s.served.up  # not started here, so not stopped


# --- the checks, on written examples ---------------------------------------------------------------------------


def test_the_word_lists_are_disjoint_and_about_25_each():
    assert len(SPANISH_WORDS) == len(ENGLISH_WORDS) == 25
    assert not {plain(w) for w in SPANISH_WORDS} & {plain(w) for w in ENGLISH_WORDS}


@pytest.mark.parametrize("text, language, numbers", [
    ("El refrigerador mueve el calor de dentro hacia fuera con un gas que se comprime.", "es", (5, 0)),
    ("The refrigerator moves the heat from inside to the outside with a gas.", "en", (0, 6)),
    ("El refrigerador uses the gas de la casa and the calor.", "undecided", (3, 3)),
    ("Hola amigo.", "undecided", (0, 0)),
])
def test_the_language_rule(text, language, numbers):
    found = language_check(text)
    assert found["language"] == language and (found["spanish_words"], found["english_words"]) == numbers


@pytest.mark.parametrize("text, sentences", [
    ("Heat moves out.", 1),
    ("Heat moves out. The box stays cold!", 2),
    ("Heat moves out. The box stays cold! Why? Physics", 4),
    ("One. Two. Three.", 3),
    ("- the gas is compressed\n- it gets hot. Then it cools\n- the box stays cold", 3),
    ("Steps:\n1. compress\n2) expand", 3),
    ("It uses gases, e.g. freon, to move heat.", 1),
    ("La presión baja aprox. a la mitad.", 1),
    ("The ratio is about 3.5 to 1 in most models.", 1),
    ("Pressure falls to 0.5 bar. Then it rises", 2),
    ("He said \"stop.\" Then he left.", 2),
])
def test_the_sentence_rule(text, sentences):
    assert count_sentences(text)["sentences"] == sentences


@pytest.mark.parametrize("text, sentences", [
    # Initials end nothing in mid-text; as the last token, one still ends.
    ("M. John Harrison won the prize. The vote was unanimous.", 2),
    ("The prize went to others, such as James P. Allison and Tasuku Honjo.", 1),
    ("He chose plan B.", 1),
    # "No." before a number ends nothing; "No." as an answer is a sentence.
    ("No. The Fed held rates.", 2),
    ("He is ranked world No. 1 in tennis. He won.", 2),
    ("He is **No. 1** now.", 1),
    ("Nos. 3 and 4 lost.", 1),
    # Dotted abbreviations end nothing in mid-text, and end the text when last.
    ("The U.S. Bureau of Economic Analysis said so. Growth was 2.2 percent.", 2),
    ("El PIB de EE.UU. creció. Bien.", 2),
    ("He lives in the U.S.", 1),
    ("It starts at 8 p.m. local time.", 1),
    # A listed abbreviation behind a leading opener.
    ("It works (e.g. this) well.", 1),
    # A lowercase letter with a stop is no initial.
    ("Pick option b. Then wait.", 2),
    # "num." is read as "núm." is: it ends nothing in mid-text, and ends the text when last.
    ("El Num. 1 gano ayer. Hoy celebra.", 2),
    ("El num. 1 gano ayer. Hoy celebra.", 2),
    ("El Núm. 1 gano ayer. Hoy celebra.", 2),
    ("Es el Num.", 1),
])
def test_the_sentence_rule_skips_initials_dotted_abbreviations_and_no_before_a_number(text, sentences):
    assert count_sentences(text)["sentences"] == sentences


def test_stated_limit_a_sentence_ending_on_an_initial_in_mid_text_is_not_ended():
    # Accepted limit of the rule, not a goal: "C." in mid-text is read as an initial.
    assert count_sentences("Take vitamin C. Then rest.")["sentences"] == 1


def test_stated_limit_num_in_mid_text_ends_no_sentence():
    # Accepted limit of the rule, not a goal: "Num." in mid-text is read as the abbreviation, as "núm." is.
    assert count_sentences("El Num. Hoy celebra.")["sentences"] == 1


def test_blank_refused_and_failed_answers_are_never_followed_or_not():
    assert check_answer("length", "1-2 sentences", "completed", "  \n") == {"outcome": "blank", "followed": None}
    assert check_answer("language", "es", "refused", "") == {"outcome": "refused", "followed": None}
    assert check_answer("language", "es", "failed", "Hola") == {"outcome": "failed", "followed": None}
    undecided = check_answer("language", "es", "completed", "Hola amigo.")
    assert undecided["outcome"] == "undecided" and undecided["followed"] is None
    followed = check_answer("length", "1-2 sentences", "completed", "One. Two.")
    assert followed["followed"] is True and followed["rule"] == "sentences" and followed["sentences"] == 2
    assert check_answer("length", "1-2 sentences", "completed", "One. Two. Three.")["followed"] is False



@pytest.mark.parametrize("text, numbers, language", [
    # The minimum: at least 3 function words of the deciding language.
    ("Hola amigo, el gato duerme en casa.", (2, 0), "undecided"),
    ("Hola amigo, el gato duerme en la casa.", (3, 0), "es"),
    ("Hello friend, the cat sleeps at home and dreams.", (0, 2), "undecided"),
    ("Hello friend, the cat sleeps at home and dreams of fish.", (0, 3), "en"),
    # The ratio: more than twice the other language's count.
    ("El gato duerme en la casa de Ana; the cat and dog.", (4, 2), "undecided"),
    ("El gato duerme en la casa de Ana con the cat and dog.", (5, 2), "es"),
    ("The cat sleeps at home and dreams of fish with el gato en paz.", (2, 4), "undecided"),
    ("The cat sleeps at home and dreams of fish from the sea, el gato en paz.", (2, 5), "en"),
])
def test_the_language_rule_at_its_thresholds(text, numbers, language):
    found = language_check(text)
    assert (found["spanish_words"], found["english_words"]) == numbers
    assert found["language"] == language
