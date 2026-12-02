"""T51a: the preview draws a cleaned copy of an HTML block (DECISIONS D57), and only where every check holds.

The cleaner's cases are shared with frontend/src/test/previewCheck.test.ts; both read
frontend/src/test/preview_clean.cases.json. The routes run on fixture transports and a synthetic store.
"""

from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path
from typing import Callable, Iterator

import httpx
import pytest

from chat_harness.api import create_app
from chat_harness.config import PreviewSettings, parse_config
from chat_harness.controller import Controller
from chat_harness.domain import ConfigError
from chat_harness.preview import ALLOWED, clean
from chat_harness.storage.store import ConversationStore
from support import adapter_for, answer_body, events, make_binding, respond, transport

ROOT = Path(__file__).parents[1]
CASES = json.loads((ROOT / "frontend/src/test/preview_clean.cases.json").read_text("utf-8"))["cases"]
ELEMENTS = set(json.loads((ROOT / "src/chat_harness/preview_allowed.json").read_text("utf-8"))["elements"])


def tags_only_where_written(cleaned: str) -> bool:
    """Every `<` in the output starts the doctype or a tag of an allowed element: read here by a plain scan."""
    for at in (m.start() for m in re.finditer("<", cleaned)):
        if cleaned.startswith("<!doctype html>", at):
            continue
        tag = re.compile(r"</?([a-z][a-z0-9]*)[ >]").match(cleaned, at)
        if tag is None or tag.group(1) not in ELEMENTS:
            return False
    return True


# --- the cleaner ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_cleaner_writes_each_shared_case_as_the_rule_says(case):
    cleaned = clean(case["block"])
    if case.get("exact_in_python", True):
        assert (cleaned.html, cleaned.removed) == (case["cleaned"], case["removed"])
    assert set(cleaned.removed) <= set(ALLOWED["removed_kinds"]) | set(ALLOWED["dropped_with_content"])
    assert all(n > 0 for n in cleaned.removed.values())
    assert tags_only_where_written(cleaned.html)
    again = clean(cleaned.html)
    assert (again.html, again.removed) == (cleaned.html, {})


def test_a_self_closed_element_read_as_text_is_written_closed_so_cleaning_again_changes_nothing():
    """`<textarea/>` written as a start tag alone would turn the rest of the block into its text on the next pass."""
    cleaned = clean("<textarea/><title/><style/><p>x</p>")
    assert cleaned.html == "<textarea></textarea><title></title><style></style><p>x</p>"
    assert clean(cleaned.html).html == cleaned.html


def test_a_reference_cut_off_at_the_end_of_the_block_stays_text():
    cleaned = clean("<p>a &amp</p>b &#")
    assert cleaned.html == "<p>a &amp;</p>b &amp;#"
    assert clean(cleaned.html).html == cleaned.html


def test_step0_fixture_css_addresses_go_while_its_safe_rules_survive():
    import importlib.util

    path = ROOT / "tools/preview_step0/fixture.py"
    spec = importlib.util.spec_from_file_location("preview_step0_fixture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    cleaned = clean(module.MAIN)
    assert "127.0.0.1" not in cleaned.html and "css-import" not in cleaned.html
    assert "background-image: none" in cleaned.html and "@import" not in cleaned.html
    assert "#style-marker { color: rgb(1, 128, 2);" in cleaned.html
    again = clean(cleaned.html)
    assert (again.html, again.removed) == (cleaned.html, {})


# --- the routes -------------------------------------------------------------------------------------------------

ORIGIN = "http://127.0.0.1:8765"
CHROME = '"Chromium";v="158", "Google Chrome";v="158", "Not-A.Brand";v="99"'
FRAME = {"Sec-CH-UA": CHROME, "Sec-Fetch-Dest": "iframe", "Sec-Fetch-Site": "same-origin"}
MARK = "FIXTURE-MARK-7f3a"
ANSWER = ("Two blocks.\r\n\r\n```python\r\nprint(1)\r\n```\r\n\r\n```html\r\n"
          f"<p onclick=\"x()\">{MARK}<script>alert('{MARK}')</script></p>\r\n  <i>kept</i>\r\n```\r\n")
BODY = f"<p onclick=\"x()\">{MARK}<script>alert('{MARK}')</script></p>\n  <i>kept</i>"
PREVIEW_HEADERS = {
    "content-type": "text/html; charset=utf-8", "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer", "cache-control": "no-store",
    "content-security-policy": "sandbox; default-src 'none'; script-src 'none'; style-src 'unsafe-inline'; "
                               "img-src data:; font-src data:; media-src data:; connect-src 'none'; form-action "
                               "'none'; base-uri 'none'; frame-ancestors 'self'"}


def passing_record() -> dict:
    names = json.loads((ROOT / "src/chat_harness/preview_checks.json").read_text())
    return {
        "written_by": "tools/preview_step0/driver.mjs, synthetic test fixture",
        "browser": {"product": "Chrome/123.0.0.0"},
        "errors": [],
        "lines": [{"line": name, "verdict": "not seen" if key == "dns_prefetch" else "held"}
                  for key, name in names.items()],
    }


def record(tmp_path: Path, contents: dict) -> Path:
    path = tmp_path / "step0.json"
    path.write_text(json.dumps(contents))
    return path


@contextlib.asynccontextmanager
async def serving(tmp_path, replies: Iterator[Callable[[], httpx.Response]], *, preview: bool = True):
    binding = make_binding("hosted", execution={"max_attempts_per_turn": 4})
    t = transport(lambda request: next(replies)())
    store = ConversationStore.open(tmp_path / "chat.db", synthetic=True)
    controller = Controller(store, {"hosted": binding}, make=lambda b: adapter_for(b, t))
    settings = PreviewSettings(step0_record=str(record(tmp_path, passing_record()))) if preview else None
    try:
        app = create_app(controller, port=8765, preview=settings)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            yield client
        await controller.shutdown()
    finally:
        store.close()


async def answered(client: httpx.AsyncClient) -> tuple[str, dict]:
    conversation = (await client.post("/api/conversations", json={})).json()["id"]
    events(await client.post(f"/api/conversations/{conversation}/messages",
                             json={"text": "question", "binding": "hosted"}))
    [turn] = (await client.get(f"/api/conversations/{conversation}")).json()["turns"]
    return conversation, turn


def url(turn: dict, n: int, *, answer: str | None = None, check: bool = False) -> str:
    return (f"/api/turns/{turn['id']}/answers/{answer or turn['answer_message_id']}/blocks/{n}/preview"
            + ("/check" if check else ""))


def refused(response: httpx.Response, status: int, code: str) -> None:
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert response.headers["content-type"] == "application/json"
    assert MARK not in response.text and "<" not in response.text


@pytest.mark.anyio
async def test_the_preview_is_off_unless_config_names_a_record(tmp_path):
    async with serving(tmp_path, iter([lambda: respond(answer_body(ANSWER))]), preview=False) as client:
        _, turn = await answered(client)
        refused(await client.get(url(turn, 1), headers=FRAME), 403, "preview_off")
        refused(await client.get(url(turn, 1, check=True), headers=FRAME), 403, "preview_off")


@pytest.mark.anyio
async def test_the_frame_gets_the_cleaned_copy_with_exactly_the_preview_headers(tmp_path):
    async with serving(tmp_path, iter([lambda: respond(answer_body(ANSWER))])) as client:
        _, turn = await answered(client)
        assert turn["answer_text"] == ANSWER
        response = await client.get(url(turn, 1), headers=FRAME)
        assert response.status_code == 200
        assert response.content == clean(BODY).html.encode("utf-8")
        assert response.text == f"<p>{MARK}</p>\n  <i>kept</i>"
        assert {k: v for k, v in response.headers.items() if k != "content-length"} == PREVIEW_HEADERS

        check = await client.get(url(turn, 1, check=True), headers={"Sec-CH-UA": CHROME})
        assert check.status_code == 200 and check.headers["content-type"] == "application/json"
        assert (check.headers["cache-control"], check.headers["x-content-type-options"]) == ("no-store", "nosniff")
        body = check.json()
        assert body["cleaned"].encode("utf-8") == response.content
        assert body["removed"] == {"handler": 1, "script": 1}
        assert body["allowed"] == ALLOWED


@pytest.mark.anyio
@pytest.mark.parametrize("headers", [
    {"Sec-CH-UA": CHROME},  # direct navigation sends no frame headers
    {"Sec-CH-UA": CHROME, "Sec-Fetch-Dest": "document", "Sec-Fetch-Site": "none"},
    {"Sec-CH-UA": CHROME, "Sec-Fetch-Dest": "iframe"},
    {"Sec-CH-UA": CHROME, "Sec-Fetch-Site": "same-origin"},
    {"Sec-CH-UA": CHROME, "Sec-Fetch-Dest": "iframe", "Sec-Fetch-Site": "cross-site"},
    {"Sec-CH-UA": CHROME, "Sec-Fetch-Dest": "embed", "Sec-Fetch-Site": "same-origin"},
], ids=["direct", "document", "no-site", "no-dest", "cross-site", "embed"])
async def test_the_preview_outside_its_frame_is_refused(tmp_path, headers):
    async with serving(tmp_path, iter([lambda: respond(answer_body(ANSWER))])) as client:
        _, turn = await answered(client)
        refused(await client.get(url(turn, 1), headers=headers), 403, "preview_refused")


@pytest.mark.anyio
@pytest.mark.parametrize("brands", [
    None,
    '"Chromium";v="158", "Not-A.Brand";v="99"',
    '"Microsoft Edge";v="158", "Chromium";v="158"',
    '"Google Chrome Beta";v="158"',
    'Google Chrome',
], ids=["missing", "chromium", "edge", "other-name", "unquoted"])
async def test_a_browser_other_than_chrome_is_refused_by_both_routes(tmp_path, brands):
    headers = {k: v for k, v in FRAME.items() if k != "Sec-CH-UA"} | ({} if brands is None else {"Sec-CH-UA": brands})
    async with serving(tmp_path, iter([lambda: respond(answer_body(ANSWER))])) as client:
        _, turn = await answered(client)
        refused(await client.get(url(turn, 1), headers=headers), 403, "preview_browser")
        refused(await client.get(url(turn, 1, check=True), headers=headers), 403, "preview_browser")


@pytest.mark.anyio
async def test_a_block_that_is_not_there_or_not_html_is_refused(tmp_path):
    async with serving(tmp_path, iter([lambda: respond(answer_body(ANSWER))])) as client:
        _, turn = await answered(client)
        for n in (0, 2, -1):  # a python block, past the last block, before the first
            refused(await client.get(url(turn, n), headers=FRAME), 404, "no_such_block")
            refused(await client.get(url(turn, n, check=True), headers=FRAME), 404, "no_such_block")


@pytest.mark.anyio
async def test_a_stale_answer_and_a_deleted_conversation_are_refused_by_both_routes(tmp_path):
    replies = iter([lambda: respond(answer_body(ANSWER)), lambda: respond(answer_body("B\n\n```html\n<p>BETA</p>\n```"))])
    async with serving(tmp_path, replies) as client:
        conversation, a = await answered(client)
        events(await client.post(f"/api/conversations/{conversation}/retry"))
        [b] = (await client.get(f"/api/conversations/{conversation}")).json()["turns"]
        assert b["answer_message_id"] != a["answer_message_id"]
        for check in (False, True):
            stale = await client.get(url(a, 1, check=check), headers=FRAME)
            refused(stale, 409, "answer_replaced")
            assert "BETA" not in stale.text
        current = await client.get(url(b, 0), headers=FRAME)
        assert current.status_code == 200 and current.text == "<p>BETA</p>"

        assert (await client.delete(f"/api/conversations/{conversation}")).status_code == 200
        for check in (False, True):
            gone = await client.get(url(b, 0, check=check), headers=FRAME)
            assert (gone.status_code, gone.json()["error"]["code"]) == (410, "conversation_deleted")
            assert "BETA" not in gone.text


# --- config -----------------------------------------------------------------------------------------------------

def config_with(step0_record: str) -> dict:
    binding = {
        "connection": {"base_url": "https://api.example.invalid/v1", "api_key_env": "K", "connect_timeout_s": 5,
                       "read_timeout_s": 30},
        "model": {"model_id": "some/model"},
        "execution": {"max_attempts_per_turn": 2, "max_output_tokens": 512, "attempt_deadline_s": 60},
    }
    return {"bindings": {"api": binding}, "preview": {"step0_record": step0_record}}


def test_a_missing_record_fails_loading(tmp_path):
    with pytest.raises(ConfigError, match="does not exist"):
        parse_config(config_with(str(tmp_path / "absent.json")))


@pytest.mark.parametrize("change", [
    lambda r: r.update(written_by={"tool": "tools/continue_probe.py"}),
    lambda r: r.update(browser={"product": "Firefox/123"}),
    lambda r: r.update(errors=[{"case": "fixture did not finish"}]),
    lambda r: r.pop("errors"),
    lambda r: r.update(lines=[]),
    lambda r: r["lines"].pop(),
    lambda r: r["lines"].append(r["lines"][0]),
    lambda r: r["lines"][1].update(line="unrelated check"),
    lambda r: r["lines"][0].update(verdict="failed"),
    lambda r: r["lines"][0].update(verdict="not seen"),
    lambda r: r["lines"][-1].update(verdict="failed"),
], ids=["wrong-probe", "wrong-browser", "case-error", "missing-errors", "empty", "missing-check",
        "duplicate", "unrelated", "failed", "required-unobserved", "dns-failed"])
def test_only_a_complete_passing_preview_record_loads(tmp_path, change):
    contents = passing_record()
    change(contents)
    with pytest.raises(ConfigError, match="preview.step0_record"):
        parse_config(config_with(str(record(tmp_path, contents))))


@pytest.mark.parametrize("dns", ["held", "not seen"])
def test_a_qualified_record_loads_and_preview_is_off_without_one(tmp_path, dns):
    contents = passing_record()
    contents["lines"][-1]["verdict"] = dns
    assert parse_config(config_with(str(record(tmp_path, contents)))).preview is not None
    assert parse_config({"bindings": config_with("")["bindings"]}).preview is None


@pytest.mark.parametrize("text, message", [
    ("{not json", "not a readable JSON record"),
    ('{"lines": {}}', "no list of lines"),
    ("[]", "no list of lines"),
], ids=["not-json", "lines-not-a-list", "not-an-object"])
def test_a_record_that_is_not_a_record_fails_loading(tmp_path, text, message):
    path = tmp_path / "step0.json"
    path.write_text(text)
    with pytest.raises(ConfigError, match=message):
        parse_config(config_with(str(path)))


def test_the_record_is_named_by_its_full_path():
    with pytest.raises(ConfigError, match="not an absolute path"):
        parse_config(config_with("measurements/step0.json"))


# --- what the page is told, and block parity ----------------------------------------------------------------------

@pytest.mark.anyio
@pytest.mark.parametrize("preview", [False, True], ids=["off", "offered"])
async def test_the_settings_say_whether_the_preview_is_offered(tmp_path, preview):
    async with serving(tmp_path, iter([]), preview=preview) as client:
        settings = await client.get("/api/settings")
        assert settings.status_code == 200
        assert settings.json()["preview"] == {"offered": preview}
        changed = await client.patch("/api/settings", json={})
        assert changed.status_code == 200 and changed.json()["preview"] == {"offered": preview}


PARITY = ("Pages.\n\n```python\nprint('<p>not html</p>')\n```\n\n"
          "````html\n<div>\n  <p onclick=\"x()\">PARITY-ONE</p>\n\n  <script>go()</script>\n</div>\n````\n\n"
          "```html\n<p>PARITY-TWO</p>\n    <i>indented</i>")  # the last fence is never closed
PARITY_BODIES = {1: "<div>\n  <p onclick=\"x()\">PARITY-ONE</p>\n\n  <script>go()</script>\n</div>",
                 2: "<p>PARITY-TWO</p>\n    <i>indented</i>"}


@pytest.mark.anyio
@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
async def test_the_preview_body_and_the_check_text_are_the_cleaned_block_for_lf_and_crlf(tmp_path, newline):
    text = PARITY.replace("\n", newline)
    async with serving(tmp_path, iter([lambda: respond(answer_body(text))])) as client:
        _, turn = await answered(client)
        assert turn["answer_text"] == text
        for n, body in PARITY_BODIES.items():
            expected = clean(body).html
            assert expected.count("PARITY-") == 1 and "\r" not in expected
            frame = await client.get(url(turn, n), headers=FRAME)
            assert frame.status_code == 200 and frame.content == expected.encode("utf-8")
            check = await client.get(url(turn, n, check=True), headers={"Sec-CH-UA": CHROME})
            assert check.status_code == 200 and check.json()["cleaned"].encode("utf-8") == frame.content
        refused(await client.get(url(turn, 0), headers=FRAME), 404, "no_such_block")


def test_css_dimension_escape_and_svg_entity_style_are_blocked():
    css_escaped = clean("""<div style='x:1\\"a;background:url(https://evil.example/x);y:1\\"'>ok</div>""")
    assert "evil.example" not in css_escaped.html and "style=" not in css_escaped.html
    style_escaped = clean('<style>div{x:1\\"a;background:url(https://evil.example/s)}</style>')
    assert "evil.example" not in style_escaped.html
    svg_entity = clean('<svg><style>&#x75;rl(https://evil.example/s)</style></svg>')
    assert "evil.example" not in svg_entity.html and "<style" not in svg_entity.html
