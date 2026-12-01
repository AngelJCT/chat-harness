"""tools/continue_probe.py (T51b Step 0) on fixture transports only.

The server is the synthetic llama-server in support.py with scripted replies; nothing here is a measurement of
llama-server or of any model.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from chat_harness.config import HarnessConfig, LamqModelsSettings, LocalModelsSettings, MlxModelsSettings
from chat_harness.local_models import LocalModels, scan
from support import Served, chunk, fake_llama_server, make_binding, sse, transport

_TOOL = Path(__file__).resolve().parent.parent / "tools" / "continue_probe.py"
_spec = importlib.util.spec_from_file_location("continue_probe", _TOOL)
continue_probe = importlib.util.module_from_spec(_spec)
sys.modules["continue_probe"] = continue_probe
_spec.loader.exec_module(continue_probe)

pytestmark = pytest.mark.anyio

NATIVE = "http://fixture.invalid"
DETECT = {"model_id": None, "context_limit_tokens": None, "context_limit_source": None, "detect": True}
BANNED = ("ms", "per_second", "duration", "seconds", "elapsed")
PARTIAL = "\n".join(str(n) for n in range(1, 13)) + "\n1"  # synthetic: cut inside "13"


# ------------------------------------------------------------------ the join

@pytest.mark.parametrize(("partial", "continuation", "expected"), [
    ("1\n2\n3\n", "4\n5\n6\n", {"join_clean": True, "first_number_in_continuation": 4}),
    ("11\n12\n1", "3\n14\n", {"join_clean": True, "first_number_in_continuation": 13,
                              "partial_ends_mid_line": True, "last_number_in_partial": 12}),
    ("1\n2\n3", "\n4\n5", {"join_clean": True, "first_number_in_continuation": 3}),
    ("1\n2\n3\n", "Sure, continuing:\n4\n5\n", {"join_clean": False, "preface": True,
                                                "text_before_first_number": "Sure, continuing:\n"}),
    ("1\n2\n3\n", "2\n3\n4\n", {"join_clean": False, "repeated_numbers": [2, 3]}),
    ("1\n2\n3\n", "6\n7\n", {"join_clean": False, "skipped_numbers": [4, 5], "skipped_count": 2}),
    ("1\n2\n3", "4\n5\n", {"join_clean": False, "first_number_in_continuation": 34}),  # joined literally: "34"
    ("1\n2\n3\n", "\n4\n", {"join_clean": False, "blank_lines": 1}),
    ("1\n2\n3\n", "four\nfive\n", {"join_clean": None, "readable": False}),
    ("1\n2\n3\n", "4\nfive\n", {"join_clean": None, "readable": False}),
    ("1\n2\n3\n", "", {"join_clean": None}),
    ("one\ntwo\n", "3\n", {"join_clean": None, "last_number_in_partial": None}),
])
def test_join_reading(partial: str, continuation: str, expected: dict[str, Any]) -> None:
    reading = continue_probe.read_join(partial, continuation)
    assert {k: reading[k] for k in expected} == expected


def test_a_continuation_cut_at_its_cap_leaves_its_last_line_unread() -> None:
    # "1" may be the start of "10": read as written it would look like a repeat of 1.
    reading = continue_probe.read_join("1\n2\n3\n", "4\n5\n6\n7\n8\n9\n1", continuation_cut=True)
    assert reading["join_clean"] is True and reading["unread_last_line"] == "1"
    assert continue_probe.read_join("1\n2\n3\n", "4\n5\n6\n7\n8\n9\n1")["join_clean"] is False


@pytest.mark.parametrize(("suffix", "clean"), [
    ("3\n9", False), ("3\n4", True), ("9", False), ("3", True), ("3\n\n4", False), ("3\nextra", False),
])
def test_capped_tail_must_still_be_possible(suffix, clean):
    assert continue_probe.read_join("1\n2\n", suffix, continuation_cut=True)["join_clean"] is clean


# ------------------------------------------------------------------- the file

def test_the_record_never_overwrites(tmp_path: Path) -> None:
    out = tmp_path / "measurements" / "probe.json"
    first = continue_probe.write_record({"n": 1}, out, numbered=True)
    second = continue_probe.write_record({"n": 2}, out, numbered=True)
    assert (first, second) == (out, out.with_name("probe-2.json"))
    with pytest.raises(FileExistsError):
        continue_probe.write_record({"n": 3}, out, numbered=False)
    assert json.loads(out.read_text(encoding="utf-8")) == {"n": 1}


def test_out_that_exists_is_refused_before_anything_starts(tmp_path: Path) -> None:
    out = tmp_path / "exists.json"
    out.write_text("kept", encoding="utf-8")
    code = continue_probe.main(["--model", "x", "--launch", "row", "--config", str(tmp_path / "none.toml"),
                                "--out", str(out)])
    assert code == 1 and out.read_text(encoding="utf-8") == "kept"


def test_default_name_carries_model_stem_and_launch() -> None:
    path = continue_probe.default_out(Path("/repo"), "/models/a/Fixture-8B-Q8_0.gguf", "config", dt.date(2026, 1, 2))
    assert path == Path("/repo/measurements/2026-01-02-continue-probe-Fixture-8B-Q8_0-config.json")


# -------------------------------------------------------------- the steps

def scripted(*, form_a: str = "3\n14\n15\n", form_b: str = "14\n15\n", cut: str = PARTIAL,
             cut_finish: str = "length", refuse_form_a: bool = False, offset: int = 0, timings: bool = True):
    """The synthetic llama-server, with replies chosen by the request's last message. Timings carry synthetic
    duration and speed fields, which the record must leave out."""

    def reply(body: dict) -> str:
        last = body["messages"][-1]
        if last["role"] == "assistant":
            return form_a
        if last["content"] == continue_probe.CONTINUE:
            return form_b
        return cut

    inner = fake_llama_server(reply=reply, offset=offset, served=Served(), timings=timings,
                              timings_more={"prompt_ms": 1.5, "predicted_per_second": 9.0},
                              props={"default_generation_settings": {
                                  "n_ctx": 8192, "params": {"temperature": 0.8, "t_max_predict_ms": -1}}})

    async def handler(request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith("/chat/completions"):
            return await inner(request)
        body = json.loads(request.content)
        if refuse_form_a and body["messages"][-1]["role"] == "assistant":
            return httpx.Response(400, json={"error": {"message": "fixture: prefill refused"}})
        response = await inner(request)
        content = response.content
        if body["messages"][-1]["role"] == "user" and body["messages"][-1]["content"] == continue_probe.PROMPT:
            content = content.replace(b'"finish_reason": "stop"', f'"finish_reason": "{cut_finish}"'.encode())
        thinking = sse(chunk(reasoning_content="synthetic thought"))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=thinking + content)

    return handler


async def run_probe(handler, *, repeat: int = 2, api_key: str | None = None) -> tuple[dict[str, Any], Any]:
    t = transport(handler)
    binding = make_binding("local", model=DETECT, llama_server={"base_url": NATIVE},
                           connection={"api_key_env": "FIXTURE_KEY" if api_key else None})
    adapter = continue_probe.make_adapter(binding, transport=t, environ={"FIXTURE_KEY": api_key} if api_key else {})
    result = await continue_probe.probe(adapter, cap=64, continue_cap=96, repeat=repeat)
    record = continue_probe.build_record(result, launch={"launch": "row", "argv": ["llama-server"]}, cap=64,
                                         continue_cap=96, repeat=repeat, today=dt.date(2026, 1, 2))
    return record, t


def keys(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [*value, *(k for v in value.values() for k in keys(v))]
    if isinstance(value, list):
        return [k for v in value for k in keys(v)]
    return []


def verdicts(record: dict) -> list[str]:
    return [line["verdict"] for line in record["lines"]]


async def test_probe_records_counts_joins_and_five_lines() -> None:
    record, t = await run_probe(scripted())
    assert len(record["lines"]) == 5
    assert verdicts(record) == ["held", "held", "held", "held", "failed"]  # form B's "14" joins "…\n1" as "114"
    assert t.count == 1 + 2 + 2  # one request per step, no retries

    assert record["cut_off"]["partial_source"] == "cut_off" and record["partial"]["text"] == PARTIAL
    form_a = record["form_a"][0]
    assert form_a["request"]["messages"][-1] == {"role": "assistant", "content": PARTIAL}
    assert form_a["request"]["body_other_fields"]["max_tokens"] == 96
    assert form_a["harness_count"]["method"] == "llama_server_tokenize"
    assert form_a["harness_count"]["value"] == form_a["reported"]["server_input_total"]
    assert form_a["count_equals_server_total"] is True
    counts = form_a["server_counts"]
    assert {"i_rendered_with_final_assistant", "ii_base_plus_partial", "iii_joined_string"} <= set(counts)
    assert counts["i_rendered_with_final_assistant"]["value"] == form_a["harness_count"]["value"]
    assert counts["rendering_tail"].endswith("<|im_start|>assistant\n")
    assert form_a["reported"]["reasoning_text"] == "synthetic thought"
    assert form_a["reported"]["reasoning_chars"] == len("synthetic thought")
    assert set(form_a["reported"]["timings"]) == {"prompt_n", "cache_n", "predicted_n"}
    assert form_a["join"]["join_clean"] is True and form_a["join"]["first_number_in_continuation"] == 13
    assert "server_counts" not in record["form_b"][0]

    settings = {row["setting"]: row["value"] for row in record["identity"]["default_generation_settings"]}
    assert settings["params.temperature"] == 0.8 and "params.t_max_predict_ms" not in settings
    assert record["identity"]["chat_template"]["length_chars"] == len("{{ fixture }}")
    assert record["identity"]["model_identity"]["model_path"]
    assert record["written_by"]["tool"] == "tools/continue_probe.py"
    assert not [k for k in keys(record) if any(b in k for b in BANNED)]
    assert "prompt_ms" not in json.dumps(record) and "per_second" not in json.dumps(record)


async def test_native_diagnostics_share_the_binding_authentication():
    secret = "synthetic-binding-key"
    handler = scripted()

    async def requires_key(request):
        if request.headers.get("Authorization") != f"Bearer {secret}":
            return httpx.Response(401)
        return await handler(request)

    record, _ = await run_probe(requires_key, repeat=1, api_key=secret)
    form = record["form_a"][0]
    assert form["count_equals_server_total"] is True
    counts = form["server_counts"]
    assert counts["i_rendered_with_final_assistant"]["value"] == form["harness_count"]["value"]
    assert counts["ii_base_plus_partial"]["value"] is not None
    assert counts["iii_joined_string"]["value"] is not None
    assert secret not in json.dumps(record)


async def test_native_diagnostic_errors_keep_the_binding_key_out_of_the_record():
    secret = "synthetic-binding-key"
    handler = scripted()

    async def failed_tokenize(request):
        if request.url.path == "/tokenize" and not json.loads(request.content)["add_special"]:
            return httpx.Response(400, json={"error": {"message": f"fixture refused {secret}"}})
        return await handler(request)

    record, _ = await run_probe(failed_tokenize, repeat=1, api_key=secret)
    failed = record["form_a"][0]["server_counts"]["ii_base_plus_partial"]
    assert failed["value"] is None and "400" in failed["error"]["message"]
    assert secret not in json.dumps(record)


@pytest.mark.parametrize("offset", [-1, 1])
async def test_a_count_the_server_contradicts_fails_its_lines(offset) -> None:
    record, _ = await run_probe(scripted(offset=offset), repeat=1)
    assert verdicts(record)[1] == "failed" and verdicts(record)[3] == "failed"
    assert record["form_a"][0]["count_equals_server_total"] is False


async def test_a_completed_response_without_a_server_total_cannot_pass_counting():
    record, _ = await run_probe(scripted(timings=False), repeat=1)
    form = record["form_a"][0]
    assert form["reported"]["status"] == "completed" and form["reported"]["server_input_total"] is None
    assert form["count_equals_server_total"] is None and verdicts(record)[1] == "not seen"


async def test_a_refused_form_a_is_recorded_and_the_run_goes_on() -> None:
    record, t = await run_probe(scripted(refuse_form_a=True), repeat=2)
    assert verdicts(record)[1:3] == ["not seen", "not seen"]
    assert record["form_a"][0]["reported"]["status"] == "failed"
    assert record["form_a"][0]["reported"]["error"]["http_status"] == 400
    assert record["form_a"][0]["count_equals_server_total"] is None
    assert len(record["form_b"]) == 2 and t.count == 1 + 2 + 2


async def test_no_length_finish_uses_the_fallback_partial() -> None:
    record, _ = await run_probe(scripted(cut="1\n2\n", cut_finish="stop", form_a="\n14\n"), repeat=1)
    assert verdicts(record)[0] == "failed"
    assert record["partial"] == {"text": continue_probe.FALLBACK_PARTIAL, "partial_source": "fallback"}
    assert record["cut_off"]["partial_note"]
    assert record["form_a"][0]["request"]["messages"][-1]["content"] == continue_probe.FALLBACK_PARTIAL
    assert record["form_a"][0]["join"]["join_clean"] is True  # "…\n13" then "\n14"


async def test_probe_on_the_llama_provider(llama_provider) -> None:
    """Opt-in live check: one cutoff and one request per form."""
    adapter = llama_provider.adapter
    result = await continue_probe.probe(adapter, cap=64, continue_cap=96, repeat=1)
    assert len(result["lines"]) == 5
    assert result["form_a"][0]["harness_count"]["method"]
    assert result["form_a"][0]["count_equals_server_total"] is True


# ------------------------------------------------------------------ launch

async def test_a_server_already_answering_is_refused_and_nothing_is_started(tmp_path: Path) -> None:
    root = tmp_path / "models"
    root.mkdir()
    (root / "Fixture-Q4_K_M.gguf").write_bytes(b"GGUF" + bytes(60))  # synthetic bytes
    settings = LocalModelsSettings.model_validate({
        "binding": "local", "folders": [str(root)], "executable": sys.executable,
        "args": ["--host", "127.0.0.1", "--port", "8080"], "startup_deadline_s": 5, "stop_deadline_s": 5})
    binding = make_binding("local", model=DETECT, connection={"base_url": "http://127.0.0.1:8080/v1"},
                           llama_server={"base_url": "http://127.0.0.1:8080"})

    async def spawn(argv, fd):
        raise AssertionError("nothing may be started")

    models = LocalModels(settings, binding, data_dir=tmp_path / "data", spawn=spawn,
                         transport=httpx.MockTransport(fake_llama_server()))
    model = scan([str(root)])[0][0]
    with pytest.raises(continue_probe.LoadRefused, match="answers at"):
        await continue_probe.start_server(models, model, print)


@pytest.fixture
def probe_launch(tmp_path, monkeypatch):
    folder = tmp_path / "models"
    folder.mkdir()
    gguf = folder / "Synthetic.gguf"
    gguf.write_bytes(b"GGUF" + bytes(60))
    bindings, launchers = {}, {}
    for name, port, cls in [("local", 8080, LocalModelsSettings), ("mlx", 8081, MlxModelsSettings),
                            ("lamq", 8082, LamqModelsSettings)]:
        url = f"http://127.0.0.1:{port}"
        profile = ({"model": DETECT, "llama_server": {"base_url": url}} if name == "local" else
                   {"mlx": {"runtime": name, "model_folder": str(folder / name)}})
        bindings[name] = make_binding(name, connection={"base_url": url + "/v1"},
                                      capabilities={"stream_usage": "supported"}, **profile)
        launchers[name + "_models"] = cls(binding=name, folders=[str(folder)], executable=sys.executable,
                                          args=["--host", "127.0.0.1", "--port", str(port)],
                                          startup_deadline_s=5, stop_deadline_s=5)
    config = HarnessConfig(bindings=bindings, **launchers)
    monkeypatch.setattr(continue_probe, "load_config", lambda _: config)
    args = continue_probe._parse(["--model", gguf.name, "--launch", "row", "--data-dir", str(tmp_path / "data")])
    return config, args


@pytest.mark.parametrize("flags", [
    ["--api-key", "synthetic-secret"], ["--api-key=synthetic-secret"],
    ["--hf-token", "synthetic-secret"], ["-hft=synthetic-secret"],
])
async def test_inline_credentials_refused_before_record_or_launch(tmp_path, probe_launch, flags):
    config, args = probe_launch
    config.local_models.args.extend(flags)
    out = tmp_path / "result.json"
    with pytest.raises(continue_probe.ProbeRefused, match="inline credential") as refused:
        await continue_probe._run(args, out)
    assert "synthetic-secret" not in str(refused.value)
    assert not args.data_dir.exists() and not out.exists()


@pytest.mark.parametrize("active", ["mlx", "lamq"])
async def test_probe_refuses_an_active_peer_under_the_shared_lock(tmp_path, monkeypatch, probe_launch, active):
    config, args = probe_launch
    panel = LocalModels(config.mlx_models, config.binding("mlx"), data_dir=args.data_dir)
    checked = []

    async def serving(launcher):
        # A panel process using this directory cannot switch during the checks and spawn.
        with pytest.raises(continue_probe.LoadRefused, match="another process is switching"):
            with panel.switch_lock():
                pass
        checked.append(launcher.runtime)
        return launcher.runtime == active, None

    async def unexpected(*args, **kwargs):
        pytest.fail("a refusal must not start or stop a runtime")

    monkeypatch.setattr(LocalModels, "probe", serving)
    monkeypatch.setattr(LocalModels, "_start", unexpected)
    monkeypatch.setattr(LocalModels, "_stop_owned", unexpected)
    out = tmp_path / "result.json"
    with panel.switch_lock(), pytest.raises(continue_probe.LoadRefused, match="another process is switching"):
        await continue_probe._run(args, out)
    assert not checked
    with pytest.raises(continue_probe.LoadRefused, match="answers at"):
        await continue_probe._run(args, out)
    assert active in checked and not out.exists()
