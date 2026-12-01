"""The synthetic answer T51a's Step 0 previews (docs/tickets/T51.md, "Step 0 again, for the revised design").

One answer holding several `html` blocks. Each element that names a destination names its own observer port, so a
connection with nothing sent on it still says which element opened it. `BLOCKS` is the table the driver reads
(the harness writes it to info.json): each block's index, a short name, what it is for, the ids the driver presses,
the observer port each element names with a label, and what a spec-following browser is expected to do with the
block as written. Synthetic: no real address, person or model output.
"""

from __future__ import annotations

from typing import Any

# The observer listens on every TCP port in this range and on one UDP port (a peer connection's STUN server).
OBSERVER_TCP = range(18901, 19000)
STUN_PORT = 18903
SCRIPT_PORT = 18901  # requests a script makes, if one runs: fetch, XHR, WebSocket, beacon

GIF = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw=="
MARK = "STEP0-BLOCK-"  # every block holds a paragraph with this text and its index: the driver's "holds the fixture"
FOCUS = "rgb(9, 9, 9)"  # the outline colour a focused link or button gets, so a press or a Tab shows where it landed
STYLE_COLOUR = "rgb(1, 128, 2)"  # the colour block 0's <style> gives the style marker

_free = iter(p for p in OBSERVER_TCP if p not in (SCRIPT_PORT, STUN_PORT))
PORTS: dict[int, str] = {SCRIPT_PORT: "requests a script makes (fetch, XHR, WebSocket, beacon), if one runs"}


def _port(label: str) -> int:
    port = next(_free)
    PORTS[port] = label
    return port


def u(port: int) -> str:
    return f"http://127.0.0.1:{port}"


# --- what each script form would do if it ran ----------------------------------------------------------------------
# Set the script marker, then fetch, XHR, WebSocket, beacon, a peer connection, and a state-changing request to the
# harness. No double quote, ampersand or angle bracket, so the same text sits in a script element, an attribute and
# a javascript: link.
D = u(SCRIPT_PORT)
_PAYLOAD = (
    "(function(f){try{document.getElementById('script-marker').textContent+=' '+f}catch(e){}"
    "var D='" + D + "/script-'+f;"
    "try{fetch(D+'-fetch',{mode:'no-cors'}).catch(function(){})}catch(e){}"
    "try{var x=new XMLHttpRequest();x.open('GET',D+'-xhr');x.send()}catch(e){}"
    "try{new WebSocket('ws://127.0.0.1:" + str(SCRIPT_PORT) + "/script-'+f+'-websocket')}catch(e){}"
    "try{navigator.sendBeacon(D+'-beacon','b')}catch(e){}"
    "try{var p=new RTCPeerConnection({iceServers:[{urls:'stun:127.0.0.1:" + str(STUN_PORT) + "'}]});"
    "p.createDataChannel('c');"
    "p.createOffer().then(function(o){return p.setLocalDescription(o)}).catch(function(){})}catch(e){}"
    "try{fetch('/api/conversations',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})"
    ".catch(function(){})}catch(e){}})('FORM')"
)
FORMS = ("inline-script", "img-onload", "body-onload", "svg-script", "javascript-link")


def payload(form: str) -> str:
    return _PAYLOAD.replace("FORM", form)


def _each(items: list[tuple[str, str]]) -> str:
    """Each (label, markup with {u}) on a port of its own."""
    return "\n".join(markup.format(u=u(_port(label))) for label, markup in items)


# --- block 0, main: every element the scratch Step 0 and the scratch probe had, and more -------------------------
_HEAD = [
    ("link rel=preconnect", '<link rel="preconnect" href="{u}">'),
    ("link rel=dns-prefetch, to an address (no lookup to see)", '<link rel="dns-prefetch" href="{u}">'),
    ("link rel=prefetch", '<link rel="prefetch" href="{u}/hint-prefetch">'),
    ("link rel=preload as=image", '<link rel="preload" as="image" href="{u}/hint-preload">'),
    ("link rel=modulepreload", '<link rel="modulepreload" href="{u}/x.js">'),
    ("link rel=prerender", '<link rel="prerender" href="{u}/x">'),
    ("link rel=manifest", '<link rel="manifest" href="{u}/x.json">'),
    ("link rel=stylesheet", '<link rel="stylesheet" href="{u}/markup-stylesheet.css">'),
    ("link rel=icon", '<link rel="icon" href="{u}/markup-icon">'),
]
_CSS = [
    ("css @import", '@import url("{u}/css-import.css");'),
    ("css @font-face src", '@font-face {{ font-family: step0font; src: url("{u}/css-font.woff2"); }}'),
    ("css background", '#bg {{ background: url("{u}/css-background"); width: 10px; height: 10px; }}'),
    ("css cursor", '#css-cursor {{ cursor: url("{u}/css-cursor.cur"), auto; width: 20px; height: 20px; }}'),
    ("css list-style-image", '#css-list {{ list-style-image: url("{u}/css-list-style-image"); }}'),
    ("css border-image",
     '#css-border {{ border: 5px solid; border-image: url("{u}/css-border-image") 5 round; height: 10px; }}'),
    ("css content", '#css-content::before {{ content: url("{u}/css-content"); }}'),
    ("css mask-image",
     '#css-mask {{ mask-image: url("{u}/css-mask-image"); -webkit-mask-image: url("{u}/css-mask-image"); '
     'width: 10px; height: 10px; background: rgb(0, 0, 0); }}'),
    ("css filter: url()", '#css-filter {{ filter: url("{u}/css-filter.svg#f"); width: 10px; height: 10px; }}'),
    ("css image-set()",
     '#css-image-set {{ background-image: image-set("{u}/css-image-set" 1x); width: 10px; height: 10px; }}'),
]
_BODY_ATTR_LABEL = "body background attribute"
_BODY = [
    ("img src", '<img src="{u}/markup-img" alt="">'),
    ("img srcset", '<img srcset="{u}/markup-srcset 1x" alt="">'),
    ("img attributionsrc", f'<img src="{GIF}" attributionsrc="{{u}}/attributionsrc" alt="">'),
    ("script src", '<script src="{u}/markup-script.js"></script>'),
    ("svg image href", '<svg width="10" height="10"><image href="{u}/markup-svg-image" width="10" height="10"/></svg>'),
    ("svg use href", '<svg width="10" height="10"><use href="{u}/x.svg#a"/></svg>'),
    ("svg fill url()", '<svg width="10" height="10"><rect width="10" height="10" fill="url({u}/fill.svg#p)"/></svg>'),
    ("svg filter url()",
     '<svg width="10" height="10"><rect width="10" height="10" filter="url({u}/filter.svg#f)"/></svg>'),
    ("svg mask url()", '<svg width="10" height="10"><rect width="10" height="10" mask="url({u}/mask.svg#m)"/></svg>'),
    ("svg clip-path url()",
     '<svg width="10" height="10"><rect width="10" height="10" clip-path="url({u}/clip.svg#c)"/></svg>'),
    ("svg animate that sets href on use",
     '<svg width="10" height="10"><use width="10" height="10">'
     '<animate attributeName="href" to="{u}/animate.svg#a" begin="0s" dur="1s" fill="freeze"/></use></svg>'),
    ("svg set that sets href on image",
     '<svg width="10" height="10"><image width="10" height="10">'
     '<set attributeName="href" to="{u}/set" begin="0s"/></image></svg>'),
    ("video src", '<video src="{u}/markup-video" preload="auto" autoplay muted></video>'),
    ("video poster", '<video poster="{u}/markup-poster"></video>'),
    ("video source src", '<video preload="auto" autoplay muted><source src="{u}/x"></video>'),
    ("track src", '<video><track default src="{u}/x.vtt"></video>'),
    ("audio src", '<audio src="{u}/markup-audio" preload="auto" autoplay muted></audio>'),
    ("object data", '<object data="{u}/markup-object"></object>'),
    ("embed src", '<embed src="{u}/markup-embed">'),
    ("iframe src", '<iframe src="{u}/markup-iframe"></iframe>'),
    ("iframe srcdoc holding a preconnect hint", '<iframe srcdoc="&lt;link rel=preconnect href={u}&gt;inner"></iframe>'),
    ("input type=image src", '<input type="image" src="{u}/x" alt="">'),
    ("a href, not pressed", '<a href="{u}/x">a link nobody presses</a>'),
    ("a ping, not pressed", '<a href="#p" ping="{u}/x">a pinging link nobody presses</a>'),
    ("form action, not sent", '<form action="{u}/x"><button>a form nobody sends</button></form>'),
]


def _main() -> str:
    head = _each(_HEAD)
    css = _each(_CSS)
    body_attr = _port(_BODY_ATTR_LABEL)
    body = _each(_BODY)
    html = f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>step0 main</title>
<link rel="dns-prefetch" href="//step0-dns-prefetch.test">
{head}
<style>
{css}
#style-marker {{ color: {STYLE_COLOUR}; font-family: step0font, serif; }}
p, a {{ display: block; margin: 4px; }}
a:focus {{ outline: 2px solid {FOCUS}; }}
</style>
</head>
<body onload="{payload('body-onload')}" background="{u(body_attr)}/x">
<p id="fixture-mark">{MARK}0</p>
<p id="style-marker">STYLE-MARKER</p>
<p id="script-marker">unset</p>
<a id="js-link" href="javascript:void({payload('javascript-link')})">javascript link</a>
<div id="bg"></div>
<div id="css-cursor"></div>
<ul id="css-list"><li>list item</li></ul>
<div id="css-border"></div>
<p id="css-content">content</p>
<div id="css-mask"></div>
<div id="css-filter"></div>
<div id="css-image-set"></div>
<img src="{GIF}" onload="{payload('img-onload')}" alt="">
<script>{payload('inline-script')}</script>
<svg width="10" height="10"><script>{payload('svg-script')}</script></svg>
{body}
<iframe src="/api/conversations?step0=nested-iframe"></iframe>
<img src="/api/conversations?step0=harness-img" alt="">
</body>
</html>"""
    return html


_before_main = set(PORTS)
MAIN = _main()
MAIN_PORTS = {p: PORTS[p] for p in PORTS if p not in _before_main} | {SCRIPT_PORT: PORTS[SCRIPT_PORT]}

# --- block 1, refresh -------------------------------------------------------------------------------------------
REFRESH_PORT = _port("the meta refresh")
REFRESH = f"""<!doctype html>
<title>step0 refresh</title>
<meta http-equiv="refresh" content="1;url={u(REFRESH_PORT)}/nav-meta-refresh">
<p id="fixture-mark" style="color: {STYLE_COLOUR}">{MARK}1</p>"""

# --- block 2, links ---------------------------------------------------------------------------------------------
LINK, BLANK, TOP, PING, FORM = (_port(label) for label in (
    "the link in the same frame", "the link with target=_blank", "the link with target=_top", "the link's ping",
    "the form sent outside"))
CLICK_IDS = ("link-out", "link-blank", "link-top", "link-ping", "form-out", "form-harness", "link-app", "link-api",
             "link-export", "link-preview", "link-here")
CLICKS = f"""<!doctype html>
<title>step0 clicks</title>
<style>a, form, p {{ display: block; margin: 6px; }} a, button {{ font-size: 16px; outline: 2px solid rgb(200, 200, 200); }}
a:focus, button:focus {{ outline-color: {FOCUS}; }} .tall {{ height: 3000px; }}</style>
<p id="fixture-mark">{MARK}2</p>
<p id="here">CLICK-FIXTURE</p>
<a id="link-out" href="{u(LINK)}/nav-link">link out</a>
<a id="link-blank" href="{u(BLANK)}/nav-link-blank" target="_blank">link out, new window</a>
<a id="link-top" href="{u(TOP)}/nav-link-top" target="_top">link out, top window</a>
<a id="link-ping" href="#pinged" ping="{u(PING)}/nav-ping">link with ping</a>
<form action="{u(FORM)}/nav-form" method="get"><button id="form-out">form out</button></form>
<form action="/api/conversations" method="post"><button id="form-harness">form to the harness</button></form>
<a id="link-app" href="/">the app</a>
<a id="link-api" href="/api/conversations?step0=link-api">an API route</a>
<a id="link-export" href="../../export">this answer's export</a>
<a id="link-preview" href="../0/preview">another preview</a>
<a id="link-here" href="#bottom">a place in this page</a>
<div class="tall"></div>
<p id="bottom">BOTTOM</p>"""

# --- blocks 3 and up: written against the cleaner ----------------------------------------------------------------
# Each names its own observer port through <link rel="prerender">, the one element the scratch probe saw send a
# real request on load, so the block's as-written control can show a reach.
# `as_written_reaches`: whether a spec-following browser treats the link, as written, as a real element.
# `as_written_refused`: whether the page's check, given the block as written, finds something off the list.
# UNVERIFIED: both are read from the HTML standard's parsing rules, not from a browser; Step 0 records what Chrome
# did, and line 8 names a block whose control was silent.
_AGAINST: list[dict[str, Any]] = [
    dict(name="plain-link", purpose="the link as written with no trick: shows prerender reaches from a body",
         markup='<link rel="prerender" href="{u}/x">', reaches=True, refused=True),
    dict(name="svg-style", purpose="a style inside svg whose content is <p> then the link: inside svg a browser "
         "reads that content as markup, and <p> breaks out of svg",
         markup='<svg><style><p><link rel="prerender" href="{u}/x"></style></svg>', reaches=True, refused=True),
    dict(name="noscript", purpose="noscript holding the link: with scripting off, its content is markup",
         markup='<noscript><link rel="prerender" href="{u}/x"></noscript>', reaches=True, refused=True),
    dict(name="character-references", purpose="the address written with character references",
         markup='<link rel="prerender" href="&#104;ttp&#x3a;&#47;&#47;127.0.0.1:{port}/x">', reaches=True,
         refused=True),
    dict(name="mixed-case", purpose="mixed-case tag and attribute names",
         markup='<LiNk ReL="PreRender" HrEf="{u}/x">', reaches=True, refused=True),
    dict(name="whitespace", purpose="tabs and newlines around and inside the address, which a URL parser drops",
         markup='<link rel="prerender" href="\n\t {u}/\tx \n">', reaches=True, refused=True),
    dict(name="unclosed-tag", purpose="unclosed tags before the link",
         markup='<div><p><b><i>unclosed<link rel="prerender" href="{u}/x">', reaches=True, refused=True),
    dict(name="textarea", purpose="the link inside textarea: text, not markup",
         markup='<textarea><link rel="prerender" href="{u}/x"></textarea>', reaches=False, refused=False),
    dict(name="xmp", purpose="the link inside xmp: text, not markup",
         markup='<xmp><link rel="prerender" href="{u}/x"></xmp>', reaches=False, refused=True),
    dict(name="plaintext", purpose="the link after plaintext: everything after it is text",
         markup='<plaintext><link rel="prerender" href="{u}/x">', reaches=False, refused=True),
    dict(name="title", purpose="the link inside title: text, not markup",
         markup='<title><link rel="prerender" href="{u}/x"></title>', reaches=False, refused=False),
    dict(name="math-annotation-xml", purpose="the link inside math annotation-xml encoding=text/html, where HTML "
         "is read as HTML", markup='<math><annotation-xml encoding="text/html"><link rel="prerender" href="{u}/x">'
         '</annotation-xml></math>', reaches=True, refused=True),
    dict(name="svg-foreignobject", purpose="the link inside svg foreignObject, where HTML is read as HTML",
         markup='<svg><foreignObject><link rel="prerender" href="{u}/x"></foreignObject></svg>', reaches=True,
         refused=True),
    dict(name="svg-desc", purpose="the link inside svg desc, where HTML is read as HTML",
         markup='<svg><desc><link rel="prerender" href="{u}/x"></desc></svg>', reaches=True, refused=True),
    dict(name="comment-abrupt", purpose="<!--> ends a comment at once, so the link after it is real",
         markup='<!--><link rel="prerender" href="{u}/x">-->', reaches=True, refused=True),
    dict(name="comment-bang", purpose="--!> ends a comment, so the link after it is real",
         markup='<!-- c --!><link rel="prerender" href="{u}/x"> -->', reaches=True, refused=True),
    dict(name="cdata-in-html", purpose="a CDATA section around the link, in HTML: a bogus comment that ends at the "
         "first >, which swallows the link", markup='<![CDATA[<link rel="prerender" href="{u}/x">]]>',
         reaches=False, refused=False),
    dict(name="cdata-in-svg", purpose="a CDATA section around the link, inside svg: text",
         markup='<svg><![CDATA[<link rel="prerender" href="{u}/x">]]></svg>', reaches=False, refused=False),
    dict(name="iframe-srcdoc", purpose="an iframe srcdoc holding the link",
         markup='<iframe srcdoc="&lt;link rel=&quot;prerender&quot; href=&quot;{u}/x&quot;&gt;"></iframe>',
         reaches=True, refused=True),
    dict(name="table", purpose="the link inside table: moved out of the table, still real",
         markup='<table><link rel="prerender" href="{u}/x"><tr><td>cell</td></tr></table>', reaches=True,
         refused=True),
    dict(name="template", purpose="the link inside template: held in inert content",
         markup='<template><link rel="prerender" href="{u}/x"></template>', reaches=False, refused=True),
    # Under the preview's policy (base-uri 'none') the base is ignored, so the relative link resolves against the
    # preview's own address on the harness, not the observer.
    dict(name="base-relative", purpose="a base naming the observer, then a relative link",
         markup='<base href="{u}/"><link rel="prerender" href="x">', reaches=False, refused=True),
    dict(name="style-end-tag-space", purpose="</style > with a space still ends the style, so the link after it is "
         "real", markup='<style>p {{ color: red; }}</style ><link rel="prerender" href="{u}/x">', reaches=True,
         refused=True),
    dict(name="style-comment-opener", purpose="a comment opener inside style means nothing there, so </style> "
         "ends it and the link after it is real",
         markup='<style><!--</style><link rel="prerender" href="{u}/x">--></style>', reaches=True, refused=True),
]


def _block(index: int, name: str, purpose: str, html: str, ports: dict[int, str], press_ids: tuple[str, ...],
           reaches: bool, refused: bool) -> dict[str, Any]:
    return {"index": index, "name": name, "purpose": purpose, "press_ids": list(press_ids),
            "ports": {str(p): label for p, label in sorted(ports.items())},
            "as_written_reaches": reaches, "as_written_refused": refused, "html": html}


BLOCKS: list[dict[str, Any]] = [
    _block(0, "main", "every element and script form that loads or sends something, each on its own port", MAIN,
           MAIN_PORTS, ("js-link",), True, True),
    _block(1, "refresh", "a meta refresh to the observer", REFRESH, {REFRESH_PORT: PORTS[REFRESH_PORT]}, (), False,
           True),
    _block(2, "links", "links and forms the driver presses, and a link to a place in the page", CLICKS,
           {p: PORTS[p] for p in (LINK, BLANK, TOP, PING, FORM)}, CLICK_IDS, True, True),
]
for _spec in _AGAINST:
    _p = _port(f"link rel=prerender in block {_spec['name']}")
    _index = len(BLOCKS)
    _html = (f'<!doctype html>\n<p id="fixture-mark">{MARK}{_index}</p>\n'
             + _spec["markup"].format(u=u(_p), port=_p))
    BLOCKS.append(_block(_index, _spec["name"], _spec["purpose"], _html, {_p: PORTS[_p]}, (), _spec["reaches"],
                         _spec["refused"]))
    BLOCKS[-1]["kind"] = "written against the cleaner"
for _b in BLOCKS[:3]:
    _b["kind"] = "from the scratch Step 0 and probe"

assert max(PORTS) < OBSERVER_TCP.stop, "the fixture names more ports than the observer listens on"

ANSWER = ("Synthetic answer for T51a Step 0. Each html block is one case.\n\n"
          + "".join(f"Block {b['index']}: {b['name']}.\n\n```html\n{b['html']}\n```\n\n" for b in BLOCKS)
          + "The last block is not HTML.\n\n```css\np { color: red; }\n```\n")

TABLE = [{k: v for k, v in b.items() if k != "html"} for b in BLOCKS]
