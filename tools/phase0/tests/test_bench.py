"""Mock integration tests. These do not benchmark an LLM or a Mac."""

import contextlib
import http.server
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench


class MockServer:
    def __init__(self, mode="normal"):
        self.mode = mode
        self.requests = []
        state = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def reply(self, body, status=200):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                state.requests.append((self.path, None))
                if self.path == "/props":
                    self.reply({"build_info": "MOCK-NOT-A-MODEL", "total_slots": 1,
                                "default_generation_settings": {"n_ctx": 8192}, "chat_template": "mock-v1"})
                else:
                    self.reply({}, 404)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                state.requests.append((self.path, body))
                if self.path == "/apply-template":
                    if state.mode == "redirect":
                        self.send_response(302)
                        self.send_header("Location", "http://127.0.0.1:1/never-follow")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    self.reply({"prompt": "".join(f"<{m['role']}>{m['content']}\n" for m in body["messages"]) + "<assistant>"})
                elif self.path == "/tokenize":
                    self.reply({"tokens": [1] + [ord(c) + 2 for c in body["content"]]})
                elif self.path == "/completion":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.close_connection = True

                    def send(raw):
                        self.wfile.write(raw)
                        self.wfile.flush()

                    try:
                        send(b": heartbeat\r\n\r\n")
                        if state.mode == "stall":
                            for _ in range(20):
                                time.sleep(0.03)
                                send(b": still alive\n\n")
                            return
                        send(b'data: {"content":"","tokens":[]}\n\n')
                        time.sleep(0.005)
                        if state.mode == "sse_error":
                            send(b'data: {"error":{"message":"secret-token-must-not-leak"}}\n\n')
                            return
                        send(b'data: {"content":"","tokens":[21]}\n\n')
                        time.sleep(0.005)
                        send('data: {"content":\ndata: "ñ","tokens":[22]}\n\n'.encode())
                        if state.mode == "incomplete":
                            return
                        final = {"content": "", "tokens": [], "stop": True, "stop_type": "eos",
                                 "tokens_cached": len(body["prompt"]) + 2, "truncated": False}
                        if state.mode != "no_metrics":
                            cached = 0 if body.get("cache_prompt") is False else min(5, len(body["prompt"]))
                            if state.mode == "bad_zero_reuse":
                                cached = 1
                            final["timings"] = {"cache_n": cached, "prompt_n": len(body["prompt"]) - cached,
                                                "predicted_n": 2, "prompt_ms": 1.5, "predicted_ms": 4.0}
                        send(b"data: " + json.dumps(final).encode() + b"\n\n")
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                else:
                    self.reply({}, 404)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=1)


class IntegrationTests(unittest.TestCase):
    def run_cli(self, server, directory, sequence="chat", hard_limit=8192, command="run"):
        path = Path(directory)
        config = bench.read_json(bench.ROOT / "config.example.json")
        config.update(base_url=server.url, prefix_repetitions=1, hard_total_tokens=hard_limit,
                      margin_tokens=32, request_timeout_seconds=2, run_timeout_seconds=10)
        config_path = path / "config.json"
        config_path.write_text(json.dumps(config))
        output = path / "result"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = bench.main([command, "--config", str(config_path), "--sequence", sequence, "--output", str(output)])
        records = [json.loads(line) for line in (output / "observations.jsonl").read_text().splitlines()] if (output / "observations.jsonl").exists() else []
        return code, output, records

    def test_complete_interleaved_numeric_prompt_and_timings(self):
        with MockServer() as server, tempfile.TemporaryDirectory() as directory:
            code, output, rows = self.run_cli(server, directory, "interleaved")
            self.assertEqual(code, 0)
            self.assertEqual([r["case"] for r in rows], ["warmup", "chat_prefix", "planner", "followup"])
            self.assertTrue(all(r["server_input_count_matches"] for r in rows))
            self.assertTrue(rows[1]["zero_reuse_confirmed"])
            target = rows[-1]
            self.assertLess(target["first_sse_data_ms"], target["first_token_id_ms"])
            self.assertLess(target["first_token_id_ms"], target["first_nonempty_content_ms"])
            self.assertEqual(target["content"], "ñ")
            self.assertEqual(target["timings"]["cache_n"], 5)
            self.assertNotEqual(target["native_tokens_cached_raw"], 5)
            inputs = bench.read_json(output / "followup.input.json")
            completions = [b for p, b in server.requests if p == "/completion"]
            self.assertEqual(completions[-1]["prompt"], inputs["input_token_ids"])
            self.assertTrue(all(b["n_predict"] == 96 for b in completions))
            manifest = bench.read_json(output / "manifest.json")
            self.assertFalse(manifest["reset_verified"])
            self.assertAlmostEqual(manifest["generation_phase_comparison"]["total_ms"], rows[-2]["total_ms"] + rows[-1]["total_ms"])
            self.assertAlmostEqual(manifest["generation_phase_comparison"]["final_phase_first_text_wait_ms"], rows[-2]["total_ms"] + rows[-1]["first_nonempty_content_ms"])

    def test_inspect_sends_no_generation_and_tail_prefix_is_measured(self):
        with MockServer() as server, tempfile.TemporaryDirectory() as directory:
            code, _, rows = self.run_cli(server, directory, "tail_edit", command="inspect")
            self.assertEqual(code, 0)
            self.assertNotIn("/completion", [p for p, _ in server.requests])
            self.assertGreater(rows[-1]["common_prefix_with_previous_input"], 100)
            self.assertLess(rows[-1]["common_prefix_with_previous_input"], rows[-1]["input_tokens"])

    def test_budget_rejection_happens_before_any_generation(self):
        with MockServer() as server, tempfile.TemporaryDirectory() as directory:
            code, output, _ = self.run_cli(server, directory, hard_limit=200)
            self.assertEqual(code, 1)
            self.assertNotIn("/completion", [p for p, _ in server.requests])
            self.assertIn("Incomplete run", (output / "report.md").read_text())

    def test_missing_metrics_are_null_and_not_inferred(self):
        with MockServer("no_metrics") as server, tempfile.TemporaryDirectory() as directory:
            code, _, rows = self.run_cli(server, directory)
            self.assertEqual(code, 0)
            self.assertIsNone(rows[-1]["timings"])
            self.assertIsNone(rows[-1]["server_input_count_matches"])
            self.assertIsNone(rows[1]["zero_reuse_confirmed"])

    def test_stream_error_and_missing_terminal_event_are_failures(self):
        for mode in ("sse_error", "incomplete"):
            with self.subTest(mode=mode), MockServer(mode) as server, tempfile.TemporaryDirectory() as directory:
                code, output, rows = self.run_cli(server, directory)
                self.assertEqual(code, 1)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["status"], "error")
                self.assertNotIn("secret-token-must-not-leak", (output / "observations.jsonl").read_text())

    def test_heartbeat_stream_does_not_defeat_deadline(self):
        with MockServer("stall") as server:
            client = bench.Client(server.url, timeout=0.12, run_timeout=1)
            started = time.monotonic()
            result = bench.generate(client, {"prompt": [1, 2], "n_predict": 2, "stream": True})
            self.assertEqual(result["status"], "error")
            self.assertLess(time.monotonic() - started, 0.6)
            self.assertIsNone(result["first_nonempty_content_ms"])

    def test_nonzero_reuse_for_no_reuse_request_rejects_baseline(self):
        with MockServer("bad_zero_reuse") as server, tempfile.TemporaryDirectory() as directory:
            code, _, rows = self.run_cli(server, directory)
            self.assertEqual(code, 1)
            self.assertFalse(rows[0]["zero_reuse_confirmed"])
            self.assertIn("baseline rejected", rows[0]["error"])

    def test_redirect_is_not_followed(self):
        with MockServer("redirect") as server, tempfile.TemporaryDirectory() as directory:
            code, _, _ = self.run_cli(server, directory)
            self.assertEqual(code, 1)
            self.assertEqual([p for p, _ in server.requests], ["/props", "/apply-template"])


if __name__ == "__main__":
    unittest.main()
