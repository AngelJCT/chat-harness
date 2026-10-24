#!/usr/bin/env python3
"""A bounded, stdlib-only rendered-token llama-server benchmark. No model management."""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import sys
import threading
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_SSE_EVENT_BYTES = 1024 * 1024
GENERATION_KEYS = {"temperature", "seed", "top_k", "top_p", "min_p", "stop", "json_schema", "grammar", "cache_prompt"}


class BenchError(Exception):
    pass


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else encoded(value)).hexdigest()


def read_json(path):
    with Path(path).open(encoding="utf-8") as handle:
        return json.load(handle)


def common_prefix(left, right):
    return next((i for i, (a, b) in enumerate(zip(left, right)) if a != b), min(len(left), len(right)))


def positive_int(value, name, ceiling=None):
    if type(value) is not int or value < 1 or (ceiling is not None and value > ceiling):
        raise BenchError(f"{name} must be a positive integer" + (f" <= {ceiling}" if ceiling else ""))
    return value


class Artifacts:
    def __init__(self, directory, secret=""):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=False)
        self.secret = secret

    def scrub(self, text):
        return text.replace(self.secret, "[REDACTED]") if self.secret else text

    def json(self, name, value):
        text = json.dumps(value, indent=2, ensure_ascii=False) + "\n"
        (self.directory / name).write_text(self.scrub(text), encoding="utf-8")

    def append(self, value):
        with (self.directory / "observations.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(self.scrub(encoded(value).decode("utf-8")) + "\n")


class Client:
    """No proxy discovery, redirects, retries, or implicit destinations."""

    def __init__(self, base_url, timeout, run_timeout, api_key=""):
        url = urlsplit(base_url)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise BenchError("base_url must be an explicit http(s) server URL")
        if url.username or url.password or url.query or url.fragment:
            raise BenchError("base_url must not contain credentials, query parameters, or a fragment")
        if url.path.rstrip("/").endswith("/v1"):
            raise BenchError("Use the server root URL, not a URL ending in /v1")
        self.url = url
        self.timeout = float(timeout)
        self.deadline = time.monotonic() + float(run_timeout)
        self.api_key = api_key

    @contextlib.contextmanager
    def response(self, path, payload=None):
        remaining = min(self.timeout, self.deadline - time.monotonic())
        if remaining <= 0:
            raise BenchError("Whole-run deadline exceeded")
        started = time.perf_counter()
        deadline = time.monotonic() + remaining
        cls = http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection
        conn = cls(self.url.hostname, self.url.port, timeout=remaining)
        timer = None
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        try:
            conn.connect()
            active_socket = conn.sock

            def abort():
                try:
                    active_socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            timer = threading.Timer(max(0.001, deadline - time.monotonic()), abort)
            timer.daemon = True
            timer.start()
            conn.request("POST" if payload is not None else "GET", self.url.path.rstrip("/") + path,
                         body=encoded(payload) if payload is not None else None, headers=headers)
            response = conn.getresponse()
            if not 200 <= response.status < 300:
                # Do not echo server bodies: they may contain reflected Authorization headers.
                raise BenchError(f"HTTP {response.status} from {path}; no redirect or retry performed")
            yield response, started
            if time.monotonic() > deadline:
                raise BenchError(f"Request deadline exceeded for {path}")
        except (OSError, http.client.HTTPException) as exc:
            if time.monotonic() >= deadline:
                raise BenchError(f"Request deadline exceeded for {path}; server cancellation is unverified") from exc
            raise BenchError(f"Transport failed for {path}: {type(exc).__name__}") from exc
        finally:
            if timer:
                timer.cancel()
            conn.close()

    def json(self, path, payload=None):
        with self.response(path, payload) as (response, _):
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise BenchError(f"Oversized JSON response from {path}")
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise BenchError(f"Invalid JSON response from {path}") from exc
        if not isinstance(value, dict) or value.get("error"):
            raise BenchError(f"Unexpected/error JSON response from {path}")
        return value


def sse_events(response):
    """Yield decoded SSE data; comments/heartbeats never become generated tokens."""
    pending = b""
    data_lines = []
    event_bytes = 0
    total = 0
    while True:
        chunk = response.read1(4096)
        if not chunk:
            if pending or data_lines:
                raise BenchError("SSE ended inside an event")
            return
        total += len(chunk)
        if total > MAX_RESPONSE_BYTES:
            raise BenchError("SSE response exceeded byte ceiling")
        pending += chunk
        if len(pending) > MAX_SSE_EVENT_BYTES:
            raise BenchError("SSE line exceeded byte ceiling")
        while b"\n" in pending:
            line, pending = pending.split(b"\n", 1)
            line = line.rstrip(b"\r")
            event_bytes += len(line)
            if event_bytes > MAX_SSE_EVENT_BYTES:
                raise BenchError("SSE event exceeded byte ceiling")
            if not line:
                if data_lines:
                    try:
                        yield b"\n".join(data_lines).decode("utf-8")
                    except UnicodeError as exc:
                        raise BenchError("Invalid UTF-8 SSE data") from exc
                data_lines = []
                event_bytes = 0
            elif line.startswith(b"data:"):
                data_lines.append(line[5:].removeprefix(b" "))


def generate(client, payload):
    result = {
        "status": "error", "first_sse_data_ms": None, "first_token_id_ms": None,
        "first_nonempty_content_ms": None, "first_nonwhitespace_content_ms": None,
        "total_ms": None, "content": "", "token_ids": [], "timings": None,
        "usage": None, "finish_reason": None, "native_tokens_cached_raw": None,
        "truncated": None, "terminal_event_received": False, "error": None,
    }
    started = time.perf_counter()
    try:
        with client.response("/completion", payload) as (response, started):
            if "text/event-stream" not in response.getheader("Content-Type", ""):
                raise BenchError("Expected text/event-stream from /completion")
            for raw in sse_events(response):
                elapsed = (time.perf_counter() - started) * 1000
                if raw.strip() == "[DONE]":
                    break
                try:
                    event = json.loads(raw)
                except ValueError as exc:
                    raise BenchError("Malformed JSON in SSE event") from exc
                if not isinstance(event, dict):
                    raise BenchError("SSE data must be an object")
                if result["first_sse_data_ms"] is None:
                    result["first_sse_data_ms"] = elapsed
                if event.get("error"):
                    raise BenchError("Server reported an SSE error (body withheld)")
                content = event.get("content", "")
                tokens = event.get("tokens", [])
                if not isinstance(content, str) or not isinstance(tokens, list):
                    raise BenchError("Unexpected native completion content/tokens format")
                if tokens and result["first_token_id_ms"] is None:
                    result["first_token_id_ms"] = elapsed
                if content and result["first_nonempty_content_ms"] is None:
                    result["first_nonempty_content_ms"] = elapsed
                if content.strip() and result["first_nonwhitespace_content_ms"] is None:
                    result["first_nonwhitespace_content_ms"] = elapsed
                result["content"] += content
                result["token_ids"].extend(tokens)
                if isinstance(event.get("timings"), dict):
                    result["timings"] = event["timings"]
                if isinstance(event.get("usage"), dict):
                    result["usage"] = event["usage"]
                if "tokens_cached" in event:
                    result["native_tokens_cached_raw"] = event["tokens_cached"]
                if "truncated" in event:
                    result["truncated"] = event["truncated"]
                if event.get("stop") is True:
                    result["terminal_event_received"] = True
                    result["finish_reason"] = event.get("stop_type")
                    break
            if not result["terminal_event_received"]:
                raise BenchError("Stream ended without the native stop event")
        result["status"] = "ok"
    except (BenchError, KeyboardInterrupt) as exc:
        result["error"] = "Interrupted by operator; server cancellation is unverified" if isinstance(exc, KeyboardInterrupt) else str(exc)
    finally:
        result["total_ms"] = (time.perf_counter() - started) * 1000
    return result


def prepare(client, case_id, case, prefix, config, artifacts, observed_capacity=None):
    if not isinstance(case.get("messages"), list) or not case["messages"]:
        raise BenchError(f"{case_id}: messages must be a nonempty list")
    messages = []
    for message in case["messages"]:
        if not isinstance(message, dict) or message.get("role") not in {"system", "user", "assistant"} or not isinstance(message.get("content"), str):
            raise BenchError(f"{case_id}: this text-only runner accepts system/user/assistant string messages")
        messages.append({"role": message["role"], "content": message["content"].replace("{{prefix}}", prefix)})
    options = config.get("template_options", {}) | case.get("template_options", {})
    if "messages" in options or "prompt" in options:
        raise BenchError("template_options cannot replace messages or prompt")
    template_request = options | {"messages": messages}
    prompt = client.json("/apply-template", template_request).get("prompt")
    if not isinstance(prompt, str) or not prompt:
        raise BenchError(f"{case_id}: /apply-template did not return a nonempty prompt")
    tokenization = {"content": prompt, "add_special": True, "parse_special": True, "with_pieces": False}
    tokens = client.json("/tokenize", tokenization).get("tokens")
    if not isinstance(tokens, list) or not tokens or any(type(t) is not int or t < 0 for t in tokens):
        raise BenchError(f"{case_id}: /tokenize did not return integer token IDs")
    generation = config.get("generation", {}) | case.get("generation", {})
    if set(generation) - GENERATION_KEYS:
        raise BenchError(f"{case_id}: unsupported generation keys: {sorted(set(generation) - GENERATION_KEYS)}")
    cap = config["output_tokens"]
    total = len(tokens) + cap + config["margin_tokens"]
    effective_limit = min(config["hard_total_tokens"], observed_capacity) if type(observed_capacity) is int and observed_capacity > 0 else config["hard_total_tokens"]
    metadata = {
        "case": case_id, "input_tokens": len(tokens), "input_token_sha256": digest(tokens),
        "rendered_prompt_sha256": digest(prompt.encode()), "reserved_output_tokens": cap,
        "margin_tokens": config["margin_tokens"], "admission_total_tokens": total,
        "hard_total_tokens": config["hard_total_tokens"], "effective_total_limit": effective_limit,
        "observed_slot_context_tokens": observed_capacity, "within_budget": total <= effective_limit,
        "template_request": template_request, "tokenization": {k: v for k, v in tokenization.items() if k != "content"},
        "generation": generation, "rendered_prompt": prompt, "input_token_ids": tokens,
    }
    artifacts.json(case_id + ".input.json", metadata)
    if not metadata["within_budget"]:
        raise BenchError(f"{case_id}: {len(tokens)} input + {cap} output + {config['margin_tokens']} margin exceeds {effective_limit}; reduce prefix repetitions or correct the runtime capacity")
    return metadata


def render_report(artifacts, manifest, rows, error=None):
    def number(value):
        return "unavailable" if value is None else (f"{value:.1f}" if isinstance(value, float) else str(value))
    lines = ["# Phase 0 benchmark observations", "", f"Mode: **{manifest['mode']}**. Sequence: **{manifest['sequence']}**.", "",
             "This is a rendered-token native `/completion` probe. It does not establish chat-API parity, answer quality, or overall hardware capacity.", "",
             f"Reset label: `{manifest['reset_label']}` — supplied by the operator; the runner did not reset or restart the server.", "",
             "Timing starts immediately before each generation HTTP request; preparation/token inspection is excluded. One observation per case does not establish p95 or a general speed ranking.", "",
             "| Case | Status | Input | Reused prefix | New prompt | Generated | First token ID ms | First text ms | Total ms |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in rows:
        timing = row.get("timings") or {}
        lines.append("| " + " | ".join([row["case"], row["status"], number(row["input_tokens"]), number(timing.get("cache_n")),
                    number(timing.get("prompt_n")), number(timing.get("predicted_n")), number(row.get("first_token_id_ms")),
                    number(row.get("first_nonempty_content_ms")), number(row.get("total_ms"))]) + " |")
    phases = manifest.get("reported_generation_phases", [])
    selected = [row for row in rows if not row.get("warmup") and row["case"] in phases]
    complete = len(selected) == len(phases) and bool(selected) and all(row["status"] == "ok" for row in selected)
    combined = sum(row["total_ms"] for row in selected) if complete else None
    first_text_wait = (sum(row["total_ms"] for row in selected[:-1]) + selected[-1]["first_nonempty_content_ms"]
                       if complete and selected[-1].get("first_nonempty_content_ms") is not None else None)
    manifest["generation_phase_comparison"] = {
        "phases": phases, "total_ms": combined, "final_phase_first_text_wait_ms": first_text_wait,
        "includes_preparation": False, "includes_warmup_or_seed": "chat_prefix" in phases,
    }
    lines += ["", "## Generation-phase comparison", "",
              f"Included phases: {', '.join(phases) or 'none'}. Combined completion wait: **{number(combined)} ms**. "
              f"Wait through earlier included phases to the final phase's first text: **{number(first_text_wait)} ms**.", "",
              "For the interleaved sequence these figures include the planner. Inspecting only the answer row would omit that work. These are sums of measured generation HTTP durations, not full user-turn latency: preparation, warmup, seed setup, and local bookkeeping are excluded."]
    lines += ["", "`first_token_id_ms` measures the first delivered token-ID event, not an internal GPU timestamp. `first_nonempty_content_ms` excludes empty/progress/comment events but may include whitespace or reasoning text. The JSON also records first nonwhitespace text.", "",
              "Cache reuse comes only from `timings.cache_n`; native `tokens_cached` is retained as raw metadata and is not treated as reused-prefix count.", "",
              "Generated outputs are saved, but follow-up histories are fixed fixtures rather than a replay of those outputs. Input-prefix overlap is not proof of a reusable runtime checkpoint.", "",
              "Warmup and the seed chat request disable prefix reuse. Zero reuse is confirmed only when the server reports cache_n = 0; this says nothing about cold model weights, OS caches, or retained auxiliary snapshots."]
    if manifest.get("warnings"):
        lines += ["", "## Limitations reported during this run", ""] + ["- " + item for item in manifest["warnings"]]
    if error:
        lines += ["", "## Incomplete run", "", error]
    (artifacts.directory / "report.md").write_text(artifacts.scrub("\n".join(lines) + "\n"), encoding="utf-8")


def execute(args):
    config = read_json(args.config)
    cases = read_json(args.cases)
    if args.base_url:
        config["base_url"] = args.base_url
    if args.prefix_repetitions is not None:
        config["prefix_repetitions"] = args.prefix_repetitions
    for key, maximum in (("prefix_repetitions", 512), ("output_tokens", 512), ("hard_total_tokens", 131072), ("margin_tokens", 8192), ("request_timeout_seconds", 300), ("run_timeout_seconds", 1800)):
        positive_int(config.get(key), key, maximum)
    env_name = config.get("api_key_env")
    if env_name is not None and (not isinstance(env_name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_name)):
        raise BenchError("api_key_env must be an environment-variable name or null")
    api_key = os.environ.get(env_name, "") if env_name else ""
    if env_name and not api_key:
        raise BenchError(f"Configured API-key environment variable {env_name} is empty")
    artifacts = Artifacts(args.output, api_key)
    manifest = {
        "schema_version": 1, "started_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "mode": args.command, "sequence": args.sequence, "reset_label": args.reset_label,
        "reset_verified": False, "measurement_path": "apply-template -> tokenize -> numeric /completion",
        "config": config, "operator_manifest": read_json(args.manifest),
        "runner_sha256": digest(Path(__file__).read_bytes()), "cases_sha256": digest(Path(args.cases).read_bytes()),
        "python_version": sys.version, "warnings": [], "completed": False,
    }
    rows = []
    error = None
    try:
        client = Client(config["base_url"], config["request_timeout_seconds"], config["run_timeout_seconds"], api_key)
        try:
            props = client.json("/props")
            manifest["server_observed"] = {
                "build_info": props.get("build_info"), "total_slots": props.get("total_slots"),
                "n_ctx_reported": (props.get("default_generation_settings") or {}).get("n_ctx"),
                "chat_template_sha256": digest(props["chat_template"].encode()) if isinstance(props.get("chat_template"), str) else None,
            }
            if props.get("total_slots") != 1:
                manifest["warnings"].append("A single server slot was not verified; other slots/clients may confound this run.")
            if type(manifest["server_observed"]["n_ctx_reported"]) is not int or manifest["server_observed"]["n_ctx_reported"] <= 0:
                manifest["warnings"].append("Runtime slot capacity was unavailable; admission uses the configured working limit only.")
        except BenchError as exc:
            manifest["server_observed"] = None
            manifest["warnings"].append(f"Server properties unavailable: {exc}")
        steps = cases.get("sequences", {}).get(args.sequence)
        if not isinstance(steps, list) or not steps or len(steps) > 8:
            raise BenchError("Select a defined sequence of 1–8 cases")
        if len(set(steps)) != len(steps):
            raise BenchError("Use distinct case IDs in a sequence, including when reusing identical message content")
        manifest["reported_generation_phases"] = cases.get("turn_phases", {}).get(args.sequence, steps)
        phases = manifest["reported_generation_phases"]
        if not isinstance(phases, list) or not phases or [step for step in steps if step in phases] != phases:
            raise BenchError("turn_phases must be an ordered, nonempty subset of the sequence")
        names = ["warmup"] + steps
        if any(not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name) for name in names):
            raise BenchError("Case IDs must be short lowercase identifiers")
        fixture_path = Path(args.cases).resolve().parent / cases["prefix_fixture"]
        fixture = fixture_path.read_text(encoding="utf-8")
        prefix = "\n\n".join(f"Synthetic block {i:03d}\n{fixture}" for i in range(1, config["prefix_repetitions"] + 1))
        manifest["prefix_fixture_sha256"] = digest(fixture.encode())
        manifest["expanded_prefix_sha256"] = digest(prefix.encode())
        prepared = {}
        observed_capacity = (manifest.get("server_observed") or {}).get("n_ctx_reported")
        for name in dict.fromkeys(names):
            prepared[name] = prepare(client, name, cases["requests"][name], prefix, config, artifacts, observed_capacity)
        artifacts.json("manifest.json", manifest)
        previous = None
        anchor = prepared[steps[0]]["input_token_ids"]
        for index, name in enumerate(names):
            item = prepared[name]
            row = {k: item[k] for k in ("case", "input_tokens", "input_token_sha256", "reserved_output_tokens", "admission_total_tokens")}
            row.update({"step": index, "warmup": index == 0,
                        "previous_case": previous[0] if previous else None,
                        "common_prefix_with_previous_input": common_prefix(previous[1], item["input_token_ids"]) if previous else None,
                        "common_prefix_with_anchor_input": common_prefix(anchor, item["input_token_ids"]) if index else None})
            if args.command == "run":
                payload = item["generation"] | {"prompt": item["input_token_ids"], "n_predict": config["output_tokens"], "stream": True, "return_tokens": True, "id_slot": 0}
                row.update(generate(client, payload))
                timing = row.get("timings") or {}
                known_input = timing.get("prompt_n"), timing.get("cache_n")
                row["server_input_count_matches"] = sum(known_input) == item["input_tokens"] if all(type(n) is int for n in known_input) else None
                row["zero_reuse_requested"] = item["generation"].get("cache_prompt") is False
                row["zero_reuse_confirmed"] = timing["cache_n"] == 0 if row["zero_reuse_requested"] and type(timing.get("cache_n")) is int else None
                if row["zero_reuse_requested"] and row["zero_reuse_confirmed"] is False:
                    row["status"] = "error"
                    row["error"] = f"{name}: cache_prompt=false but server reported nonzero cache_n; baseline rejected"
                elif row["zero_reuse_requested"] and row["zero_reuse_confirmed"] is None:
                    manifest["warnings"].append(f"{name}: zero prefix reuse requested but cache_n was unavailable; not verified.")
                if row["server_input_count_matches"] is False:
                    manifest["warnings"].append(f"{name}: server prompt/cache counts differ from submitted token count; investigate before using results.")
                if row.get("truncated") is True:
                    manifest["warnings"].append(f"{name}: server reported context truncation; this run does not validate admission.")
            else:
                row["status"] = "inspected_only"
            rows.append(row)
            artifacts.append(row)
            print(f"{name}: {row['status']}, input={row['input_tokens']}")
            previous = name, item["input_token_ids"]
            if row["status"] == "error":
                raise BenchError(row["error"])
        manifest["completed"] = True
    except (BenchError, KeyError, TypeError, ValueError, OSError, KeyboardInterrupt) as exc:
        error = "Interrupted by operator" if isinstance(exc, KeyboardInterrupt) else str(exc)
        manifest["error"] = error
    finally:
        manifest["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
        render_report(artifacts, manifest, rows, error)
        artifacts.json("manifest.json", manifest)
    if error:
        print(artifacts.scrub(error), file=sys.stderr)
    return 1 if error else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("inspect", "run"))
    parser.add_argument("--config", type=Path, default=ROOT / "config.example.json")
    parser.add_argument("--cases", type=Path, default=ROOT / "cases.json")
    parser.add_argument("--manifest", type=Path, default=ROOT / "manifest.example.json")
    parser.add_argument("--sequence", default="chat")
    parser.add_argument("--output", type=Path, required=True, help="A new directory; existing directories are never overwritten")
    parser.add_argument("--base-url", help="Explicit server root URL; overrides config")
    parser.add_argument("--prefix-repetitions", type=int)
    parser.add_argument("--reset-label", default="not_verified", choices=("not_verified", "operator_restarted", "operator_erased_live_slot"))
    try:
        return execute(parser.parse_args(argv))
    except (BenchError, ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
