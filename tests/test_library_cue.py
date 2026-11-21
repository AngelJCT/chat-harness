"""T33 (DECISIONS D35): the library is read for a how-to request, under `[web] library_cue = "procedural"`.

Every file and name here is synthetic. As in test_library.py, the turns run through the API on a fixture
llama-server; the index is written under pytest's tmp_path.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import pytest

from chat_harness.search.library import Library
from chat_harness.search.routing import WebMode, how_to, route
from support import fake_chat_server, fake_llama_server
from test_library import rows, with_library
from test_web_api import events, serving, web_event

pytestmark = pytest.mark.anyio

TAP = "How do I fix a leaking tap?"
PUMP = "Help me troubleshoot a failing water pump."
MANUAL = """# Workshop manual

## Taps

To fix a leaking tap, close the stop valve and change the washer.

## Pumps

To troubleshoot a failing water pump, check the inlet filter before the impeller.

## Calibration

Calibrate the gauge against the reference weight.
"""
PAINT = "# Painting\n\nFix the masking tape along the skirting before the first coat.\n"
BOMBA = "# Manual del taller\n\nPara reparar la bomba de agua, revise primero el filtro de entrada.\n"
NO_CUE = "library: not searched: no factual cue (D10 rules)"


def indexed(tmp_path: Path, **files: str) -> Library:
    root = tmp_path / "manuals"
    root.mkdir()
    for name, text in ({"workshop.md": MANUAL, "paint.md": PAINT} | files).items():
        (root / name).write_text(text, encoding="utf-8")
    library = Library([root], tmp_path / "index" / "library-index.db", passage_words=60, max_file_bytes=1_000_000)
    library.index()
    return library


def procedural(h) -> None:
    h.controller.change_settings(web={"library_cue": "procedural"})


# --- the rule -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("message, cue", [
    (TAP, "how do i"),
    (PUMP, "troubleshoot"),
    ("What are the steps to bleed a radiator?", "steps to"),
    ("¿Cómo puedo reparar la bomba de agua?", "como puedo"),  # the accent is folded, as the index folds it
    ("Necesito instalar un grifo nuevo", "instalar"),
])
def test_a_how_to_request_has_a_cue_that_auto_does_not_search(message, cue):
    assert how_to(message) == cue
    assert route(message, WebMode.AUTO, max_query_chars=400).search is False  # the web rules are as they were


@pytest.mark.parametrize("message", [
    "Rewrite these steps to fix the tone: close the valve, then change the washer slowly.",  # rule 1
    "Write me a poem about how to fix a tap",  # rule 1
    "What did I say about how to fix the tap?",  # rule 1
    "How do I fix it?",  # rule 2: its only subject is a pronoun
    "My tap is leaking",  # no cue word
    "I was fixing the tap",  # whole words only
    "thanks, that helps",
])
def test_what_the_rules_exclude_and_what_has_no_cue_is_not_a_how_to_request(message):
    assert how_to(message) is None


# --- a turn ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("message", [TAP, PUMP])
async def test_off_a_how_to_request_reads_nothing_and_the_request_is_what_it_was(tmp_path, message):
    library = indexed(tmp_path)
    async with serving(tmp_path, local=fake_llama_server()) as h:
        with_library(h, library)
        assert h.controller.web.settings.library_cue == "factual"  # the default
        info = web_event(await h.send(await h.conversation(web_mode="off"), message, "local"))
        assert h.last_user("local") == message

    assert info["label"].endswith(NO_CUE)
    assert rows(tmp_path, "SELECT status FROM turn_library") == [("no_cue",)]


@pytest.mark.parametrize("message, cue, passage", [
    (TAP, "how do i", "To fix a leaking tap, close the stop valve and change the washer."),
    (PUMP, "troubleshoot", "To troubleshoot a failing water pump, check the inlet filter before the impeller."),
])
@pytest.mark.parametrize("web_mode", ["auto", "off"])
async def test_on_a_how_to_request_reads_the_library_and_sends_no_query(tmp_path, message, cue, passage, web_mode):
    library = indexed(tmp_path)
    async with serving(tmp_path, local=fake_llama_server()) as h:
        with_library(h, library)
        procedural(h)
        conversation = await h.conversation(web_mode=web_mode)
        info = web_event(await h.send(conversation, message, "local"))
        sent = h.last_user("local")
        stored = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"][0]
        assert (h.searches.requests, h.fetches.requests) == ([], [])  # nothing left the machine for it

    assert sent.startswith(message + "\n\n[Sources for the message above.")
    assert "\n[S1] Workshop manual\nFile: manuals/workshop.md\n" in sent and passage in sent
    assert "masking tape" not in sent  # the file that shares one word with the message
    why = f"the library is read for a how-to request ({cue!r})"
    assert why in info["label"] and "found in 1 file" in info["label"]
    assert info["library"]["status"] == "searched" and info["from_sources"] is True
    # The record: the library's one code for a lookup that ran, and the reason with the turn's routing.
    assert rows(tmp_path, "SELECT status, files, from_sources FROM turn_library") == [("searched", 1, 1)]
    (searched, reason), = rows(tmp_path, "SELECT searched, reason FROM turn_web")
    assert searched == 0 and reason.endswith(why)
    assert stored["web"]["library"]["status"] == "searched" and why in stored["web"]["reason"]


async def test_offline_a_how_to_request_still_reads_the_library(tmp_path):
    library = indexed(tmp_path)
    async with serving(tmp_path, local=fake_llama_server()) as h:
        with_library(h, library)
        h.controller.change_settings(web={"library_cue": "procedural", "enabled": False})
        info = web_event(await h.send(await h.conversation(web_mode="auto"), TAP, "local"))
        assert "close the stop valve" in h.last_user("local")
        assert (h.searches.requests, h.fetches.requests) == ([], [])

    assert info["library"]["status"] == "searched"


async def test_every_other_reason_not_to_read_the_library_stands(tmp_path):
    library = indexed(tmp_path)
    async with serving(tmp_path, local=fake_llama_server(), hosted=fake_chat_server()) as h:
        with_library(h, library)
        procedural(h)
        hosted = web_event(await h.send(await h.conversation(web_mode="off"), TAP, "hosted"))
        assert h.transports["hosted"].bodies[-1]["messages"][-1]["content"] == TAP
        excluded = web_event(await h.send(await h.conversation(web_mode="off"), "How do I fix it?", "local"))
        assert h.last_user("local") == "How do I fix it?"
        with_file = await h.conversation(web_mode="off")
        put = await h.client.put(f"/api/conversations/{with_file}/attachment", content=PAINT.encode(),
                                 headers={"X-Attachment-Name": quote("paint.md")})
        assert put.status_code == 200, put.text
        attached = web_event(await h.send(with_file, TAP, "local"))
        assert "close the stop valve" not in h.last_user("local")  # the file is the source, not the library
        library.index_path.unlink()
        no_index = web_event(await h.send(await h.conversation(web_mode="off"), TAP, "local"))
        assert h.last_user("local") == TAP

    assert hosted["library"]["status"] == "hosted"
    assert excluded["library"]["status"] == "no_cue" and "how-to request" not in excluded["label"]
    assert attached["library"]["status"] == "attached"
    assert no_index["library"]["status"] == "no_index"


async def test_a_how_to_lookup_that_finds_nothing_says_so_and_is_marked_not_from_sources(tmp_path):
    library = indexed(tmp_path)
    question = "How do I descale an espresso boiler?"
    async with serving(tmp_path, local=fake_llama_server()) as h:
        with_library(h, library)
        procedural(h)
        info = web_event(await h.send(await h.conversation(web_mode="off"), question, "local"))
        sent = h.last_user("local")

    assert "\n\n[Library lookup for the message above]\n" in sent and sent.endswith("[End of library lookup]")
    assert "Recorded retrieval outcome: no library file contained the message's words." in sent
    assert "No source text from this lookup was provided to you" in sent
    assert info["from_sources"] is False and "answer not from sources" in info["label"]
    assert rows(tmp_path, "SELECT status, hits, from_sources FROM turn_library") == [("searched", 0, 0)]


async def test_a_spanish_how_to_request_reads_a_spanish_manual(tmp_path):
    library = indexed(tmp_path, **{"taller.md": BOMBA})
    async with serving(tmp_path, local=fake_llama_server()) as h:
        with_library(h, library)
        procedural(h)
        info = web_event(await h.send(await h.conversation(web_mode="off"),
                                      "¿Cómo puedo reparar la bomba de agua?", "local"))
        sent = h.last_user("local")

    assert "Para reparar la bomba de agua, revise primero el filtro de entrada." in sent
    assert "how-to request ('como puedo')" in info["label"]


async def test_a_retry_of_a_how_to_turn_resends_its_passages_and_reads_no_index(tmp_path):
    library = indexed(tmp_path)
    async with serving(tmp_path, local=fake_llama_server()) as h:
        with_library(h, library)
        procedural(h)
        conversation = await h.conversation(web_mode="off")
        await h.send(conversation, TAP, "local")
        sent = h.last_user("local")

    library.index_path.unlink()
    async with serving(tmp_path, local=fake_llama_server()) as h:  # a restart, with the setting back at its default
        with_library(h, library)
        retried = await h.client.post(f"/api/conversations/{conversation}/retry")
        assert events(retried)[-1][0] == "completed"
        assert h.last_user("local") == sent and "close the stop valve" in sent


# --- the floor ------------------------------------------------------------------------------------------


def urls(hits) -> list[str]:
    return sorted(s.url for s in hits.sources)


def test_a_how_to_lookup_needs_two_of_the_messages_words_in_a_passage(tmp_path):
    library = indexed(tmp_path)
    both = ["library:manuals/paint.md", "library:manuals/workshop.md"]

    assert urls(library.lookup(TAP, 20)) == both  # as before T33: any one word ("fix")
    assert urls(library.lookup(TAP, 20, min_words=2)) == ["library:manuals/workshop.md"]
    kept = [p.text for s in library.lookup(TAP, 20, min_words=2).sources for p in s.passages]
    # A passage's text carries its heading path, so a heading's words count as the passage's.
    assert kept == ["Workshop manual > Taps\nTo fix a leaking tap, close the stop valve and change the washer."]
    # A message with one content word keeps a one-word match: there is no second word to ask for.
    assert urls(library.lookup("Calibrate?", 20, min_words=2)) == ["library:manuals/workshop.md"]


async def test_a_factual_lookup_keeps_the_one_word_rule(tmp_path):
    library = indexed(tmp_path)
    async with serving(tmp_path, local=fake_llama_server()) as h:
        with_library(h, library)
        procedural(h)
        info = web_event(await h.send(await h.conversation(web_mode="off"), "Search for how to fix a leaking tap.",
                                      "local"))

    assert "how-to request" not in info["label"]  # an explicit request was already a lookup; it is not T33's
    assert info["library"]["files"] == 2


# --- the switch -----------------------------------------------------------------------------------------


async def test_the_page_can_switch_it_for_the_running_process(tmp_path):
    async with serving(tmp_path, local=fake_llama_server()) as h:
        before = (await h.client.get("/api/settings")).json()
        changed = await h.client.patch("/api/settings", json={"web": {"library_cue": "procedural"}})
        refused = await h.client.patch("/api/settings", json={"web": {"library_cue": "always"}})

    assert before["web"]["library_cue"] == "factual" and "web.library_cue" not in before["changed"]
    assert changed.status_code == 200 and changed.json()["web"]["library_cue"] == "procedural"
    assert "web.library_cue" in changed.json()["changed"]
    assert (refused.status_code, refused.json()["error"]["code"]) == (400, "setting_refused")
