"""T59/D64 Build 1 interactive preview preparation, serving and revocation."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import httpx
import pytest

from chat_harness.api import APP_CSP
from chat_harness.controller import Controller
from chat_harness.interactive_preview import InteractivePreviewServer, load_all_vendor_assets, load_vendor_assets, prepare_interactive
from chat_harness.storage.store import ConversationStore
from support import adapter_for, answer_body, make_binding, respond, transport
from test_preview import CHROME, answered, serving

pytestmark = pytest.mark.anyio

ORIGIN = "http://127.0.0.1:9999"
TOKEN = "token-fixture"
HTML = '<!doctype html>\n<html><head></head><body><script type="module">\nimport * as THREE from "three";\n</script></body></html>'


def prep(source: str):
    return prepare_interactive(source, origin=ORIGIN, token=TOKEN, parent_origin="http://127.0.0.1:8765")


def test_vendor_assets_match_their_pinned_digests(tmp_path):
    assets = load_vendor_assets()
    assert {"three.module.js", "three.core.js", "addons/controls/OrbitControls.js", "addons/environments/RoomEnvironment.js"}.issubset(assets)
    assert len(assets) == 77 and len(assets["three.core.js"]) == 1_403_455
    copied = tmp_path / "three"
    copied.mkdir()
    for name, body in assets.items():
        target = copied / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
    (copied / "manifest.json").write_text((Path("src/chat_harness/web/vendor/three/manifest.json")).read_text())
    (copied / "addons/controls/OrbitControls.js").write_bytes(assets["addons/controls/OrbitControls.js"] + b"x")
    with pytest.raises(ValueError, match="digest"):
        load_vendor_assets(copied)


def test_all_vendor_assets_match_their_pinned_digests_and_fail_closed(tmp_path):
    assets = load_all_vendor_assets()
    assert len(assets["chartjs/chart.umd.min.js"]) == 205_889
    assert len(assets["mermaid/mermaid.min.js"]) == 2_571_900
    assert len(assets["katex/katex.min.js"]) == 276_574
    assert len(assets["katex/contrib/auto-render.min.js"]) > 0
    assert len(assets["katex/katex.min.css"]) > 0
    assert len([name for name in assets if name.startswith("katex/fonts/") and name.endswith(".woff2")]) == 20
    assert len(assets["p5/p5.min.js"]) == 1_056_654

    root = Path("src/chat_harness/web/vendor")
    copied = tmp_path / "vendor"
    for library in ("three", "chartjs", "mermaid", "katex", "p5"):
        shutil.copytree(root / library, copied / library)
    target = copied / "chartjs" / "chart.umd.min.js"
    target.write_bytes(target.read_bytes() + b"x")
    with pytest.raises(ValueError, match="digest"):
        load_all_vendor_assets(copied)


def test_prepare_rewrites_approved_classic_libraries_and_katex_css():
    source = (
        '<html>\n<head>\n<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.21/dist/katex.min.css?x#y">\n'
        '<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js?x#y"></script>\n'
        '<script src="https://unpkg.com/mermaid@11.4.1/dist/mermaid.min.js"></script>\n'
        '<script src="https://cdnjs.cloudflare.com/ajax/libs/KaTeX/0.16.21/katex.min.js"></script>\n'
        '<script src="https://cdn.jsdelivr.net/npm/katex@0.16.21/dist/contrib/auto-render.min.js"></script>\n'
        '<script src="https://cdn.jsdelivr.net/npm/p5@1.11.3/lib/p5.min.js"></script>\n'
        '</head><body></body></html>'
    )
    prepared = prep(source)
    assert prepared.ok, prepared.issues
    assert prepared.html is not None and prepared.html.count("\n") == source.count("\n")
    base = "http://127.0.0.1:9999/s/token-fixture/vendor/"
    for asset in ("chartjs/chart.umd.min.js", "mermaid/mermaid.min.js", "katex/katex.min.js",
                  "katex/contrib/auto-render.min.js", "katex/katex.min.css", "p5/p5.min.js"):
        assert base + asset in prepared.html
        assert asset in {m["to"] for m in prepared.mappings}


def test_prepare_classic_library_before_importmap_keeps_importmap_position():
    source = ('<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js"></script>\n'
              '<script type="importmap">{"imports":{"three":"https://unpkg.com/three@0.180.0/build/three.module.js"}}</script>\n'
              '<script type="module">import * as THREE from "three";</script>')
    prepared = prep(source)
    assert prepared.ok, prepared.issues
    assert prepared.html is not None and prepared.html.count("\n") == source.count("\n")
    assert prepared.html.count('type="importmap"') == 1
    assert prepared.html.index('type="importmap"') < prepared.html.index('import * as THREE')
    assert "vendor/chartjs/chart.umd.min.js" in prepared.html


def test_prepare_refuses_unquoted_recognized_script_url():
    prepared = prep('<script src=https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js></script>')
    assert not prepared.ok and any("external script sources" in issue for issue in prepared.issues)


@pytest.mark.parametrize("source", [
    '<script type="importmap" src="https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js"></script>',
    '<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js">',
])
def test_prepare_refuses_importmap_src_and_unclosed_script_source(source):
    prepared = prep(source)
    assert not prepared.ok and any("external script source" in issue for issue in prepared.issues)


@pytest.mark.parametrize("source,match", [
    ('<link rel="stylesheet" href="https://evil.invalid/a.css">', "<link>"),
    ('<script src="https://evil.invalid/chart.umd.min.js"></script>', "external script source"),
    ('<script src="https://cdn.jsdelivr.net/npm/unknown@1/x.js"></script>', "external script source"),
])
def test_prepare_still_refuses_unapproved_links_and_classic_scripts(source, match):
    prepared = prep(source)
    assert not prepared.ok and any(match in issue for issue in prepared.issues)


def test_preview_server_serves_library_content_types_and_rejects_paths():
    server = InteractivePreviewServer({"127.0.0.1:8765"})
    try:
        token, url = server.start_session("<html></html>")
        base = url.rsplit("/", 1)[0] + "/vendor/"
        with httpx.Client() as raw:
            js = raw.get(base + "chartjs/chart.umd.min.js")
            css = raw.get(base + "katex/katex.min.css")
            font = raw.get(base + "katex/fonts/KaTeX_Main-Regular.woff2")
            assert js.status_code == 200 and js.headers["content-type"] == "text/javascript; charset=utf-8"
            assert css.status_code == 200 and css.headers["content-type"] == "text/css; charset=utf-8"
            assert font.status_code == 200 and font.headers["content-type"] == "font/woff2"
            for response in (js, css, font):
                assert response.headers["access-control-allow-origin"] == "*"
            assert raw.get(base + "missing.js").status_code == 404
            assert raw.get(base + "..%2F..%2Fmanifest.json").status_code == 404
    finally:
        server.close()


def test_prepare_plain_html_and_three_imports_preserves_lines():
    prepared = prep(HTML)
    assert prepared.ok and prepared.issues == []
    assert prepared.html is not None and prepared.html.count("\n") == HTML.count("\n")
    assert prepared.html.count("<script") >= 3
    assert {m["to"] for m in prepared.mappings} == {"three.module.js"}
    assert "http://127.0.0.1:9999/s/token-fixture/vendor/three.module.js" in prepared.html


def test_prepare_maps_cdn_imports_and_multiline_importmap_without_rewriting_user_js():
    source = ('<html><head><script type="importmap">{\n "imports": {\n'
              '  "three": "https://unpkg.com/three@0.170.0/build/three.module.js"\n }\n}</script>'
              '<script type="module">\nimport { OrbitControls } from "https://cdn.jsdelivr.net/npm/three@0.180.0/examples/jsm/controls/OrbitControls.js";\n'
              '// https://threejs.org and fetch in a comment stay inert\n</script></head></html>')
    prepared = prep(source)
    assert prepared.ok, prepared.issues
    assert prepared.html is not None and prepared.html.count("\n") == source.count("\n")
    assert '// https://threejs.org and fetch in a comment stay inert' in prepared.html
    assert {m["to"] for m in prepared.mappings} == {"three.module.js", "addons/controls/OrbitControls.js"}


def test_prepare_recognized_module_script_src_is_rewritten():
    source = '<script type="module" src="https://unpkg.com/three@0.180.0/build/three.module.js"></script>\n<p>x</p>'
    prepared = prep(source)
    assert prepared.ok and prepared.html is not None
    assert "/vendor/three.module.js" in prepared.html and prepared.html.count("\n") == 1


@pytest.mark.parametrize("source,match", [
    ('<script src="https://cdn.example/three.min.js"></script>', "Legacy pre-r148"),
    ('<script type="importmap">{}</script><script type="importmap">{}</script>', "at most one"),
    ('<script type="module"></script><script type="importmap">{}</script>', "before module"),
    ('<script type="importmap">not json</script>', "valid JSON"),
    ('<script type="module">import x from "https://evil.invalid/x.js"</script>', "external module import"),
    ('<link rel="preconnect" href="//e">', "<link>"),
    ('<meta http-equiv="refresh" content="0">', "refresh"),
    ('<iframe src="https://e"></iframe>', "<iframe>"),
    ('<base href="https://e">', "<base>"),
    ('<style>@import url(//e/x.css)</style>', "external CSS"),
    ('<img src="data:image/svg+xml,<svg/>">', "SVG data"),
    ('<script>new RTCPeerConnection()</script>', "RTCPeerConnection"),
    ('<script>new Worker("x.js")</script>', "Worker"),
    ('<script>new WebSocket("wss://e")</script>', "WebSocket"),
    ('<script>navigator.sendBeacon("https://e")</script>', "sendBeacon"),
    ('<script>fetch("https://evil.invalid/x")</script>', "fetch"),
])
def test_prepare_refuses_egress_and_legacy_constructs(source, match):
    prepared = prep(source)
    assert not prepared.ok and any(match in issue for issue in prepared.issues)


async def start_block(client, answer: str = f"```html\n{HTML}\n```"):
    cid, turn = await answered(client)
    response = await client.post("/api/interactive-preview/sessions", headers={"sec-ch-ua": CHROME}, json={
        "kind": "block", "turn_id": turn["id"], "answer_message_id": turn["answer_message_id"], "block_index": 0})
    assert response.status_code == 201, response.text
    return cid, response.json()


async def test_interactive_session_routes_are_strictly_framed_and_revocable(tmp_path):
    replies = iter([lambda: respond(answer_body(f"```html\n{HTML}\n```"))])
    async with serving(tmp_path, replies) as client:
        _, session = await start_block(client)
        url = session["url"]
        async with httpx.AsyncClient() as raw:
            assert (await raw.get(url, headers={"Sec-Fetch-Dest": "document"})).status_code == 403
            framed = await raw.get(url, headers={"Sec-Fetch-Dest": "iframe"})
            assert framed.status_code == 200
            assert "sandbox allow-scripts" in framed.headers["content-security-policy"]
            assert "connect-src 'none'" in framed.headers["content-security-policy"]
            assert "clipboard-write=()" in framed.headers["permissions-policy"]
            vendor = await raw.get(url.rsplit("/", 1)[0] + "/vendor/three.module.js")
            assert vendor.status_code == 200 and len(vendor.content) == 603_113
            assert vendor.headers["access-control-allow-origin"] == "*"
            base = url.rsplit("/", 1)[0] + "/vendor/"
            room = await raw.get(base + "addons/environments/RoomEnvironment.js")
            assert room.status_code == 200 and room.headers["access-control-allow-origin"] == "*"
            pass_asset = await raw.get(base + "addons/postprocessing/Pass.js")
            assert pass_asset.status_code == 200 and pass_asset.headers["access-control-allow-origin"] == "*"
            assert (await raw.get(base + "../three.module.js")).status_code == 404
            assert (await raw.get(base + "addons/../../manifest.json")).status_code == 404
        stopped = await client.delete(f"/api/interactive-preview/sessions/{session['token']}", headers={"sec-ch-ua": CHROME})
        assert stopped.status_code == 200 and stopped.json() == {"stopped": True}
        async with httpx.AsyncClient() as raw:
            assert (await raw.get(url, headers={"Sec-Fetch-Dest": "iframe"})).status_code == 404


async def test_interactive_sessions_start_for_combined_files_and_archive_is_refused(tmp_path):
    answer = "```html\n<p>one</p>\n```\n\n```html\n<p>two</p>\n```"
    async with serving(tmp_path, iter([lambda: respond(answer_body(answer))])) as client:
        cid, turn = await answered(client)
        sources = [{"turn_id": turn["id"], "answer_message_id": turn["answer_message_id"], "block_index": n} for n in (0, 1)]
        made = await client.post(f"/api/conversations/{cid}/files", json={"name": "pond.html", "sources": sources})
        assert made.status_code == 201, made.text
        file = made.json()
        started = await client.post("/api/interactive-preview/sessions", headers={"sec-ch-ua": CHROME}, json={
            "kind": "file", "conversation_id": cid, "file_id": file["id"], "revision": file["revision"]})
        assert started.status_code == 201, started.text
        archived = await client.patch(f"/api/conversations/{cid}", json={"archived": True})
        assert archived.status_code == 200
        again = await client.post("/api/interactive-preview/sessions", headers={"sec-ch-ua": CHROME}, json={
            "kind": "file", "conversation_id": cid, "file_id": file["id"], "revision": file["revision"]})
        assert again.status_code == 403 and "active conversation" in again.text
        async with httpx.AsyncClient() as raw:
            assert (await raw.get(started.json()["url"], headers={"Sec-Fetch-Dest": "iframe"})).status_code == 404


async def test_mutating_loopback_origin_and_server_close(tmp_path):
    server = InteractivePreviewServer({"127.0.0.1:8765"})
    try:
        assert server.port > 0 and server.origin.startswith("http://127.0.0.1:")
    finally:
        server.close(); server.close()
    replies = iter([lambda: respond(answer_body("<p>x</p>"))])
    async with serving(tmp_path, replies) as client:
        refused = await client.post("/api/interactive-preview/sessions", headers={"sec-ch-ua": CHROME, "origin": "null"},
                                    json={"kind": "block", "turn_id": "x", "answer_message_id": "x", "block_index": 0})
        assert refused.status_code == 403 and refused.json()["error"]["code"] == "forbidden"


def test_prepare_accepts_official_three_addon_importmap_prefix():
    source = ('<script type="importmap">{"imports":{"three/addons/":'
              '"https://cdn.jsdelivr.net/npm/three@0.180.0/examples/jsm/"}}</script>\n'
              '<script type="module">import { OrbitControls } from "three/addons/controls/OrbitControls.js";</script>')
    prepared = prep(source)
    assert prepared.ok, prepared.issues
    assert prepared.html is not None and prepared.html.count("\n") == source.count("\n")
    assert "three/addons/controls/OrbitControls.js" in prepared.html


@pytest.mark.parametrize("source,match", [
    ('<script type="module">import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js"</script>', "unbundled module import"),
    ('<script type="importmap">{"imports":{"x":"/api/memory"}}</script>', "unmapped import-map entry"),
])
def test_prepare_refuses_unbundled_addons_and_unknown_importmap_targets(source, match):
    prepared = prep(source)
    assert not prepared.ok and any(match in issue for issue in prepared.issues)


def test_prepare_recomputes_importmap_offsets_after_module_src_rewrite():
    source = ('<script\n type="importmap">{\n "imports": {\n  "three": "https://unpkg.com/three@0.180.0/build/three.module.js"\n }\n}</script>\n'
              '<script type="module" src="https://unpkg.com/three@0.180.0/build/three.module.js"></script>\n'
              '<script type="module">import * as THREE from "three";</script>')
    prepared = prep(source)
    assert prepared.ok, prepared.issues
    assert prepared.html is not None and prepared.html.count("\n") == source.count("\n")
    assert prepared.html.index('type="importmap"') < prepared.html.index('src="http://127.0.0.1:9999/s/token-fixture/vendor/three.module.js"')


async def make_file_session(client):
    answer = "```html\n<p>one</p>\n```\n\n```html\n<p>two</p>\n```"
    cid, turn = await answered(client)
    sources = [{"turn_id": turn["id"], "answer_message_id": turn["answer_message_id"], "block_index": n} for n in (0, 1)]
    made = await client.post(f"/api/conversations/{cid}/files", json={"name": "scene.html", "sources": sources})
    assert made.status_code == 201, made.text
    file = made.json()
    started = await client.post("/api/interactive-preview/sessions", headers={"sec-ch-ua": CHROME}, json={
        "kind": "file", "conversation_id": cid, "file_id": file["id"], "revision": file["revision"]})
    assert started.status_code == 201, started.text
    return cid, file, started.json()


async def revoked_404(url: str) -> None:
    async with httpx.AsyncClient() as raw:
        assert (await raw.get(url, headers={"Sec-Fetch-Dest": "iframe"})).status_code == 404
        assert (await raw.get(url.rsplit("/", 1)[0] + "/vendor/three.module.js")).status_code == 404


async def test_file_edit_and_conversation_deletion_revoke_sessions(tmp_path):
    answer = "```html\n<p>one</p>\n```\n\n```html\n<p>two</p>\n```"
    async with serving(tmp_path, iter([lambda: respond(answer_body(answer)), lambda: respond(answer_body(answer))])) as client:
        cid, file, session = await make_file_session(client)
        edited = await client.put(f"/api/conversations/{cid}/files/{file['id']}", json={
            "revision": file["revision"], "name": file["name"], "body": "<p>edited</p>"})
        assert edited.status_code == 200, edited.text
        await revoked_404(session["url"])

        cid2, file2, session2 = await make_file_session(client)
        deleted = await client.delete(f"/api/conversations/{cid2}")
        assert deleted.status_code == 200, deleted.text
        await revoked_404(session2["url"])


async def test_app_csp_frame_src_is_exact_or_ephemerally_widened(tmp_path):
    replies = iter([lambda: respond(answer_body("<p>x</p>"))])
    async with serving(tmp_path, replies, preview=False) as client:
        page = await client.get("/")
        assert page.headers["content-security-policy"] == APP_CSP
    async with serving(tmp_path, iter([lambda: respond(answer_body("<p>x</p>"))]), preview=True) as client:
        page = await client.get("/")
        csp = page.headers["content-security-policy"]
        assert csp.startswith(APP_CSP.replace("frame-src 'self'", "frame-src 'self' http://127.0.0.1:"))
        assert "frame-src 'self' http://127.0.0.1:" in csp


async def test_controller_revocation_and_shutdown_close_preview_server(tmp_path):
    binding = make_binding("hosted", execution={"max_attempts_per_turn": 4})
    t = transport(lambda request: respond(answer_body("<p>x</p>")))
    store = ConversationStore.open(tmp_path / "controller-preview.db", synthetic=True)
    controller = Controller(store, {"hosted": binding}, make=lambda b: adapter_for(b, t))
    server = InteractivePreviewServer({"127.0.0.1:8765"})
    controller.add_preview_revoke_hook(server.revoke_for_conversation)
    controller.add_shutdown_hook(server.close)
    try:
        token, url = server.start_session("<html></html>", conversation_id="conversation")
        async with httpx.AsyncClient() as raw:
            assert (await raw.get(url, headers={"Sec-Fetch-Dest": "iframe"})).status_code == 200
        controller._revoke_preview(None)
        async with httpx.AsyncClient() as raw:
            assert (await raw.get(url, headers={"Sec-Fetch-Dest": "iframe"})).status_code == 404
        await controller.shutdown()
        assert not server.thread.is_alive()
    finally:
        server.close()
        store.close()


def test_manifest_addon_transitive_import_closure():
    root = Path("src/chat_harness/web/vendor/three")
    manifest = json.loads((root / "manifest.json").read_text())
    assets = set(manifest["assets"])
    pattern = re.compile(r"(?:import|export)\s+(?:[^'\";]+?\s+from\s+)?[\"']([^\"']+)[\"']")
    missing = []
    bare = set()
    for path in (root / "addons").rglob("*.js"):
        rel = path.relative_to(root / "addons").as_posix()
        for spec in pattern.findall(path.read_text(errors="replace")):
            if spec.startswith(("./", "../")):
                parts = []
                for part in [*rel.split("/")[:-1], *spec.split("/")]:
                    if part in ("", "."):
                        continue
                    if part == "..":
                        if parts:
                            parts.pop()
                    else:
                        parts.append(part)
                dep = "/".join(parts)
                if not dep.endswith(".js"):
                    dep += ".js"
                if "addons/" + dep not in assets:
                    missing.append((rel, spec, dep))
            elif spec != "three" and ("addons/" + spec.removeprefix("three/addons/").removeprefix("three/examples/jsm/")) not in assets:
                bare.add((rel, spec))
    assert missing == []
    assert bare == set()


@pytest.mark.parametrize("spec", [
    "three/addons/environments/RoomEnvironment.js",
    "three/addons/objects/Water.js",
    "three/addons/objects/Sky.js",
    "three/addons/postprocessing/UnrealBloomPass.js",
])
def test_prepare_maps_common_bundled_addons(spec):
    prepared = prep(f'<script type="module">import x from "{spec}"</script>')
    assert prepared.ok, prepared.issues
    assert prepared.html is not None and '"three/addons/":"http://127.0.0.1:9999/s/token-fixture/vendor/addons/"' in prepared.html


def test_prepare_refuses_unbundled_addon_and_traversal():
    for spec in ("three/addons/loaders/DefinitelyMissingLoader.js", "three/addons/../../manifest.json"):
        prepared = prep(f'<script type="module">import x from "{spec}"</script>')
        assert not prepared.ok and any("unbundled module import" in issue for issue in prepared.issues)


def test_interactive_hardening_blocks_script_escapes_handlers_svg_entities_and_css_escapes():
    from chat_harness.interactive_preview import _inserted_importmap

    assert _inserted_importmap({"a</script>": "/s/t/vendor/x.js"}).count("</script>") == 1
    assert "\\u003c" in _inserted_importmap({"a</script>": "/s/t/vendor/x.js"})

    bad_key = prep('<script type="importmap">{"imports":{"bad</script>":"three"}}</script>')
    assert not bad_key.ok

    broad_close = prep('<script type="module">const a=1;</script foo><script>new RTCPeerConnection()</script>')
    assert not broad_close.ok

    unclosed = prep('<script type="module">const a=1;')
    unclosed_bad = prep('<script>new RTCPeerConnection()')
    assert unclosed.ok and not unclosed_bad.ok

    handler = prep('<body onload="new RTCPeerConnection()"><p>hi</p></body>')
    assert not handler.ok

    svg_entity = prep('<svg><style>&#x75;rl(https://evil.example/s)</style></svg>')
    assert not svg_entity.ok

    css_escape = prep("""<div style='x:1\\"a;background:url(https://evil.example/x)'>hi</div>""")
    assert not css_escape.ok


def test_interactive_preview_server_bounds_sessions_and_revokes_by_conversation():
    server = InteractivePreviewServer({"127.0.0.1:8765"})
    try:
        tokens = [server.start_session(f"<html>{i}</html>", conversation_id=f"c{i % 2}")[0] for i in range(10)]
        assert len(server._sessions) == server.MAX_SESSIONS
        assert all(tok not in server._sessions for tok in tokens[:2])
        server.revoke(conversation_id="c0")
        remaining_cids = {entry.conversation_id for entry in server._sessions.values()}
        assert remaining_cids == {"c1"}
    finally:
        server.close()
