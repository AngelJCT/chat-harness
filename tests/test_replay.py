"""T42 (DECISIONS D43): a recorded web, and rows replayed on it.

Fixtures only, as tests/test_row.py: the in-process llama-server, fixture search and pages, a fixture judge.
Nothing here measures a model. What is tested is the lifecycle: what a recording holds and must not hold, that
a replay asks the web nothing and sends the model the same request each time, that a request the recording
lacks is sent nowhere and counted, and that a row with neither flag is what it was.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import gzip
import json
import zlib
from pathlib import Path

import httpx
import pytest

from chat_harness.controller import Controller
from chat_harness.domain import ConfigError
from chat_harness.evaluation.__main__ import _questions, main
from chat_harness.evaluation.recording import (
    BODIES,
    ENTRIES,
    MANIFEST,
    Recorder,
    RecordingTransport,
    ReplayTransport,
    WebRecording,
    replayed_web,
)
from chat_harness.evaluation.report import render_comparison, render_repeats
from chat_harness.evaluation.row import Deps, find_model, replay_refusals, run_row
from chat_harness.evaluation.run import ARM_WEB_ON, run_harness
from chat_harness.search.tavily import SearchFailed
from chat_harness.storage.store import ConversationStore
from support import adapter_for, fake_chat_server, make_binding, transport
from test_current_set import CURRENT
from test_eval_harness import SET, scripted
from test_row import QUESTIONS, InProcess, config_for, deps, options, read
from test_row_repeat import judged_run
from test_web_api import ALLOWANCES
from web_support import HTML_A, KEY, PAGE_A, PAGE_B, PAGE_MISSING, PROVIDER, fake_pages, fake_tavily, settings, web

pytestmark = pytest.mark.anyio

RECORDED_AT = "2026-01-02T03:04:05+00:00"  # a recording made on another day than the replay runs


def row_deps(make, made: list, *, lines: list | None = None, environ: dict | None = None) -> Deps:
    """The row's fixtures, keeping every fixture search and page transport a step was given."""

    def build(s):
        pipeline, searches, fetches = web(coverage_trigger=s.coverage_trigger)
        made.append((searches, fetches))
        return pipeline

    base = deps(make, lines=lines)
    return dataclasses.replace(base, web=build, environ=base.environ if environ is None else environ)


def asked(made: list) -> int:
    return sum(len(searches.requests) + len(fetches.requests) for searches, fetches in made)


def redated(folder: Path, recorded_at: str = RECORDED_AT) -> WebRecording:
    manifest = json.loads((folder / MANIFEST).read_text())
    (folder / MANIFEST).write_text(json.dumps({**manifest, "recorded_at": recorded_at}))
    return WebRecording.load(folder)


def harness_runs(tmp_path) -> list[Path]:
    return sorted(p for p in (tmp_path / "runs").glob("*-web_auto-*.jsonl") if not p.name.endswith(".judged.jsonl"))


async def recorded_row(tmp_path, s: InProcess, made: list) -> Path:
    config, model = config_for(s.binding, s.settings), find_model(s.models, "Garden-7B-Q4_K_M")
    await run_row(config, s.binding, s.models, model, QUESTIONS, dataclasses.replace(options(tmp_path), record=True),
                  row_deps(s.make, made))
    [folder] = (tmp_path / "runs").glob("*.web")
    return folder


# --- exit condition -----------------------------------------------------------------------------


async def test_a_replayed_row_asks_the_web_nothing_and_two_replays_send_the_model_the_same_request(tmp_path):
    s = InProcess(tmp_path)
    config, model = config_for(s.binding, s.settings), find_model(s.models, "Garden-7B-Q4_K_M")
    made: list = []
    folder = await recorded_row(tmp_path, s, made)
    assert asked(made) > 0  # the live row searched and read its pages
    [recorded] = [p for p in harness_runs(tmp_path) if read(p)[0].get("web_recorded")]
    assert read(recorded)[0]["web_recorded"] == folder.name and folder == recorded.with_suffix(".web")
    assert read(recorded)[0]["web"]["coverage_trigger"] == "off"  # the baseline, and only it
    recording = redated(folder)

    before, again, lines = len(s.t.bodies), [], []
    opts = dataclasses.replace(options(tmp_path), replay=recording, repeat=2)
    row = await run_row(config, s.binding, s.models, model, QUESTIONS, opts,
                        row_deps(s.make, again, lines=lines, environ={}))  # no search key: nothing is searched
    assert asked(again) == 0 and not recording.misses
    replayed = [p for p in harness_runs(tmp_path) if read(p)[0].get("web_source") == "recording"]
    assert len(replayed) == 3  # the baseline, the trigger arm and the repeat: none reused from the live row
    for p in replayed:
        assert read(p)[0]["web_recording"] == recording.label()
        assert [r["status"] for r in read(p)[1:]] == ["completed", "completed"]
    sent = [b["messages"] for b in s.t.bodies[before:]]
    assert len(sent) == 6  # two questions on each of three arms; the bare arm and the probe were reused
    assert sent[0:2] == sent[4:6]  # the baseline and its repeat: the same request, the time line included
    searched = json.dumps(sent[0], ensure_ascii=False)
    assert "2026-01-02T03:04:05Z" in searched and "Fetched 2026-01-02 03:04 UTC" in searched  # the recording's time
    text = row.read_text()
    assert f"every harness arm read the recording {folder.name}" in text
    assert "- Web: every harness run read the recording" in text  # the comparison says it too
    assert "and one recording" in text and "what differs between runs is the model's sampling" in text

    chats, lines = len(s.t.bodies), []
    await run_row(config, s.binding, s.models, model, QUESTIONS, options(tmp_path), row_deps(s.make, [], lines=lines))
    assert len(s.t.bodies) == chats and sum("reusing" in line for line in lines) == 4  # a live row reuses live runs


async def test_a_request_the_recording_lacks_is_sent_nowhere_and_its_question_is_left_out(tmp_path):
    s = InProcess(tmp_path)
    config, model = config_for(s.binding, s.settings), find_model(s.models, "Garden-7B-Q4_K_M")
    recording = WebRecording.load(await recorded_row(tmp_path, s, []))
    other = [QUESTIONS[0].model_copy(update={"question": "What did the b11670 release add?"}), QUESTIONS[1]]
    before, again = len(s.t.bodies), []
    row = await run_row(config, s.binding, s.models, model, other, dataclasses.replace(options(tmp_path), replay=recording),
                        row_deps(s.make, again))
    assert asked(again) == 0
    assert len(s.t.bodies) - before == 2  # one answer per replayed arm: the question that missed was not generated
    for p in (p for p in harness_runs(tmp_path) if read(p)[0].get("web_source") == "recording"):
        miss, answered = read(p)[1:]
        assert miss["status"] == "refused" and miss["dispatches"] == 0 and answered["status"] == "completed"
        assert [(m["method"], m["url"]) for m in miss["replay_missed"]] == [("POST", PROVIDER + "/search")]
        assert "is not in the recording" in miss["error"]["message"]
        judged = read(p.with_name(p.stem + ".judged.jsonl"))[2]
        assert judged["judge"]["status"] == "not_judged"
    text = row.read_text()
    assert "**Left out of every column:** 1 question with a request that is not in the recording: en-stable-01" in text
    assert "| Requests not in the recording (questions) | — | 1 | 1 |" in text
    assert "| en-stable-01 | " in text and "replay_miss" in text
    assert "| Accuracy (answerable) | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) |" in text  # over the question all could answer


async def test_with_neither_flag_a_rows_headers_say_nothing_of_a_recording(tmp_path):
    s = InProcess(tmp_path)
    await run_row(config_for(s.binding, s.settings), s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"),
                  QUESTIONS, options(tmp_path), deps(s.make))
    for p in harness_runs(tmp_path):
        assert not {"web_source", "web_recording", "web_recorded"} & set(read(p)[0])
    assert not list((tmp_path / "runs").glob("*.web"))


async def test_record_reuses_a_baseline_only_with_its_finished_recording(tmp_path):
    s = InProcess(tmp_path)
    config, model = config_for(s.binding, s.settings), find_model(s.models, "Garden-7B-Q4_K_M")
    await run_row(config, s.binding, s.models, model, QUESTIONS, options(tmp_path), deps(s.make))  # live, unrecorded
    lines: list[str] = []
    recording = dataclasses.replace(options(tmp_path), record=True)
    await run_row(config, s.binding, s.models, model, QUESTIONS, recording, row_deps(s.make, [], lines=lines))
    assert "Web Auto, trigger off (baseline): running" in lines  # the unrecorded baseline was not taken for it
    assert sum("reusing" in line for line in lines) == 3
    [folder] = (tmp_path / "runs").glob("*.web")
    chats, lines = len(s.t.bodies), []
    await run_row(config, s.binding, s.models, model, QUESTIONS, recording, row_deps(s.make, [], lines=lines))
    assert len(s.t.bodies) == chats and sum("reusing" in line for line in lines) == 4
    assert [folder] == list((tmp_path / "runs").glob("*.web"))  # and no second recording


@pytest.mark.parametrize(("damage", "reason"), [("missing", "lacks the body"), ("altered", "sha256 differs")])
async def test_record_replaces_a_baseline_with_a_missing_or_altered_response_body(tmp_path, damage, reason):
    s = InProcess(tmp_path)
    config, model = config_for(s.binding, s.settings), find_model(s.models, "Garden-7B-Q4_K_M")
    opts = dataclasses.replace(options(tmp_path), record=True)
    damaged = await recorded_row(tmp_path, s, [])
    body = next((damaged / BODIES).iterdir())
    if damage == "missing":
        body.unlink()
    else:
        body.write_bytes(b"altered fixture response")
    with pytest.raises(ConfigError, match=reason):
        WebRecording.load(damaged)

    before, made, lines = len(s.t.bodies), [], []
    row = await run_row(config, s.binding, s.models, model, QUESTIONS, opts, row_deps(s.make, made, lines=lines))
    assert "Web Auto, trigger off (baseline): running" in lines
    assert any(damaged.name in line and reason in line for line in lines)
    assert sum("reusing" in line for line in lines) == 3
    assert len(s.t.bodies) - before == len(QUESTIONS) and asked(made) > 0
    [fresh] = set(opts.out_dir.glob("*.web")) - {damaged}
    assert fresh.name in row.read_text() and damaged.name not in row.read_text()
    with pytest.raises(ConfigError, match=reason):
        WebRecording.load(damaged)  # the original was preserved
    assert WebRecording.load(fresh).manifest["run_id"] == read(fresh.with_suffix(".jsonl"))[0]["run_id"]

    before, made = len(s.t.bodies), []
    # The old live answers are eligible as a repeat. Only the selected baseline supplies the recording.
    again = await run_row(config, s.binding, s.models, model, QUESTIONS, dataclasses.replace(opts, repeat=2),
                          row_deps(s.make, made))
    assert len(s.t.bodies) == before and asked(made) == 0
    assert fresh.name in again.read_text() and damaged.name not in again.read_text()


# --- what a recording holds ---------------------------------------------------------------------


BIG = "https://big.fixture.example/page"
MOVED = "https://moved.fixture.example/old"
DOWN = "https://down.fixture.example/"
PDF = "https://files.fixture.example/report.pdf"
ZIPPED = "https://zipped.fixture.example/page"
HUGE_ZIPPED = "https://zipped.fixture.example/huge"


def pages(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url == DOWN:
        raise httpx.ConnectError("fixture: no route to host", request=request)
    served = {
        BIG: (200, {"content-type": "text/html"}, b"<p>" + b"gasket torque " * 40_000 + b"</p>"),
        MOVED: (301, {"location": PAGE_A}, b""),
        PDF: (200, {"content-type": "application/pdf"}, b"%PDF-1.7"),
        ZIPPED: (200, {"content-type": "text/html; charset=utf-8", "content-encoding": "gzip", "etag": '"v1"'},
                 gzip.compress(HTML_A.encode())),
        HUGE_ZIPPED: (200, {"content-type": "text/html", "content-encoding": "gzip"},
                      gzip.compress(b"<p>" + b"slot erase " * 60_000 + b"</p>")),
    }
    if url in served:
        status, headers, content = served[url]
        return httpx.Response(status, headers=headers, content=content)
    return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, content=HTML_A.encode()) \
        if url == PAGE_A else httpx.Response(404, headers={"content-type": "text/html"}, content=b"not found")


def seen(fetched) -> list:
    """What the pipeline reads of each fetch, without the times it was stamped with."""
    return [(f.url, f.status, f.reason, f.detail,
             None if f.body is None else (f.body.url, f.body.data, f.body.truncated, f.body.content_type,
                                          f.body.charset, f.body.etag))
            for f in fetched]


async def test_a_redirect_a_failure_a_cut_page_and_an_encoded_one_replay_as_they_were_read(tmp_path):
    urls = [PAGE_A, MOVED, PAGE_MISSING, BIG, DOWN, PDF, ZIPPED, HUGE_ZIPPED]
    pipeline, searches, fetches = web(pages=pages)
    recorder = Recorder(tmp_path / "arm.web", secrets=[KEY])
    pipeline.wrap_transports(lambda inner: RecordingTransport(inner, recorder))
    live = await pipeline.fetcher.fetch_all(urls)
    results = await pipeline.client.search("b11669 release")
    recorder.finish()
    by_url = {f.url: f for f in live}
    assert [by_url[u].reason for u in (PAGE_MISSING, DOWN, PDF)] == ["http_404", "connect", "content_type"]
    assert by_url[BIG].body.truncated and by_url[HUGE_ZIPPED].body.truncated and by_url[MOVED].body.url == PAGE_A
    assert by_url[ZIPPED].body.data == HTML_A.encode()

    replay = replayed_web(settings(), WebRecording.load(tmp_path / "arm.web"))
    was = len(searches.requests) + len(fetches.requests)
    assert seen(await replay.fetcher.fetch_all(urls)) == seen(live)
    assert await replay.client.search("b11669 release") == results
    assert len(searches.requests) + len(fetches.requests) == was  # the fixtures were not asked again
    again = await replay.fetcher.fetch_all([PAGE_A])
    assert again[0].body.fetched_at == replay.fetcher._now().isoformat(timespec="seconds")  # the recording's time
    # Nothing stands behind a replayed pipeline: both transports are the recording, and nothing wraps them.
    assert isinstance(replay.client._transport, ReplayTransport) and isinstance(replay.fetcher._transport, ReplayTransport)
    assert replay.client.wrap is None and replay.fetcher.wrap is None
    recording = replay.fetcher._transport.recording
    [unknown] = await replay.fetcher.fetch_all(["https://never.fixture.example/asked"])
    assert (unknown.status, unknown.reason) == ("failed", "other") and "not in the recording" in unknown.detail
    assert recording.misses == [{"method": "GET", "url": "https://never.fixture.example/asked"}]
    with pytest.raises(SearchFailed, match="not in the recording"):
        await replay.client.search("a query the recording run never sent")
    assert len(recording.misses) == 2 and len(searches.requests) + len(fetches.requests) == was


async def test_the_provider_key_is_in_no_recorded_file_even_when_the_provider_repeats_it(tmp_path):
    pipeline, _, _ = web(search=fake_tavily(status=401))  # the fixture's error body names the key
    recorder = Recorder(tmp_path / "refused.web", secrets=[KEY])
    pipeline.wrap_transports(lambda inner: RecordingTransport(inner, recorder))
    with pytest.raises(SearchFailed) as live:
        await pipeline.client.search("b11669")
    await pipeline.fetcher.fetch_all([PAGE_A, PAGE_B])
    recorder.finish()
    files = [p for p in (tmp_path / "refused.web").rglob("*") if p.is_file()]
    assert len(files) >= 4 and all(KEY.encode() not in p.read_bytes() for p in files)
    assert any(b"[key]" in p.read_bytes() for p in (tmp_path / "refused.web" / BODIES).iterdir())
    assert all("authorization" not in line.lower() for line in (tmp_path / "refused.web" / ENTRIES).read_text().splitlines())
    replay = replayed_web(settings(), WebRecording.load(tmp_path / "refused.web"))
    with pytest.raises(SearchFailed) as replayed:
        await replay.client.search("b11669")
    assert str(replayed.value) == str(live.value) and "[key]" in str(live.value)
    # An encoded error from the provider cannot be searched for the key, so its body is not kept.
    encoded = Recorder(tmp_path / "encoded.web", secrets=[KEY])
    encoded.add({"method": "POST", "url": PROVIDER + "/search", "json": {"query": "q"}}, status=401,
                headers={"content-type": "application/json", "content-encoding": "gzip"},
                body=gzip.compress(f"bad key {KEY}".encode()))
    encoded.finish()
    [entry] = WebRecording.load(tmp_path / "encoded.web").entries.values()
    assert entry["withheld"] is True and entry["bytes"] == 0 and "content-encoding" not in entry["headers"]


@pytest.mark.parametrize(("encoding", "compress"), [
    ("gzip", gzip.compress), ("deflate", zlib.compress),
    pytest.param("deflate", lambda data: zlib.compress(data, wbits=-zlib.MAX_WBITS), id="raw-deflate"),
])
async def test_a_key_echoed_in_compressed_success_responses_is_redacted_on_disk_and_replay(tmp_path, encoding, compress):
    headers = {"content-encoding": encoding}
    data = {"results": [{"url": f"{PAGE_A}?trace={KEY}", "content": f"Fixture replay note for {KEY}."}]}

    def search(request):
        return httpx.Response(200, headers=headers, content=compress(json.dumps(data).encode()))

    def page(request):
        return httpx.Response(200, headers={**headers, "content-type": "text/plain"},
                              content=compress(f"Fixture page for {KEY}.".encode()))

    pipeline, searches, fetches = web(search=search, pages=page)
    recorder = Recorder(tmp_path / "echo.web", secrets=[KEY])
    pipeline.wrap_transports(lambda inner: RecordingTransport(inner, recorder))
    [live] = await pipeline.client.search("fixture note")
    await pipeline.fetcher.fetch_all([live.url])
    recorder.finish()

    recording = WebRecording.load(recorder.folder)
    assert len(recording.entries) == 2
    assert all(KEY.encode() not in p.read_bytes() for p in recorder.folder.rglob("*") if p.is_file())
    # A raw-byte scan alone would miss a key inside a compressed body. Read both through the real decoders.
    replay = replayed_web(settings(), recording)
    [result] = await replay.client.search("fixture note")
    [replayed_page] = await replay.fetcher.fetch_all([result.url])
    assert result == live and result.snippet == "Fixture replay note for [key]."
    assert result.url == f"{PAGE_A}?trace=[key]" and fetches.urls == [result.url]
    assert replayed_page.body.data == b"Fixture page for [key]." and len(searches.requests) == 1


@pytest.mark.parametrize(("encoding", "body"), [
    ("gzip", gzip.compress(b"filler " * 40 + KEY.encode())),
    ("other", gzip.compress(KEY.encode())),
    ("gzip", b"malformed " + KEY.encode()),
    ("gzip", gzip.compress(b"first") + gzip.compress(KEY.encode())),
], ids=["over-limit", "unknown-encoding", "invalid-stream", "trailing-member"])
async def test_an_encoded_body_that_cannot_be_checked_is_withheld_and_counts_as_a_replay_miss(
    tmp_path, monkeypatch, encoding, body,
):
    monkeypatch.setattr("chat_harness.evaluation.recording._MAX_DECODED_BYTES", 128)
    recorder = Recorder(tmp_path / "withheld.web", secrets=[KEY])
    fields = {"method": "GET", "url": PAGE_A}
    recorder.add(fields, status=200, headers={"Content-Encoding": encoding, "content-type": "text/plain"}, body=body)
    recorder.finish()

    recording = WebRecording.load(recorder.folder)
    [entry] = recording.entries.values()
    assert entry["withheld"] and "content-encoding" not in entry["headers"]
    assert [p.read_bytes() for p in (recorder.folder / BODIES).iterdir()] == [b""]
    [page] = await replayed_web(settings(), recording).fetcher.fetch_all([PAGE_A])
    assert page.body is None and "body withheld" in page.detail and recording.misses == [fields]


@pytest.mark.parametrize("stage", ["connect", "read"])
async def test_transport_errors_keep_their_type_and_redact_the_provider_key(tmp_path, stage):
    class Interrupted(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'{"results":'
            raise httpx.ReadError(f"fixture read failed for {KEY}")

    def search(request):
        if stage == "connect":
            raise httpx.ConnectError(f"fixture connect failed for {KEY}", request=request)
        return httpx.Response(200, stream=Interrupted())

    pipeline, _, _ = web(search=search)
    recorder = Recorder(tmp_path / "failure.web", secrets=[KEY])
    pipeline.wrap_transports(lambda inner: RecordingTransport(inner, recorder))
    with pytest.raises(SearchFailed) as live:
        await pipeline.client.search("fixture error")
    recorder.finish()

    recording = WebRecording.load(recorder.folder)
    [entry] = recording.entries.values()
    kind = "ConnectError" if stage == "connect" else "ReadError"
    assert entry["error"] == {"type": kind, "message": f"fixture {stage} failed for [key]"}
    assert all(KEY.encode() not in p.read_bytes() for p in recorder.folder.rglob("*") if p.is_file())
    with pytest.raises(SearchFailed) as replayed:
        await replayed_web(settings(), recording).client.search("fixture error")
    assert str(live.value) == str(replayed.value) and f"{kind}: fixture {stage} failed for [key]" in str(live.value)


async def test_a_page_error_can_be_replayed_by_the_redacted_url_from_a_redirect(tmp_path):
    recorder = Recorder(tmp_path / "redirect.web", secrets=[KEY])
    destination = f"{PAGE_B}?trace={KEY}"
    recorder.add({"method": "GET", "url": PAGE_A}, status=302, headers={"location": destination})
    recorder.add({"method": "GET", "url": destination}, error={"type": "ConnectError", "message": destination})
    recorder.finish()

    recording = WebRecording.load(recorder.folder)
    assert KEY not in (recorder.folder / ENTRIES).read_text()
    [page] = await replayed_web(settings(), recording).fetcher.fetch_all([PAGE_A])
    assert page.reason == "connect" and "[key]" in page.detail and not recording.misses


async def test_the_first_response_to_a_request_is_the_recordings_and_later_ones_are_counted(tmp_path):
    pipeline, _, fetches = web(page_cache_ttl_s=0)  # every fetch asks again
    recorder = Recorder(tmp_path / "twice.web")
    pipeline.wrap_transports(lambda inner: RecordingTransport(inner, recorder))
    await pipeline.fetcher.fetch_all([PAGE_A])
    await pipeline.fetcher.fetch_all([PAGE_A])
    manifest = recorder.finish(run_id="evalrun_fixture")
    assert len(fetches.requests) == 2 and manifest["entries"] == 1 and manifest["repeat_requests"] == 1
    assert manifest["run_id"] == "evalrun_fixture"


async def test_an_unfinished_or_changed_recording_is_refused_before_anything_runs(tmp_path):
    with pytest.raises(ConfigError, match="is not a recording folder"):
        WebRecording.load(tmp_path / "absent.web")
    pipeline, _, _ = web()
    recorder = Recorder(tmp_path / "cut.web")
    pipeline.wrap_transports(lambda inner: RecordingTransport(inner, recorder))
    await pipeline.fetcher.fetch_all([PAGE_A, PAGE_B])
    recorder.close()  # the arm stopped: no manifest
    with pytest.raises(ConfigError, match="did not finish"):
        WebRecording.load(tmp_path / "cut.web")
    with pytest.raises(FileExistsError):
        Recorder(tmp_path / "cut.web")  # never into an existing recording

    def finished(name: str) -> Path:
        r = Recorder(tmp_path / name)
        r.add({"method": "GET", "url": PAGE_A}, status=200, headers={"content-type": "text/html"}, body=b"<p>one</p>")
        r.add({"method": "GET", "url": PAGE_B}, error={"type": "ConnectError", "message": "fixture"})
        r.finish()
        return tmp_path / name

    assert len(WebRecording.load(finished("whole.web")).entries) == 2
    body = next((finished("body.web") / BODIES).iterdir())
    body.write_bytes(b"<p>two</p>")
    with pytest.raises(ConfigError, match="was changed"):
        WebRecording.load(tmp_path / "body.web")
    entries = finished("entries.web") / ENTRIES
    entries.write_text(entries.read_text() + json.dumps({"method": "GET", "url": PAGE_MISSING, "error": {}}) + "\n")
    with pytest.raises(ConfigError, match="does not match its manifest"):
        WebRecording.load(tmp_path / "entries.web")
    next((finished("gone.web") / BODIES).iterdir()).unlink()
    with pytest.raises(ConfigError, match="lacks the body"):
        WebRecording.load(tmp_path / "gone.web")


# --- the command --------------------------------------------------------------------------------


def test_the_arms_a_recording_cannot_answer_are_refused_by_name():
    replay_refusals([("selection", "anchors"), ("min_passage_words", 8), ("entity_check", True),
                     ("max_passages", 6), ("corroboration", "check"), ("corroboration", "instruct")])
    for changed in ([("query_form", "stripped")], [("corroboration", "search")], [("unread_page", "next_result")],
                    [("fresh_pages", "recheck")], [("result_dates", "snippets")], [("max_pages", 8)]):
        with pytest.raises(ConfigError, match="changes what is requested"):
            replay_refusals(changed)
    with pytest.raises(ConfigError, match="--also-web-on"):
        replay_refusals([], also_web_on=True)


def test_the_command_refuses_both_flags_and_an_unfinished_recording(tmp_path, capsys):
    assert main(["row", "--models", "any.gguf", "--record", "--replay", str(tmp_path)]) == 2
    assert "give one of them" in capsys.readouterr().err
    (tmp_path / "cut.web").mkdir()
    assert main(["row", "--models", "any.gguf", "--replay", str(tmp_path / "cut.web")]) == 2
    assert "did not finish" in capsys.readouterr().err
    Recorder(tmp_path / "other.web").finish(question_set="another.toml", question_set_sha256="f" * 64)
    questions = tmp_path / "current.toml"
    questions.write_text(CURRENT, encoding="utf-8")
    assert main(["row", "--models", "any.gguf", "--replay", str(tmp_path / "other.web"), "--set", str(questions)]) == 2
    assert "was recorded on another question set (another.toml, sha256 ffffffffffff)" in capsys.readouterr().err


def test_a_replayed_row_is_dated_by_its_recording(tmp_path, capsys):
    path = tmp_path / "current.toml"
    path.write_text(CURRENT, encoding="utf-8")
    args = argparse.Namespace(set=path, max_gold_age_days=7)
    questions, _, dated = _questions(args, dt.date(2026, 11, 5))  # the gold was checked 2026-11-01
    assert dated["gold_oldest_as_of"] == "2026-11-01"
    assert [e["id"] for e in dated["expired"]] == ["en-notyet-02"]  # past its date on the recording's day too
    assert "4 days before the recording of 2026-11-05" in capsys.readouterr().out
    with pytest.raises(ConfigError, match="19 days before the recording of 2026-11-20"):
        _questions(args, dt.date(2026, 11, 20))
    early, _, dated = _questions(args, dt.date(2026, 2, 1))  # before en-notyet-02's last day: it runs
    assert "expired" not in dated and len(early) == len(questions) + 1


# --- the reports --------------------------------------------------------------------------------


def compared(run_id: str, labels: dict):
    """A judged harness run with what a comparison reads beside the labels."""
    header, judge, items = judged_run(run_id, labels)
    return ({**header, "binding": "local", "model_id": "fixture"}, judge,
            [{**i, "text": "an answer", "harness": {"conversation_id": "c", "turn_id": None}} for i in items])


def on_recording(run, sha: str = "a" * 64):
    header, judge, items = run
    return ({**header, "web_source": "recording",
             "web_recording": {"name": "base.web", "sha256": sha, "recorded_at": RECORDED_AT}}, judge, items)


def test_a_comparison_names_mixed_web_sources_and_leaves_a_missed_question_out_of_every_column():
    live = compared("0000000000aaaaaaaa", {"a1": "correct", "a2": "incorrect"})
    replayed = on_recording(compared("0000000000bbbbbbbb", {"a1": "correct", "a2": "correct"}))
    text = render_comparison([live, replayed])
    assert "**Mixed web sources:** web_auto aaaaaaaa: live; web_auto bbbbbbbb: recording aaaaaaaaaaaa" in text
    assert "| Requests not in the recording (questions) | — | 0 |" in text
    assert "Left out" not in text

    header, judge, items = on_recording(compared("0000000000cccccccc", {"a1": "correct", "a2": "correct"}))
    missed = {**items[1], "status": "refused", "judge": {"status": "not_judged"},
              "replay_missed": [{"method": "GET", "url": PAGE_A}]}
    text = render_comparison([replayed, (header, judge, [items[0], missed])])
    assert "- Web: every harness run read the recording base.web (sha256 aaaaaaaaaaaa" in text
    assert "**Left out of every column:** 1 question with a request that is not in the recording: a2 (web_auto cccccccc)" in text
    assert "| Accuracy (answerable) | 1/1 (100%) | 1/1 (100%) |" in text  # a2 is in neither column's rate
    assert "| a2 | correct | replay_miss |" in text  # and still listed

    other = on_recording(compared("0000000000dddddddd", {"a1": "correct", "a2": "correct"}), "b" * 64)
    assert "**Mixed web sources:**" in render_comparison([replayed, other])  # two recordings are not one web


def test_repeats_say_whether_the_web_was_one_recording_or_searched_again():
    runs = [judged_run(n, {"a1": "correct", "a2": label}) for n, label in (("0000000000aaaaaaaa", "correct"),
                                                                           ("0000000000bbbbbbbb", "incorrect"))]
    assert "Each run searches and reads its pages again" in render_repeats(runs)
    text = render_repeats([on_recording(r) for r in runs])
    assert "and one recording (base.web, sha256 aaaaaaaaaaaa" in text and "searches and reads" not in text
    assert "but not one web" in render_repeats([runs[0], on_recording(runs[1])])


# --- a live binding -----------------------------------------------------------------------------


async def test_a_live_binding_answers_a_replayed_arm(provider, tmp_path):
    """Live with --binding (a binding with evidence_limit_tokens); fixture search and pages either way. The
    arm is recorded, then replayed on the same binding: the second pass asks the fixtures nothing."""
    from chat_harness.evaluation.questions import parse_question_set

    binding = provider.adapter.binding if provider.live else make_binding("fixture", execution=ALLOWANCES)
    if binding.execution.evidence_limit_tokens is None:
        pytest.skip(f"binding {binding.name!r} has no evidence_limit_tokens, so it is never searched")
    adapter = provider.adapter if provider.live else adapter_for(binding, transport(fake_chat_server(reply=scripted)))
    questions = parse_question_set(SET).confirmed()
    pipeline, searches, fetches = web()
    recorder = Recorder(tmp_path / "arm.web", secrets=[KEY])
    pipeline.wrap_transports(lambda inner: RecordingTransport(inner, recorder))
    with ConversationStore.open(tmp_path / "live.db") as store:
        controller = Controller(store, {binding.name: binding}, make=lambda b: adapter, web=pipeline)
        live = [r async for r in run_harness(controller, binding.name, ARM_WEB_ON, questions)]
        await controller.shutdown()
    recorder.finish()
    recording = WebRecording.load(tmp_path / "arm.web")
    was = len(searches.requests) + len(fetches.requests)
    with ConversationStore.open(tmp_path / "replay.db") as store:
        controller = Controller(store, {binding.name: binding}, make=lambda b: adapter,
                                web=replayed_web(pipeline.settings, recording), now=lambda: recording.recorded_at)
        replayed = [r async for r in run_harness(controller, binding.name, ARM_WEB_ON, questions,
                                                 misses=lambda: recording.misses)]
        await controller.shutdown()
    assert [r["status"] for r in replayed] == ["completed", "completed"], [r["error"] for r in replayed]
    assert len(searches.requests) + len(fetches.requests) == was and not recording.misses
    assert [[s["url"] for s in r["harness"]["sources"]] for r in replayed] == \
        [[s["url"] for s in r["harness"]["sources"]] for r in live]
