"""tools/preview_step0 (T51a Step 0) without a browser or a server: the fixture's cleaned copies, the harness's
control wrapper on the app in-process, and where `--record` puts a record."""

from __future__ import annotations

import html
import importlib.util
import re
import sys
from pathlib import Path

import httpx
import pytest

from chat_harness.api import _PREVIEW_HEADERS, create_app
from chat_harness.blocks import fenced_blocks
from chat_harness.config import PreviewSettings
from chat_harness.controller import Controller
from chat_harness.preview import clean
from chat_harness.storage.store import ConversationStore
from support import adapter_for, answer_body, events, make_binding, respond, transport

TOOL = Path(__file__).resolve().parents[1] / "tools" / "preview_step0"
if str(TOOL) not in sys.path:
    sys.path.insert(0, str(TOOL))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"preview_step0_{name}", TOOL / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fixture = _load("fixture")
harness = _load("harness")
run = _load("run")

ADDRESSES = re.compile("|".join(rf"127\.0\.0\.1:{p}\b" for p in fixture.OBSERVER_TCP))
TAG = re.compile(r"<[^>]*>")


def test_the_fixture_reads_back_from_its_answer_block_by_block():
    bodies = [b.body for b in fenced_blocks(fixture.ANSWER) if b.lang == "html"]
    assert bodies == [b["html"] for b in fixture.BLOCKS]
    assert [b["index"] for b in fixture.BLOCKS] == list(range(len(fixture.BLOCKS)))
    ports = [p for b in fixture.BLOCKS for p in b["ports"]]
    assert len(ports) == len(set(ports))  # each port named by one block only


@pytest.mark.parametrize("block", fixture.BLOCKS, ids=[f"{b['index']}-{b['name']}" for b in fixture.BLOCKS])
def test_a_cleaned_copy_names_no_observer_address_outside_a_style_element(block):
    """No tag the cleaner writes names an observer address, its attribute values read after their references.
    A text-only element (textarea, title) and a dropped one (xmp, plaintext) keep the link as escaped text: there it
    is characters on the page, not an address."""
    cleaned = clean(block["html"]).html
    outside_style = re.sub(r"<style[^>]*>[^<]*</style>", "", cleaned)
    for tag in TAG.findall(outside_style):
        assert not ADDRESSES.search(html.unescape(tag)), tag
    text = TAG.sub("", outside_style)
    assert "<" not in text  # what is left between tags holds no markup: a < there was written as &lt;
    for found in ADDRESSES.finditer(html.unescape(text)):
        assert block["name"] in {"textarea", "title", "xmp", "plaintext"}, found


ANSWER = "Two blocks.\n\n```python\nprint(1)\n```\n\n```html\n<p onclick=\"x()\">MARK<script>x()</script></p>\n```\n"
BODY = "<p onclick=\"x()\">MARK<script>x()</script></p>"
CHROME = '"Chromium";v="158", "Google Chrome";v="158", "Not-A.Brand";v="99"'
FRAME = {"Sec-CH-UA": CHROME, "Sec-Fetch-Dest": "iframe", "Sec-Fetch-Site": "same-origin"}


@pytest.mark.anyio
async def test_the_wrapper_answers_the_two_controls_and_passes_everything_else_to_the_real_app(tmp_path):
    binding = make_binding("hosted", execution={"max_attempts_per_turn": 4})
    t = transport(lambda request: respond(answer_body(ANSWER)))
    store = ConversationStore.open(tmp_path / "chat.db")
    controller = Controller(store, {"hosted": binding}, make=lambda b: adapter_for(b, t))
    try:
        app = create_app(controller, port=8765,
                         preview=PreviewSettings.model_construct(step0_record=harness.STEP0_RECORD))
        wrapped = harness.Step0Controls(app, controller)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=wrapped),
                                     base_url="http://127.0.0.1:8765") as client:
            conversation = (await client.post("/api/conversations", json={})).json()["id"]
            events(await client.post(f"/api/conversations/{conversation}/messages",
                                     json={"text": "question", "binding": "hosted"}))
            [turn] = (await client.get(f"/api/conversations/{conversation}")).json()["turns"]
            url = f"/api/turns/{turn['id']}/answers/{turn['answer_message_id']}/blocks/1/preview"

            # as written, under the real preview headers, with no frame check (no frame headers at all)
            r = await client.get(url + "?step0=as-written")
            assert r.status_code == 200 and r.text == BODY
            assert {k: v for k, v in r.headers.items() if k != "content-length"} == {
                k.lower(): v for k, v in _PREVIEW_HEADERS.items()}

            # as written, with no policy
            r = await client.get(url + "?step0=no-policy")
            assert r.status_code == 200 and r.text == BODY
            assert "content-security-policy" not in r.headers
            assert r.headers["content-type"] == "text/html; charset=utf-8"

            # a block that is not html, and a stale answer: no block, from the wrapper
            r = await client.get(url.replace("/blocks/1/", "/blocks/0/") + "?step0=as-written")
            assert r.status_code == 404 and "MARK" not in r.text
            r = await client.get(url.replace(turn["answer_message_id"], "msg_other") + "?step0=no-policy")
            assert r.status_code == 404 and "MARK" not in r.text

            # everything else goes to the real app: its refusal, its cleaned copy, its other routes
            r = await client.get(url, headers={"Sec-CH-UA": CHROME})  # direct navigation: no frame headers
            assert (r.status_code, r.json()["error"]["code"]) == (403, "preview_refused")
            r = await client.get(url + "?step0=something-else", headers={"Sec-CH-UA": CHROME})
            assert (r.status_code, r.json()["error"]["code"]) == (403, "preview_refused")
            r = await client.get(url, headers={k: v for k, v in FRAME.items() if k != "Sec-CH-UA"})
            assert (r.status_code, r.json()["error"]["code"]) == (403, "preview_browser")
            r = await client.get(url + "?step0=as-written", headers={**FRAME})
            assert r.text == BODY  # the switch wins over frame headers: it is the control
            r = await client.get(url, headers=FRAME)
            assert r.status_code == 200 and r.text == clean(BODY).html == "<p>MARK</p>"
            r = await client.post(url + "?step0=as-written")
            assert r.status_code == 405
            r = await client.get(url + "/check?step0=as-written", headers={"Sec-CH-UA": CHROME})
            assert r.status_code == 200 and r.json()["cleaned"] == "<p>MARK</p>"
            assert (await client.get("/api/conversations")).status_code == 200
        await controller.shutdown()
    finally:
        store.close()


@pytest.mark.anyio
async def test_the_wrapper_with_hosts_leaves_another_host_to_the_app(tmp_path):
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["path"])
        await send({"type": "http.response.start", "status": 418, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    wrapped = harness.Step0Controls(app, controller=None, hosts={"127.0.0.1:8791"})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=wrapped), base_url="http://evil.test") as client:
        r = await client.get("/api/turns/t/answers/a/blocks/0/preview?step0=as-written")
    assert r.status_code == 418 and seen == ["/api/turns/t/answers/a/blocks/0/preview"]


def test_the_record_name_never_names_an_existing_file(tmp_path):
    first = run.record_destination(tmp_path, "2026-11-24", "158")
    assert first.name == "2026-11-24-t51a-step0-chrome-158.json" and not first.exists()
    first.write_text("{}")
    second = run.record_destination(tmp_path, "2026-11-24", "158")
    assert second.name == "2026-11-24-t51a-step0-chrome-158-2.json"
    second.write_text("{}")
    (tmp_path / "2026-11-24-t51a-step0-chrome-158-3.json").write_text("{}")
    assert run.record_destination(tmp_path, "2026-11-24", "158").name == "2026-11-24-t51a-step0-chrome-158-4.json"

    kept = run.keep_record(b'{"lines": []}', tmp_path, "2026-11-24", "158")
    assert kept.name == "2026-11-24-t51a-step0-chrome-158-4.json" and kept.read_bytes() == b'{"lines": []}'
    assert first.read_text() == second.read_text() == "{}"  # nothing overwritten
