"""T23 (plan 2026-11-08 step 3): the query's opening, anchor-first selection, and passage hygiene.

Each is a `[web]` setting that is off by default. The fixtures are synthetic: made-up names and numbers.
"""

from __future__ import annotations

import datetime as dt

import pytest

from chat_harness.search.coverage import anchor_sets
from chat_harness.search.passages import Passage, Source, select
from chat_harness.search.routing import WebMode, query_of, route, strip_opening
from web_support import fake_pages, fake_tavily, result, settings, web

pytestmark = pytest.mark.anyio
AS_OF = dt.datetime(2026, 11, 11, 18, 0, 0, tzinfo=dt.timezone.utc)
FILLER = " and the committee met again to review the long agenda of the season"


def passage(url: str, text: str, *, snippet: bool = False, supplied: bool = False) -> Passage:
    return Passage(url, None, text, snippet, None if snippet else "2026-11-11T18:00:00+00:00", None, None,
                   supplied=supplied)


# --- 3.1: the query's opening -----------------------------------------------------------------


@pytest.mark.parametrize("message, query", [
    ("now a different question, who wrote Brimwald Ledger?", "who wrote Brimwald Ledger?"),
    ("Thanks! Now, can you tell me who runs Orrin Vale Labs?", "who runs Orrin Vale Labs?"),
    ("Quick question - when was Tessaly 3.50 released?", "when was Tessaly 3.50 released?"),
    ("Hola, ¿puedes decirme quién escribió El Faro de Brimwald?", "quién escribió El Faro de Brimwald?"),
    ("Me puedes decir cuál es la capital de Verlandia?", "cuál es la capital de Verlandia?"),
    # A first-person statement that names nothing goes when what follows names something.
    ("I'm writing a paper on rivers. What is the longest river in Verlandia?",
     "What is the longest river in Verlandia?"),
    ('i\'m searching and do not find anything about that paper. can you give me the link to "Recursive Lattice '
     'Folding"?', 'the link to "Recursive Lattice Folding"?'),
])
def test_an_opening_that_names_nothing_leaves_the_query(message, query):
    assert strip_opening(message) == query
    assert query_of(message, 400, strip=True) == query
    assert query_of(message, 400) == message  # the default sends the message


@pytest.mark.parametrize("message", [
    "the first, second, and third laws of thermodynamics",  # an ordinal is not an aside
    "What is the tallest mountain in the world, and how tall is it?",  # a question is not an opening
    "In verlandia, what is the longest river",  # a place is not an aside, capitalized or not
    "I live in Brimwald. What is the nearest airport?",  # the statement holds the anchor
    "I'm writing a paper on rivers. Which one is the longest?",  # nothing after it names anything
    "ok",  # nothing would be left
])
def test_an_opening_that_carries_the_question_stays(message):
    assert strip_opening(message) == message


def test_routing_says_when_the_query_left_the_opening_out():
    message = "ok, another question: who is the director of Orrin Vale Labs?"
    stripped = route(message, WebMode.AUTO, max_query_chars=400, query_form="stripped")
    assert stripped.search and stripped.query == "who is the director of Orrin Vale Labs?"
    assert stripped.reason.endswith("the query leaves out the message's opening words")
    as_written = route(message, WebMode.AUTO, max_query_chars=400)
    assert as_written.query == message and "opening" not in as_written.reason
    untouched = route("Who is the director of Orrin Vale Labs?", WebMode.AUTO, max_query_chars=400,
                      query_form="stripped")
    assert "opening" not in untouched.reason  # nothing to say when nothing was removed


# --- 3.3: passage hygiene ---------------------------------------------------------------------


def test_a_passage_with_too_few_words_under_its_heading_is_not_a_candidate():
    crumbs = Source("https://shop.example", (
        passage("https://shop.example", "Books > Brimwald Shoes\nBrimwald"),
        passage("https://shop.example", "Books > History\nBrimwald was founded in 1877 by river traders who built "
                                        "the first stone quay and a customs house there"),
    ))
    lone = Source("https://note.example", (passage("https://note.example", "Brimwald", snippet=True),))
    assert len(select("Brimwald history", [crumbs, lone], 10)) == 3  # the default keeps the breadcrumb
    kept = select("Brimwald history", [crumbs, lone], 10, min_words=8)
    assert [p.text.split("\n")[0] for p in kept] == ["Books > History", "Brimwald"]  # a source's only passage stays


# --- 3.2, 3.4: anchors first, and the limit as a ceiling --------------------------------------


def _markovic_shape() -> tuple[str, list[Source]]:
    """Profile snippets with the name, papers with the title's words, nothing with both (T19's shape, with
    made-up names)."""
    message = 'What did Dr. Ileana Varkosi write about "lattice folding" methods?'
    papers = [Source(f"https://papers{n}.example/a", tuple(
        passage(f"https://papers{n}.example/a", f"Section {i}\nA survey of lattice folding methods, part {n}{i},"
                + FILLER + f" number {n}{i}") for i in range(4))) for n in range(2)]
    profiles = [Source(f"https://people{n}.example/p", (
        passage(f"https://people{n}.example/p", f"Ileana Varkosi is a researcher at institute {n}." + FILLER,
                snippet=True),)) for n in range(2)]
    return message, [*papers, *profiles]


def test_passages_with_the_messages_anchors_come_first_and_fewer_are_sent():
    message, sources = _markovic_shape()
    before = select(message, sources, 12)
    assert len(before) == 10  # eight paper passages and both profiles
    held = anchor_sets(message)
    chosen = select(message, sources, 12, anchored=held)
    # The passages with the whole name lead: they hold more anchors than a passage with the title words.
    assert ["Varkosi" in p.text for p in chosen[:2]] == [True, True]
    covered = frozenset().union(*(held(p) for p in chosen))
    assert covered == frozenset().union(*(held(p) for s in sources for p in s.passages))
    assert len(chosen) == 4  # one passage of each source, and every anchor a candidate holds is in them


def test_a_passage_without_an_anchor_is_usable_only_when_no_passage_has_one():
    named = Source("https://a.example", (passage("https://a.example", "Brimwald has 4,210 residents" + FILLER),
                                         passage("https://a.example", "the residents voted in spring" + FILLER)))
    other = Source("https://b.example", (passage("https://b.example", "residents of the valley towns" + FILLER),))
    chosen = select("How many residents does Brimwald have?", [named, other], 10,
                    anchored=anchor_sets("How many residents does Brimwald have?"))
    assert [p.text[:8] for p in chosen] == ["Brimwald"]
    # A message with no anchor is selected exactly as before.
    plain_message = "how many residents live in the valley towns"
    assert select(plain_message, [named, other], 10, anchored=anchor_sets(plain_message)) \
        == select(plain_message, [named, other], 10)


def test_a_page_read_comes_before_a_snippet_with_the_same_anchors():
    snippet = Source("https://s.example", (passage(
        "https://s.example", "Brimwald Brimwald Brimwald harbor harbor harbor", snippet=True),))
    page = Source("https://p.example", (passage("https://p.example", "The harbor of Brimwald opened" + FILLER),))
    message = "When did the Brimwald harbor open?"
    assert select(message, [snippet, page], 10)[0].snippet  # BM25 alone puts the keyword-heavy snippet first
    assert not select(message, [snippet, page], 10, anchored=anchor_sets(message))[0].snippet


def test_a_later_passage_is_added_only_for_an_anchor_no_chosen_passage_has():
    page = Source("https://a.example", (
        passage("https://a.example", "Brimwald is a river town" + FILLER),
        passage("https://a.example", "Brimwald again, a second time" + FILLER + " twice"),
        passage("https://a.example", "In 1877 the quay was built" + FILLER + " thrice"),
    ))
    message = "What happened in Brimwald in 1877?"
    chosen = select(message, [page], 10, anchored=anchor_sets(message))
    assert sorted(p.text[:8] for p in chosen) == ["Brimwald", "In 1877 "]  # not the second "Brimwald" passage


def test_a_supplied_page_is_not_cut_short():
    text = [f"Part {i} of the page about Brimwald" + FILLER + f" item {i}" for i in range(3)]
    supplied = Source("https://mine.example", tuple(passage("https://mine.example", t, supplied=True) for t in text)
                      + (passage("https://mine.example", "A closing note with other words entirely here",
                                 supplied=True),), supplied=True)
    message = "What does this page say about Brimwald?"
    assert len(select(message, [supplied], 10, anchored=anchor_sets(message))) == 4


# --- the settings reach a turn ----------------------------------------------------------------


async def test_the_settings_change_a_turns_query_and_passages_and_the_defaults_change_nothing():
    pages = {f"https://site{n}.example/p": "<html><head><title>Brimwald</title></head><body>"
             + "".join(f"<h2>Part {i}</h2><p>Brimwald, part {n}{i}, has 4,210 residents{FILLER} entry {n}{i}.</p>"
                       for i in range(3)) + "<h2>Crumbs</h2><p>Home</p></body></html>" for n in range(2)}
    results = [result(url, "Brimwald", "Brimwald snippet") for url in pages]
    message = "ok, another question: how many residents does Brimwald have?"

    default, searches, _ = web(fake_tavily(results), pages)
    turn = await default.run(route(message, WebMode.AUTO, max_query_chars=400), message, as_of=AS_OF)
    assert searches.body(0)["query"] == message and len(turn.candidates) == 6

    tuned, searches, _ = web(fake_tavily(results), pages, selection="anchors", min_passage_words=8,
                             query_form="stripped")
    routed = route(message, WebMode.AUTO, max_query_chars=400, query_form=tuned.settings.query_form)
    turn = await tuned.run(routed, message, as_of=AS_OF)
    assert searches.body(0)["query"] == "how many residents does Brimwald have?"
    assert len(turn.candidates) == 2 and all("Brimwald" in p.text for p in turn.candidates)


def test_the_settings_are_off_by_default_and_refuse_other_values():
    assert (settings().query_form, settings().selection, settings().min_passage_words) == ("message", "bm25", 0)
    for bad in (dict(query_form="rewritten"), dict(selection="embedding"), dict(min_passage_words=-1)):
        with pytest.raises(ValueError):
            settings(**bad)


def test_a_row_does_not_reuse_a_run_made_under_other_evidence_settings(tmp_path):
    import json

    from chat_harness.evaluation.report import evidence
    from chat_harness.evaluation.row import RowOptions, Step, model_key, reusable
    from chat_harness.evaluation.run import ARM_WEB_AUTO
    from chat_harness.grounding import RULES

    runs = tmp_path / "runs"
    runs.mkdir()
    model = {"file": "Garden-7B-Q4_K_M.gguf", "path": "/m/Garden-7B-Q4_K_M.gguf", "size_bytes": 1, "modified": "x",
             "build": "b1", "template_sha256": "t", "capacity": 4096, "slots": 1}

    def write(name: str, web: dict) -> None:
        header = {"record": "run", "arm": ARM_WEB_AUTO, "binding": "local", "model": model, "questions": 1,
                  "question_set_sha256": "sha", "source_guards": True, "d8_rules": RULES, "web": web}
        (runs / name).write_text(json.dumps(header) + "\n" + json.dumps({"record": "item"}) + "\n", encoding="utf-8")

    def options(**changed) -> RowOptions:
        return RowOptions(set_path=tmp_path / "q.toml", set_sha256="sha", out_dir=runs,
                          measurements_dir=tmp_path / "m", repo_root=tmp_path, judge_binding=None,
                          evidence={"query_form": "message", "selection": "bm25", "min_passage_words": 0, **changed})

    write("before-t23.jsonl", {"coverage_trigger": "off"})  # a header from before the settings existed
    step = Step("Web Auto, trigger off (baseline)", ARM_WEB_AUTO, "off")
    assert reusable(runs, step, model_key(model), "local", options()).name == "before-t23.jsonl"
    for changed in (dict(selection="anchors"), dict(min_passage_words=8), dict(query_form="stripped")):
        assert reusable(runs, step, model_key(model), "local", options(**changed)) is None
    write("anchors.jsonl", {"coverage_trigger": "off", "selection": "anchors"})
    assert reusable(runs, step, model_key(model), "local", options(selection="anchors")).name == "anchors.jsonl"
    assert evidence({"web": {"selection": "anchors"}}) == (
        "query_form message; selection anchors; min_passage_words 0; entity_check False")
    assert evidence({}) == "query_form message; selection bm25; min_passage_words 0; entity_check False"
    # A recheck names the name rule it applied (T24), whatever the run's own setting was.
    assert evidence({"rechecked_entities": "check"}).endswith("entity_check True")
