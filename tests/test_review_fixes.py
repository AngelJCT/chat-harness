"""Regression tests for the defects found in the review of 2026-11-13 (docs/codebase-analysis-2026-11-13.md).
Fixture transports and synthetic content throughout."""

from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
import zoneinfo
from contextlib import closing

import pytest

from chat_harness import cli, computed, grounding
from chat_harness.config import WebSettings
from chat_harness.controller import ATTACHMENT_TTL_S
from chat_harness.domain import ConfigError
from chat_harness.evaluation.__main__ import main as evaluation_main
from chat_harness.evaluation.row import RowOptions, Step, _same, model_key, reusable
from chat_harness.evaluation.run import ARM_BARE, ARM_WEB_AUTO
from chat_harness.grounding import RULES
from chat_harness.search.library import Library
from chat_harness.storage.store import ConversationStore
from support import adapter_for, fake_chat_server, fake_llama_server, make_binding, transport
from test_attachment import NOTES, upload
from test_corroboration import ALPHA, ASKED, BETA, PAGES, SEARCH, alias_of
from test_web_api import ALLOWANCES, LOCAL, events, serving
from web_support import settings as web_settings, web

anyio = pytest.mark.anyio


# --- 2.1: Mark good with an information flag (schema v22) -------------------------------------------------


def one_site_number(body: dict) -> str:
    """9300 is only on the beta page: an information flag (single_source), no mismatch."""
    a, b = alias_of(body, ALPHA), alias_of(body, BETA)
    return f"The ferry carried 4810 passengers [{a}]. Its hull weighs 9300 tonnes [{b}]."


def a_mismatch(body: dict) -> str:
    return f"The ferry carried 9999 passengers [{alias_of(body, ALPHA)}]."


@anyio
async def test_mark_good_is_saved_when_the_only_flags_are_information(tmp_path):
    async with serving(tmp_path, search=SEARCH, pages=PAGES, synthetic=True, web_settings={"corroboration": "check"},
                       hosted=fake_chat_server(reply=one_site_number)) as h:
        conversation = await h.conversation()
        events(await h.send(conversation, ASKED, "hosted"))
        turn = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"][0]
        assert [f["kind"] for f in turn["check"]["flags"]] == ["single_source"]
        assert turn["feedback"]["mark_good_refused"] is None
        saved = await h.client.post("/api/feedback", json={"message_id": turn["answer_message_id"], "type": "approval"})
        assert saved.status_code == 201, saved.text  # the store agrees with what the page offered
        assert saved.json()["memory"]["kind"] == "exemplar"


@anyio
async def test_mark_good_is_still_refused_for_a_mismatch_by_the_page_and_by_the_store(tmp_path):
    async with serving(tmp_path, search=SEARCH, pages=PAGES, synthetic=True,
                       hosted=fake_chat_server(reply=a_mismatch)) as h:
        conversation = await h.conversation()
        events(await h.send(conversation, ASKED, "hosted"))
        turn = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"][0]
        assert [f["kind"] for f in turn["check"]["flags"]] == ["unsupported"]
        refused = await h.client.post("/api/feedback", json={"message_id": turn["answer_message_id"], "type": "approval"})
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "feedback_refused"
    with closing(sqlite3.connect(tmp_path / "chat.db")) as conn:  # and the store's own rule, under the page's
        rule = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'memory_approval_unflagged'").fetchone()[0]
        assert "answer_checks" in rule and "answer_flags" not in rule
        message = conn.execute("SELECT answer_message_id FROM turns").fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError, match="mismatch flags"):
            conn.execute(
                """INSERT INTO memory_items (id, kind, original_text, status, revision, created_at, updated_at,
                                             outcome, source_message_id, applicability)
                   SELECT 'mem_x', 'exemplar', 'x', 'active', 1, 'now', 'now', 'approved', ?, 'x'""", (message,))


# --- 2.2: the time line on a turn that only had a file -----------------------------------------------------


@anyio
async def test_todays_date_from_the_time_line_is_not_a_mismatch_on_an_attached_file_turn(tmp_path):
    def reply(body: dict) -> str:
        sent = [m["content"] for m in body["messages"] if m["role"] == "user"][-1]
        today = re.search(r"Current time: (\d{4}-\d{2}-\d{2}) ", sent).group(1)
        return f"As of {today}, the ferry has 42 berths [S1]."

    async with serving(tmp_path, local=fake_llama_server(reply=reply)) as h:
        conversation = await h.conversation()
        await upload(h, conversation, "notes.md", NOTES)
        events(await h.send(conversation, "How many berths does the Zorvale ferry have?", "local"))
        turn = (await h.client.get(f"/api/conversations/{conversation}")).json()["turns"][0]
        assert turn["web"]["attachment"]["name"] == "notes.md"
        assert turn["check"]["checked"] == 1 and turn["check"]["flags"] == []  # the date is the block's own time line


# --- 2.3: a link whose URL holds brackets ------------------------------------------------------------------


def test_a_markdown_link_with_brackets_in_its_url_is_read_whole():
    assert RULES >= 8
    url = "https://en.wikipedia.org/wiki/Python_(programming_language)"
    text = f"See [Python]({url}) and [plain](https://a.example/b) (also https://c.example/d)."
    assert [u for *_, u in grounding.links(text)] == [url, "https://a.example/b", "https://c.example/d"]
    assert grounding.unsent_links(f"See [Python]({url}).", [f"[S1] Python\nURL: {url}\n"]) == ()
    assert len(grounding.unsent_links(f"See [Python]({url}).", ["URL: https://en.wikipedia.org/wiki/Python\n"])) == 1


# --- 2.5: a row reuses only a run made under the same values ---------------------------------------------


MODEL = {"file": "Garden-7B-Q4_K_M.gguf", "path": "/m/Garden-7B-Q4_K_M.gguf", "size_bytes": 1, "modified": "x",
         "build": "b1", "template_sha256": "t", "capacity": 4096, "slots": 1}
POLICY = {"working_limit_tokens": 4096, "soft_limit_tokens": None, "safety_margin_tokens": 32, "reserve_tokens": 64,
          "memory_limit_tokens": 512, "evidence_limit_tokens": 2048, "exemplar_limit_tokens": None}


def test_a_row_does_not_reuse_a_run_made_under_other_limits_sampling_bounds_or_library(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    now = web_settings().model_dump(mode="json", exclude={"api_key_env", "local_roots"})
    expected = {"sampling": {"temperature": None, "top_p": None}, "max_output_tokens": 64, "attempt_deadline_s": 5,
                "context_policy": POLICY, "web": now, "library": None}
    header = {"record": "run", "arm": ARM_WEB_AUTO, "binding": "local", "model": MODEL, "questions": 1,
              "question_set_sha256": "sha", "source_guards": True, "d8_rules": RULES, **expected}
    (runs / "same.jsonl").write_text(json.dumps(header) + "\n" + json.dumps({"record": "item"}) + "\n", encoding="utf-8")
    step = Step("Web Auto, trigger off (baseline)", ARM_WEB_AUTO, "off")
    options = RowOptions(set_path=tmp_path / "q.toml", set_sha256="sha", out_dir=runs, measurements_dir=tmp_path / "m",
                         repo_root=tmp_path, judge_binding=None)

    def found(**changed) -> str | None:
        path = reusable(runs, step, model_key(MODEL), "local", options, {**expected, **changed})
        return None if path is None else path.name

    assert found() == "same.jsonl"
    assert found(context_policy={**POLICY, "evidence_limit_tokens": 4096}) is None
    assert found(max_output_tokens=128) is None
    assert found(sampling={"temperature": 0.2, "top_p": None}) is None
    assert found(attempt_deadline_s=60) is None
    assert found(web={**now, "max_passages": 6}) is None
    assert found(web={**now, "passage_words": 120}) is None
    assert found(library={"roots": ["manuals"], "files": 3, "passages": 40, "built_at": "2026-11-13T00:00:00+00:00"}) is None


def test_a_run_from_before_a_setting_existed_ran_that_settings_default():
    now = web_settings().model_dump(mode="json", exclude={"api_key_env", "local_roots"})
    older = {k: v for k, v in now.items() if k not in ("pronoun_subject", "release_model")}
    assert _same({"web": older}, {"web": now})  # absent: the default, which is what ran
    assert not _same({"web": older}, {"web": {**now, "pronoun_subject": True}})
    required = next(name for name, field in WebSettings.model_fields.items() if field.is_required())
    assert not _same({"web": {k: v for k, v in now.items() if k != required}}, {"web": now})  # no default to assume


def test_the_bare_arm_compares_what_a_bare_run_records(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    header = {"record": "run", "arm": ARM_BARE, "binding": "local", "model": MODEL, "questions": 1,
              "question_set_sha256": "sha", "sampling": {"temperature": None, "top_p": None}, "max_output_tokens": 64,
              "attempt_deadline_s": 5}
    (runs / "bare.jsonl").write_text(json.dumps(header) + "\n" + json.dumps({"record": "item"}) + "\n", encoding="utf-8")
    step = Step("bare", ARM_BARE, None)
    options = RowOptions(set_path=tmp_path / "q.toml", set_sha256="sha", out_dir=runs, measurements_dir=tmp_path / "m",
                         repo_root=tmp_path, judge_binding=None)
    same = {"sampling": {"temperature": None, "top_p": None}, "max_output_tokens": 64, "attempt_deadline_s": 5}
    assert reusable(runs, step, model_key(MODEL), "local", options, same).name == "bare.jsonl"
    assert reusable(runs, step, model_key(MODEL), "local", options, {**same, "max_output_tokens": 256}) is None


def test_judging_a_judged_file_is_refused(tmp_path, capsys):
    judged = tmp_path / "run.judged.jsonl"
    judged.write_text(json.dumps({"record": "run", "arm": ARM_BARE}) + "\n" + json.dumps({"record": "judge"}) + "\n",
                      encoding="utf-8")
    config = tmp_path / "config.toml"
    config.write_text("", encoding="utf-8")
    assert evaluation_main(["judge", str(judged), "--config", str(config)]) == 2
    assert "already a judged file" in capsys.readouterr().err
    assert not (tmp_path / "run.judged.judged.jsonl").exists()


# --- 2.6: the library index ----------------------------------------------------------------------------------


def library(tmp_path, roots, words=60) -> Library:
    return Library(roots, tmp_path / "index" / "library-index.db", passage_words=words, max_file_bytes=1_000_000)


def test_changing_the_passage_size_rebuilds_the_index(tmp_path):
    root = tmp_path / "manuals"
    root.mkdir()
    (root / "ferry.md").write_text("# Ferry\n\n" + " ".join(f"word{i}" for i in range(200)) + ".\n", encoding="utf-8")
    first = library(tmp_path, [root], words=60).index()
    assert (first.read, first.kept) == (1, 0)
    again = library(tmp_path, [root], words=60).index()
    assert (again.read, again.kept, again.passages) == (0, 1, first.passages)  # unchanged: kept
    smaller = library(tmp_path, [root], words=20).index()
    assert (smaller.read, smaller.kept) == (1, 0) and smaller.passages > first.passages  # cut again, not kept


def test_a_folder_taken_out_of_the_roots_is_no_longer_searched(tmp_path):
    manuals, private = tmp_path / "manuals", tmp_path / "private"
    for root, text in ((manuals, "The Zorvale ferry manual."), (private, "The Zorvale ferry diary.")):
        root.mkdir()
        (root / "notes.md").write_text(f"# Notes\n\n{text}\n", encoding="utf-8")
    library(tmp_path, [manuals, private]).index()
    both = library(tmp_path, [manuals, private]).lookup("Zorvale ferry", 10)
    assert sorted(s.url for s in both.sources) == ["library:manuals/notes.md", "library:private/notes.md"]
    narrowed = library(tmp_path, [manuals]).lookup("Zorvale ferry", 10)  # the index was not rebuilt
    assert [s.url for s in narrowed.sources] == ["library:manuals/notes.md"]


@pytest.mark.parametrize("exclude_by", ["removed-folder", "minimum-words"])
def test_ineligible_library_passages_do_not_take_places_in_the_ranked_limit(tmp_path, exclude_by):
    manuals, archive = tmp_path / "manuals", tmp_path / "archive"
    manuals.mkdir()
    archive.mkdir()
    for i in range(8):
        term = "gasket" if i % 2 else "spindle"
        (archive / f"{i}.txt").write_text((term + " ") * 8, encoding="utf-8")
    for i, padding in enumerate((26, 42, 55)):
        (manuals / f"{i}.txt").write_text("gasket spindle " + "packing " * padding, encoding="utf-8")

    both = library(tmp_path, [manuals, archive])
    both.index()
    query = "gasket spindle"
    first = both.lookup(query, 2)
    assert first.passages == 2 and all(s.url.startswith("library:archive/") for s in first.sources)

    if exclude_by == "removed-folder":
        hits = library(tmp_path, [manuals]).lookup(query, 2)  # same index, no rebuild
    else:
        hits = both.lookup(query, 2, min_words=2)  # the higher-ranked passages each match only one term
    assert hits.passages == 2
    assert [s.url for s in hits.sources] == ["library:manuals/0.txt", "library:manuals/1.txt"]


def test_a_file_that_now_leads_outside_its_root_counts_as_changed(tmp_path):
    root, outside = tmp_path / "manuals", tmp_path / "outside.md"
    root.mkdir()
    (root / "notes.md").write_text("# Notes\n\nThe Zorvale ferry manual.\n", encoding="utf-8")
    outside.write_text("# Notes\n\nThe Zorvale ferry manual.\n", encoding="utf-8")
    lib = library(tmp_path, [root])
    lib.index()
    assert not lib.lookup("Zorvale ferry", 10).sources[0].passages[0].stale
    (root / "notes.md").unlink()
    (root / "notes.md").symlink_to(outside)
    assert lib.lookup("Zorvale ferry", 10).sources[0].passages[0].stale  # same bytes, but no longer inside the root


def test_a_file_that_cannot_be_read_is_named_and_the_rest_is_indexed(tmp_path):
    root = tmp_path / "manuals"
    root.mkdir()
    (root / "good.md").write_text("# Good\n\nThe Zorvale ferry manual.\n", encoding="utf-8")
    (root / "gone.md").symlink_to(root / "missing.md")  # listed, then not there to read
    report = library(tmp_path, [root]).index()
    assert report.read == 1 and any("gone.md" in r.path for r in report.refused)


# --- 2.7: computed answers that read two ways go to the model ------------------------------------------------


NOW = dt.datetime(2026, 11, 13, 12, 0, tzinfo=zoneinfo.ZoneInfo("UTC"))


@pytest.mark.parametrize("message, text", [
    ("what is -3^2", None), ("what is -2**4", None), ("what is (-3)^2", "(-3)^2 = 9"), ("what is 2^-2", "2^-2 = 0.25"),
    ("what is 200 / 50% of 10", None), ("what is 50% of 10 * 2", None), ("what is 15% of 240", "15% of 240 = 36"),
    ("what is 15% of 240 + 3", "15% of 240 + 3 = 39"), ("what is 2 * 3 / 4", "2 × 3 ÷ 4 = 1.5"),
    ("what is the date in 5 days ago", None), ("what was the date in 5 days", None),
    ("what was the date 5 days ago", "Sunday 2026-11-08 (5 days before Friday 2026-11-13)."),
    ("what date was it 5 days ago", "Sunday 2026-11-08 (5 days before Friday 2026-11-13)."),
    ("what is the date in 5 days", "Wednesday 2026-11-18 (5 days after Friday 2026-11-13)."),
])
def test_an_expression_or_date_that_reads_two_ways_is_not_computed(message, text):
    found = computed.compute(message, ("arithmetic", "dates"), now=NOW, zone="UTC", earlier=lambda: [])
    assert (None if found is None else found.text) == text


# --- 2.9, 3.x: the API, the controller and chat --------------------------------------------------------------


@anyio
async def test_a_negative_limit_is_refused_not_read_as_no_limit(tmp_path):
    async with serving(tmp_path) as h:
        for _ in range(3):
            await h.conversation()
        refused = await h.client.get("/api/conversations?limit=-1")
        assert refused.status_code == 400 and "limit must be 0 or more" in refused.json()["error"]["message"]
        assert len((await h.client.get("/api/conversations?limit=2")).json()["conversations"]) == 2


@anyio
async def test_an_upload_is_refused_before_its_body_is_read_when_nothing_bounds_it(tmp_path):
    async with serving(tmp_path, configured=False) as h:
        conversation = await h.conversation()
        refused = await upload(h, conversation, "notes.md", b"x" * 100_000)
        assert refused.status_code == 422 and "[web] section" in refused.json()["error"]["message"]
    async with serving(tmp_path / "bounded", web_settings={"local_max_file_bytes": 2048}) as h:
        conversation = await h.conversation()
        refused = await upload(h, conversation, "notes.md", b"x" * 100_000)  # its declared length is enough to refuse
        assert refused.status_code == 422 and "over local_max_file_bytes (2048)" in refused.json()["error"]["message"]


@anyio
async def test_a_file_nobody_came_back_for_is_dropped_when_any_conversation_is_served(tmp_path):
    async with serving(tmp_path) as h:
        abandoned, other = await h.conversation(), await h.conversation()
        await upload(h, abandoned, "notes.md", NOTES)
        assert abandoned in h.controller._attachments
        now = h.controller._clock()
        h.controller._clock = lambda: now + ATTACHMENT_TTL_S + 1
        assert h.controller.attachment(other) is None  # another conversation's turn
        assert abandoned not in h.controller._attachments  # the abandoned file's text is gone from memory


@anyio
async def test_a_retry_of_a_whole_file_turn_still_says_the_file_went_whole(tmp_path):
    async with serving(tmp_path) as h:
        conversation = await h.conversation()
        await upload(h, conversation, "notes.md", NOTES)
        events(await h.send(conversation, "How many berths does the Zorvale ferry have?", "local"))
        record = h.store.last_turn(conversation)
        assert record.attachment.whole
        pack = await h.controller._pack(h.controller.adapter("local").binding, conversation, record.user_text,
                                        record.context, before_seq=record.seq, web=h.controller._retried_web(record))
        assert pack.whole_file and pack.attached_sent == 2  # the streamed turn says "sent whole" again


def test_chat_goes_on_when_the_store_refuses(tmp_path):
    """The conversation is deleted (as the page would) while chat is open: the next message is refused and said
    so, and the session is not lost to an error."""
    pipeline, _, _ = web()
    binding = make_binding("local", execution=ALLOWANCES, **LOCAL)
    adapter = adapter_for(binding, transport(fake_llama_server()))
    out: list[str] = []
    with ConversationStore.open(tmp_path / "chat.db") as store:
        conversation = store.create_conversation(web_mode="off").id
        asked = iter(["delete-then-send", "/web on", "/remember a note", None])

        def read_line(_prompt):
            line = next(asked)
            if line == "delete-then-send":
                store.delete_conversation(conversation)
                return "hello after the delete"
            return line

        assert cli.run_chat(adapter, store, conversation, read_line=read_line, write=out.append,
                            handle_sigint=False, web=pipeline) == 0
    text = "".join(out)
    assert "[not sent: " in text and "was deleted" in text  # said, and the two commands after it still ran
    assert "nothing was saved" in text


def test_loading_an_incomplete_split_model_is_refused_before_anything_is_stopped():
    import asyncio
    from chat_harness.local_models import LoadRefused, LocalModel, LocalModels

    stopped = []

    class Watched(LocalModels):
        def __init__(self):  # no settings: the refusal comes before anything that needs them
            pass

        def running(self):
            stopped.append("asked")
            return True

    model = LocalModel("/m/big-00001-of-00003.gguf", "big-00001-of-00003.gguf", "/m", 10, parts=3, parts_found=2)
    with pytest.raises(LoadRefused, match="2 of its 3 parts"):
        asyncio.run(Watched().load(model))
    assert stopped == []  # the running server was never asked about, let alone stopped
