"""T54/T55: admitted source status, counting, persistence and opt-in local answers."""

import datetime as dt
import json
from dataclasses import replace

import httpx
import pytest
from support import adapter_for, fake_llama_server, make_binding, transport
from test_web_api import ALLOWANCES, LOCAL, candidates, policy, words

from chat_harness.config import load_config
from chat_harness.context import pack_context
from chat_harness.controller import Controller
from chat_harness.evaluation.diagnostic_sources import AS_OF, settings
from chat_harness.evaluation.run import _generate
from chat_harness.providers import make_adapter
from chat_harness.search.fetch import Fetcher
from chat_harness.search.pipeline import STALE_GUIDANCE, WebSearch
from chat_harness.search.routing import WebMode, route
from chat_harness.storage.store import ConversationStore

pytestmark = pytest.mark.anyio
FAILED = "Failed recheck (old copy only):"
READ = "Other read pages (not marked as failed):"
READ_NOTE = "Retrieval only: this page was read; its claims were not independently fact-checked."
FAILED_NOTE = "Refresh failed: no current page was obtained; the following text is only the old saved copy."


def mixed_web(reverse=False):
    web = candidates("The zorblat wait is 5 hours.", "The zorblat wait is 9 hours.")
    old, other = web.candidates
    old = replace(old, stale=True)
    return replace(web, candidates=(other, old) if reverse else (old, other))


async def pack(web, *, evidence=2000, **kwargs):
    return await pack_context(words, policy(evidence=evidence, working=9000), system=None,
                              history=(), current="What is the current zorblat wait?", web=web, **kwargs)


@pytest.mark.parametrize("reverse", [False, True])
async def test_mixed_aliases_follow_admitted_order_and_instruction_is_counted(reverse):
    web = mixed_web(reverse)
    result = await pack(web)
    assert result.evidence == web.candidates
    text = result.messages[-1].content
    assert f"{FAILED} [S{2 if reverse else 1}]." in text
    assert f"{READ} [S{1 if reverse else 2}]." in text
    assert "Lead with the relevant report" in text
    assert text.index("[End of web sources]") < text.index("Lead with the relevant report")
    assert f"Lead with the relevant report from [S{1 if reverse else 2}]" in text
    assert f"limitation of [S{2 if reverse else 1}] alone" in text
    assert "Time of the failed recheck: not provided." in text
    assert "current-time line dates the question, not the failed recheck" in text
    assert "copy's fetch date is not the time of the failed refresh" in text
    assert STALE_GUIDANCE not in text
    assert "Fetch time is not publication or update time" in text
    assert "Use neutral attribution" in text
    assert "exactly two short bullet points" in text
    assert "No independent fact check was performed" in text
    assert "do not add a confidence verdict" in text
    other = 1 if reverse else 2
    assert text.count(READ_NOTE) == 1
    assert text.count(FAILED_NOTE) == 1
    assert text.index(f"\n[S{other}] ") < text.index(READ_NOTE) < text.index(web.candidates[other - 1].text)
    failed = 2 if reverse else 1
    assert text.index(f"\n[S{failed}] ") < text.index(FAILED_NOTE) < text.index(web.candidates[failed - 1].text)
    assert result.input_count == await words(result.messages)


async def test_read_notes_follow_only_admitted_read_pages_among_mixed_source_kinds():
    web = mixed_web()
    old, other = web.candidates
    web = replace(web, candidates=(old, other,
                                  replace(other, url="https://snippet.example/wait", snippet=True),
                                  replace(other, url="library:manual/wait.md"),
                                  replace(other, url="https://another.example/wait", text="The wait is 11 hours.")))
    result = await pack(web)
    assert result.evidence == web.candidates
    text = result.messages[-1].content
    assert f"{READ} [S2], [S5]." in text and text.count(READ_NOTE) == 2
    assert text.count(FAILED_NOTE) == 1
    for number in range(1, 6):
        section = text.split(f"\n[S{number}] ", 1)[1].split("\n[S", 1)[0]
        assert (READ_NOTE in section) == (number in (2, 5))
        assert (FAILED_NOTE in section) == (number == 1)
    assert all(READ_NOTE not in p.text and FAILED_NOTE not in p.text for p in result.evidence)
    assert result.input_count == await words(result.messages)


@pytest.mark.parametrize("excluded", ["old", "other", "both"])
async def test_unfitted_status_does_not_leak_into_the_sent_instruction(excluded):
    web = mixed_web()
    old, other = web.candidates
    large = "oversized synthetic passage " * 2000
    web = replace(web, candidates=(replace(old, text=large) if excluded in ("old", "both") else old,
                                   replace(other, text=large) if excluded in ("other", "both") else other))
    result = await pack(web, evidence=400, evidence_fit="pass_over")
    assert len(result.evidence) == (0 if excluded == "both" else 1)
    text = result.messages[-1].content
    assert FAILED not in text and READ not in text
    assert READ_NOTE not in text
    assert FAILED_NOTE not in text
    assert (STALE_GUIDANCE in text) == (excluded == "other")
    assert result.input_count == await words(result.messages)


@pytest.mark.parametrize("replacement", ["snippet", "library:manual/status.md", "attached:status.md"])
async def test_snippets_and_files_are_not_described_as_other_read_web_pages(replacement):
    web = mixed_web()
    old, other = web.candidates
    other = replace(other, snippet=True) if replacement == "snippet" else replace(other, url=replacement)
    result = await pack(replace(web, candidates=(old, other)))
    assert len(result.evidence) == 2 and STALE_GUIDANCE in result.messages[-1].content
    assert READ not in result.messages[-1].content
    assert READ_NOTE not in result.messages[-1].content
    assert FAILED_NOTE not in result.messages[-1].content


async def test_coverage_withholding_removes_the_status_summary_and_recounts():
    web = mixed_web()
    result = await pack_context(words, policy(evidence=2000, working=9000), system=None, history=(),
                                current="What is the current Zorvale wait?", web=web,
                                coverage_trigger="no_passages")
    assert result.trigger is not None and result.evidence == ()
    assert FAILED not in result.messages[-1].content and READ not in result.messages[-1].content
    assert result.input_count == await words(result.messages)


async def test_boundary_dropping_the_other_page_removes_the_mixed_instruction():
    web = mixed_web()
    # Make evidence larger than T41's required no-evidence block, using synthetic words.
    web = replace(web, candidates=tuple(replace(p, text=p.text + " context" * 100) for p in web.candidates))
    question = "What is the current Zorvale wait?"
    required = await pack_context(words, policy(evidence=None, working=9000), system=None, history=(),
                                  current=question, web=web)
    plain = await pack_context(words, policy(evidence=2000, working=9000), system=None, history=(),
                               current=question, web=web)
    allowance = plain.input_count.value - required.input_count.value
    assert allowance > 0 and len(plain.evidence) == 2
    result = await pack_context(words, policy(evidence=allowance, working=9000), system=None, history=(),
                                current=question, web=web, coverage_trigger="boundary")
    assert result.evidence == web.candidates[:1] and result.trigger is not None
    assert FAILED not in result.messages[-1].content and READ not in result.messages[-1].content
    assert STALE_GUIDANCE in result.messages[-1].content
    assert result.input_count == await words(result.messages)
    assert result.input_count.value - required.input_count.value <= allowance


class MixedSources:
    """Controlled Tavily and page transports, using the real cache/extraction path."""

    def __init__(self, language, reverse=False, unchanged=False):
        self.language, self.reverse, self.elapsed = language, reverse, 0
        self.unchanged = unchanged
        self.searches, self.fetches = [], []
        self.old_url, self.other_url = "https://operator.example/wait", "https://notice.example/wait"
        self.question = ("What is the current zorblat service wait, and do the sources agree?" if language == "en"
                         else "¿Cuál es la espera actual del servicio zorblat y coinciden las fuentes?")

    def pipeline(self, **overrides):
        cfg = settings(**overrides)
        fetch = httpx.MockTransport(self.fetch)
        web = WebSearch(cfg, search_transport=httpx.MockTransport(self.search), fetch_transport=fetch,
                        environ={cfg.api_key_env: "synthetic"}, clock=lambda: self.elapsed)
        web.fetcher = Fetcher(cfg, transport=fetch, clock=lambda: self.elapsed,
                              now=lambda: AS_OF + dt.timedelta(seconds=self.elapsed))
        return web

    async def search(self, request):
        self.searches.append(request.url.path)
        urls = [self.other_url, self.old_url] if self.reverse else [self.old_url, self.other_url]
        return httpx.Response(200, json={"results": [
            {"url": url, "title": "zorblat", "content": "zorblat information"} for url in urls]})

    async def fetch(self, request):
        url = str(request.url)
        self.fetches.append(url)
        if url not in (self.old_url, self.other_url):
            return httpx.Response(404)
        if self.elapsed and url == self.old_url:
            return httpx.Response(503)
        if self.elapsed and self.unchanged:
            assert request.headers["if-none-match"] == '"v9"'
            return httpx.Response(304)
        # Distinct copies survive passage deduplication even when one is unchanged.
        value = 9 if self.elapsed or (self.unchanged and url == self.other_url) else 5
        text = (f"The zorblat service wait is {value} hours." if self.language == "en"
                else f"La espera del servicio zorblat es de {value} horas.")
        return httpx.Response(200, headers={"content-type": "text/html", "etag": f'"v{value}"'},
                              text=f"<html><body><p>{text}</p></body></html>")


@pytest.mark.parametrize("language", ["en", "es"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("unchanged", [False, True])
async def test_mixed_status_is_counted_sent_and_preserved_on_reopened_retry(
    tmp_path, request, language, reverse, unchanged,
):
    name = request.config.getoption("--binding")
    if name:
        binding = load_config(request.config.getoption("--harness-config")).binding(name)
        make = make_adapter
    else:
        binding = make_binding("local", execution=ALLOWANCES, **LOCAL)
        wire = transport(fake_llama_server(reply=lambda _: "The other page reports 9 hours; the old copy is stale."))
        make = lambda b: adapter_for(b, wire)
    sources = MixedSources(language, reverse, unchanged)
    pipeline = sources.pipeline(fresh_pages="recheck")
    routed = route(sources.question, WebMode.ON, max_query_chars=400)
    await pipeline.run(routed, sources.question, as_of=AS_OF)
    sources.elapsed = 600
    original = None
    for retry in (False, True):
        if retry:
            sources = MixedSources(language, not reverse, not unchanged)
            pipeline = sources.pipeline()  # default cached, empty cache; must not look up again
        with ConversationStore.open(tmp_path / "synthetic.db", synthetic=True) as store:
            controller = Controller(store, {binding.name: binding}, default_binding=binding.name,
                                    make=make, web=pipeline, source_guards=True)
            controller._now = lambda: AS_OF + dt.timedelta(seconds=600)
            try:
                if not retry:
                    cid = store.create_conversation(memory_enabled=False, web_mode="on").id
                turn = (await controller.retry_turn(cid) if retry else
                        await controller.new_turn(cid, sources.question, binding.name))
                try:
                    pack = turn.context
                    stored = store.turn_sources(turn.turn_id)
                    assert len(stored) == 2 and sum(s.passage.stale for s in stored) == 1
                    failed = next(s.alias for s in stored if s.passage.stale)
                    other = next(s.alias for s in stored if not s.passage.stale)
                    assert failed == ("S2" if reverse else "S1")
                    assert f"{FAILED} [{failed}]." in pack.messages[-1].content
                    assert f"{READ} [{other}]." in pack.messages[-1].content
                    assert "Time of the failed recheck: not provided." in pack.messages[-1].content
                    assert "Do not attach that clock time to the failed recheck" in pack.messages[-1].content
                    assert "No independent fact check was performed" in pack.messages[-1].content
                    assert "exactly two short bullet points" in pack.messages[-1].content
                    assert pack.messages[-1].content.count(READ_NOTE) == 1
                    assert pack.messages[-1].content.count(FAILED_NOTE) == 1
                    assert all(READ_NOTE not in s.passage.text and FAILED_NOTE not in s.passage.text for s in stored)
                    assert next(s.passage.fetched_at for s in stored if s.passage.stale) == (
                        AS_OF.isoformat(timespec="seconds"))
                    assert next(s.passage.fetched_at for s in stored if not s.passage.stale) == (
                        AS_OF + dt.timedelta(seconds=0 if unchanged else 600)).isoformat(timespec="seconds")
                    other_text = next(s.passage.text for s in stored if not s.passage.stale)
                    assert "9" in other_text
                    if not retry:
                        assert any(f.status == ("revalidated" if unchanged else "fetched")
                                   for f in pack.web.fetches)
                    assert pack.input_count == await controller.adapter(binding.name).count_input(pack.messages)
                    if retry:
                        assert pack.messages == original
                        assert not sources.searches and not sources.fetches
                    else:
                        original = pack.messages
                    result, _ = await _generate(turn.dispatch())
                    assert result.status == "completed" and result.has_answer
                    assert store.get_turn(turn.turn_id).attempts == (2 if retry else 1)
                    if name:
                        total = result.diagnostics.server_prompt_tokens + result.diagnostics.server_cached_tokens
                        assert pack.input_count.value == total
                        print(json.dumps({"language": language, "reverse": reverse, "retry": retry,
                                          "unchanged": unchanged,
                                          "turn_id": turn.turn_id, "attempt_id": result.attempt_id,
                                          "input": pack.input_count.value, "server_input": total,
                                          "answer": result.text}, ensure_ascii=False))
                    else:
                        assert wire.bodies[-1]["messages"] == [
                            {"role": m.role.value, "content": m.content} for m in pack.messages]
                finally:
                    controller.release(turn)
            finally:
                await controller.shutdown()
    if not name:
        assert wire.count == 2
