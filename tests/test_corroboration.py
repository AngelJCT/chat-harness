"""T22 (DECISIONS D31): independent sources, the single-source rule (D8 rules 6), and the `instruct` form.

All pages, sites and numbers are synthetic. The provider-facing tests run on both fixture bindings; with
`--binding=local` the suite's live path applies as for T8.
"""

from __future__ import annotations

import re

import pytest
from pydantic import ValidationError

from chat_harness.context import pack_context
from chat_harness.evaluation.row import RowOptions, Step, reusable
from chat_harness.evaluation.run import ARM_WEB_AUTO
from chat_harness.grounding import RULES, check
from chat_harness.search.passages import Passage, origins, site_of
from chat_harness.search.pipeline import CORROBORATE, one_origin_domains
from support import fake_chat_server, fake_llama_server
from test_context import _web_turn, estimate, policy
from test_web_api import events, serving, web_event
from web_support import fake_tavily, result, settings

pytestmark = pytest.mark.anyio

NOWHERE = lambda turn, alias: False  # noqa: E731 - no earlier turn sent anything


def passage(url: str, text: str, title: str = "Synthetic page") -> Passage:
    return Passage(url, title, text, False, "2026-10-27T00:00:00+00:00", None, None)


# --- what "independent" means ---------------------------------------------------------------------


@pytest.mark.parametrize("url, site", [
    ("https://en.encyclo.example/wiki/Zorvale", "encyclo.example"),  # a language subdomain is the same site
    ("https://es.encyclo.example/wiki/Zorvale", "encyclo.example"),
    ("https://www.herald.example/a", "herald.example"),
    ("https://HERALD.example./a", "herald.example"),
    ("https://news.herald.co.uk/a", "herald.co.uk"),  # a short generic label under a country code keeps three
    ("https://www.agencia.gob.mx/a", "agencia.gob.mx"),
    ("https://www.gob.mx/a", "gob.mx"),
    ("http://192.0.2.7:8080/a", "192.0.2.7"),
    ("http://intranet/a", "intranet"),
    ("not a url", "not a url"),  # no host: named by its own text, so it matches only itself
])
def test_a_site_is_the_hosts_registrable_domain_by_a_rule_of_thumb(url, site):
    assert site_of(url) == site


def test_passages_of_one_site_or_of_one_text_are_one_origin():
    copied = "The Zorvale ferry carried 4810 passengers in its first season, the harbour office reported."
    sent = [
        passage("https://en.encyclo.example/a", "Zorvale is a harbour town."),
        passage("https://es.encyclo.example/b", "Zorvale es un pueblo."),
        passage("https://mirror.example/c", copied),
        passage("https://herald.example/d", copied),  # a syndicated copy: one origin with the mirror
        passage("https://gazette.example/e", "The ferry opened in spring."),
    ]
    assert origins(sent) == ["encyclo.example", "encyclo.example", "mirror.example = herald.example",
                             "mirror.example = herald.example", "gazette.example"]
    assert origins([]) == []


# --- the single-source rule (D8 rules 6) ----------------------------------------------------------


def single(text: str, sources: dict[str, str], by_alias: dict[str, str] | None, **turn_texts):
    found = check(text, sources=sources, resolves=NOWHERE, turn=1, origins=by_alias, **turn_texts)
    return found, [(f.kind, text[f.start:f.end], f.detail) for f in found.flags]


def test_a_number_two_sites_carry_is_not_flagged_and_one_a_single_site_carries_is():
    assert RULES >= 6  # 7 since T24
    sources = {"S1": "The ferry carried 4810 passengers and has 42 berths.",
               "S2": "The ferry carried 4810 passengers.",
               "S3": "It has 42 berths, the same page says elsewhere."}
    by_alias = {"S1": "encyclo.example", "S2": "herald.example", "S3": "encyclo.example"}
    answer = "The ferry carried 4810 passengers [S1]. It has 42 berths [S1]."
    found, flags = single(answer, sources, by_alias)
    assert flags == [("single_source", "It has 42 berths [S1].", "42: in passages from encyclo.example only")]
    assert (found.checked, found.unsupported, found.single, found.flagged()) == (2, 0, 1, 0)  # not a mismatch
    assert found.label().endswith("(digits only; passing is not verification) · 1 from one source only")


def test_the_second_origin_may_be_a_passage_the_sentence_does_not_cite():
    sources = {"S1": "It has 42 berths.", "S2": "The harbour list gives 42 berths."}
    _, flags = single("It has 42 berths [S1].", sources, {"S1": "encyclo.example", "S2": "herald.example"})
    assert flags == []


def test_a_copy_of_the_same_text_is_not_a_second_source():
    sources = {"S1": "It has 42 berths.", "S2": "It has 42 berths."}
    _, flags = single("It has 42 berths [S1][S2].", sources,
                      {"S1": "mirror.example = herald.example", "S2": "mirror.example = herald.example"})
    assert flags == [("single_source", "It has 42 berths [S1][S2].",
                      "42: in passages from mirror.example and herald.example only")]


def test_an_unsupported_sentence_gets_no_second_flag_and_a_number_no_passage_holds_is_skipped():
    sources = {"S1": "It has 42 berths."}
    by_alias = {"S1": "encyclo.example"}
    _, flags = single("It has 99 berths [S1].", sources, by_alias)
    assert [kind for kind, _, _ in flags] == ["unsupported"]
    # A negated echo of the message's number is supported by the message, not by a source: nothing to count.
    _, flags = single("No passage gives 77 berths [S1].", sources, by_alias, echoes=["Does it have 77 berths?"])
    assert flags == []


def test_each_single_origin_is_named_with_its_numbers_once():
    sources = {"S1": "It has 42 berths and 42 cabins.", "S2": "It weighs 9300 tonnes."}
    _, flags = single("It has 42 berths, 42 cabins and weighs 9300 tonnes [S1][S2].", sources,
                      {"S1": "encyclo.example", "S2": "herald.example"})
    assert [detail for _, _, detail in flags] == [
        "42: in passages from encyclo.example only; 9300: in passages from herald.example only"]


def test_without_origins_the_check_is_what_it_was():
    sources = {"S1": "It has 42 berths."}
    found, flags = single("It has 42 berths [S1].", sources, None)
    assert flags == [] and found.single == 0
    assert found.label() == ("number check: 1 cited sentence checked, 0 unsupported, 0 uncited, 0 unknown "
                             "citations (digits only; passing is not verification)")


# --- admission: the record and the `instruct` form -------------------------------------------------

QUESTION_F = "How many passengers did the Zorvale ferry carry?"
ONE = passage("https://en.encyclo.example/ferry", "The Zorvale ferry carried 4810 passengers.")
SAME_SITE = passage("https://es.encyclo.example/ferry", "El ferry de Zorvale tiene 42 literas.")
OTHER = passage("https://herald.example/ferry", "The Zorvale ferry has 42 berths, the herald wrote.")


def limits(evidence: int | None = 2048):
    base = policy(working=4096, soft=None)
    return type(base)(**{**vars(base), "evidence_limit_tokens": evidence})


@pytest.mark.parametrize("form", ["off", "check"])
async def test_off_and_check_send_the_same_request_and_record_the_sites(form):
    web = _web_turn(ONE, SAME_SITE, OTHER)
    before = await pack_context(estimate, limits(), system=None, history=[], current=QUESTION_F, web=web)
    pack = await pack_context(estimate, limits(), system=None, history=[], current=QUESTION_F, web=web,
                              corroboration=form)
    assert pack.messages == before.messages
    assert pack.messages[-1].content == QUESTION_F + "\n\n" + web.block((ONE, SAME_SITE, OTHER))  # as before T22
    assert CORROBORATE not in pack.messages[-1].content
    assert pack.coverage.sites == ("encyclo.example", "herald.example")
    assert pack.coverage.to_dict()["sites"] == ["encyclo.example", "herald.example"]
    assert "3 passages from 3 sources sent · 2 sites" in pack.label()


async def test_instruct_adds_one_sentence_and_names_a_single_site():
    two = await pack_context(estimate, limits(), system=None, history=[], current=QUESTION_F,
                             web=_web_turn(ONE, OTHER), corroboration="instruct")
    text = two.messages[-1].content
    assert f"say what they do not cover. {CORROBORATE}\n" in text and "All of these" not in text
    assert two.input_count.value == (await estimate(two.messages)).value  # the admitted count is the sent request's

    one = await pack_context(estimate, limits(), system=None, history=[], current=QUESTION_F,
                             web=_web_turn(ONE, SAME_SITE), corroboration="instruct")
    assert f"{CORROBORATE} All of these come from one site (encyclo.example).\n" in one.messages[-1].content
    assert one.coverage.sites == ("encyclo.example",) and "· 1 site" in one.label()


async def test_the_longer_instruction_is_counted_inside_the_evidence_allowance():
    long = passage("https://herald.example/ferry", "The Zorvale ferry has 42 berths, the herald wrote. " * 20)
    web = _web_turn(ONE, long)
    # Count the same budget-exclusion baseline that these candidates use, not an empty search result.
    base = (await pack_context(estimate, limits(None), system=None, history=[], current=QUESTION_F,
                               web=web)).input_count.value
    plain = await pack_context(estimate, limits(), system=None, history=[], current=QUESTION_F, web=web)
    assert plain.input_count.value > base
    tight = limits(plain.input_count.value - base)  # fits both passages under the plain instruction, no more
    assert len((await pack_context(estimate, tight, system=None, history=[], current=QUESTION_F,
                                   web=web)).evidence) == 2
    pack = await pack_context(estimate, tight, system=None, history=[], current=QUESTION_F, web=web,
                              corroboration="instruct")
    assert len(pack.evidence) == 1 and pack.coverage.sites == ("encyclo.example",)
    assert pack.input_count.value - base <= tight.evidence_limit_tokens
    assert "All of these come from one site (encyclo.example)." in pack.messages[-1].content  # of what was sent


async def test_instruct_keeps_its_sentence_under_a_stated_boundary():
    web = _web_turn(ONE, OTHER)
    pack = await pack_context(estimate, limits(), system=None, history=[], current=QUESTION_F + " In 1931?",
                              web=web, coverage_trigger="boundary", corroboration="instruct")
    text = pack.messages[-1].content
    assert pack.coverage.trigger.form == "boundary" and "mentions '1931'. Say so." in text
    assert f"If you add anything from general knowledge, say so. {CORROBORATE}\n" in text


# --- a turn, on a hosted and a llama-server fixture binding ---------------------------------------

ALPHA = "https://docs.alpha.example/ferry"
BETA = "https://news.beta.example/ferry"
ALPHA_HTML = ("<html><head><title>Alpha harbour notes</title></head><body><p>The Zorvale ferry carried 4810 "
              "passengers in its first season and has 42 berths.</p></body></html>")
BETA_HTML = ("<html><head><title>Beta ferry digest</title></head><body><p>The Zorvale ferry carried 4810 "
             "passengers; its hull weighs 9300 tonnes.</p></body></html>")
SEARCH = fake_tavily([result(ALPHA, "Alpha harbour notes", "ferry notes"),
                      result(BETA, "Beta ferry digest", "ferry digest")])
PAGES = {ALPHA: ALPHA_HTML, BETA: BETA_HTML}
ASKED = "How many passengers did the Zorvale ferry carry?"


def alias_of(body: dict, url: str) -> str:
    sent = [m["content"] for m in body["messages"] if m["role"] == "user"][-1]
    return re.search(rf"\[(S\d+)\][^\n]*\nURL: {re.escape(url)}", sent).group(1)


def scripted(body: dict) -> str:
    a, b = alias_of(body, ALPHA), alias_of(body, BETA)
    return (f"The ferry carried 4810 passengers [{a}]. It has 42 berths [{a}]. "
            f"Its hull weighs 9300 tonnes [{b}]. It never carried 99 [{a}].")


def servers():
    return {"hosted": fake_chat_server(reply=scripted), "local": fake_llama_server(reply=scripted)}


def without_time(text: str) -> str:
    return re.sub(r"Current time: [^\n]*\n", "", text)


async def one_turn(tmp_path, binding: str, **web_settings):
    async with serving(tmp_path, search=SEARCH, pages=PAGES, web_settings=web_settings, **servers()) as h:
        conversation = await h.conversation(web_mode="on")
        response = await h.send(conversation, ASKED, binding)
        done = next(d for k, d in events(response) if k == "completed")
        stored = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"][0]
        record = h.store.last_turn(conversation)
        answer = stored["answer_text"]
        rechecked = (h.store.recheck_answer(record.id, answer), h.store.recheck_answer(record.id, answer, corroborate=True))
        return h.last_user(binding), web_event(response), done, stored, rechecked


def single_flags(check_view: dict, answer: str) -> list[tuple[str, str]]:
    return [(answer[f["start"]:f["end"]], f["detail"]) for f in check_view["flags"] if f["kind"] == "single_source"]


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_check_flags_what_one_site_alone_carries_and_changes_no_request(tmp_path, binding):
    off_sent, off_web, off_done, _, (plain, rule) = await one_turn(tmp_path / "off", binding)
    sent, web, done, stored, _ = await one_turn(tmp_path / "check", binding, corroboration="check")

    assert without_time(sent) == without_time(off_sent)  # the request is the same, byte for byte
    assert sorted(web["coverage"]["sites"]) == sorted(off_web["coverage"]["sites"]) == ["alpha.example", "beta.example"]
    assert "2 sites" in web["label"]

    answer = stored["answer_text"]
    assert [(text.split(" [")[0], detail) for text, detail in single_flags(done["check"], answer)] == [
        ("It has 42 berths", "42: in passages from alpha.example only"),
        ("Its hull weighs 9300 tonnes", "9300: in passages from beta.example only"),
    ]
    assert (done["check"]["checked"], done["check"]["unsupported"], done["check"]["single_source"]) == (4, 1, 2)
    assert done["check"]["label"].endswith("· 2 from one source only")
    assert stored["check"] == done["check"]  # the store reads back what the stream reported

    # Under `off` the rule did not run; a recheck of that stored turn can run it, and finds the same.
    assert off_done["check"]["single_source"] == 0 and single_flags(off_done["check"], answer) == []
    assert {k: v for k, v in off_done["check"].items() if k != "single_source"} == {
        k: v for k, v in done["check"].items() if k not in ("single_source", "flags", "label")} | {
        "flags": [f for f in done["check"]["flags"] if f["kind"] != "single_source"],
        "label": done["check"]["label"].removesuffix(" · 2 from one source only")}
    assert plain.single == 0 and rule.single == 2


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_instruct_sends_the_sentence_checks_the_answer_and_a_retry_sends_the_same(tmp_path, binding):
    form = {"corroboration": "instruct"}
    async with serving(tmp_path, search=SEARCH, pages=PAGES, web_settings=form, **servers()) as h:
        conversation = await h.conversation(web_mode="on")
        done = next(d for k, d in events(await h.send(conversation, ASKED, binding)) if k == "completed")
        first = h.last_user(binding)

    assert CORROBORATE in first and "All of these" not in first
    assert done["check"]["single_source"] == 2

    async with serving(tmp_path, search=SEARCH, pages=PAGES, web_settings=form, **servers()) as h:  # a restart
        retried = await h.client.post(f"/api/conversations/{conversation}/retry")
        assert events(retried)[-1][0] == "completed"
        assert h.last_user(binding) == first  # the same instruction, passages and aliases
        assert (h.searches.requests, h.fetches.requests) == ([], [])
        again = next(d for k, d in events(retried) if k == "completed")
        assert again["check"]["single_source"] == 2  # the stored passages keep their origins


async def test_a_turn_whose_passages_all_come_from_one_site_is_told_so(tmp_path):
    same = "https://blog.alpha.example/ferry"
    search = fake_tavily([result(ALPHA, "Alpha harbour notes", "ferry notes"), result(same, "Alpha blog", "ferry")])
    pages = {ALPHA: ALPHA_HTML, same: BETA_HTML.replace("Beta ferry digest", "Alpha blog")}
    reply = lambda body: "The ferry carried 4810 passengers [S1]."  # noqa: E731
    async with serving(tmp_path, search=search, pages=pages, web_settings={"corroboration": "instruct"},
                       local=fake_llama_server(reply=reply)) as h:
        conversation = await h.conversation(web_mode="on")
        response = await h.send(conversation, ASKED, "local")
        done = next(d for k, d in events(response) if k == "completed")
        sent = h.last_user("local")

    assert f"{CORROBORATE} All of these come from one site (alpha.example).\n" in sent
    assert web_event(response)["coverage"]["sites"] == ["alpha.example"]
    # Two URLs of one site carry 4810: that is one source, and the sentence says where it stands.
    assert [f["detail"] for f in done["check"]["flags"]] == ["4810: in passages from alpha.example only"]


# --- the second search (`search` form) ------------------------------------------------------------

ALPHA_BLOG = "https://blog.alpha.example/ferry"
ALPHA_BLOG_HTML = ("<html><head><title>Alpha blog</title></head><body><p>The Zorvale ferry has 42 berths, the "
                   "blog adds.</p></body></html>")
ONE_SITE = [result(ALPHA, "Alpha harbour notes", "ferry notes"), result(ALPHA_BLOG, "Alpha blog", "ferry blog")]
ELSEWHERE = [result(BETA, "Beta ferry digest", "The Zorvale ferry carried 4810 passengers, the digest says.")]
SITE_PAGES = {ALPHA: ALPHA_HTML, ALPHA_BLOG: ALPHA_BLOG_HTML, BETA: BETA_HTML}


def two_searches(first=ONE_SITE, second=ELSEWHERE, *, second_status: int = 200):
    """The first results for a plain query; `second` when the request excludes domains."""

    async def handler(request):
        import json

        import httpx

        body = json.loads(request.content)
        if "exclude_domains" not in body:
            return httpx.Response(200, json={"query": body["query"], "results": first})
        if second_status != 200:
            return httpx.Response(second_status, json={"detail": {"error": "fixture failure"}})
        return httpx.Response(200, json={"query": body["query"], "results": second})

    return handler


def answer_4810(body: dict) -> str:
    return f"The ferry carried 4810 passengers [{alias_of(body, ALPHA)}]."


@pytest.mark.parametrize("binding", ["hosted", "local"])
async def test_one_site_sends_the_same_query_once_more_without_it_and_the_new_page_joins(tmp_path, binding):
    handlers = {"hosted": fake_chat_server(reply=answer_4810), "local": fake_llama_server(reply=answer_4810)}
    form = {"corroboration": "search"}
    async with serving(tmp_path, search=two_searches(), pages=SITE_PAGES, web_settings=form, **handlers) as h:
        conversation = await h.conversation(web_mode="on")
        response = await h.send(conversation, ASKED, binding)
        done = next(d for k, d in events(response) if k == "completed")
        info, sent = web_event(response), h.last_user(binding)
        first, second = h.searches.body(0), h.searches.body(1)
        fetched = list(h.fetches.urls)

    assert len(h.searches.requests) == 2 and first["query"] == second["query"] == ASKED
    assert "exclude_domains" not in first
    assert second["exclude_domains"] == ["alpha.example", "docs.alpha.example", "blog.alpha.example"]
    assert {k: v for k, v in second.items() if k != "exclude_domains"} == first  # nothing else differs
    assert fetched == [ALPHA, ALPHA_BLOG, BETA]  # three pages, within max_pages
    assert sorted(info["coverage"]["sites"]) == ["alpha.example", "beta.example"]
    assert info["coverage"]["second_search"] == {
        "excluded": ["alpha.example", "docs.alpha.example", "blog.alpha.example"], "status": "ok", "error": None,
        "results": 1, "cached": False}
    assert "2 results · searched again without alpha.example: 1 more result" in info["label"]
    assert CORROBORATE in sent and "All of these" not in sent  # the block is of what was found in the end
    assert done["check"]["single_source"] == 0  # 4810 is now in passages of two sites

    async with serving(tmp_path, search=two_searches(), pages=SITE_PAGES, web_settings=form, **handlers) as h:
        retried = await h.client.post(f"/api/conversations/{conversation}/retry")  # after a restart
        assert events(retried)[-1][0] == "completed"
        assert h.last_user(binding) == sent and (h.searches.requests, h.fetches.requests) == ([], [])


@pytest.mark.parametrize("form", ["off", "check", "instruct"])
async def test_the_other_forms_send_one_search_and_no_exclusion(tmp_path, form):
    async with serving(tmp_path, search=two_searches(), pages=SITE_PAGES, web_settings={"corroboration": form},
                       local=fake_llama_server(reply=answer_4810)) as h:
        conversation = await h.conversation(web_mode="on")
        info = web_event(await h.send(conversation, ASKED, "local"))
    assert len(h.searches.requests) == 1 and "exclude_domains" not in h.searches.body(0)
    assert info["coverage"]["sites"] == ["alpha.example"] and "second_search" not in info["coverage"]


async def test_two_sites_at_first_send_no_second_search(tmp_path):
    async with serving(tmp_path, search=SEARCH, pages=PAGES, web_settings={"corroboration": "search"},
                       **servers()) as h:
        conversation = await h.conversation(web_mode="on")
        info = web_event(await h.send(conversation, ASKED, "local"))
    assert len(h.searches.requests) == 1 and "second_search" not in info["coverage"]
    assert "searched again" not in info["label"]


async def test_a_failed_second_search_leaves_the_first_results_and_says_so(tmp_path):
    async with serving(tmp_path, search=two_searches(second_status=500), pages=SITE_PAGES,
                       web_settings={"corroboration": "search"}, local=fake_llama_server(reply=answer_4810)) as h:
        conversation = await h.conversation(web_mode="on")
        response = await h.send(conversation, ASKED, "local")
        assert events(response)[-1][0] == "completed"
        info, sent = web_event(response), h.last_user("local")
    assert len(h.searches.requests) == 2 and h.fetches.urls == [ALPHA, ALPHA_BLOG]
    assert info["search_status"] == "ok" and info["from_sources"] is True
    assert info["coverage"]["second_search"]["status"] == "failed"
    assert "HTTP 500" in info["coverage"]["second_search"]["error"]
    assert "searched again without alpha.example: failed" in info["label"]
    assert "All of these come from one site (alpha.example)." in sent


async def test_the_second_search_does_not_raise_the_turns_page_bound(tmp_path):
    form = {"corroboration": "search", "max_pages": 2}
    async with serving(tmp_path, search=two_searches(), pages=SITE_PAGES, web_settings=form,
                       local=fake_llama_server(reply=answer_4810)) as h:
        conversation = await h.conversation(web_mode="on")
        response = await h.send(conversation, ASKED, "local")
        info = web_event(response)
        done = next(d for k, d in events(response) if k == "completed")
    assert h.fetches.urls == [ALPHA, ALPHA_BLOG]  # both pages of the bound were used by the first search
    beta = next(s for s in info["sources"] if s["url"] == BETA)
    assert beta["snippet"] is True and "the page itself was not read" in beta["dates"]
    assert sorted(info["coverage"]["sites"]) == ["alpha.example", "beta.example"]
    assert done["check"]["single_source"] == 0  # the snippet of another site carries 4810 too


async def test_a_repeated_turn_reuses_both_searches_from_the_cache(tmp_path):
    async with serving(tmp_path, search=two_searches(), pages=SITE_PAGES, web_settings={"corroboration": "search"},
                       local=fake_llama_server(reply=answer_4810)) as h:
        await h.send(await h.conversation(web_mode="on"), ASKED, "local")
        info = web_event(await h.send(await h.conversation(web_mode="on"), ASKED, "local"))
    assert len(h.searches.requests) == 2  # the second conversation sent none
    assert info["coverage"]["second_search"]["cached"] is True


# --- the setting and the row -----------------------------------------------------------------------


def test_the_setting_defaults_to_off_and_takes_only_its_four_forms():
    assert settings().corroboration == "off"
    assert [settings(corroboration=f).corroboration for f in ("check", "instruct", "search")] == [
        "check", "instruct", "search"]
    with pytest.raises(ValidationError):
        settings(corroboration="block")


def test_a_row_does_not_reuse_a_run_made_under_another_corroboration_form(tmp_path):
    import json

    runs = tmp_path / "runs"
    runs.mkdir()
    model = {"file": "Garden-7B-Q4_K_M.gguf", "path": "/m/Garden-7B-Q4_K_M.gguf", "size_bytes": 1, "modified": "x",
             "build": "b1", "template_sha256": "t", "capacity": 4096, "slots": 1}

    def write(name: str, web: dict) -> None:
        header = {"record": "run", "arm": ARM_WEB_AUTO, "binding": "local", "model": model, "questions": 1,
                  "question_set_sha256": "sha", "source_guards": True, "d8_rules": RULES, "web": web}
        (runs / name).write_text(json.dumps(header) + "\n" + json.dumps({"record": "item"}) + "\n", encoding="utf-8")

    from chat_harness.evaluation.row import model_key

    write("before-t22.jsonl", {"coverage_trigger": "off"})  # a header from before the setting existed
    step = Step("Web Auto, trigger off (baseline)", ARM_WEB_AUTO, "off")

    def options(form: str) -> RowOptions:
        return RowOptions(set_path=tmp_path / "q.toml", set_sha256="sha", out_dir=runs,
                          measurements_dir=tmp_path / "m", repo_root=tmp_path, judge_binding=None, corroboration=form)

    assert reusable(runs, step, model_key(model), "local", options("off")).name == "before-t22.jsonl"
    assert reusable(runs, step, model_key(model), "local", options("check")) is None
    write("checked.jsonl", {"coverage_trigger": "off", "corroboration": "check"})
    assert reusable(runs, step, model_key(model), "local", options("check")).name == "checked.jsonl"


def test_one_origin_domains_never_includes_local_or_attached_filenames():
    local_only = [passage("library:private/notes.pdf", "Local text.")]
    attached_only = [passage("attached:secret_budget.pdf", "Attached text.")]
    mixed = [passage("library:private/notes.pdf", "Local text."),
             passage("https://encyclo.example/a", "Web text.")]
    web_only = [passage("https://sub.encyclo.example/a", "Web text.")]
    assert one_origin_domains(local_only) == ()
    assert one_origin_domains(attached_only) == ()
    assert one_origin_domains(mixed) == ()
    assert one_origin_domains(web_only) == ("encyclo.example", "sub.encyclo.example")
