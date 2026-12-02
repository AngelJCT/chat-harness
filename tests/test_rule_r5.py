"""T43 (DECISIONS D44): D9 trigger 2's rule r5, the bookkeeping that keeps r1 turns and runs apart, and the
model-free `rule-table`. Fixtures only: synthetic passages, invented names, fixture transports. The two
recorded cases are rebuilt here as synthetic passages; no recorded page text is used.

`--binding=<name>` runs the provider-facing cases against that binding (opt-in); searches and pages stay
synthetic.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

import chat_harness.context as context_module
from chat_harness.config import load_config
from chat_harness.evaluation.__main__ import main
from chat_harness.evaluation.questions import parse_question_set
from chat_harness.evaluation.report import render_comparison
from chat_harness.evaluation.row import RowOptions, Step, model_key, reusable
from chat_harness.evaluation.rule_table import read_runs, render_rule_table
from chat_harness.evaluation.run import ARM_WEB_AUTO, ARM_WEB_ON, harness_header, run_harness
from chat_harness.grounding import RULES as D8_RULES
from chat_harness.search.coverage import RULE, Coverage, Term, coverage, fires, reason
from chat_harness.search.passages import Passage
from support import CountingTransport, fake_chat_server, fake_llama_server, make_binding
from test_eval_harness import harness, write_run
from test_no_evidence import complete, session
from web_support import fake_tavily, result, settings, web

pytestmark = pytest.mark.anyio

BSN = "¿Qué equipo ganó el campeonato del Baloncesto Superior Nacional de Puerto Rico en 2026?"
BALONES = "¿Cuántos Balones de Oro suma Aitana Bonmatí tras ganar el de 2026?"


def passage(text: str, title: str | None = "Synthetic page") -> Passage:
    return Passage("https://fixture.invalid/page", title, text, False, "2026-10-25T00:00:00+00:00", None, None)


def by_text(found: Coverage) -> dict[str, Term]:
    return {t.text: t for t in found.terms}


# --- the rule -------------------------------------------------------------------------------------------


def test_the_rule_in_force_is_r5():
    assert RULE == "r6"


def test_a_name_of_several_words_is_mentioned_by_a_passage_holding_its_words():
    """es-event-03, rebuilt: passages hold the league and the island, never the five words as one name."""
    found = coverage(BSN, [passage("El Baloncesto Superior Nacional cerró en 2026 su final en Puerto Rico."),
                           passage("La temporada de 2026 del Baloncesto Superior Nacional terminó en junio.")])
    assert by_text(found)["Baloncesto Superior Nacional de Puerto Rico"].hits == 0  # as written: still 0
    assert fires(found, "r1") and found.missing("r1") == ["Baloncesto Superior Nacional de Puerto Rico"]
    assert not fires(found)


def test_a_sentences_first_word_is_not_required_of_a_name():
    """es-false-01, rebuilt: the passages hold "Balones de Oro" and "Aitana Bonmatí", never "cuántos"."""
    found = coverage(BALONES, [passage("Aitana Bonmatí ganó en 2026 y ya suma tres Balones de Oro.")])
    terms = by_text(found)
    assert terms["Cuántos Balones de Oro"].opener == "Cuántos" and terms["Cuántos"].hits == 0
    assert fires(found, "r1") and found.missing("r1") == ["Cuántos Balones de Oro"]
    assert not fires(found)


def test_words_spread_over_two_passages_none_holding_all_still_fire_and_name_it_as_before():
    message = "What did the Varnel Ostrova Foundation fund in 2026?"
    found = coverage(message, [passage("Varnel grants in 2026."), passage("Ostrova and its Foundation.")])
    assert fires(found) and fires(found, "r1")
    assert found.missing() == found.missing("r1") == ["Varnel Ostrova Foundation"]
    assert reason(found, 240) == reason(found, 240, "r1") == (
        "none of the 2 passages read mentions 'Varnel Ostrova Foundation'")


def test_invented_names_still_fire():
    seen = [passage("The archive lists towns founded in 1931.")]
    assert coverage("When was Zorvale founded, in 1931?", seen).missing() == ["Zorvale"]
    # Two words mid-sentence: missing when either word is in no passage.
    found = coverage("What did the Zorvale Institute publish in 1931?",
                     [passage("The Institute published a list in 1931.")])
    assert fires(found) and found.missing() == ["Zorvale Institute"]
    found = coverage("What did the Zorvale Institute publish in 1931?",
                     [passage("Zorvale published a list in 1931.")])
    assert fires(found) and found.missing() == ["Zorvale Institute"]


def test_the_opener_is_not_the_missing_anchor():
    found = coverage("¿Cuántos Zorvale hay en 2026?", [passage("En 2026 hay muchos.")])
    assert fires(found) and found.missing() == ["Zorvale"]
    assert reason(found, 240) == "none of the 1 passage read mentions 'Zorvale'"
    assert found.missing("r1") == ["Cuántos Zorvale"]  # r1, by name, as before


def test_a_name_that_opens_its_sentence_needs_its_other_words():
    message = "Puerto Rico tiene cuántos habitantes en 2026?"
    assert fires(coverage(message, [passage("Puerto es una palabra; 2026.")]))
    assert coverage(message, [passage("Puerto es una palabra; 2026.")]).missing() == ["Rico"]
    assert not fires(coverage(message, [passage("Puerto Rico en 2026.")]))


def test_an_acronym_is_mentioned_with_or_without_its_dots():
    message = "What is the current target range for the US federal funds rate?"
    seen = [passage("The U.S. central bank held the range."), passage("Rates in the U.S held."),
            passage("U.S.A. is another acronym."), passage("Nothing here.")]
    found = coverage(message, seen)
    us = by_text(found)["US"]
    assert (us.hits, us.aliases, us.also_in) == (0, (), ("S1", "S2"))  # stored hits keep their meaning
    assert fires(found, "r1") and not fires(found)
    assert found.absent(parts=frozenset({1, 2})) == [us]  # r5 without part 3
    assert Coverage.from_dict(found.to_dict()) == found
    assert found.to_dict()["terms"][[t.text for t in found.terms].index("US")]["also_in"] == ["S1", "S2"]


def test_a_record_from_before_r5_reads_back_and_evaluates_under_r1_as_before():
    old = {"passages": 2, "terms": [{"text": "Zorvale Institute", "kind": "name", "hits": 0, "in": []},
                                    {"text": "Zorvale", "kind": "name", "hits": 0, "in": []},
                                    {"text": "Institute", "kind": "name", "hits": 1, "in": ["S2"]},
                                    {"text": "2026", "kind": "number", "hits": 2, "in": ["S1", "S2"]}],
           "trigger": {"rule": "r1", "form": "no_passages",
                       "reason": "none of the 2 passages read mentions 'Zorvale Institute'"}}
    found = Coverage.from_dict(old)
    assert all(t.opener is None and t.also_in == () for t in found.terms)
    assert found.to_dict() == old  # the new fields are written only when set
    assert found.trigger.rule == "r1" and found.anchors_missing == 2
    assert fires(found, "r1") and found.missing("r1") == ["Zorvale Institute"]
    assert reason(found, 240, "r1") == old["trigger"]["reason"]


# --- a stored turn keeps its rule; with the rule acting, what is sent -------------------------------------


PAGE = "https://liga.fixture.example/final"
PAGE_HTML = ("<p>El Baloncesto Superior Nacional cerró su final de 2026 en Puerto Rico: "
             "los Vaqueros de Zorvale ganaron el último juego.</p>")


@pytest.fixture(params=["openai", "llama"])
async def model(request):
    """As test_no_evidence's: fixture adapters, or one selected binding in opt-in live mode."""
    name = request.config.getoption("--binding")
    if name:
        if request.param == "openai":
            pytest.skip("the selected live binding runs once, with its configured adapter")
        binding = load_config(request.config.getoption("--harness-config")).binding(name)
        inner = httpx.AsyncHTTPTransport(retries=0)
    else:
        local = request.param == "llama"
        sections = ({"connection": {"base_url": "http://127.0.0.1:8080/v1"},
                     "llama_server": {"base_url": "http://127.0.0.1:8080"}} if local else {})
        binding = make_binding(request.param, **sections)
        inner = httpx.MockTransport(fake_llama_server() if local else fake_chat_server())
    recorded = CountingTransport(inner)
    try:
        yield binding, recorded, bool(name)
    finally:
        await inner.aclose()


def league(form: str):
    search = fake_tavily([result(PAGE, "Liga de baloncesto", None)])
    return web(search, {PAGE: PAGE_HTML}, passage_words=2500, coverage_trigger=form)


@pytest.mark.parametrize("form", ["no_passages", "boundary"])
async def test_a_turn_stored_as_fired_under_r1_keeps_r1_and_its_retry_decides_nothing(
        tmp_path, model, form, monkeypatch):
    binding, recorded, live = model
    execution = binding.execution.model_copy(update={"evidence_limit_tokens": 2048, "max_attempts_per_turn": 2})
    binding = binding.model_copy(update={"execution": execution})
    pipeline, searches, _ = league(form)
    # Admitted as a turn was before T43: under r1, which fires on the five-word name.
    monkeypatch.setattr(context_module, "RULE", "r1")
    monkeypatch.setattr(context_module, "fires", lambda found: fires(found, "r1"))
    monkeypatch.setattr(context_module, "reason", lambda found, limit: reason(found, limit, "r1"))
    async with session(tmp_path / "synthetic.db", binding, recorded, pipeline) as (controller, store):
        cid = store.create_conversation(web_mode="on", memory_enabled=False).id
        turn = await controller.new_turn(cid, BSN, binding.name)
        why = "none of the 1 passage read mentions 'Baloncesto Superior Nacional de Puerto Rico'"
        assert (turn.context.trigger.rule, turn.context.trigger.form, turn.context.trigger.reason) == ("r1", form, why)
        assert not fires(turn.context.coverage)  # r5 would not have fired on it
        await complete(controller, turn, live=live, case=f"stored r1 {form}")
        first = recorded.bodies[-1]["messages"]
        stored = store.last_turn(cid)
        assert stored.web.coverage["trigger"]["rule"] == "r1"

        # The retry, under r5: the stored form and reason are resent; nothing is decided again.
        monkeypatch.undo()

        def decided(*_args, **_kwargs):
            raise AssertionError("a retry decided the trigger again")

        monkeypatch.setattr(context_module, "fires", decided)
        retried = await controller.retry_turn(cid)
        assert retried.messages == turn.messages and retried.context.web.restored
        if form == "boundary":
            assert retried.context.trigger.rule == "r1" and retried.context.trigger.reason == why
            assert f"{why}: boundary stated" in retried.context.web_label()
        else:
            assert why in retried.messages[-1].content and retried.context.evidence == ()
        await complete(controller, retried, live=live, case=f"stored r1 {form} retry")
        assert recorded.bodies[-1]["messages"] == first and recorded.count == 2
        assert store.last_turn(cid).web.coverage["trigger"]["rule"] == "r1"
        assert len(searches.requests) == 1  # no new search


async def test_with_the_trigger_on_the_recorded_case_is_sent_its_passages(tmp_path, model):
    binding, recorded, live = model
    execution = binding.execution.model_copy(update={"evidence_limit_tokens": 2048})
    binding = binding.model_copy(update={"execution": execution})
    pipeline, _, _ = league("no_passages")
    async with session(tmp_path / "synthetic.db", binding, recorded, pipeline) as (controller, store):
        cid = store.create_conversation(web_mode="on", memory_enabled=False).id
        turn = await controller.new_turn(cid, BSN, binding.name)
        assert turn.context.trigger is None and turn.context.from_sources is not False
        assert "los Vaqueros de Zorvale" in turn.messages[-1].content and "[S1]" in turn.messages[-1].content
        await complete(controller, turn, live=live, case="r5 quiet")
        assert "trigger" not in store.last_turn(cid).web.coverage


# --- runs: the header, reuse, the comparison --------------------------------------------------------------


MODEL = {"file": "Garden-7B-Q4_K_M.gguf", "path": "/m/Garden-7B-Q4_K_M.gguf", "size_bytes": 1, "modified": "x",
         "build": "b1", "template_sha256": "t", "capacity": 4096, "slots": 1}


def test_a_harness_run_header_records_the_rule(tmp_path):
    header = harness_header(make_binding("hosted"), settings(coverage_trigger="no_passages"), tmp_path / "run.db")
    assert header["coverage_rule"] == RULE == "r6"


def test_a_row_does_not_reuse_a_trigger_arm_made_under_r1_and_reuses_a_trigger_off_run(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()

    def write(name: str, trigger: str, **extra) -> None:
        header = {"record": "run", "arm": ARM_WEB_AUTO, "binding": "local", "model": MODEL, "questions": 1,
                  "question_set_sha256": "sha", "source_guards": True, "d8_rules": D8_RULES,
                  "web": {"coverage_trigger": trigger}, **extra}
        (runs / name).write_text(json.dumps(header) + "\n" + json.dumps({"record": "item"}) + "\n", encoding="utf-8")

    options = RowOptions(set_path=tmp_path / "q.toml", set_sha256="sha", out_dir=runs,
                         measurements_dir=tmp_path / "m", repo_root=tmp_path, judge_binding=None)
    on = Step("Web Auto, trigger no_passages", ARM_WEB_AUTO, "no_passages")
    off = Step("Web Auto, trigger off (baseline)", ARM_WEB_AUTO, "off")
    key = model_key(MODEL)

    write("a-r1-on.jsonl", "no_passages")  # a header from before T43: r1
    write("b-r1-off.jsonl", "off")
    assert reusable(runs, on, key, "local", options) is None
    assert reusable(runs, off, key, "local", options).name == "b-r1-off.jsonl"
    write("c-r5-on.jsonl", "no_passages", coverage_rule="r5")
    assert reusable(runs, on, key, "local", options) is None
    write("d-r6-on.jsonl", "no_passages", coverage_rule=RULE)
    assert reusable(runs, on, key, "local", options).name == "d-r6-on.jsonl"


def comparison_run(run_id: str, trigger: str, rule: str | None) -> tuple[dict, dict, list]:
    header = {"record": "run", "arm": ARM_WEB_AUTO, "run_id": run_id, "binding": "local", "model_id": "m",
              "question_set": "s", "question_set_sha256": "0" * 64, "questions": 0, "started_at": "t",
              "web": {"coverage_trigger": trigger}, "d8_rules": D8_RULES}
    if rule is not None:
        header["coverage_rule"] = rule
    return header, {"record": "judge", "judge_binding": "j", "judge_model_id": "j"}, []


def test_the_comparison_says_when_two_trigger_runs_differ_in_rule():
    old, new = comparison_run("evalrun_aaaaaaaa", "no_passages", None), comparison_run("evalrun_bbbbbbbb", "no_passages", "r5")
    text = render_comparison([old, new])
    assert "- **Differs — coverage rule:** web_auto aaaaaaaa: r1; web_auto bbbbbbbb: r5" in text
    # No line when the rules agree, or when one run had the trigger off (it is sent the same under either).
    for runs in ([old, comparison_run("evalrun_cccccccc", "no_passages", "r1")],
                 [comparison_run("evalrun_dddddddd", "off", None), new]):
        assert "coverage rule" not in render_comparison(runs)


# --- the model-free table ---------------------------------------------------------------------------------


SET = """
[[question]]
id = "es-league-01"
language = "es"
category = "stable"
question = "¿Qué equipo ganó el campeonato del Baloncesto Superior Nacional de Puerto Rico en 2026?"
gold = ["los Vaqueros"]
status = "confirmed"

[[question]]
id = "en-rate-01"
language = "en"
category = "stable"
question = "What is the current target range for the US federal funds rate in 2026?"
gold = ["3%"]
status = "confirmed"

[[question]]
id = "en-unans-01"
language = "en"
category = "unanswerable"
question = "What did the Kestrel Ostrova Institute publish in 2026?"
status = "confirmed"
"""

TABLE_PAGE = ("<p>El Baloncesto Superior Nacional cerró su final de 2026 en Puerto Rico: ganaron los Vaqueros. "
              "In 2026 the U.S. central bank set its federal funds rate target range. "
              "The Institute published nothing on the current funds rate.</p>")


async def table_runs(tmp_path: Path) -> Path:
    """One fixture run with its database, and two copies of its run file: one from before r5 whose database
    is gone, one whose stored record says something the passages do not reproduce."""
    runs = tmp_path / "runs"
    runs.mkdir()
    questions = parse_question_set(SET).confirmed()
    search = fake_tavily([result(PAGE, "Fixture notes", None)])
    async with harness(runs, search=search, pages={PAGE: TABLE_PAGE},
                       web_settings={"passage_words": 2500}) as (controller, _, _):
        records = [r async for r in run_harness(controller, "hosted", ARM_WEB_ON, questions)]
    write_run(runs, records, arm=ARM_WEB_ON)
    missing = write_run(runs, records, arm=ARM_WEB_ON, run_id="evalrun_0000000000cccccccc")
    header, *items = [json.loads(line) for line in missing.read_text().splitlines()]
    header["database"] = str(runs / "gone.db")
    for item in items:  # written before r5: no opener or also_in marks
        for term in ((item["harness"]["web"] or {}).get("coverage") or {}).get("terms", ()):
            term.pop("opener", None), term.pop("also_in", None)
    missing.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [header, *items]) + "\n")
    tampered = [json.loads(json.dumps(r)) for r in records]
    tampered[0]["harness"]["web"]["coverage"]["terms"][0]["hits"] += 1
    write_run(runs, tampered, arm=ARM_WEB_ON, run_id="evalrun_0000000000dddddddd")
    (runs / "bad.jsonl").write_text("{not json\n")
    write_run(runs, records, arm="bare", run_id="evalrun_0000000000eeeeeeee")
    return runs


def snapshot(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


async def test_the_rule_table_reads_runs_and_databases_and_changes_nothing(tmp_path, capsys):
    runs = await table_runs(tmp_path)
    before = snapshot(runs)
    read, turns = read_runs(runs)
    assert sorted(r.file for r in read) == ["evalrun_0000000000aaaaaaaa.jsonl", "evalrun_0000000000cccccccc.jsonl",
                                            "evalrun_0000000000dddddddd.jsonl"]
    sources = {(t.file[-14:-6], t.qid): t.source for t in turns}
    assert {q: s for (f, q), s in sources.items() if f == "aaaaaaaa"} == dict.fromkeys(
        ["es-league-01", "en-rate-01", "en-unans-01"], "database")
    assert {s for (f, _), s in sources.items() if f == "cccccccc"} == {"no database"}
    assert sources[("dddddddd", "es-league-01")] == "not reproduced"
    assert sources[("dddddddd", "en-rate-01")] == "database"

    by = {(t.file[-14:-6], t.qid): t for t in turns}
    league_, rate, unans = (by[("aaaaaaaa", q)] for q in ("es-league-01", "en-rate-01", "en-unans-01"))
    assert league_.fires("r1") and not league_.fires("r5")
    assert rate.fires("r1") and not rate.fires("r5") and rate.fires("r5", frozenset({1, 2}))
    assert unans.fires("r1") and unans.fires("r5")
    # From a stored record, part 3 cannot be read: the acronym's dots need the passages.
    assert by[("cccccccc", "en-rate-01")].fires("r5")

    out = tmp_path / "table.md"
    assert main(["rule-table", "--runs-dir", str(runs), "--out", str(out)]) == 0
    text = out.read_text()
    assert "No model call, no network." in text
    assert "Recomputed from the database: 5. Not reproduced (read from the stored record): 1. " \
           "No database (read from the stored record): 3." in text
    assert "| s | answer | en | 3 | 3 | 1 | 3 |" in text and "| s | answer | es | 3 | 3 | 0 | 0 |" in text
    assert "| s | abstain | en | 3 | 3 | 3 | 3 |" in text
    assert "| es-league-01 | evalrun_0000000000aaaaaaaa.jsonl | database | fires | quiet | " \
           "'Baloncesto Superior Nacional de Puerto Rico' | — | needs part 1" in text
    assert "| en-rate-01 | evalrun_0000000000aaaaaaaa.jsonl | database | fires | quiet | 'US' | — | needs part 3" in text
    assert "Vaqueros" not in text  # no page text reaches the table
    assert snapshot(runs) == before  # the run files and databases are byte-identical; nothing was added
    assert main(["rule-table", "--runs-dir", str(runs), "--out", str(runs / "t.md")]) == 2
    assert "outside the runs folder" in capsys.readouterr().err
    assert snapshot(runs) == before
    assert render_rule_table(runs, read, turns) == text


# --- the record round-trips r5's marks --------------------------------------------------------------------


def test_the_record_round_trips_the_opener_and_also_in_and_r5_reads_the_same_from_it():
    found = coverage("¿Cuántos Zorvale tiene el US en 2026?",
                     [passage("El U.S. publicó en 2026 su lista."), passage("Nada en 2026.")])
    record = found.to_dict()
    terms = {t["text"]: t for t in record["terms"]}
    assert terms["Cuántos Zorvale"]["opener"] == "Cuántos"
    assert terms["US"]["also_in"] == ["S1"] and terms["US"]["hits"] == 0 and terms["US"]["in"] == []
    assert [t["text"] for t in record["terms"] if "opener" in t] == ["Cuántos Zorvale"]
    assert [t["text"] for t in record["terms"] if "also_in" in t] == ["US"]
    restored = Coverage.from_dict(json.loads(json.dumps(record, ensure_ascii=False)))
    assert restored == found
    for rule in ("r1", "r5"):
        assert fires(restored, rule) == fires(found, rule)
        assert restored.missing(rule) == found.missing(rule)
    assert fires(restored) and restored.missing() == ["Zorvale"]  # 'US' is mentioned through its dots
    assert restored.missing("r1") == ["Cuántos Zorvale", "US"]


def test_a_record_without_the_marks_reads_back_without_them_and_writes_neither_key():
    old = {"passages": 1, "terms": [{"text": "Cuántos Zorvale", "kind": "name", "hits": 0, "in": []},
                                    {"text": "US", "kind": "name", "hits": 0, "in": []}]}
    found = Coverage.from_dict(old)
    assert [(t.opener, t.also_in) for t in found.terms] == [(None, ()), (None, ())]
    written = found.to_dict()
    assert written == old and not any("opener" in t or "also_in" in t for t in written["terms"])


async def test_a_stored_turn_whose_name_opens_its_sentence_keeps_the_opener_in_its_record(tmp_path, model):
    binding, recorded, live = model
    execution = binding.execution.model_copy(update={"evidence_limit_tokens": 2048})
    binding = binding.model_copy(update={"execution": execution})
    pipeline, _, _ = league("off")
    async with session(tmp_path / "synthetic.db", binding, recorded, pipeline) as (controller, store):
        cid = store.create_conversation(web_mode="on", memory_enabled=False).id
        turn = await controller.new_turn(cid, "¿Cuántos Vaqueros de Zorvale ganaron en 2026?", binding.name)
        await complete(controller, turn, live=live, case="opener stored")
        record = store.last_turn(cid).web.coverage
    terms = {t["text"]: t for t in record["terms"]}
    assert terms["Cuántos Vaqueros de Zorvale"]["opener"] == "Cuántos"
    assert Coverage.from_dict(record).missing() == []  # "Vaqueros de Zorvale" is in the page
