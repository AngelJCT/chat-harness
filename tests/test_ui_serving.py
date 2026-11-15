"""The T11 interface as the server ships it, and the read-only turn routes, on fixture transports.

The bundle under src/chat_harness/web/app is built by `pnpm build` in frontend/ and committed. Its
build-info.json records a digest of the sources it was built from; this suite recomputes that digest
with the same rule (frontend/vite.config.ts), so a source change that was not rebuilt fails here,
without Node.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import re
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

import httpx
import pytest

from chat_harness.api import APP_CSP, create_app
from chat_harness.controller import Controller
from chat_harness.storage.store import ConversationStore
from support import adapter_for, crash_mid_attempt, fake_chat_server, fake_llama_server, make_binding, transport
from web_support import web

pytestmark = pytest.mark.anyio

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
APP = Path(str(files("chat_harness") / "web" / "app"))
TOP = ["index.html", "package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "tsconfig.json", "vite.config.ts"]
LOCAL = {"connection": {"base_url": "http://127.0.0.1:8080/v1"}, "llama_server": {"base_url": "http://127.0.0.1:8080"},
         "execution": {"evidence_limit_tokens": 2048}}  # fixture policy, not a measurement


def source_files() -> list[str]:
    """The digest rule: TOP, and every file under public/ and src/ except src/fixtures/, src/test/, and *.test.*."""
    out = list(TOP)
    for folder in ("public", "src"):
        out += [p.relative_to(FRONTEND).as_posix() for p in (FRONTEND / folder).rglob("*") if p.is_file()]
    return sorted(p for p in out if not p.startswith(("src/fixtures/", "src/test/")) and ".test." not in p.rsplit("/", 1)[-1])


def sources_digest() -> str:
    digest = hashlib.sha256()
    for name in source_files():
        digest.update(f"{name}\n{hashlib.sha256((FRONTEND / name).read_bytes()).hexdigest()}\n".encode())
    return digest.hexdigest()


@contextlib.asynccontextmanager
async def serving(tmp_path, *, store_path=None, **handlers):
    bindings = {name: make_binding(name, **(LOCAL if name == "local" else {})) for name in handlers}
    transports = {name: transport(h) for name, h in handlers.items()}
    pipeline, _, _ = web()
    with ConversationStore.open(store_path or tmp_path / "chat.db") as store:
        controller = Controller(store, bindings, make=lambda b: adapter_for(b, transports[b.name]), web=pipeline)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(controller, port=PORT)),
                                     base_url=ORIGIN) as client:
            yield client, store
        await controller.shutdown()


# --- the bundle -----------------------------------------------------------------------------------


def test_the_committed_bundle_was_built_from_the_current_sources():
    info = json.loads((APP / "build-info.json").read_text(encoding="utf-8"))

    assert info["files"] == len(source_files())
    assert info["sources_sha256"] == sources_digest(), (
        "frontend/ changed since the bundle was built: run `pnpm build` in frontend/ and commit "
        "src/chat_harness/web/app")


async def test_the_interface_is_served_from_the_package_under_its_policy(tmp_path):
    async with serving(tmp_path, hosted=fake_chat_server()) as (client, _):
        page = await client.get("/")
        referenced = re.findall(r'(?:src|href)="([^"]+)"', page.text)
        assets = [await client.get(r) for r in referenced]
        missing = await client.get("/assets/nope.js")
        climbing = await client.get("/assets/..%2F..%2F..%2Fapi.py")
        thin = await client.get("/thin")

    assert page.status_code == 200 and '<div id="root">' in page.text
    assert page.headers["content-security-policy"] == APP_CSP
    assert page.headers["referrer-policy"] == "no-referrer"
    assert referenced and all(r.startswith("/assets/") for r in referenced)  # nothing from another host
    assert "http://" not in page.text and "https://" not in page.text
    assert [a.status_code for a in assets] == [200] * len(assets)
    assert all(a.headers["content-security-policy"] == APP_CSP for a in assets)
    types = {r.rsplit(".", 1)[-1]: a.headers["content-type"] for r, a in zip(referenced, assets)}
    assert types["js"].startswith("text/javascript") and types["css"].startswith("text/css")
    assert (missing.status_code, climbing.status_code) == (404, 404)
    assert thin.status_code == 200


async def test_the_thin_client_runs_under_a_policy_that_allows_only_its_own_script_and_style(tmp_path):
    async with serving(tmp_path, hosted=fake_chat_server()) as (client, _):
        thin = await client.get("/thin")

    def hashed(tag: str) -> str:  # as a browser hashes an inline block: the element's text, base64 SHA-256
        (block,) = re.findall(rf"<{tag}>(.*?)</{tag}>", thin.text, re.DOTALL)
        return "'sha256-" + base64.b64encode(hashlib.sha256(block.encode()).digest()).decode() + "'"

    policy = dict(part.split(" ", 1) for part in thin.headers["content-security-policy"].split("; "))
    assert policy["default-src"] == "'none'" and policy["connect-src"] == "'self'"
    assert policy["script-src"] == hashed("script") and policy["style-src"] == hashed("style")
    assert thin.headers["x-content-type-options"] == "nosniff" and thin.headers["referrer-policy"] == "no-referrer"
    # What a hash cannot allow, the page must not use: style attributes and handler attributes.
    assert not re.search(r"""<[^>]*\s(style|on\w+)\s*=""", thin.text.split("<script>")[0])


def test_the_interface_needs_no_node_to_serve(tmp_path):
    script = f"""
import asyncio, httpx
from chat_harness.api import create_app
from chat_harness.controller import Controller
from chat_harness.storage.store import ConversationStore
async def main():
    with ConversationStore.open({str(tmp_path / 'chat.db')!r}) as store:
        app = create_app(Controller(store, {{}}), port={PORT})
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url={ORIGIN!r}) as c:
            page = await c.get("/")
            js = page.text.split('src="', 1)[1].split('"', 1)[0]
            print(page.status_code, (await c.get(js)).status_code)
asyncio.run(main())
"""
    done = subprocess.run([sys.executable, "-c", script], env={"PATH": str(tmp_path / "empty"), "HOME": str(tmp_path)},
                          capture_output=True, text=True, timeout=60)

    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["200", "200"]


# --- diagnostics --------------------------------------------------------------------------------


@pytest.mark.parametrize("name, handler", [("hosted", fake_chat_server()), ("local", fake_llama_server())])
async def test_diagnostics_return_what_each_attempt_recorded_with_typed_counts(tmp_path, name, handler):
    async with serving(tmp_path, **{name: handler}) as (client, store):
        conversation = (await client.post("/api/conversations", json={"web_mode": "off"})).json()["id"]
        await client.post(f"/api/conversations/{conversation}/messages", json={"text": "hello", "binding": name})
        turn = store.last_turn(conversation)
        diagnostics = (await client.get(f"/api/turns/{turn.id}/diagnostics")).json()

    [attempt] = diagnostics["attempts"]
    assert (diagnostics["binding"], diagnostics["destination"]) == (name, turn.destination)
    assert diagnostics["context"]["input_allowance"] == turn.context.hard_input_allowance
    assert attempt["status"] == "completed" and attempt["finish_reason"] == "stop"
    for count in (attempt["admitted_input"], attempt["input"], attempt["output"]):
        if count is not None:
            assert set(count) == {"value", "method", "exactness", "label"}
            assert count["exactness"] in ("exact", "estimate") and count["exactness"] in count["label"]
    assert attempt["admitted_input"] is not None
    assert isinstance(attempt["wall_s"], float) and attempt["wall_s"] >= 0
    if name == "local":
        assert attempt["server"]["generated"] == 3 and attempt["server"]["label"] == "as llama-server reported them"
    else:
        assert attempt["server"] is None


@pytest.mark.skipif(sys.platform == "win32", reason="the crash helper needs a POSIX process")
async def test_an_abandoned_attempt_has_no_wall_time_and_no_invented_counts(tmp_path):
    path = tmp_path / "chat.db"
    crash_mid_attempt(path)
    async with serving(tmp_path, store_path=path, fixture=fake_chat_server()) as (client, store):
        turn = store.last_turn(store.latest_conversation().id)
        diagnostics = (await client.get(f"/api/turns/{turn.id}/diagnostics")).json()

    [attempt] = diagnostics["attempts"]
    assert (attempt["status"], attempt["finished_at"], attempt["wall_s"]) == ("abandoned", None, None)
    assert (attempt["input"], attempt["output"], attempt["interrupted"]) == (None, None, None)


async def test_turn_routes_refuse_an_unknown_turn(tmp_path):
    async with serving(tmp_path, hosted=fake_chat_server()) as (client, _):
        diagnostics = await client.get("/api/turns/turn_missing/diagnostics")
        sources = await client.get("/api/turns/turn_missing/sources")

    assert (diagnostics.status_code, diagnostics.json()["error"]["code"]) == (404, "unknown_turn")
    assert (sources.status_code, sources.json()["error"]["code"]) == (404, "unknown_turn")


async def test_a_turns_sources_carry_the_passage_text_it_sent_under_each_alias(tmp_path):
    async with serving(tmp_path, hosted=fake_chat_server()) as (client, store):
        conversation = (await client.post("/api/conversations", json={"web_mode": "on"})).json()["id"]
        await client.post(f"/api/conversations/{conversation}/messages",
                          json={"text": "What did the b11669 release add?", "binding": "hosted"})
        turn = store.last_turn(conversation)
        view = (await client.get(f"/api/conversations/{conversation}")).json()["turns"][0]["sources"]
        sources = (await client.get(f"/api/turns/{turn.id}/sources")).json()["sources"]
        sent = {s.alias: s.passage.text for s in store.turn_sources(turn.id)}

    assert [{k: v for k, v in s.items() if k != "passages"} for s in sources] == view
    assert {p["alias"]: p["text"] for s in sources for p in s["passages"]} == sent
    assert all([p["alias"] for p in s["passages"]] == s["aliases"] for s in sources)


async def test_the_page_is_the_one_read_at_start_so_it_always_matches_the_running_code(tmp_path, monkeypatch):
    # A bundle rebuilt (or pulled) while serve runs is not served against the older code: the process keeps the
    # page it started with until it restarts.
    async with serving(tmp_path, hosted=fake_chat_server()) as (client, _):
        before = await client.get("/")
        js = re.findall(r'src="([^"]+)"', before.text)[0]
        real_read = Path.read_text
        monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: "rebuilt" if self.name == "index.html"
                            else real_read(self, *a, **k))
        monkeypatch.setattr(Path, "read_bytes", lambda self: b"rebuilt")
        after, asset = await client.get("/"), await client.get(js)
    assert after.text == before.text and asset.content != b"rebuilt"
