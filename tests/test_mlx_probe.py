"""tools/mlx_probe.py (T47 Step 0) against synthetic servers and folders.

The fake server follows the documented mlx_lm.server shape only; nothing here
is a measurement of the real server.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import sys
from pathlib import Path

import httpx
import pytest

_TOOL = Path(__file__).resolve().parent.parent / "tools" / "mlx_probe.py"
_spec = importlib.util.spec_from_file_location("mlx_probe", _TOOL)
mlx_probe = importlib.util.module_from_spec(_spec)
sys.modules["mlx_probe"] = mlx_probe
_spec.loader.exec_module(mlx_probe)

BASE = "http://127.0.0.1:8081"
FINGERPRINT = "synthetic-fingerprint"
STEPS = ["health", "models", "answer", "stream_usage", "stream_follow_up",
         "stream_no_options", "thinking_off", "thinking_on", "cap"]


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "models" / "synthetic-mlx"
    path.mkdir(parents=True)
    (path / "config.json").write_text(json.dumps({
        "architectures": ["SyntheticForCausalLM"],
        "model_type": "synthetic",
        "quantization": {"group_size": 64, "bits": 4},
        "text_config": {"max_position_embeddings": 4096},
        "vision_config": {},
    }), encoding="utf-8")
    (path / "tokenizer.json").write_text('{"model": {"vocab": {}}}', encoding="utf-8")
    (path / "chat_template.jinja").write_text("{{ messages }}", encoding="utf-8")
    weights = path / "model-00001-of-00001.safetensors"
    weights.write_bytes(b"\0" * 100)
    weights.chmod(0)  # unreadable by design: the probe must never open it
    yield path
    weights.chmod(0o600)


def _sse(chunks: list[dict], *, done: bool = True) -> bytes:
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks]
    if done:
        lines.append("data: [DONE]\n\n")
    return "".join(lines).encode()


def fake_server(folder: Path, sent: list[httpx.Request]):
    model_path = str(folder)

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"object": "list",
                                             "data": [{"id": model_path, "object": "model", "created": 1}]})
        body = json.loads(request.content)
        if body["model"] != model_path:
            return httpx.Response(404, json={"error": "model not found"})
        messages = body["messages"]
        prompt_tokens = 10 * len(messages)
        base = {"id": "c1", "created": 1, "model": body["model"], "system_fingerprint": FINGERPRINT}
        if not body["stream"]:
            capped = body["max_tokens"] == 1
            return httpx.Response(200, json={
                **base, "object": "chat.completion",
                "choices": [{"index": 0, "finish_reason": "length" if capped else "stop",
                             "message": {"role": "assistant", "content": "One" if capped else "Blue."}}],
                "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": 1,
                          "total_tokens": prompt_tokens + 1},
            })
        chunk = {**base, "object": "chat.completion.chunk"}
        chunks = [{**chunk, "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]}]
        if (body.get("chat_template_kwargs") or {}).get("enable_thinking") is not False:
            for piece in ("Thinking ", "about colors."):
                chunks.append({**chunk, "choices": [{"index": 0, "delta": {"reasoning": piece},
                                                     "finish_reason": None}]})
        for piece in ("Gr", "een."):
            chunks.append({**chunk, "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]})
        chunks.append({**chunk, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        if (body.get("stream_options") or {}).get("include_usage"):
            usage = {"prompt_tokens": prompt_tokens, "completion_tokens": 3, "total_tokens": prompt_tokens + 3}
            if len(messages) == 4:
                usage["prompt_tokens_details"] = {"cached_tokens": 17}
            chunks.append({**chunk, "choices": [], "usage": usage})
        return httpx.Response(200, content=_sse(chunks), headers={"content-type": "text/event-stream"})

    return handler


def _run_main(folder: Path, out: Path, handler, *extra: str, base: str = BASE) -> int:
    argv = ["--base-url", base, "--model-folder", str(folder), "--read-timeout-s", "30",
            "--out", str(out), *extra]
    return mlx_probe.main(argv, transport=httpx.MockTransport(handler))


def _steps(record: dict) -> dict[str, dict]:
    return {s["step"]: s for s in record["steps"]}


def test_full_run_records_what_the_server_reported(folder, tmp_path):
    sent: list[httpx.Request] = []
    out = tmp_path / "probe.json"
    assert _run_main(folder, out, fake_server(folder, sent)) == 0
    record = json.loads(out.read_text(encoding="utf-8"))
    steps = _steps(record)
    assert [s["step"] for s in record["steps"]] == STEPS

    usage = steps["stream_usage"]["result"]
    assert len(usage["usage_seen"]) == 1
    assert usage["usage_seen"][0]["chunk_index"] == usage["data_chunks"] - 1
    assert usage["done_received"] is True
    assert steps["stream_no_options"]["result"]["usage_seen"] == []
    follow = steps["stream_follow_up"]["result"]["usage_seen"][0]["usage"]
    assert follow["prompt_tokens_details"] == {"cached_tokens": 17}

    assert steps["thinking_on"]["result"]["delta_text"]["reasoning"]["chars"] > 0
    assert "reasoning" not in steps["thinking_off"]["result"]["delta_text"]
    assert steps["thinking_off"]["result"]["delta_text"]["content"]["head"] == "Green."
    assert steps["cap"]["result"]["finish_reason"] == "length"
    assert steps["answer"]["result"]["finish_reason"] == "stop"
    assert steps["answer"]["result"]["system_fingerprint"] == FINGERPRINT
    assert steps["answer"]["result"]["model"] == str(folder)
    assert steps["stream_usage"]["result"]["models_seen"] == [str(folder)]
    assert steps["stream_usage"]["result"]["system_fingerprints_seen"] == [FINGERPRINT]
    assert steps["models"]["result"]["id_matches_folder_path"] is True

    posts = [json.loads(r.content) for r in sent if r.method == "POST"]
    assert posts and all(p["model"] == str(folder) for p in posts)
    # Every body is recorded as it was sent, in order, and nothing else is added.
    assert posts == [s["request"]["body"] for s in record["steps"] if s["request"]["method"] == "POST"]
    assert all("temperature" not in p and "seed" not in p for p in posts)
    assert "stream_options" not in steps["stream_no_options"]["request"]["body"]

    config = record["folder"]["config"]
    assert config["quantization_bits"] == 4 and config["has_vision_config"] is True
    assert config["text_config_max_position_embeddings"] == 4096


def test_missing_model_step_is_opt_in(folder, tmp_path):
    sent: list[httpx.Request] = []
    assert _run_main(folder, tmp_path / "a.json", fake_server(folder, sent)) == 0
    assert not any(b"chat-harness-mlx-probe" in r.content for r in sent)

    sent.clear()
    out = tmp_path / "b.json"
    assert _run_main(folder, out, fake_server(folder, sent), "--missing-model") == 0
    missing = [r for r in sent if r.method == "POST" and json.loads(r.content)["model"] == mlx_probe.MISSING_MODEL]
    assert len(missing) == 1
    step = _steps(json.loads(out.read_text(encoding="utf-8")))["missing_model"]
    assert step["status"] == 404 and step["error"]["type"] == "http_status"


def test_failing_steps_are_recorded_and_the_run_goes_on(folder, tmp_path):
    sent: list[httpx.Request] = []
    good = fake_server(folder, sent)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            sent.append(request)
            return httpx.Response(404, text="no such route")
        if request.content and json.loads(request.content).get("stream_options") and \
                len(json.loads(request.content)["messages"]) == 2 and \
                "chat_template_kwargs" not in json.loads(request.content):
            sent.append(request)
            return httpx.Response(500, text="internal boom")
        return good(request)

    out = tmp_path / "probe.json"
    assert _run_main(folder, out, handler) == 0
    steps = _steps(json.loads(out.read_text(encoding="utf-8")))
    assert list(steps) == STEPS
    assert steps["health"]["status"] == 404 and "no such route" in steps["health"]["error"]["body_head"]
    assert steps["stream_usage"]["status"] == 500
    assert steps["stream_usage"]["error"]["body_head"] == "internal boom"
    assert "result" not in steps["stream_usage"]
    for later in STEPS[4:]:
        assert steps[later]["status"] == 200 and "error" not in steps[later]


def test_non_json_answer_is_recorded(folder, tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>not json</html>")

    out = tmp_path / "probe.json"
    assert _run_main(folder, out, handler) == 0
    steps = _steps(json.loads(out.read_text(encoding="utf-8")))
    assert steps["answer"]["error"]["type"] == "not_json"
    assert steps["answer"]["error"]["body_head"] == "<html>not json</html>"


def test_malformed_stream_is_recorded_not_raised(folder, tmp_path):
    good = fake_server(folder, [])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.content and json.loads(request.content).get("stream"):
            chunk = {"model": str(folder), "choices": [{"delta": {"content": "Hi"}, "finish_reason": None}]}
            body = _sse([chunk], done=False) + b"data: not json at all\n\n"
            return httpx.Response(200, content=body)
        return good(request)

    out = tmp_path / "probe.json"
    assert _run_main(folder, out, handler) == 0
    result = _steps(json.loads(out.read_text(encoding="utf-8")))["stream_usage"]["result"]
    assert result["done_received"] is False
    assert result["data_chunks"] == 1
    assert result["non_json_data_lines"] == {"count": 1, "first_head": "not json at all"}
    assert result["delta_text"]["content"]["chars"] == 2


def test_server_extras_keep_their_last_value(folder, tmp_path):
    good = fake_server(folder, [])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.content and json.loads(request.content).get("stream"):
            base = {"id": "c1", "object": "chat.completion.chunk", "created": 1,
                    "model": str(folder), "system_fingerprint": FINGERPRINT}
            chunks = [
                {**base, "x_cache": {"hit": 1},
                 "choices": [{"index": 0, "delta": {"content": "Bl"}, "finish_reason": None}]},
                {**base, "choices": [{"index": 0, "delta": {"content": "ue."}, "finish_reason": "stop"}]},
                {**base, "x_cache": {"hit": 2}, "choices": [],
                 "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
            ]
            return httpx.Response(200, content=_sse(chunks))
        return good(request)

    out = tmp_path / "probe.json"
    assert _run_main(folder, out, handler) == 0
    result = _steps(json.loads(out.read_text(encoding="utf-8")))["stream_usage"]["result"]
    assert result["other_chunk_keys"] == {"x_cache": {"hit": 2}}


def test_inline_think_tag_is_flagged(folder, tmp_path):
    good = fake_server(folder, [])

    def handler(request: httpx.Request) -> httpx.Response:
        if not request.content:
            return good(request)
        body = json.loads(request.content)
        if body["stream"]:
            chunks = [{"model": str(folder), "choices": [{"delta": {"content": piece}, "finish_reason": None}]}
                      for piece in ("<thi", "nk>hm</think>Blue.")]
            return httpx.Response(200, content=_sse(chunks))
        return httpx.Response(200, json={
            "model": str(folder),
            "choices": [{"finish_reason": "stop",
                         "message": {"role": "assistant", "content": "<think>hm</think>Blue."}}],
        })

    out = tmp_path / "probe.json"
    assert _run_main(folder, out, handler) == 0
    steps = _steps(json.loads(out.read_text(encoding="utf-8")))
    assert steps["stream_usage"]["result"]["think_tag_in_text"] is True
    assert steps["answer"]["result"]["think_tag_in_text"] is True

    plain = tmp_path / "plain.json"
    assert _run_main(folder, plain, fake_server(folder, [])) == 0
    steps = _steps(json.loads(plain.read_text(encoding="utf-8")))
    assert steps["stream_usage"]["result"]["think_tag_in_text"] is False
    assert steps["answer"]["result"]["think_tag_in_text"] is False


def test_overlong_stream_line_stops_reading(folder, tmp_path):
    good = fake_server(folder, [])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.content and json.loads(request.content).get("stream"):
            return httpx.Response(200, content=b"data: " + b"x" * (mlx_probe.MAX_LINE_BYTES + 10) + b"\n\n")
        return good(request)

    out = tmp_path / "probe.json"
    assert _run_main(folder, out, handler) == 0
    result = _steps(json.loads(out.read_text(encoding="utf-8")))["stream_usage"]["result"]
    assert result["truncated"] is True
    assert result["non_json_data_lines"]["count"] == 0


def test_unreachable_server_writes_nothing(folder, tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    out = tmp_path / "probe.json"
    assert _run_main(folder, out, handler) != 0
    assert not out.exists()


@pytest.mark.parametrize("base", ["http://192.168.1.5:8081", "http://example.com:8081",
                                  "http://127.0.0.1:8081/v1"])
def test_non_loopback_or_non_root_url_is_refused_before_any_request(folder, tmp_path, base):
    sent: list[httpx.Request] = []
    out = tmp_path / "probe.json"
    assert _run_main(folder, out, fake_server(folder, sent), base=base) != 0
    assert sent == [] and not out.exists()
    with pytest.raises(mlx_probe.ProbeRefused):
        mlx_probe.run_probe(base, folder, read_timeout_s=30,
                            transport=httpx.MockTransport(fake_server(folder, sent)))
    assert sent == []


@pytest.mark.parametrize("base", ["http://localhost:8081", "http://[::1]:8081", "http://127.3.0.9:8081/"])
def test_loopback_forms_are_accepted(base):
    assert mlx_probe.check_base_url(base).startswith("http://")


def test_folder_without_config_is_refused_before_any_request(folder, tmp_path):
    (folder / "config.json").unlink()
    sent: list[httpx.Request] = []
    out = tmp_path / "probe.json"
    assert _run_main(folder, out, fake_server(folder, sent)) != 0
    assert sent == [] and not out.exists()


def test_existing_output_is_not_overwritten(folder, tmp_path):
    sent: list[httpx.Request] = []
    out = tmp_path / "probe.json"
    out.write_text("earlier run\n", encoding="utf-8")
    assert _run_main(folder, out, fake_server(folder, sent)) != 0
    assert out.read_text(encoding="utf-8") == "earlier run\n"
    assert sent == []


def test_default_output_path(tmp_path):
    path = mlx_probe.default_out_path(tmp_path, Path("/models/org/Some-Model-MLX"), dt.date(2026, 11, 22))
    assert path == tmp_path / "measurements" / "2026-11-22-mlx-probe-Some-Model-MLX.json"


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can read a mode-0 file")
def test_weights_are_never_hashed(folder, tmp_path):
    out = tmp_path / "probe.json"
    assert _run_main(folder, out, fake_server(folder, [])) == 0
    described = json.loads(out.read_text(encoding="utf-8"))["folder"]
    weights = [f for f in described["files"] if f["name"].endswith(".safetensors")]
    assert len(weights) == 1 and weights[0]["size_bytes"] == 100 and "error" not in weights[0]
    assert all(not name.endswith(".safetensors") for name in described["sha256"])
    assert isinstance(described["sha256"]["config.json"], str)
    assert described["sha256"]["tokenizer_config.json"] is None


def test_record_holds_no_timing_keys(folder, tmp_path):
    out = tmp_path / "probe.json"
    assert _run_main(folder, out, fake_server(folder, []), "--missing-model") == 0
    record = json.loads(out.read_text(encoding="utf-8"))
    banned = ("seconds", "duration", "elapsed", "_ms", "latency", "tokens_per")
    found: list[str] = []

    def walk(node, under_other: bool) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if not under_other and key != "read_timeout_s" and any(b in key.lower() for b in banned):
                    found.append(key)
                walk(value, under_other or key == "other_chunk_keys")
        elif isinstance(node, list):
            for item in node:
                walk(item, under_other)

    walk(record, False)
    assert found == []
