"""T15: the evaluation runner on a detecting binding, timing fields, the packing probe, and their reports.

On fixtures only; the probe and the live-binding harness test take --binding=<name> through the existing
provider fixtures. Nothing here is a measurement of any model.
"""

from __future__ import annotations

import contextlib
import json
import math
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from chat_harness.config import Binding
from chat_harness.controller import Controller
from chat_harness.counting import utf8_bytes_estimate
from chat_harness.domain import ConfigError, ContextRefused, TokenCount
from chat_harness.evaluation.__main__ import main
from chat_harness.evaluation.probe import PROBE_SIZES, check_counting, probe_header, run_probe, synthetic_history
from chat_harness.evaluation.questions import parse_question_set
from chat_harness.evaluation.report import render, render_comparison, render_probe, timing_summary
from chat_harness.evaluation.run import ARM_BARE, ARM_WEB_AUTO, ARM_WEB_ON, run_bare, run_harness, run_header
from chat_harness.providers.llama_server import LlamaServerAdapter
from chat_harness.storage.store import ConversationStore
from support import Served, adapter_for, chunk, fake_chat_server, fake_llama_server, make_binding, respond, sse, transport
from test_eval_harness import SET, judged, scripted, write_run
from test_web_api import ALLOWANCES, LOCAL
from web_support import web

pytestmark = pytest.mark.anyio

REPO = Path(__file__).resolve().parents[1]
QUESTIONS = parse_question_set(SET).confirmed()


def detecting_binding(name: str = "local") -> Binding:
    source = make_binding(name, execution=ALLOWANCES, **LOCAL).model_dump()
    source["model"].update(detect=True, model_id=None, context_limit_tokens=None, context_limit_source=None)
    source["llama_server"].update(input_counting="estimate", input_counting_source=None)
    return Binding.model_validate(source)


@contextlib.asynccontextmanager
async def serving(tmp_path, binding: Binding, handler):
    t = transport(handler)
    pipeline, searches, fetches = web()
    with ConversationStore.open(tmp_path / "run.db") as store:
        controller = Controller(store, {binding.name: binding}, make=lambda b: adapter_for(b, t), web=pipeline)
        try:
            yield controller, t, searches
        finally:
            await controller.shutdown()


# --- a detecting binding (D26) ----------------------------------------------------------------------


async def test_a_detecting_binding_records_the_model_it_ran_on_and_stops_when_it_changes(tmp_path):
    served = Served()
    binding = detecting_binding()
    async with serving(tmp_path, binding, fake_llama_server(reply=scripted, served=served)) as (controller, t, _):
        await controller.prepare("local")
        identity = controller.identity("local")
        header = run_header(controller.adapter("local"), run_id="evalrun_x", set_path=Path("s"), set_sha256="0" * 64,
                            questions=2, repo_root=REPO, arm=ARM_WEB_ON, identity=identity)
        records = []
        async for record in run_harness(controller, "local", ARM_WEB_ON, QUESTIONS, identity=identity):
            records.append(record)
            if record["record"] == "item":
                served.swap("/models/fixture/B-Q5_K_M.gguf")  # as restarting llama-server with another file
    assert header["model"]["file"] == "A-Q4_K_M.gguf" and header["model"]["capacity"] == 8192
    assert header["model_id"] == "A-Q4_K_M.gguf"  # the fitted binding's name, not a placeholder
    assert [r["record"] for r in records] == ["item", "stopped"]
    assert records[0]["model"]["file"] == "A-Q4_K_M.gguf"
    stopped = records[1]
    assert (stopped["reason"], stopped["items_done"]) == ("model changed", 1)
    assert (stopped["was"]["file"], stopped["now"]["file"]) == ("A-Q4_K_M.gguf", "B-Q5_K_M.gguf")
    assert "now serves B-Q5_K_M.gguf" in stopped["detail"]
    assert t.count == 1  # nothing was dispatched on the other model


async def test_the_bare_arm_reads_the_model_before_each_item_and_stops_on_a_change(tmp_path):
    served = Served()
    t = transport(fake_llama_server(reply=scripted, served=served))
    adapter = adapter_for(detecting_binding(), t)
    assert isinstance(adapter, LlamaServerAdapter)
    await adapter.prepare()
    identity = adapter.identity
    records = []
    async for record in run_bare(adapter, QUESTIONS, run_id="evalrun_x", identity=identity):
        records.append(record)
        served.swap("/models/fixture/B-Q5_K_M.gguf")
    assert [r["record"] for r in records] == ["item", "stopped"]
    assert records[0]["model"]["file"] == "A-Q4_K_M.gguf" and records[0]["dispatches"] == 1
    assert t.count == 1


async def test_a_named_binding_records_no_model_and_the_header_is_as_before(tmp_path):
    binding = make_binding("hosted", execution=ALLOWANCES)
    async with serving(tmp_path, binding, fake_chat_server(reply=scripted)) as (controller, _, _):
        header = run_header(controller.adapter("hosted"), run_id="evalrun_x", set_path=Path("s"),
                            set_sha256="0" * 64, questions=2, repo_root=REPO, arm=ARM_WEB_AUTO)
        records = [r async for r in run_harness(controller, "hosted", ARM_WEB_AUTO, QUESTIONS)]
    assert header["model"] is None and header["model_id"] == "fixture-model"
    assert all(r["model"] is None for r in records) and len(records) == 2


def test_the_run_command_no_longer_refuses_a_detecting_binding_for_being_one(tmp_path, capsys):
    path = tmp_path / "config.toml"
    path.write_text(
        '[bindings.b.connection]\nbase_url = "http://127.0.0.1:9/v1"\nconnect_timeout_s = 1\nread_timeout_s = 1\n'
        "[bindings.b.model]\ndetect = true\n"
        "[bindings.b.execution]\nmax_attempts_per_turn = 2\nmax_output_tokens = 64\nattempt_deadline_s = 5\n"
        "working_limit_tokens = 4096\nsafety_margin_tokens = 32\n"
        '[bindings.b.llama_server]\nbase_url = "http://127.0.0.1:9"\n'
    )
    (tmp_path / "questions.toml").write_text(SET)
    code = main(["run", "--arm", ARM_BARE, "--binding", "b", "--config", str(path), "--set", str(tmp_path / "questions.toml"),
                 "--out-dir", str(tmp_path / "runs")])
    err = capsys.readouterr().err
    assert code == 2 and "detects its model" not in err and "cannot use llama-server" in err  # nothing listens on :9


# --- timing fields -----------------------------------------------------------------------------------


async def test_reasoning_without_answer_content_has_no_first_visible_text():
    def reply(_):
        return respond(sse(chunk(reasoning_content="Synthetic reasoning"), chunk(finish="stop"), "[DONE]"))

    adapter = adapter_for(make_binding(), transport(reply))
    [record] = [r async for r in run_bare(adapter, QUESTIONS[:1], run_id="evalrun_fixture")]
    assert (record["status"], record["text"]) == ("completed", "")
    assert record["reasoning_chars"] > 0
    assert record["first_visible_text_s"] is None and "first_token_s" not in record


@pytest.mark.parametrize("binding_name", ["hosted", "local"])
async def test_items_record_where_the_time_went_and_one_dispatch(tmp_path, binding_name):
    binding = make_binding("local", execution=ALLOWANCES, **LOCAL) if binding_name == "local" else make_binding(
        "hosted", execution=ALLOWANCES)
    handler = fake_llama_server(reply=scripted) if binding_name == "local" else fake_chat_server(reply=scripted)
    async with serving(tmp_path, binding, handler) as (controller, t, _):
        adapter = controller.adapter(binding_name)
        records = [r async for r in run_harness(controller, binding_name, ARM_WEB_ON, QUESTIONS)]
        assert not {"count_input", "_client"} & adapter.__dict__.keys()
    for r in records:
        assert r["status"] == "completed" and r["dispatches"] == 1 and r["searched_then_refused"] is False
        for field in ("wall_time_s", "admission_s", "counting_s", "first_visible_text_s", "generation_s"):
            assert isinstance(r[field], float) and r[field] >= 0, field
        assert r["admission_s"] <= r["wall_time_s"] and r["first_visible_text_s"] <= r["generation_s"]
        assert r["count_calls"] >= 1 and r["tokenizer_cache_hits"] == 0
    native = [path for _, path in t.requests if path in ("/apply-template", "/tokenize")]
    if binding_name == "local":  # the prepare probe used both endpoints outside count_input
        assert sum(r["count_calls"] for r in records) == native.count("/apply-template") - 1
        assert sum(r["count_http_requests"] for r in records) == len(native) - 2
    else:
        assert all(r["count_http_requests"] == 0 for r in records) and t.count == len(records)


async def test_an_empty_completion_and_a_refusal_have_no_first_visible_text(tmp_path):
    binding = make_binding("hosted", execution=ALLOWANCES)
    async with serving(tmp_path, binding, fake_chat_server(reply=lambda body: "")) as (controller, _, _):
        [empty, _] = [r async for r in run_harness(controller, "hosted", ARM_WEB_ON, QUESTIONS[:2])]
    assert (empty["status"], empty["text"], empty["first_visible_text_s"]) == ("completed", "", None)
    assert isinstance(empty["generation_s"], float) and empty["harness"]["check"] is None

    async with serving(tmp_path / "b", binding, fake_chat_server(reply=scripted)) as (controller, t, searches):
        async def refuse(*args, **kwargs):
            raise ContextRefused("fixture refusal")

        controller._pack = refuse
        [refused, *_] = [r async for r in run_harness(controller, "hosted", ARM_WEB_ON, QUESTIONS[:1])]
    assert refused["status"] == "refused" and refused["dispatches"] == 0
    assert (refused["first_visible_text_s"], refused["generation_s"]) == (None, None)
    assert isinstance(refused["admission_s"], float) and refused["count_calls"] >= 1
    assert refused["searched_then_refused"] is True and len(searches.requests) == 1 and t.count == 0


# --- the packing probe --------------------------------------------------------------------------------


def fixture_adapter(**execution):
    binding = make_binding("local", execution={**ALLOWANCES, **execution}, **LOCAL)
    t = transport(fake_llama_server())
    return adapter_for(binding, t), t


async def test_probe_separates_calls_http_requests_and_cache_reuse_after_preflight():
    trace = transport(fake_llama_server(served=Served()))
    adapter = adapter_for(detecting_binding(), trace)
    await adapter.prepare()
    await check_counting(adapter)
    before = len(trace.requests)
    async for row in run_probe(adapter, sizes=(0, 5)):
        observed = trace.requests[before:]
        before = len(trace.requests)
        if row["record"] == "probe":
            assert row["count_http_requests"] == len(observed)
            assert row["count_calls"] == observed.count(("POST", "/apply-template"))
            if row["exchanges"] == 0:
                assert observed == [("POST", "/apply-template")]
                assert row["tokenizer_cache_hits"] == 1
            else:
                assert ("POST", "/tokenize") in observed
                assert row["tokenizer_cache_hits"] == 1  # the repeated base prompt
        else:
            assert row["linear_count_http_requests"] == len(observed)
            assert row["linear_count_calls"] == observed.count(("POST", "/apply-template"))
            assert row["linear_tokenizer_cache_hits"] > 0  # shares prompts with the binary pass
    assert trace.count == 0


async def test_a_failed_template_request_is_counted_but_is_not_a_cache_hit(tmp_path):
    fake = fake_llama_server(served=Served())
    fail = False

    async def handler(request):
        if fail and request.url.path == "/apply-template":
            return httpx.Response(503, json={"error": {"message": "synthetic render failure"}})
        return await fake(request)

    async with serving(tmp_path, detecting_binding(), handler) as (controller, trace, _):
        await controller.prepare("local")
        fail = True
        before = len(trace.requests)
        [record] = [r async for r in run_harness(controller, "local", ARM_WEB_ON, QUESTIONS[:1])]
    assert record["status"] == "refused" and record["dispatches"] == 0
    assert [path for _, path in trace.requests[before:]] == ["/props", "/apply-template"]
    assert (record["count_calls"], record["count_http_requests"], record["tokenizer_cache_hits"]) == (1, 1, 0)


async def test_the_probe_generates_nothing_and_counts_logarithmically(tmp_path):
    adapter, t = fixture_adapter()
    await adapter.prepare()
    counting = await check_counting(adapter)
    header = probe_header(adapter, run_id="probe_x", repo_root=REPO, identity=None, counting=counting, sizes=PROBE_SIZES)
    records = [r async for r in run_probe(adapter)]
    assert t.count == 0 and not any(path.endswith("/chat/completions") for _, path in t.requests)
    assert (header["counting"]["method"], header["record"]) == ("llama_server_tokenize", "probe_run")
    assert header["context_policy"]["working_limit_tokens"] == 4096
    assert "preflight and earlier passes can supply hits" in header["note"] and "count_cache" not in header
    probes = [r for r in records if r["record"] == "probe"]
    assert [p["exchanges"] for p in probes] == list(PROBE_SIZES)
    for p in probes:
        n = p["exchanges"]
        assert p["count_calls"] <= math.ceil(math.log2(n + 1)) + 1, (n, p["count_calls"])
        assert p["tokenizer_cache_hits"] == 0  # named fixture binding has no cache identity
        assert p["exchanges_kept"] + p["left_out"] == n and p["input_count"]["method"] == "llama_server_tokenize"
    assert probes[-1]["left_out"] > 0  # 80 synthetic exchanges do not fit the fixture allowance
    [check] = [r for r in records if r["record"] == "monotonicity"]
    assert check["exchanges"] == 80 and check["agree"] is True and check["binary_k"] == check["linear_k"]
    assert check["linear_count_calls"] == check["linear_k"] + 1  # the linear loop counts every k up to the first miss
    # prepare()'s probe count, check_counting's count, the probes, then the linear loop: nothing else counted
    assert sum(p["count_calls"] for p in probes) == t.requests.count(("POST", "/apply-template")) - 2 - check[
        "linear_count_calls"]


async def test_the_probe_runs_on_a_live_llama_server_binding(llama_provider):
    """Live with --binding=<name> (needs [llama_server] and context limits): zero generations, zero searches,
    counts within the logarithmic bound. The numbers it prints are not kept; the `probe` command keeps them."""
    adapter = llama_provider.adapter
    await adapter.prepare()
    try:
        adapter.binding.context_policy()
    except ConfigError as exc:
        pytest.skip(str(exc))
    before = len(llama_provider.transport.requests)
    sizes = (0, 5, 20)
    records = [r async for r in run_probe(adapter, sizes=sizes)]
    observed = llama_provider.transport.requests[before:]
    assert not any(path.endswith("/chat/completions") for _, path in observed)
    probes = [r for r in records if r["record"] == "probe"]
    assert [p["exchanges"] for p in probes] == list(sizes)
    assert all(p["count_calls"] <= math.ceil(math.log2(p["exchanges"] + 1)) + 1 for p in probes)
    [check] = [r for r in records if r["record"] == "monotonicity"]
    assert sum(p["count_http_requests"] for p in probes) + check["linear_count_http_requests"] == len(observed)
    assert isinstance(check["agree"], bool)  # a disagreement is a result, recorded, not a failure here


async def test_the_probe_records_a_disagreement_with_the_linear_loop_instead_of_hiding_it():
    binding = make_binding("fixture", execution={"soft_limit_tokens": 4000})
    over = binding.context_policy().soft_input_allowance + 1

    async def non_monotone(messages):  # exactly five messages (two exchanges) count as too long; the rest do not
        estimate = utf8_bytes_estimate(messages)
        return TokenCount(over, "fake", estimate.exactness) if len(messages) == 5 else estimate

    fake = SimpleNamespace(binding=binding, count_input=non_monotone)
    records = [r async for r in run_probe(fake, sizes=(5,))]
    [check] = [r for r in records if r["record"] == "monotonicity"]
    assert (check["binary_k"], check["linear_k"], check["agree"]) == (5, 1, False)
    assert records[0]["count_http_requests"] is None and check["linear_tokenizer_cache_hits"] is None


async def test_the_probe_refuses_unavailable_counting():
    async def unavailable(messages):
        return TokenCount.unavailable("no counter")

    fake = SimpleNamespace(binding=make_binding(), count_input=unavailable)
    with pytest.raises(ConfigError, match="unavailable"):
        await check_counting(fake)


def test_synthetic_history_is_fixed_and_distinct():
    history = synthetic_history(8)
    assert len(history) == 8 and len({u.content for u, _ in history}) == 8
    assert history[0][0].content.startswith("(1) ") and history[4][0].content.startswith("(5) ")


# --- reports ------------------------------------------------------------------------------------------


async def test_reports_summarize_timing_and_compare_keeps_model_files_apart(tmp_path):
    binding = make_binding("hosted", execution=ALLOWANCES)
    async with serving(tmp_path, binding, fake_chat_server(reply=scripted)) as (controller, _, _):
        records = [r async for r in run_harness(controller, "hosted", ARM_WEB_ON, QUESTIONS)]
    t = timing_summary(records)
    assert set(t) >= {"admission_s", "counting_s", "generation_s", "first_visible_text_s", "count_calls",
                      "count_http_requests", "tokenizer_cache_hits"}
    assert (t["dispatches_max"], t["searched_then_refused"]) == (1, 0)
    t15 = {*t, "dispatches"}
    assert timing_summary([{k: v for k, v in r.items() if k not in t15} for r in records]) == {}  # pre-T15 items

    a = write_run(tmp_path, records)
    legacy_fields = {"first_visible_text_s": "first_token_s", "count_calls": "count_requests"}
    legacy = [{legacy_fields.get(k, k): v for k, v in row.items()
               if k not in {"count_http_requests", "tokenizer_cache_hits"}} for row in records]
    old_timing = timing_summary(legacy)
    assert old_timing["first_visible_text_s"] == t["first_visible_text_s"] and old_timing["count_calls"] == t["count_calls"]
    assert "count_http_requests" not in old_timing and "tokenizer_cache_hits" not in old_timing
    b = write_run(tmp_path, legacy, run_id="evalrun_0000000000bbbbbbbb")
    for path, file in ((a, "A-Q4_K_M.gguf"), (b, "B-Q5_K_M.gguf")):  # as detecting runs on two files would record
        lines = path.read_text().splitlines()
        header = json.loads(lines[0])
        header["model"] = {"file": file, "capacity": 8192, "read_at": "t"}
        path.write_text("\n".join([json.dumps(header), *lines[1:]]) + "\n")
    ja, jb = judged(a), judged(b, label="incorrect")
    out = tmp_path / "compare.md"
    assert main(["compare", str(ja), str(jb), "--out", str(out)]) == 0
    text = out.read_text()
    assert "| Rate | A-Q4_K_M.gguf web_on aaaaaaaa | B-Q5_K_M.gguf web_on bbbbbbbb |" in text
    assert "- **Differs — model file:** " in text and "no rate here combines two models" in text
    assert "| Dispatches per turn (max) | 1 | 1 |" in text and "| Searched, then refused | 0 | 0 |" in text
    assert "| Median admission_s | " in text
    assert "| Time to first visible text | " in text
    assert "| Counting HTTP requests per turn | 0.0 (max 0, n=2) | — |" in text
    assert "| Tokenizer cache hits per turn | 0.0 (max 0, n=2) | — |" in text

    assert main(["report", str(ja)]) == 0
    report = ja.with_name(ja.name.removesuffix(".judged.jsonl") + ".report.md").read_text()
    assert "— A-Q4_K_M.gguf" in report.splitlines()[0] and "## Timing" in report
    assert "| Dispatches per turn (max) | 1 |" in report and "| Counter calls per turn | " in report
    assert "| Time to first visible text | " in report and "Time to first token" not in report


async def test_the_probe_report_renders_the_table_and_the_check(tmp_path):
    adapter, _ = fixture_adapter()
    await adapter.prepare()
    header = probe_header(adapter, run_id="probe_x", repo_root=REPO, identity=None,
                          counting=await check_counting(adapter), sizes=(10, 80))
    records = [r async for r in run_probe(adapter, sizes=(10, 80))]
    path = tmp_path / "probe.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in [header, *records]) + "\n")
    assert main(["probe-report", str(path)]) == 0
    text = (tmp_path / "probe.report.md").read_text()
    assert text == render_probe(header, records)
    assert "| Exchanges | Counter calls | Counting HTTP requests | Tokenizer cache hits |" in text and "| 80 |" in text
    assert "## Monotonicity check" in text and "**agree**" in text
    assert "Packing time at 80 exchanges over 10 exchanges" in text
    legacy_fields = {"count_calls": "count_requests", "linear_count_calls": "linear_count_requests"}
    legacy = [{legacy_fields.get(k, k): v for k, v in row.items()
               if not k.endswith(("count_http_requests", "tokenizer_cache_hits"))} for row in records]
    old_text = render_probe({**header, "count_cache": "cold counts", "note": "two HTTP requests each"}, legacy)
    assert "HTTP requests and tokenizer cache hits were not recorded" in old_text
    assert "cold counts" not in old_text and "two HTTP requests each" not in old_text
    assert f"| 10 | {records[0]['count_calls']} | — | — |" in old_text
    assert main(["probe-report", str(path)]) == 2  # never overwrites
    bad = tmp_path / "run.jsonl"
    bad.write_text(json.dumps({"record": "run"}) + "\n")
    assert main(["probe-report", str(bad)]) == 2
