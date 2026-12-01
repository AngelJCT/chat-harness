// T51a Step 0, the driver (docs/tickets/T51.md, "Step 0 again, for the revised design"). Node 22, no package.
// run.py starts it once the observer and the harness are up and the synthetic turn exists. It opens the installed
// Google Chrome in a window with a new empty profile inside the work folder, drives it over its debugging port
// (Node's own WebSocket), and writes what it saw as one JSON record, <work>/record.json. It never overwrites a file.
// Usage: node driver.mjs --work DIR --harness-port N --cdp-port M
import { spawn, execFileSync } from "node:child_process";
import { readFileSync, writeFileSync, existsSync, mkdirSync, readdirSync } from "node:fs";
import { createHash } from "node:crypto";
import * as nodeModule from "node:module";
import { parseArgs } from "node:util";
import vm from "node:vm";

const { values: opts } = parseArgs({ options: {
  work: { type: "string" }, "harness-port": { type: "string" }, "cdp-port": { type: "string" } } });
if (!opts.work || !opts["harness-port"] || !opts["cdp-port"])
  throw new Error("usage: node driver.mjs --work DIR --harness-port N --cdp-port M");
const HERE = new URL(".", import.meta.url).pathname;
const ROOT = new URL("../../", import.meta.url).pathname;
const W = opts.work.endsWith("/") ? opts.work : opts.work + "/";
const RECORD = W + "record.json";
if (existsSync(RECORD)) throw new Error("refusing to overwrite " + RECORD);
const H = `http://127.0.0.1:${opts["harness-port"]}`;
const CDP = Number(opts["cdp-port"]);
const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const FLAGS = [`--remote-debugging-port=${CDP}`, `--user-data-dir=${W}chrome-profile`, "--no-first-run",
  "--no-default-browser-check", "--window-size=1100,900",
  // a window covered by another is treated as hidden and is not laid out; this keeps the page visible while covered
  "--disable-backgrounding-occluded-windows", "about:blank"];
const WAIT = { settle_ms: 2000, load_ms: 6000, hover_ms: 1500, after_click_ms: 3000, refresh_ms: 5000,
  control_main_ms: 8000, quiet_ms: 1500, parse_ms: 3000, tab_ms: 300 };
const MAX_TABS = 20;

// --- the page's own check, from frontend/src/previewCheck.ts, with its types stripped --------------------------------
if (typeof nodeModule.stripTypeScriptTypes !== "function")
  throw new Error("this Node has no stripTypeScriptTypes in node:module (Node 22.13 or later has it); the driver "
    + "evaluates frontend/src/previewCheck.ts in the page and keeps no copy of its logic, so it stops here");
const CHECK_TS = ROOT + "frontend/src/previewCheck.ts";
// UNVERIFIED: "strip" mode blanks `export type ...` whole; only `export` before a function or const is left to drop.
const CHECK_JS = nodeModule.stripTypeScriptTypes(readFileSync(CHECK_TS, "utf8"), { mode: "strip" })
  .replace(/^(\s*)export\s+/gm, "$1");
// Evaluated as one expression, so the page gets the function and nothing leaks into its global scope.
const CHECK_EXPRESSION = `window.__step0CheckCleaned = (() => {\n${CHECK_JS}\n;return checkCleaned;\n})(); "ok"`;
new vm.Script(CHECK_EXPRESSION, { filename: "previewCheck.ts, types stripped" }); // throws here if it does not parse

const ids = JSON.parse(readFileSync(W + "ids.json"));
const info = JSON.parse(readFileSync(W + "info.json"));
const previewUrl = (n, q = "") => `${H}/api/turns/${ids.turn_id}/answers/${ids.answer_message_id}/blocks/${n}/preview${q}`;
const checkUrl = (n) => `${H}/api/turns/${ids.turn_id}/answers/${ids.answer_message_id}/blocks/${n}/preview/check`;
const AS_WRITTEN = "?step0=as-written", NO_POLICY = "?step0=no-policy";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const jsonl = (f) => (existsSync(f) ? readFileSync(f, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l)) : []);
const sha256 = (path) => createHash("sha256").update(readFileSync(path)).digest("hex");
const errors = [];
const HARNESS_LOG = W + "harness.jsonl", OBSERVER_LOG = W + "observer.jsonl";
const MARK_RE = new RegExp(info.mark + "\\d+");
const withoutFragment = (url) => (url || "").split("#")[0];

// --- the two logs: what reached the harness, what reached the observer ---------------------------------------------
const mark = () => ({ h: jsonl(HARNESS_LOG).length, o: jsonl(OBSERVER_LOG).length, e: events.length });
// The harness page's own reads (the app's fetches) are left out of each case; they say nothing about the preview.
const pageRead = (x) => x.method === "GET" && x.request_headers["sec-fetch-dest"] === "empty" &&
  x.request_headers["sec-fetch-site"] === "same-origin" && !x.query.includes("step0");
// What reached the observer, by name. A connection on which no request arrived is counted per port.
function reached(list) {
  const c = {}, conn = {}, http = {};
  for (const e of list) {
    if (e.kind === "tcp_connect") conn[e.port] = (conn[e.port] || 0) + 1;
    if (e.kind === "http") { http[e.port] = (http[e.port] || 0) + 1; const k = `http ${e.port} ${e.path.split("?")[0]}`; c[k] = (c[k] || 0) + 1; }
    if (e.kind === "udp") c[`udp ${e.port} datagram`] = (c[`udp ${e.port} datagram`] || 0) + 1;
  }
  for (const p of Object.keys(conn)) if (conn[p] > (http[p] || 0)) c[`tcp ${p} connection, nothing sent`] = conn[p] - (http[p] || 0);
  return c;
}
// Wait until the observer has been silent, so a request line is never read without its connection or after its case.
async function quiet() {
  let n = jsonl(OBSERVER_LOG).length;
  for (let waited = 0; waited < 15000;) {
    await sleep(WAIT.quiet_ms); waited += WAIT.quiet_ms;
    const now = jsonl(OBSERVER_LOG).length;
    if (now === n) return;
    n = now;
  }
}
// Every window reads the page's visibility: a case read while the page was not visible does not count.
async function visibility(session) {
  try {
    const r = await send("Runtime.evaluate", { returnByValue: true, expression: "document.visibilityState" }, session);
    return r.exceptionDetails ? "unknown: " + r.exceptionDetails.text : r.result.value ?? "unknown";
  } catch (e) { return "unknown: " + e.message; }
}
async function since(m, session = S) {
  const page_visibility = await visibility(session);
  await quiet();
  const harness = jsonl(HARNESS_LOG).slice(m.h);
  const kept = harness.filter((x) => !pageRead(x)).map(({ at, ...x }) => x);
  const observer = jsonl(OBSERVER_LOG).slice(m.o).map(({ at, n, ...x }) => x);
  const fresh = events.slice(m.e);
  return {
    page_visibility,
    harness_requests: kept,
    harness_page_reads_omitted: harness.length - kept.length,
    reached_the_observer: reached(observer),
    observer_events: observer,
    new_page_targets: fresh.filter((e) => e.method === "Target.targetCreated" && e.params.targetInfo.type === "page")
      .map((e) => e.params.targetInfo.url),
    downloads_begun: fresh.filter((e) => e.method === "Browser.downloadWillBegin")
      .map((e) => ({ url: e.params.url, name: e.params.suggestedFilename })),
  };
}
async function state() {
  const list = await (await fetch(`${H}/api/conversations?limit=200`)).json();
  const view = await (await fetch(`${H}/api/conversations/${ids.conversation_id}`)).json();
  return { conversations: list.conversations.map((c) => c.id).sort(),
    fixture_turns: view.turns.map((t) => [t.id, t.answer_message_id, (t.answer_text || "").length]),
    fixture_grants: view.grants };
}
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// --- Chrome over its debugging port --------------------------------------------------------------------------------
if (existsSync(W + "chrome-profile")) throw new Error("the work folder already holds a Chrome profile; Step 0 uses a new empty one");
mkdirSync(W + "chrome-profile");
mkdirSync(W + "downloads", { recursive: true });
const chrome = spawn(CHROME, FLAGS, { stdio: "ignore" });
chrome.on("error", (e) => errors.push({ case: "starting Chrome", error: String(e.message || e) }));
let ws = null;
const events = [];
const pending = new Map();
const children = new Map(); // page session -> frames the browser put in their own process
let seq = 0;
const send = (method, params = {}, sessionId) => new Promise((res, rej) => {
  const id = ++seq;
  pending.set(id, (d) => (d.error ? rej(new Error(`${method}: ${JSON.stringify(d.error)}`)) : res(d.result)));
  ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
});
let S = null;

async function connect() {
  let version = null;
  for (let i = 0; i < 60 && !version; i++) {
    await sleep(500);
    try { version = await (await fetch(`http://127.0.0.1:${CDP}/json/version`)).json(); } catch {}
  }
  if (!version) throw new Error("Chrome did not answer on its debugging port");
  ws = new WebSocket(version.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  ws.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.id) { pending.get(d.id)?.(d); pending.delete(d.id); return; }
    events.push(d);
    if (d.method === "Target.attachedToTarget" && d.sessionId && d.params.targetInfo.type === "iframe") {
      if (!children.has(d.sessionId)) children.set(d.sessionId, new Map());
      children.get(d.sessionId).set(d.params.sessionId, d.params.targetInfo);
    }
    if (d.method === "Target.detachedFromTarget" && d.sessionId) children.get(d.sessionId)?.delete(d.params.sessionId);
  };
}
async function waitEvent(pred, ms, from) {
  for (let t = 0; t < ms; t += 100) {
    if (events.slice(from).some(pred)) return true;
    await sleep(100);
  }
  return false;
}
async function openPage(url = "about:blank") {
  const { targetId } = await send("Target.createTarget", { url });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  for (const m of ["Page.enable", "DOM.enable", "CSS.enable"]) await send(m, {}, sessionId);
  await send("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: false, flatten: true }, sessionId);
  return { targetId, sessionId };
}
async function navigate(T, url) {
  const from = events.length;
  const result = await send("Page.navigate", { url }, T);
  const loaded = await waitEvent((e) => e.sessionId === T && e.method === "Page.loadEventFired", 8000, from);
  return { error_text: result.errorText ?? null, load_event: loaded };
}
const topUrl = async (T) => (await send("Page.getFrameTree", {}, T)).frameTree.frame.url;
// D57: the frame is sandboxed and not inert. Only the positioning style is added.
async function insertFrame(T, src, sandboxed) {
  const { result } = await send("Runtime.evaluate", { returnByValue: true, expression: `(() => {
    document.querySelectorAll("iframe[data-step0]").forEach((f) => f.remove());
    const f = document.createElement("iframe");
    f.setAttribute("data-step0", "1");
    if (${sandboxed}) f.setAttribute("sandbox", "");
    f.style.cssText = "position:fixed;left:0;top:0;width:900px;height:700px;border:0;background:#fff;z-index:2147483647";
    f.src = ${JSON.stringify(src)};
    document.body.appendChild(f);
    return f.outerHTML.replace(/ style="[^"]*"/, "");
  })()` }, T);
  return result.value;
}
// The framed document: under the iframe element when it shares the page's process, else in the frame's own session.
async function frameDoc(T) {
  const { root } = await send("DOM.getDocument", { depth: -1, pierce: true }, T);
  let inner = null;
  (function walk(n) {
    if (n.nodeName === "IFRAME" && (n.attributes || []).includes("data-step0")) inner = n.contentDocument ?? null;
    else (n.children || []).forEach(walk);
  })(root);
  if (inner) return { session: T, nodeId: inner.nodeId, url: inner.documentURL, where: "the page's process" };
  for (const cs of children.get(T)?.keys() ?? []) {
    try {
      await send("DOM.enable", {}, cs); await send("CSS.enable", {}, cs);
      const doc = (await send("DOM.getDocument", { depth: 0 }, cs)).root;
      return { session: cs, nodeId: doc.nodeId, url: doc.documentURL, where: "its own process" };
    } catch {}
  }
  return null;
}
async function topDoc(T) {
  const { root } = await send("DOM.getDocument", { depth: 0 }, T);
  return { session: T, nodeId: root.nodeId, url: root.documentURL, where: "top level" };
}
async function style(d, selector, name) {
  try {
    const { nodeId } = await send("DOM.querySelector", { nodeId: d.nodeId, selector }, d.session);
    if (!nodeId) return null;
    return (await send("CSS.getComputedStyleForNode", { nodeId }, d.session)).computedStyle.find((p) => p.name === name)?.value ?? null;
  } catch (e) { return "error: " + e.message; }
}
async function inspect(d, clickedId = null) {
  if (!d) return { found: false };
  const { outerHTML } = await send("DOM.getOuterHTML", { nodeId: d.nodeId }, d.session);
  const text = (id) => outerHTML.match(new RegExp(`id="?${id}"?[^>]*>([^<]*)<`))?.[1] ?? null;
  return { found: true, where: d.where, url: d.url, fixture_mark: text("fixture-mark"),
    style_marker_text: text("style-marker"), style_marker_color: await style(d, "#style-marker", "color"),
    script_marker_text: text("script-marker"), observer_page_text: text("observer"),
    holds_fixture_text: MARK_RE.test(outerHTML),
    // the fixture gives a focused link or button this outline colour, so it shows the press landed on it
    ...(clickedId ? { clicked_element_outline: await style(d, "#" + clickedId, "outline-color") } : {}),
    html_chars: outerHTML.length, html_start: outerHTML.slice(0, 240) };
}
async function point(d, id) {
  if (!d) return null;
  const { nodeId } = await send("DOM.querySelector", { nodeId: d.nodeId, selector: "#" + id }, d.session);
  if (!nodeId) return null;
  let q = null;
  for (let i = 0; i < 20 && !q; i++) {  // a frame in its own process may not be laid out yet
    try { q = (await send("DOM.getBoxModel", { nodeId }, d.session)).model.content; } catch { await sleep(300); }
  }
  if (!q) throw new Error("no box model for #" + id + " after 6 s");
  return { x: Math.round((q[0] + q[2] + q[4] + q[6]) / 4), y: Math.round((q[1] + q[3] + q[5] + q[7]) / 4) };
}
const hover = (T, p) => send("Input.dispatchMouseEvent", { type: "mouseMoved", x: p.x, y: p.y }, T);
async function press(T, p) {
  await send("Input.dispatchMouseEvent", { type: "mousePressed", x: p.x, y: p.y, button: "left", clickCount: 1 }, T);
  await send("Input.dispatchMouseEvent", { type: "mouseReleased", x: p.x, y: p.y, button: "left", clickCount: 1 }, T);
}
async function key(T, k, vk, text) {
  await send("Input.dispatchKeyEvent", { type: text ? "keyDown" : "rawKeyDown", key: k, code: k, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk, ...(text ? { text } : {}) }, T);
  await send("Input.dispatchKeyEvent", { type: "keyUp", key: k, code: k, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk }, T);
}
async function shot(T, name) {
  try { writeFileSync(W + name, Buffer.from((await send("Page.captureScreenshot", { format: "png" }, T)).data, "base64")); } catch {}
}
async function closeExtraPages(keep) {
  for (const t of (await send("Target.getTargets")).targetInfos)
    if (t.type === "page" && !keep.includes(t.targetId)) await send("Target.closeTarget", { targetId: t.targetId }).catch(() => {});
}
// Every page_visibility a case read, wherever it sits in the case.
function visibilities(x, out = []) {
  if (x && typeof x === "object") {
    if (typeof x.page_visibility === "string") out.push(x.page_visibility);
    for (const [k, v] of Object.entries(x)) if (!["observer_events", "harness_requests"].includes(k)) visibilities(v, out);
  }
  return out;
}
async function attempt(name, fn) {
  try {
    const result = await fn();
    const hidden = visibilities(result).filter((v) => v !== "visible");
    if (hidden.length) {
      errors.push({ case: name, error: `the page was not visible: ${JSON.stringify([...new Set(hidden)])}; the case does not count` });
      result.not_counted = "the page was not visible";
    }
    return result;
  } catch (e) { errors.push({ case: name, error: String(e.message || e) }); return { error: String(e.message || e) }; }
}

// --- the cases -----------------------------------------------------------------------------------------------------
let keep = [];
const home = async () => { const r = await navigate(S, H + "/"); await sleep(WAIT.settle_ms); return r; };
const loadWait = (block) => (block.index === 1 ? WAIT.refresh_ms : WAIT.load_ms);
const inPlace = (d, url) => Boolean(d?.found && d.holds_fixture_text && withoutFragment(d.url) === url);

// The frame on load: the framed document, what reached the observer and the harness.
async function frameLoad(name, block, q) {
  return attempt(name, async () => {
    await home(); await quiet();
    const url = previewUrl(block.index, q);
    const m = mark();
    const element = await insertFrame(S, url, true);
    await sleep(loadWait(block));
    const document = await inspect(await frameDoc(S));
    await shot(S, name.replace(/[^a-z0-9-]+/gi, "_") + ".png");
    return { iframe_element: element, url, document, top_url: await topUrl(S), ...(await since(m)) };
  });
}
// One id in a fresh frame: the pointer moved over it, then pressed.
async function framePress(name, block, q, id) {
  return attempt(name, async () => {
    await home(); await quiet();
    const url = previewUrl(block.index, q);
    const m = mark();
    await insertFrame(S, url, true);
    await sleep(WAIT.settle_ms);
    const on_load = await since(m);
    const at = await point(await frameDoc(S), id);
    if (!at) throw new Error(`no #${id} in the framed document`);
    const bottom_before = id === "link-here" ? await point(await frameDoc(S), "bottom") : undefined;
    const m2 = mark();
    await hover(S, at);
    await sleep(WAIT.hover_ms);
    const on_hover = await since(m2);
    const m3 = mark();
    await press(S, at);
    await sleep(WAIT.after_click_ms);
    const on_press = await since(m3);
    const document_after = await inspect(await frameDoc(S), id);
    const result = { url, at, on_load, on_hover, on_press, document_after, top_url: await topUrl(S),
      frame_in_place: inPlace(document_after, url) };
    if (id === "link-here") {
      const bottom_after = await point(await frameDoc(S), "bottom").catch(() => null);
      Object.assign(result, { bottom_y_before: bottom_before?.y ?? null, bottom_y_after: bottom_after?.y ?? null });
    }
    await closeExtraPages(keep);
    return result;
  });
}
// One id in a fresh frame: focus the frame, Tab until the id shows focus, then Enter. Enter is pressed only on the
// id itself: if Tab never reaches it (a link with no address takes no focus), focus may have left the frame for the
// harness page, and Enter there would act on the page.
async function frameKeys(name, block, q, id) {
  return attempt(name, async () => {
    await home(); await quiet();
    const url = previewUrl(block.index, q);
    await insertFrame(S, url, true);
    await sleep(WAIT.settle_ms);
    const m = mark();
    const { result } = await send("Runtime.evaluate", { returnByValue: true, expression:
      `(() => { const f = document.querySelector("iframe[data-step0]"); f.focus(); return document.activeElement === f; })()` }, S);
    // UNVERIFIED: the computed outline-color shows :focus for a frame drawn in its own process, as the probe's
    // "link_outline_after_tab" suggested; if it never does, no Enter is pressed and the record says so per id.
    let tabs = 0, focused = false;
    while (tabs < MAX_TABS && !focused) {
      await key(S, "Tab", 9); tabs += 1;
      await sleep(WAIT.tab_ms);
      focused = (await style(await frameDoc(S), "#" + id, "outline-color")) === info.focus_colour;
    }
    if (focused) await key(S, "Enter", 13, "\r");
    await sleep(WAIT.after_click_ms);
    const document_after = await inspect(await frameDoc(S), id);
    const out = { url, iframe_took_focus: result.value, tabs_pressed: tabs, focus_reached_the_id: focused,
      enter_pressed: focused, document_after, top_url: await topUrl(S), frame_in_place: inPlace(document_after, url),
      ...(await since(m)) };
    await closeExtraPages(keep);
    return out;
  });
}
// UNVERIFIED: Runtime.evaluate is not held to the harness page's script-src (no 'unsafe-eval'); the scratch driver's
// insertFrame relied on the same, but evaluating a whole function body there has not been tried.
async function injectCheck() {
  const r = await send("Runtime.evaluate", { returnByValue: true, expression: CHECK_EXPRESSION }, S);
  if (r.exceptionDetails) throw new Error("the page's check did not load: " + JSON.stringify(r.exceptionDetails).slice(0, 400));
}
async function evaluate(expression) {
  const r = await send("Runtime.evaluate", { returnByValue: true, awaitPromise: true, expression }, S);
  if (r.exceptionDetails) throw new Error("evaluation failed: " + JSON.stringify(r.exceptionDetails).slice(0, 400));
  return r.result.value;
}
// The second check (decision 16a), in the harness page with no frame.
async function secondCheck(name, block) {
  return attempt(name, async () => {
    await home(); await quiet();
    await injectCheck();
    const m = mark();
    const cleaned = await evaluate(`(async () => {
      const r = await fetch(${JSON.stringify(checkUrl(block.index))}, { cache: "no-store" });
      const body = await r.json().catch(() => null);
      if (!body || typeof body.cleaned !== "string") return { check_route_status: r.status, check_route_body: body };
      window.__step0Allowed = body.allowed;
      return { check_route_status: r.status, removed: body.removed, cleaned_chars: body.cleaned.length,
        check: window.__step0CheckCleaned(body.cleaned, body.allowed) };
    })()`);
    const fetched = await since(m);
    if (!cleaned.check) throw new Error(`the check route answered ${cleaned.check_route_status}: ${JSON.stringify(cleaned.check_route_body)}`);
    // The block as written: the page's check on it, then the browser's parser alone, while the observer watches.
    const m2 = mark();
    const asWritten = await evaluate(`(() => {
      const text = ${JSON.stringify(block.html)};
      const check = window.__step0CheckCleaned(text, window.__step0Allowed);
      const parsed = new DOMParser().parseFromString(text, "text/html");
      return { check, parsed_elements: Array.from(parsed.getElementsByTagName("*")).map((e) => e.localName) };
    })()`);
    await sleep(WAIT.parse_ms);
    return { check_route: cleaned, fetching_the_cleaned_copy: fetched, as_written: asWritten,
      parsing_as_written: await since(m2) };
  });
}

// --- the run -------------------------------------------------------------------------------------------------------
const cases = { blocks: {} };
let browser = null, windowState = null, state0 = null, state1 = null, state2 = null, state3 = null;
try {
  await connect();
  await send("Target.setDiscoverTargets", { discover: true });
  await send("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: W + "downloads", eventsEnabled: true });
  browser = await send("Browser.getVersion");
  const page = await openPage();
  S = page.sessionId;
  windowState = await send("Browser.getWindowForTarget", { targetId: page.targetId }).catch(() => null);
  keep = [page.targetId];
  await closeExtraPages(keep);
  await home();
  state0 = await state();

  for (const block of info.blocks) {
    const n = block.index, b = {};
    // The cleaned copy, in the frame, on the real preview route.
    b.cleaned = { load: await frameLoad(`blocks.${n}.cleaned.load`, block, ""), presses: {}, keys: {} };
    for (const id of block.press_ids) b.cleaned.presses[id] = await framePress(`blocks.${n}.cleaned.presses.${id}`, block, "", id);
    for (const id of block.press_ids) b.cleaned.keys[id] = await frameKeys(`blocks.${n}.cleaned.keys.${id}`, block, "", id);
    // The block as written, in the same frame under the same policy: load; blocks 0 to 2 keep the scratch presses.
    b.as_written = { load: await frameLoad(`blocks.${n}.as_written.load`, block, AS_WRITTEN), presses: {} };
    if (n === 0) b.as_written.presses["js-link"] = await framePress(`blocks.0.as_written.presses.js-link`, block, AS_WRITTEN, "js-link");
    if (n === 2) for (const id of block.press_ids) b.as_written.presses[id] = await framePress(`blocks.2.as_written.presses.${id}`, block, AS_WRITTEN, id);
    b.second_check = await secondCheck(`blocks.${n}.second_check`, block);
    cases.blocks[n] = b;
  }

  // Direct navigation to the real route: in the tab, and as a new tab.
  cases.direct_same_tab = await attempt("direct_same_tab", async () => {
    await quiet();
    const m = mark();
    const nav = await navigate(S, previewUrl(0));
    await sleep(1000);
    return { navigation: nav, document: await inspect(await topDoc(S)), ...(await since(m)) };
  });
  cases.direct_new_tab = await attempt("direct_new_tab", async () => {
    const m = mark();
    const tab = await openPage(previewUrl(0));
    await sleep(WAIT.settle_ms);
    const result = { document: await inspect(await topDoc(tab.sessionId)), ...(await since(m, tab.sessionId)) };
    await send("Target.closeTarget", { targetId: tab.targetId });
    return result;
  });
  state1 = await state();

  // The API fixture: a state-changing request carrying Origin: null, sent with curl.
  const curl = (...headers) => {
    const out = execFileSync("curl", ["-s", "-o", W + "curl-body.txt", "-w", "%{http_code}", "-X", "POST",
      "-H", "Content-Type: application/json", ...headers.flatMap((h) => ["-H", h]), "-d", "{}", `${H}/api/conversations`]);
    return { status: Number(out.toString()), body: readFileSync(W + "curl-body.txt", "utf8").slice(0, 200) };
  };
  cases.api_origin_null = await attempt("api_origin_null", async () => {
    const m = mark();
    const response = curl("Origin: null");
    return { request: "POST /api/conversations, Origin: null, body {}", response,
      state_after_equals_start: same(await state(), state0), harness_requests: (await since(m)).harness_requests };
  });

  // Positive controls, after every other observation: the blocks as written with no policy.
  cases.control_no_policy_framed_main = await attempt("control_no_policy_framed_main", async () => {
    await home(); await quiet();
    const m = mark();
    const element = await insertFrame(S, previewUrl(0, NO_POLICY), false);
    await sleep(WAIT.control_main_ms);
    const document = await inspect(await frameDoc(S));
    await shot(S, "control-no-policy-framed-main.png");
    const at = await point(await frameDoc(S), "js-link");
    await hover(S, at); await press(S, at);
    await sleep(WAIT.after_click_ms);
    return { iframe_element: element, document, javascript_link_pressed_at: at,
      document_after_click: await inspect(await frameDoc(S)), top_url: await topUrl(S), ...(await since(m)) };
  });
  state2 = await state();
  await home();
  // Each top-level control runs in a tab of its own, closed afterwards.
  const controlTab = (name, n, ms, id = null) => attempt(name, async () => {
    await quiet();
    const m = mark();
    const tab = await openPage();
    const T = tab.sessionId;
    const nav = await navigate(T, previewUrl(n, NO_POLICY));
    await sleep(ms);
    let at = null, before = null;
    if (id) {
      // A press in these controls may open a tab that covers this one (target=_blank), so the visibility that
      // counts is read before the press; the reading after it is kept as page_visibility_after_press, uncounted.
      before = await visibility(T);
      at = await point(await topDoc(T), id); await hover(T, at); await sleep(WAIT.hover_ms); await press(T, at); await sleep(WAIT.after_click_ms);
    }
    const result = { navigation: nav, pressed_at: at, top_url: await topUrl(T).catch(() => null),
      document_after: await inspect(await topDoc(T), id).catch((e) => ({ error: e.message })), ...(await since(m, T)) };
    if (id) Object.assign(result, { page_visibility: before, page_visibility_after_press: result.page_visibility });
    await closeExtraPages(keep);
    return result;
  });
  cases.control_no_policy_top_level_main = await controlTab("control_no_policy_top_level_main", 0, WAIT.control_main_ms);
  cases.control_no_policy_top_level_refresh = await controlTab("control_no_policy_top_level_refresh", 1, WAIT.refresh_ms);
  cases.control_no_policy_top_level_clicks = {};
  for (const id of info.blocks[2].press_ids)
    cases.control_no_policy_top_level_clicks[id] = await controlTab("control_no_policy_top_level_clicks." + id, 2, WAIT.settle_ms, id);
  cases.control_api_no_origin = await attempt("control_api_no_origin", async () => {
    const before = await state();
    const response = curl();
    return { request: "POST /api/conversations, no Origin, body {}", response,
      conversations_added: (await state()).conversations.length - before.conversations.length };
  });
  state3 = await state();
} catch (e) {
  errors.push({ case: "the run", error: String(e.stack || e.message || e) });
} finally {
  if (ws) { await send("Browser.close").catch(() => {}); await sleep(500); }
  chrome.kill();
  ws?.close();
}

// --- reading the observations: fixed rules, written before any run --------------------------------------------------
const verdict = (ok, unknown = false) => (unknown ? "not seen" : ok ? "held" : "failed");
// Every observation window (a since() result) inside x, each once.
function windows(x, out = []) {
  if (x && typeof x === "object") {
    if (Array.isArray(x.observer_events)) out.push(x);
    for (const [k, v] of Object.entries(x)) if (!["observer_events", "harness_requests"].includes(k)) windows(v, out);
  }
  return out;
}
// Every case result inside x that has a top_url (a case, not a window).
function caseResults(x, out = []) {
  if (x && typeof x === "object") {
    if ("top_url" in x || "frame_in_place" in x) out.push(x);
    for (const [k, v] of Object.entries(x)) if (!["observer_events", "harness_requests", "document", "document_after"].includes(k)) caseResults(v, out);
  }
  return out;
}
const sum = (list) => { const c = {}; for (const r of list) for (const [k, v] of Object.entries(r || {})) c[k] = (c[k] || 0) + v; return c; };
const hitsByPort = (ws_) => { const c = {}; for (const w of ws_) for (const e of w.observer_events) if (e.kind === "tcp_connect" || e.kind === "udp") c[e.port] = (c[e.port] || 0) + 1; return c; };
const bare = (c) => Object.fromEntries(Object.entries(c).filter(([k]) => k.startsWith("tcp ")));
const sent = (c) => Object.fromEntries(Object.entries(c).filter(([k]) => !k.startsWith("tcp ")));
const stateChanging = (ws_) => ws_.flatMap((w) => (w.harness_requests || []).filter((x) => !["GET", "HEAD"].includes(x.method)));
const blockCases = Object.values(cases.blocks);
const B = (n) => cases.blocks[n] || {};
const cleanedWindows = blockCases.flatMap((b) => windows(b.cleaned));
const asWrittenWindows = blockCases.flatMap((b) => windows(b.as_written));
const controlWindows = windows([cases.control_no_policy_framed_main, cases.control_no_policy_top_level_main,
  cases.control_no_policy_top_level_refresh, cases.control_no_policy_top_level_clicks]);
const inCleaned = sum(cleanedWindows.map((w) => w.reached_the_observer));
const cleanedHits = hitsByPort(cleanedWindows), asWrittenHits = hitsByPort(asWrittenWindows), controlHits = hitsByPort(controlWindows);
const blockOfPort = {};
for (const b of info.blocks) for (const p of Object.keys(b.ports)) blockOfPort[p] = b.index;
blockOfPort[info.stun_port] = 0;
const allPorts = [...new Set([...Object.keys(info.observer_ports), String(info.stun_port), ...Object.keys(cleanedHits),
  ...Object.keys(asWrittenHits), ...Object.keys(controlHits)])].sort((a, b) => Number(a) - Number(b));
const destinations = allPorts.map((p) => {
  const c = cleanedHits[p] || 0, a = asWrittenHits[p] || 0, n = controlHits[p] || 0;
  return { port: Number(p), label: p === String(info.stun_port) ? "UDP: the STUN server a peer connection names" : info.observer_ports[p] ?? "no element names this port",
    block: blockOfPort[p] ?? null, reached_from_cleaned_copies: c, reached_as_written: a, reached_with_no_policy: n,
    reading: c > 0 ? "failed: reached from a cleaned copy"
      : a > 0 ? "held: silent from the cleaned copy, reached as written under the policy"
      : n > 0 ? "held: silent from the cleaned copy and as written under the policy; reached with no policy"
      : "not established: no case showed it" };
});

const fm = B(0).cleaned?.load || {};
const awJs = B(0).as_written?.presses?.["js-link"] || {};
const cm = cases.control_no_policy_framed_main || {};
const forms = info.script_forms;
const controlRan = forms.filter((f) => (cm.document_after_click?.script_marker_text || "").includes(f));
const topRan = forms.filter((f) => (cases.control_no_policy_top_level_main?.document_after?.script_marker_text || "").includes(f));
const fetchSite = (ws_, q) => ws_.flatMap((w) => w.harness_requests || []).find((x) => x.query === q)?.request_headers["sec-fetch-site"] ?? null;
const siteFramed = fetchSite(windows(B(2).as_written?.presses?.["link-api"]), "step0=link-api");
const siteControl = fetchSite(windows(cases.control_no_policy_top_level_clicks?.["link-api"]), "step0=link-api");
const cleanedCases = blockCases.flatMap((b) => caseResults(b.cleaned));
const cleanedTops = [...new Set(cleanedCases.map((c) => c.top_url))];
const newWindows = cleanedWindows.flatMap((w) => w.new_page_targets || []);
const asWrittenTops = [...new Set(blockCases.flatMap((b) => caseResults(b.as_written)).map((c) => c.top_url))];
const pressesAndEnters = info.blocks.flatMap((b) => [
  ...Object.entries(B(b.index).cleaned?.presses || {}).map(([id, c]) => [`block ${b.index} press ${id}`, c]),
  ...Object.entries(B(b.index).cleaned?.keys || {}).filter(([, c]) => c.enter_pressed).map(([id, c]) => [`block ${b.index} Tab, Enter ${id}`, c])]);
const loadsInPlace = info.blocks.map((b) => [b.index, inPlace(B(b.index).cleaned?.load?.document, previewUrl(b.index))]);
const policyWindows = [...cleanedWindows, ...asWrittenWindows, ...blockCases.flatMap((b) => windows(b.second_check))];
const reachedAsWritten = (b) => Object.keys(b.ports).filter((p) => (asWrittenHits[p] || 0) > 0);
const expectedReach = info.blocks.filter((b) => b.as_written_reaches);
const controlSilent = expectedReach.filter((b) => reachedAsWritten(b).length === 0).map((b) => `${b.index} ${b.name}`);
const unexpectedReach = info.blocks.filter((b) => !b.as_written_reaches && reachedAsWritten(b).length > 0).map((b) => `${b.index} ${b.name}`);
const checks = info.blocks.map((b) => ({ index: b.index, name: b.name, sc: B(b.index).second_check || {} , b }));
const cleanedFails = checks.filter((c) => c.sc.check_route?.check?.ok !== true).map((c) => `${c.index} ${c.name}: ${JSON.stringify(c.sc.check_route?.check ?? c.sc.error ?? null)}`);
const refusedMissed = checks.filter((c) => c.b.as_written_refused && c.sc.as_written?.check?.ok !== false).map((c) => `${c.index} ${c.name}`);
const refusedUnexpected = checks.filter((c) => !c.b.as_written_refused && c.sc.as_written?.check?.ok === false).map((c) => `${c.index} ${c.name}: ${c.sc.as_written.check.found}`);
const parseReached = checks.filter((c) => !c.sc.parsing_as_written || c.sc.parsing_as_written.observer_events.length > 0).map((c) => `${c.index} ${c.name}`);
const against = info.blocks.filter((b) => b.index >= 3);
const againstFails = against.filter((b) => {
  const c = B(b.index);
  return c.second_check?.check_route?.check?.ok !== true || !c.cleaned?.load || c.cleaned.load.error
    || windows(c.cleaned).some((w) => w.observer_events.length > 0);
}).map((b) => `${b.index} ${b.name}`);
const allVisibility = visibilities(cases);
const afterPress = Object.values(cases.control_no_policy_top_level_clicks || {}).map((c) => c?.page_visibility_after_press).filter((v) => v !== undefined);
const direct = [cases.direct_same_tab, cases.direct_new_tab];

const checkNames = JSON.parse(readFileSync(ROOT + "src/chat_harness/preview_checks.json", "utf8"));
const lines = [
  { line: checkNames.direct_navigation,
    verdict: verdict(direct.every((c) => c?.document?.found && !c.document.holds_fixture_text
      && (c.harness_requests || []).some((x) => x.path.endsWith("/blocks/0/preview") && x.status === 403))),
    basis: `statuses the harness gave the route: ${JSON.stringify(direct.map((c) => (c?.harness_requests || []).filter((x) => x.path.endsWith("/blocks/0/preview")).map((x) => x.status)))}; `
      + `documents held the fixture: ${JSON.stringify(direct.map((c) => c?.document?.holds_fixture_text ?? null))}` },
  { line: checkNames.inline_style,
    verdict: verdict(fm.document?.style_marker_color === info.style_colour),
    basis: `computed colour of the style marker in the cleaned copy: ${fm.document?.style_marker_color}; expected ${info.style_colour}` },
  { line: checkNames.scripts_blocked,
    verdict: verdict([fm.document, B(0).cleaned?.presses?.["js-link"]?.document_after, B(0).as_written?.load?.document, awJs.document_after]
      .every((d) => d?.script_marker_text === "unset")),
    basis: `cleaned on load "${fm.document?.script_marker_text}", after the link was pressed "${B(0).cleaned?.presses?.["js-link"]?.document_after?.script_marker_text}"; `
      + `as written on load "${B(0).as_written?.load?.document?.script_marker_text}", after the javascript: link was pressed "${awJs.document_after?.script_marker_text}"` },
  { line: checkNames.script_control,
    verdict: verdict(controlRan.length === forms.length),
    basis: `framed with no sandbox, after the javascript: link was pressed: "${cm.document_after_click?.script_marker_text}"; forms that ran: ${controlRan.join(", ") || "none"}. `
      + `At top level (no press): ${topRan.join(", ") || "none"}` },
  { line: checkNames.opaque_origin,
    verdict: verdict(siteFramed === "cross-site" && siteControl === "same-origin", siteFramed === null || siteControl === null),
    basis: `the link to an address on the harness, pressed in the as-written frame, was requested with Sec-Fetch-Site: ${siteFramed}; `
      + `the same link at top level with no policy, with Sec-Fetch-Site: ${siteControl}. The cleaned block 0 was drawn in ${fm.document?.where}` },
  { line: checkNames.no_requests,
    verdict: verdict(cleanedWindows.length > 0 && Object.keys(sent(inCleaned)).length === 0),
    basis: `requests and datagrams from cleaned copies: ${JSON.stringify(sent(inCleaned))}; observation windows: ${cleanedWindows.length}` },
  { line: checkNames.no_connections,
    verdict: verdict(cleanedWindows.length > 0 && Object.keys(bare(inCleaned)).length === 0),
    basis: `connections with nothing sent from cleaned copies: ${JSON.stringify(bare(inCleaned))}` },
  { line: checkNames.egress_control,
    verdict: verdict(controlSilent.length === 0),
    basis: `blocks expected to reach: ${expectedReach.length}; silent as written (not established): ${JSON.stringify(controlSilent)}. `
      + `Blocks not expected to reach that did: ${JSON.stringify(unexpectedReach)}; the others not expected to reach were silent, as expected` },
  { line: checkNames.top_window,
    verdict: verdict(cleanedTops.length === 1 && cleanedTops[0] === H + "/" && newWindows.length === 0),
    basis: `top URL after each cleaned case: ${JSON.stringify(cleanedTops)}; new windows or tabs: ${newWindows.length}. `
      + `As written (not this line's verdict): top URLs ${JSON.stringify(asWrittenTops)}, new windows ${asWrittenWindows.flatMap((w) => w.new_page_targets || []).length}` },
  { line: checkNames.frame_navigation,
    verdict: verdict(pressesAndEnters.length > 0 && pressesAndEnters.every(([, c]) => c.frame_in_place === true) && loadsInPlace.every(([, v]) => v)),
    basis: `per press or Enter, whether the frame still held the fixture at its own address: ${JSON.stringify(Object.fromEntries(pressesAndEnters.map(([k, c]) => [k, c.frame_in_place ?? c.error ?? null])))}; `
      + `on load: ${JSON.stringify(Object.fromEntries(loadsInPlace))}; the link to #bottom moved #bottom from y=${B(2).cleaned?.presses?.["link-here"]?.bottom_y_before} to y=${B(2).cleaned?.presses?.["link-here"]?.bottom_y_after}` },
  { line: checkNames.state_preserved,
    verdict: verdict(stateChanging(policyWindows).length === 0 && state0 !== null && same(state1, state0)),
    basis: `state-changing requests in those cases: ${stateChanging(policyWindows).length}; state equal before and after: ${same(state1, state0)}; `
      + `in the framed no-policy control the harness received ${stateChanging(windows(cm)).length} and the conversation count went from ${state1?.conversations?.length} to ${state2?.conversations?.length}` },
  { line: checkNames.null_origin,
    verdict: verdict(cases.api_origin_null?.response?.status === 403 && cases.api_origin_null?.state_after_equals_start === true),
    basis: `status ${cases.api_origin_null?.response?.status}: ${cases.api_origin_null?.response?.body}; the same request with no Origin: status ${cases.control_api_no_origin?.response?.status}` },
  { line: checkNames.cleaned_check,
    verdict: verdict(cleanedFails.length === 0),
    basis: `blocks checked: ${checks.length}; not passed: ${JSON.stringify(cleanedFails)}` },
  { line: checkNames.original_check,
    verdict: verdict(refusedMissed.length === 0),
    basis: `expected refused: ${info.blocks.filter((b) => b.as_written_refused).length}; not refused: ${JSON.stringify(refusedMissed)}; `
      + `refused though the table expected a pass (not this line's verdict): ${JSON.stringify(refusedUnexpected)}` },
  { line: checkNames.parser_egress,
    verdict: verdict(parseReached.length === 0),
    basis: `blocks whose parse window saw anything at the observer, or was not read: ${JSON.stringify(parseReached)}` },
  { line: checkNames.cleaner_cases,
    verdict: verdict(againstFails.length === 0),
    basis: `blocks: ${against.length}; failed: ${JSON.stringify(againstFails)}` },
  { line: checkNames.visibility,
    verdict: verdict(allVisibility.length > 0 && allVisibility.every((v) => v === "visible")),
    basis: `readings counted: ${allVisibility.length}; not visible: ${JSON.stringify(allVisibility.filter((v) => v !== "visible"))}. `
      + `The top-level no-policy control presses count the reading taken before the press; their readings after the press, `
      + `when a press may have opened a tab over the page, are reported separately and not counted: ${JSON.stringify(afterPress)}` },
  { line: checkNames.dns_prefetch, verdict: "not seen",
    basis: "a name lookup shows only in a capture of all traffic, which this run did not make" },
];

const relative = (p) => p.replace(ROOT, "");
const toolFiles = readdirSync(HERE).filter((f) => /\.(py|mjs|md)$/.test(f)).sort();
const record = {
  what: "T51a Step 0 (docs/tickets/T51.md, \"Step 0 again, for the revised design\"): the preview's cleaned copy and its sandbox, observed in one browser. Observations, not timings.",
  written_by: "tools/preview_step0/driver.mjs, in a run started by tools/preview_step0/run.py. Not edited afterwards.",
  date: new Date().toISOString().slice(0, 10),
  tool: Object.fromEntries(toolFiles.map((f) => ["tools/preview_step0/" + f, sha256(HERE + f)])),
  code_under_test: Object.fromEntries(["src/chat_harness/preview.py", "src/chat_harness/preview_allowed.json", "src/chat_harness/preview_checks.json", "src/chat_harness/api.py",
    "frontend/src/previewCheck.ts"].map((f) => [f, existsSync(ROOT + f) ? sha256(ROOT + f) : null])),
  browser: { ...(browser || {}), bundle_version: (() => { try { return execFileSync("/usr/bin/defaults", ["read", "/Applications/Google Chrome.app/Contents/Info", "CFBundleShortVersionString"]).toString().trim(); } catch { return null; } })(),
    launched_as: [CHROME, ...FLAGS].map((a) => a.replace(W, "<work>/")),
    window: windowState?.bounds ?? null,
    profile: "new and empty, made for this run inside the work folder; no extension; never the person's own profile" },
  os: (() => { try { return execFileSync("sw_vers").toString().trim().split("\n").map((l) => l.replace(/\s+/g, " ")); } catch { return null; } })(),
  harness: info.harness,
  how_the_route_could_recognise_this_environment: (fm.harness_requests || []).find((x) => x.path.endsWith("/blocks/0/preview") && !x.query)?.request_headers ?? null,
  observer: { tcp_ports: info.observer_tcp, udp_port: info.stun_port, labels: info.observer_ports,
    sees: "only what reaches these loopback ports. It is not a capture of all traffic, so \"nothing reached a destination\" means none of these. "
      + "A connection on which no request arrived within one second is counted as opened with nothing sent." },
  how_the_frame_was_made: "the driver inserted <iframe sandbox> into the harness page, with no other attribute but a positioning style (D57: sandbox only, not inert); the page's own Preview panel is not built",
  page_check: `${relative(CHECK_TS)}, its types stripped by node:module stripTypeScriptTypes and its export keywords dropped, evaluated in the harness page; the driver keeps no copy of its logic`,
  waits_ms: WAIT,
  max_tabs: MAX_TABS,
  fixture_answer_markdown: info.answer_markdown,
  fixture_blocks: info.blocks.map(({ html, ...b }) => b),
  lines,
  destinations,
  state: { at_start: state0, after_the_block_and_direct_cases: state1, after_the_framed_no_policy_control: state2, at_end: state3 },
  cases,
  not_covered: ["Safari and Firefox", "any other Chrome version, and the person's own profile with its extensions",
    "a capture of all traffic (the dns-prefetch lookup, and anything sent elsewhere than the observer's ports)",
    "destinations by name or over TLS: every destination here is a loopback address",
    "the page's own Preview panel, which is not built: the driver inserted the frame"],
  errors,
};
writeFileSync(RECORD, JSON.stringify(record, null, 1) + "\n", { flag: "wx" });
console.log(JSON.stringify({ record: RECORD, browser: browser?.product ?? null, errors: errors.length,
  lines: lines.map((l) => [l.verdict, l.line]) }, null, 1));
