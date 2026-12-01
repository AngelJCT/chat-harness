"""The harness for T51a's Step 0: the real app on a synthetic store, behind a stand-in for llama-server.

Usage: python harness.py --work DIR --port N --llama-port M. run.py starts it; it is not a server to use.

- The stand-in is the test suite's synthetic llama-server (tests/support.py), answering every prompt with
  fixture.ANSWER. No model runs.
- The app is `create_app` with `PreviewSettings.model_construct(step0_record="step 0 in progress")`: the two
  real preview routes are on in this process's copy of the app only. No config names a record, and the record
  says so.
- `Step0Controls`, in front of the app and only in this process, answers the two controls the driver needs:
  `?step0=as-written` (the block as written, under the real preview headers, with no frame check) and
  `?step0=no-policy` (the block as written with no policy header). Every other request goes to the real app.
- `RequestLog` writes one JSON line per request the harness receives to <work>/harness.jsonl.
- Its own config, with one local llama-server binding pointing at the stand-in, is written into the work folder.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for _path in (str(HERE), str(ROOT / "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import httpx  # noqa: E402
from fastapi.responses import JSONResponse, Response  # noqa: E402

import fixture  # noqa: E402
from chat_harness import api  # noqa: E402
from chat_harness.blocks import fenced_blocks  # noqa: E402
from chat_harness.config import PreviewSettings  # noqa: E402
from chat_harness.domain import HarnessError  # noqa: E402

PREVIEW_PATH = re.compile(r"/api/turns/([^/]+)/answers/([^/]+)/blocks/(-?[0-9]+)/preview")
SWITCHES = {
    "as-written": "the block as written, under the real preview headers (api._PREVIEW_HEADERS), with no frame check",
    "no-policy": "the block as written, with no policy header and no frame check (the positive control)",
}
STEP0_RECORD = "step 0 in progress"
KEEP = ("host", "origin", "referer", "sec-fetch-dest", "sec-fetch-site", "sec-fetch-mode", "sec-fetch-user",
        "sec-ch-ua", "sec-ch-ua-platform", "sec-ch-ua-mobile", "user-agent", "content-type", "sec-purpose", "purpose")


def config_text(llama_port: int) -> str:
    """One local llama-server binding, from the `local` binding in config.example.toml, at the stand-in."""
    return f"""# Written by tools/preview_step0/harness.py for one Step 0 run. Synthetic; not a config to use.
default_binding = "local"

[bindings.local.connection]
base_url = "http://127.0.0.1:{llama_port}/v1"
connect_timeout_s = 5
read_timeout_s = 300

[bindings.local.model]
detect = true
usage_exactness = "estimate"

[bindings.local.execution]
max_attempts_per_turn = 2
max_output_tokens = 2048
attempt_deadline_s = 600
working_limit_tokens = 16384
soft_limit_tokens = 12288
safety_margin_tokens = 512

[bindings.local.llama_server]
base_url = "http://127.0.0.1:{llama_port}"
input_counting = "estimate"
"""


class Step0Controls:
    """ASGI, in front of the app: answers the two control switches on the preview path; passes all else through."""

    def __init__(self, app: Any, controller: Any, *, hosts: set[str] | None = None) -> None:
        self.app = app
        self.controller = controller
        self.hosts = hosts  # None: any Host (in-process tests); otherwise only the harness's own loopback names

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD"):
            match = PREVIEW_PATH.fullmatch(scope["path"])
            switch = parse_qs(scope["query_string"].decode("latin-1")).get("step0", [None])[0]
            host = dict(scope["headers"]).get(b"host", b"").decode("latin-1")
            if match and switch in SWITCHES and (self.hosts is None or host in self.hosts):
                response = self._control(switch, match.group(1), match.group(2), int(match.group(3)))
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

    def _control(self, switch: str, turn_id: str, answer_message_id: str, n: int) -> Response:
        try:
            turn = api._stored_turn(self.controller, turn_id)
        except HarnessError as exc:
            status, body = api._error(exc)
            return JSONResponse({"error": body}, status_code=status)
        blocks = fenced_blocks(turn.answer_text or "")
        if (turn.answer_message_id != answer_message_id or turn.answer_text is None or not 0 <= n < len(blocks)
                or blocks[n].lang != "html"):
            return JSONResponse({"error": {"code": "step0_no_block", "message": "no such HTML block"}},
                                status_code=404)
        body = blocks[n].body.encode("utf-8")
        if switch == "as-written":
            return Response(body, headers=api._PREVIEW_HEADERS)
        return Response(body, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})


class RequestLog:
    """ASGI, outermost: one JSON line per request the harness receives, with its status."""

    def __init__(self, app: Any, log: Path) -> None:
        self.app = app
        self.log = log
        self.count = itertools.count(1)

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        entry: dict[str, Any] = {"n": next(self.count), "at": time.time(), "method": scope["method"],
                                 "path": scope["path"], "query": scope["query_string"].decode("latin-1"),
                                 "request_headers": {k: headers[k] for k in KEEP if k in headers}, "status": None}
        written = False

        def write() -> None:
            nonlocal written
            if not written:
                written = True
                with self.log.open("a") as f:
                    f.write(json.dumps(entry) + "\n")

        async def _send(message: dict) -> None:
            if message["type"] == "http.response.start":
                got = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in message["headers"]}
                entry["status"] = message["status"]
                entry["response_headers"] = {k: got[k] for k in ("content-type", "content-security-policy",
                                                                 "content-disposition") if k in got}
                write()
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            write()


def stand_in(llama_port: int) -> None:
    """The test suite's synthetic llama-server on a loopback port, answering with the fixture."""
    from support import Served, fake_llama_server  # tests/support.py

    loop = asyncio.new_event_loop()
    handler = fake_llama_server(served=Served("/models/step0/Synthetic-Q4_K_M.gguf", n_ctx=32768),
                                reply=lambda body: fixture.ANSWER)

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *a: Any) -> None:
            pass

        def _go(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            request = httpx.Request(self.command, f"http://127.0.0.1:{llama_port}{self.path}", content=body)
            response = loop.run_until_complete(handler(request))
            raw = loop.run_until_complete(response.aread())
            self.send_response(response.status_code)
            self.send_header("Content-Type", response.headers.get("content-type", "application/json"))
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST = _go

    HTTPServer(("127.0.0.1", llama_port), H).serve_forever()


def info(port: int) -> dict[str, Any]:
    """What the driver reads, and the record keeps: the fixture's table and the harness's policies."""
    return {
        "harness": {
            "address": f"http://127.0.0.1:{port}",
            "store": "synthetic (opened with synthetic=True), made for this run in the work folder",
            "model": "none: a stand-in for llama-server built on the test suite's synthetic handler (tests/support.py)",
            "config": "written by the tool into the work folder: one local llama-server binding at the stand-in",
            "routes": "the two real preview routes of create_app, switched on in the tool's own copy of the app by "
                      f"PreviewSettings.model_construct(step0_record={STEP0_RECORD!r}); no config names a record, "
                      "and create_app is unchanged",
            "page_policy": api.APP_CSP,
            "page_headers": api._APP_HEADERS,
            "preview_response_headers": api._PREVIEW_HEADERS,
            "preview_frame_check": "Sec-Fetch-Dest: iframe and Sec-Fetch-Site: same-origin, and Google Chrome named "
                                   "in Sec-CH-UA; otherwise a JSON refusal (403)",
            "control_switches": {f"step0={k}": v for k, v in SWITCHES.items()},
            "control_switches_where": "an ASGI wrapper in front of the app, in the tool's process only; never in "
                                      "create_app",
        },
        "answer_markdown": fixture.ANSWER,
        "blocks": fixture.BLOCKS,
        "script_forms": list(fixture.FORMS),
        "observer_ports": {str(k): v for k, v in sorted(fixture.PORTS.items())},
        "observer_tcp": [fixture.OBSERVER_TCP.start, fixture.OBSERVER_TCP.stop - 1],
        "stun_port": fixture.STUN_PORT,
        "mark": fixture.MARK,
        "focus_colour": fixture.FOCUS,
        "style_colour": fixture.STYLE_COLOUR,
    }


def main() -> None:
    import uvicorn

    from chat_harness.cli import open_store
    from chat_harness.config import load_config
    from chat_harness.controller import Controller

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--llama-port", required=True, type=int)
    args = parser.parse_args()
    work: Path = args.work

    bodies = [b.body for b in fenced_blocks(fixture.ANSWER) if b.lang == "html"]
    if bodies != [b["html"] for b in fixture.BLOCKS]:
        raise SystemExit("the fixture's blocks do not read back from its answer as written")

    threading.Thread(target=stand_in, args=(args.llama_port,), daemon=True).start()
    (work / "config.toml").write_text(config_text(args.llama_port), encoding="utf-8")
    config = load_config(work / "config.toml")
    (work / "info.json").write_text(json.dumps(info(args.port), indent=1), encoding="utf-8")
    with open_store(work / "chat.db", synthetic=True) as store:
        controller = Controller.from_config(config, store)
        app = api.create_app(controller, port=args.port,
                             preview=PreviewSettings.model_construct(step0_record=STEP0_RECORD))
        hosts = {f"127.0.0.1:{args.port}", f"localhost:{args.port}", f"[::1]:{args.port}"}
        wrapped = RequestLog(Step0Controls(app, controller, hosts=hosts), work / "harness.jsonl")
        print(f"step0 harness: http://127.0.0.1:{args.port}/", flush=True)
        uvicorn.run(wrapped, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
