"""Prepare and serve Build 1 isolated interactive previews (T59/D64)."""

from __future__ import annotations

import dataclasses
import hashlib
import html
import html.parser
import json
import re
import secrets
import threading
from collections import OrderedDict
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from typing import Any, Collection

from chat_harness.preview import _css_has_unsafe_address

VENDOR_DIR = Path(str(files("chat_harness") / "web" / "vendor" / "three"))
VENDOR_ROOT = VENDOR_DIR.parent
REQUIRED_ASSETS = {"three.module.js", "three.core.js", "addons/controls/OrbitControls.js"}
BODY_LIMIT = 1024 * 1024
FORBIDDEN_TAGS = {"iframe", "frame", "frameset", "object", "embed", "base", "applet", "portal"}
ADDRESS_ATTRS = {"src", "poster", "data", "action", "formaction", "srcset", "xlink:href", "href"}
RASTER_DATA = re.compile(r"^data:image/(?:png|jpe?g|gif|webp|avif)(?:[;,]|$)", re.I)
CORE_RE = re.compile(r"(?:^|/)(?:build/)?three\.module(?:\.min)?\.js(?:[?#].*)?$|(?:^|/)esm\.sh/three(?:[/?#@].*)?$", re.I)
ORBIT_RE = re.compile(r"(?:^|/)(?:examples/jsm/)?controls/OrbitControls\.js(?:[?#].*)?$", re.I)
EXTERNAL_RE = re.compile(r"^(?:https?:)?//|^(?:file|data|blob):", re.I)
NETWORK_RE = re.compile(
    r"\b(?:webkit)?RTCPeerConnection\b|\bnew\s+(?:Shared)?Worker\b|\bnavigator\s*\.\s*serviceWorker\b|"
    r"\bimportScripts\b|\bnavigator\s*\.\s*sendBeacon\b|\bWebSocket\b|\bEventSource\b|\bXMLHttpRequest\b")
FETCH_RE = re.compile(r"\bfetch\s*\(")
IMPORT_RE = re.compile(r"(?:^|[;\n])\s*(?:import(?:\s+[^'\"]*?\s+from)?|export\s+[^'\"]*?\s+from)\s*['\"]([^'\"]+)['\"]|(?:^|[^\w.])import\s*\(\s*['\"]([^'\"]+)['\"]", re.M)


def _valid_vendor_relpath(rel: str) -> bool:
    parts = rel.split("/")
    return bool(rel) and not rel.startswith("/") and "\\" not in rel and all(part not in ("", ".", "..") for part in parts)


def _load_manifest_assets(vendor_dir: Path, *, release: str, library: str) -> dict[str, bytes]:
    try:
        manifest = json.loads((vendor_dir / "manifest.json").read_text("utf-8"))
        assets = manifest.get("assets")
        if manifest.get("release") != release or manifest.get("library", library) != library or not isinstance(assets, dict):
            raise ValueError("unexpected vendor manifest")
        if vendor_dir.is_symlink():
            raise ValueError("vendor asset root is a symlink")
        root = vendor_dir.resolve()
        out = {}
        for rel, expected in assets.items():
            if not isinstance(rel, str) or not _valid_vendor_relpath(rel):
                raise ValueError(f"unsafe vendor asset path {rel!r}")
            path = vendor_dir / rel
            resolved = path.resolve()
            if root not in resolved.parents or path.is_symlink() or not path.is_file():
                raise ValueError(f"vendor asset {rel} is not a regular file")
            cursor = path.parent
            while cursor != vendor_dir:
                if cursor.is_symlink():
                    raise ValueError(f"vendor asset {rel} has a symlinked parent")
                cursor = cursor.parent
            data = path.read_bytes()
            if len(data) != expected["bytes"] or hashlib.sha256(data).hexdigest() != expected["sha256"]:
                raise ValueError(f"vendor asset {rel} does not match the pinned digest")
            out[rel] = data
        return out
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError(f"offline {library} vendor assets are unavailable: {exc}") from None


def load_vendor_assets(vendor_dir: Path = VENDOR_DIR) -> dict[str, bytes]:
    """Verified immutable Three.js r180 bytes keyed by normalized POSIX relative paths."""
    assets = _load_manifest_assets(vendor_dir, release="0.180.0", library="three")
    if not REQUIRED_ASSETS.issubset(assets):
        raise ValueError("vendor manifest is missing required Three.js assets")
    return assets


def load_all_vendor_assets(vendor_root: Path = VENDOR_ROOT) -> dict[str, bytes]:
    """Verified immutable offline bytes for every approved interactive-preview library."""
    out = load_vendor_assets(vendor_root / "three")
    for library, release in {
        "chartjs": "4.4.7",
        "mermaid": "11.4.1",
        "katex": "0.16.21",
        "p5": "1.11.3",
    }.items():
        for rel, data in _load_manifest_assets(vendor_root / library, release=release, library=library).items():
            out[f"{library}/{rel}"] = data
    return out

_available_cache: frozenset[str] | None = None


def default_available_assets() -> frozenset[str]:
    global _available_cache
    if _available_cache is None:
        _available_cache = frozenset(load_all_vendor_assets())
    return _available_cache


def _safe_address(value: str, *, script: bool = False) -> bool:
    v = value.strip()
    return bool(v) and (v.startswith("#") or RASTER_DATA.match(v) is not None)


def _strip_js_comments(source: str) -> str:
    out=[]; i=0; quote=None; template=False
    while i < len(source):
        c=source[i]
        if quote:
            out.append(c)
            if c=="\\" and i+1<len(source): i+=1; out.append(source[i])
            elif c==quote: quote=None
            i+=1; continue
        if c in "'\"`": quote=c; out.append(c); i+=1; continue
        if c=="/" and i+1<len(source) and source[i+1]=="/":
            while i<len(source) and source[i] not in "\r\n": i+=1
            continue
        if c=="/" and i+1<len(source) and source[i+1]=="*":
            end=source.find("*/",i+2); i=len(source) if end<0 else end+2; continue
        out.append(c); i+=1
    return "".join(out)


def _clean_addon_subpath(subpath: str) -> str | None:
    subpath = subpath.split("?", 1)[0].split("#", 1)[0]
    return subpath if _valid_vendor_relpath(subpath) else None


def _three_asset(spec: str, available: Collection[str]) -> str | None:
    s = spec.strip().split("?", 1)[0].split("#", 1)[0]
    if s == "three" or CORE_RE.search(s):
        return "three.module.js" if "three.module.js" in available else None
    subpath = None
    for prefix in ("three/addons/", "three/examples/jsm/"):
        if s.startswith(prefix):
            subpath = s[len(prefix):]
            break
    if subpath is None:
        match = re.search(r"/examples/jsm/(.+)$", s, re.I)
        if match:
            subpath = match.group(1)
    if subpath is not None:
        clean = _clean_addon_subpath(subpath)
        asset = f"addons/{clean}" if clean else None
        return asset if asset in available else None
    if s == "controls/OrbitControls.js" or ORBIT_RE.search(s):
        asset = "addons/controls/OrbitControls.js"
        return asset if asset in available else None
    return None


def _cdn_url(value: str) -> tuple[str, str] | None:
    clean = value.strip().split("?", 1)[0].split("#", 1)[0]
    parsed = urlsplit(clean)
    host = parsed.netloc.lower()
    if parsed.scheme not in ("http", "https", ""):
        return None
    return clean, host


def _approved_library_url(value: str, *, allow_bare: str | None = None) -> str | None:
    parsed = _cdn_url(value)
    if parsed is None:
        return None
    clean, host = parsed
    if allow_bare is not None and clean == allow_bare:
        return clean
    if host not in {"cdn.jsdelivr.net", "unpkg.com", "cdnjs.cloudflare.com"}:
        return None
    return clean


def _classic_library_asset(value: str, available: Collection[str]) -> str | None:
    clean = _approved_library_url(value, allow_bare="chart.js")
    if clean is None:
        return None
    name = clean.rsplit("/", 1)[-1].lower()
    asset = None
    if name in {"chart.js", "chart.umd.js", "chart.umd.min.js", "chart.min.js"}:
        asset = "chartjs/chart.umd.min.js"
    elif name in {"mermaid.min.js", "mermaid.js", "mermaid.esm.min.mjs"}:
        asset = "mermaid/mermaid.min.js"
    elif name in {"katex.min.js", "katex.js"}:
        asset = "katex/katex.min.js"
    elif name in {"auto-render.min.js", "auto-render.js"}:
        asset = "katex/contrib/auto-render.min.js"
    elif name in {"p5.min.js", "p5.js"}:
        asset = "p5/p5.min.js"
    return asset if asset in available else None


def _katex_css_asset(value: str, available: Collection[str]) -> str | None:
    clean = _approved_library_url(value)
    if clean is None:
        return None
    name = clean.rsplit("/", 1)[-1].lower()
    asset = "katex/katex.min.css" if name in {"katex.min.css", "katex.css"} else None
    return asset if asset in available else None


def _script_type(attrs: str) -> str:
    match = re.search(r"type\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", attrs, re.I)
    if not match:
        return ""
    return next((g for g in match.groups() if g is not None), "").lower()


def _three_addon_prefix(key: str, target: str) -> bool:
    return (key in ("three/addons/", "three/examples/jsm/") and
            (target.endswith("/examples/jsm/") and ("three" in target or "unpkg.com" in target or "cdn.jsdelivr.net" in target or "esm.sh" in target)
             or target.endswith("/three/addons/")))


def _inserted_importmap(entries: dict[str,str], newline_pad:int=0) -> str:
    body=json.dumps({"imports":entries},separators=(",",":")).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    if newline_pad: body=body[:-1]+("\n"*newline_pad)+"}"
    return '<script type="importmap">'+body+'</script>'


def _scan_script_body(
    body: str,
    *,
    available: Collection[str],
    origin: str,
    token: str,
    imports: dict[str, str],
    mappings: list[dict[str, str]],
    issues: list[str],
) -> None:
    stripped = _strip_js_comments(body)
    for match in IMPORT_RE.finditer(stripped):
        spec = match.group(1) or match.group(2)
        asset = _three_asset(spec, available)
        if asset:
            imports[spec] = f"{origin}/s/{token}/vendor/{asset}"
            mappings.append({"from": spec, "to": asset})
        elif EXTERNAL_RE.search(spec) or spec.startswith("/"):
            issues.append(f"Interactive preview does not allow external module import {spec!r}.")
        else:
            issues.append(f"Interactive preview does not allow unbundled module import {spec!r}.")
    bad = NETWORK_RE.search(stripped)
    if bad:
        issues.append(f"Interactive preview does not allow network or worker primitive {bad.group(0)}.")
    if FETCH_RE.search(stripped):
        issues.append("Interactive preview does not allow fetch; offline scenes cannot use network resources.")


@dataclasses.dataclass(frozen=True)
class PreparedInteractive:
    ok: bool
    html: str | None
    issues: list[str]
    mappings: list[dict[str,str]]
    line_count: int
    source_sha256: str


def prepare_interactive(source: str, *, origin: str, token: str, parent_origin: str, available_assets: Collection[str] | None = None) -> PreparedInteractive:
    digest=hashlib.sha256(source.encode()).hexdigest(); lines=source.count("\n")+1
    available = frozenset(available_assets) if available_assets is not None else default_available_assets()
    issues=[]; mappings=[]; imports={
        "three": f"{origin}/s/{token}/vendor/three.module.js",
        "three/addons/": f"{origin}/s/{token}/vendor/addons/",
        "three/examples/jsm/": f"{origin}/s/{token}/vendor/addons/",
    }
    if len(source.encode())>BODY_LIMIT: issues.append("Interactive preview accepts at most 1 MiB of HTML.")
    class P(html.parser.HTMLParser):
        def __init__(self): super().__init__(convert_charrefs=True); self.scripts=[]; self.importmaps=[]; self.stack=[]
        def handle_starttag(self,tag,attrs): self._tag(tag,attrs)
        def handle_startendtag(self,tag,attrs): self._tag(tag,attrs)
        def _tag(self,tag,attrs):
            a={k.lower():(v or "") for k,v in attrs}; tag=tag.lower()
            if tag in FORBIDDEN_TAGS: issues.append(f"Interactive preview does not allow <{tag}>.")
            if tag=="meta" and a.get("http-equiv","").lower() in ("refresh","content-security-policy"):
                issues.append("Interactive preview does not allow refresh or CSP meta elements.")
            if tag=="script":
                typ=a.get("type","").lower(); src=a.get("src","")
                if typ=="importmap":
                    self.importmaps.append((self.getpos(),src))
                    if src:
                        issues.append(f"Interactive preview does not allow external script source {src!r}.")
                elif src:
                    if re.search(r"three\.min\.js|/examples/js/|three\.js(?:[?#]|$)",src,re.I):
                        issues.append("Legacy pre-r148 UMD Three.js is not supported; use ES modules such as import * as THREE from 'three'.")
                    elif typ == "module":
                        if not _three_asset(src,available):
                            issues.append(f"Interactive preview does not allow external script source {src!r}.")
                    elif not _classic_library_asset(src,available):
                        issues.append(f"Interactive preview does not allow external script source {src!r}.")
                elif "src" in a: issues.append("Interactive preview does not allow external script sources.")
                self.scripts.append((self.getpos(),typ,src))
            for k,v in a.items():
                if k.startswith("on") and v:
                    _scan_script_body(v, available=available, origin=origin, token=token,
                                      imports=imports, mappings=mappings, issues=issues)
                if k=="style" and _css_has_unsafe_address(v): issues.append("Interactive preview does not allow an external CSS address in a style attribute.")
                elif k in ADDRESS_ATTRS and not ((tag=="script" and k=="src") or (tag=="link" and k=="href")) and v and not _safe_address(v):
                    if v.lower().startswith("data:image/svg"): issues.append("Interactive preview does not allow SVG data images.")
                    else: issues.append(f"Interactive preview does not allow external address in {k}.")
        def handle_data(self,data):
            if self.get_starttag_text() is not None: pass
        def handle_endtag(self,tag): pass
    parser=P()
    try: parser.feed(source); parser.close()
    except Exception: pass
    # Extract script bodies and module specifiers with a simple position-preserving tag scanner.
    script_re=re.compile(r"<script\b([^>]*)>(.*?)</script(?:\s+[^>]*)?\s*>",re.I|re.S)
    complete_script_starts={m.start() for m in script_re.finditer(source)}
    for opening in re.finditer(r"<script\b([^>]*)>",source,re.I|re.S):
        if opening.start() not in complete_script_starts:
            if re.search(r"\bsrc\s*=",opening.group(1),re.I):
                issues.append("Interactive preview does not allow external script sources.")
            if _script_type(opening.group(1)) != "importmap":
                _scan_script_body(source[opening.end():], available=available, origin=origin, token=token,
                                  imports=imports, mappings=mappings, issues=issues)
    importmap_count=0; first_module=10**9; importmap_pos=None; importmap_ordinal=None
    for m in script_re.finditer(source):
        attrs=m.group(1); body=m.group(2); typ=_script_type(attrs)
        if typ=="module": first_module=min(first_module,m.start())
    for ordinal,m in enumerate(script_re.finditer(source)):
        attrs=m.group(1); body=m.group(2); typ=_script_type(attrs)
        if typ=="importmap":
            importmap_count+=1; importmap_pos=m; importmap_ordinal=ordinal
            if importmap_count>1: issues.append("Interactive preview allows at most one import map.")
            if m.start()>first_module: issues.append("Interactive preview requires an import map before module scripts.")
            try:
                data=json.loads(body); entries=data.get("imports",{})
                if not isinstance(entries,dict): raise ValueError
                if data.get("scopes"): issues.append("Interactive preview does not allow external or scoped import maps.")
                for key,target in entries.items():
                    if not isinstance(key,str) or any(ch in key for ch in "<>\r\n") or any(ord(ch) < 32 for ch in key):
                        issues.append("Interactive preview does not allow invalid import-map keys.")
                        continue
                    asset=_three_asset(str(target),available) or _three_asset(str(key),available)
                    if asset: imports[str(key)]=f"{origin}/s/{token}/vendor/{asset}"; mappings.append({"from":str(key),"to":asset})
                    elif _three_addon_prefix(str(key),str(target)):
                        mappings.append({"from":str(key),"to":"offline Three.js addon bundle"})
                    else: issues.append(f"Interactive preview does not allow unmapped import-map entry {key!r}.")
            except Exception: issues.append("Interactive preview requires a valid JSON import map.")
        else:
            _scan_script_body(body, available=available, origin=origin, token=token,
                              imports=imports, mappings=mappings, issues=issues)
    # style elements (including HTML5 end tags with trailing attributes and SVG entity-decoded <style>)
    for m in re.finditer(r"<style\b[^>]*>(.*?)(?:</style(?:\s+[^>]*)?\s*>|\Z)",source,re.I|re.S):
        style_body = m.group(1)
        if _css_has_unsafe_address(style_body) or _css_has_unsafe_address(html.unescape(style_body)):
            issues.append("Interactive preview does not allow external CSS addresses.")
    # Rewrite recognized script and approved KaTeX stylesheet URLs. Their replacements contain no newline,
    # so source line numbering is unchanged and no JavaScript body is rewritten.
    rewritten=source
    replacements=[]
    for m in script_re.finditer(source):
        attrs=m.group(1)
        typ=_script_type(attrs)
        src_match=re.search(r"src\s*=\s*(['\"])([^'\"]+)\1",attrs,re.I)
        if re.search(r"src\s*=",attrs,re.I) and not src_match:
            issues.append("Interactive preview does not allow external script sources.")
        if src_match:
            asset=None
            if typ == "module":
                asset=_three_asset(src_match.group(2),available)
            elif typ != "importmap":
                asset=_classic_library_asset(src_match.group(2),available)
            if asset:
                # m.start(1) is just after '<script', so convert the attrs-relative span directly.
                absolute=m.start(1)+src_match.start(2)
                target=f"{origin}/s/{token}/vendor/{asset}"
                replacements.append((absolute,absolute+len(src_match.group(2)),target,src_match.group(2),asset))
    for m in re.finditer(r"<link\b([^>]*)>",source,re.I|re.S):
        attrs=m.group(1)
        rel_match=re.search(r"rel\s*=\s*(['\"])([^'\"]+)\1",attrs,re.I)
        href_match=re.search(r"href\s*=\s*(['\"])([^'\"]+)\1",attrs,re.I)
        rel=(rel_match.group(2) if rel_match else "").lower()
        href=href_match.group(2) if href_match else ""
        asset=_katex_css_asset(href,available) if "stylesheet" in rel.split() and href else None
        if asset:
            absolute=m.start(1)+href_match.start(2)
            target=f"{origin}/s/{token}/vendor/{asset}"
            replacements.append((absolute,absolute+len(href),target,href,asset))
        else:
            issues.append("Interactive preview does not allow <link> fetching hints or stylesheets.")
            if href and not _safe_address(href):
                issues.append("Interactive preview does not allow external address in href.")
    for a,b,target,spec,asset in sorted(replacements,reverse=True):
        rewritten=rewritten[:a]+target+rewritten[b:]
        mappings.append({"from":spec,"to":asset})
    source_for_assembly=rewritten
    if importmap_pos is not None:
        importmap_pos = next((candidate for ordinal, candidate in enumerate(script_re.finditer(source_for_assembly))
                              if ordinal == importmap_ordinal), None)
    # unique issues/mappings
    issues=list(dict.fromkeys(issues)); mappings=list({json.dumps(x,sort_keys=True):x for x in mappings}.values())
    if issues: return PreparedInteractive(False,None,issues,mappings,lines,digest)
    importmap=_inserted_importmap(imports, importmap_pos.group(0).count("\n") if importmap_pos else 0)
    TOKEN=json.dumps(token); PARENT=json.dumps(parent_origin); PREFIX=json.dumps(f"{origin}/s/{token}/"); VP=json.dumps(f"{origin}/s/{token}/vendor/")
    shim=("<script>(()=>{const TOKEN="+TOKEN+",PARENT="+PARENT+",SELF="+PREFIX+",MAX="+str(lines)+",VP="+VP+";let paused=false,n=0,q=[];const rep=(k,m,l,s)=>{if(n++>=20)return;m=String(m).slice(0,1000);let lk='unavailable';if(s&&s.startsWith(VP)){s=s.slice(VP.length);lk='vendor'}else if(s&&s.startsWith(SELF)&&l>=1&&l<=MAX)lk='source';else{l=null;s=null}parent.postMessage({type:'t59:error',session:TOKEN,kind:k,message:m,line:l,source:s,location_kind:lk},PARENT)};addEventListener('error',e=>{if(e.target&&e.target!==window){let t=e.target;rep('resource',(t.tagName||'resource')+' failed to load '+(t.src||t.href||''))}else rep(e.error?'error':'error',e.message,e.lineno,e.filename)},true);addEventListener('unhandledrejection',e=>rep('unhandledrejection',e.reason&&e.reason.message||e.reason));const ce=console.error.bind(console);console.error=(...a)=>{rep('console.error',a.map(x=>x&&x.message?x.message:String(x)).join(' '));ce(...a)};addEventListener('webglcontextlost',e=>rep('webglcontextlost','WebGL context lost'),true);const ra=window.requestAnimationFrame.bind(window),ca=window.cancelAnimationFrame.bind(window),ids=new Map;window.requestAnimationFrame=f=>paused?(q.push(f),-q.length):ra(f);window.cancelAnimationFrame=id=>{if(id<0)q[id=-id-1]=null;else ca(id)};addEventListener('message',e=>{if(e.origin===PARENT&&e.data&&e.data.session===TOKEN&&e.data.type==='t59:pause'){paused=!!e.data.paused;if(!paused){const x=q.filter(Boolean);q.length=0;x.forEach(f=>ra(f))}}});const ready=()=>parent.postMessage({type:'t59:ready',session:TOKEN},PARENT);document.readyState==='loading'?addEventListener('DOMContentLoaded',ready):ready()})();</script>")
    insertion=shim+("" if importmap_pos else importmap)
    execution=source_for_assembly
    if importmap_pos:
        execution=execution[:importmap_pos.start()]+importmap+execution[importmap_pos.end():]
        # shim goes immediately before rewritten importmap at same byte position
        execution=execution[:importmap_pos.start()]+shim+execution[importmap_pos.start():]
    else:
        mm=re.search(r"<head\b[^>]*>",execution,re.I) or re.search(r"<html\b[^>]*>",execution,re.I) or re.search(r"<!doctype[^>]*>",execution,re.I)
        at=mm.end() if mm else 0
        execution=execution[:at]+insertion+execution[at:]
    if execution.count("\n")!=source.count("\n"):
        return PreparedInteractive(False,None,["Interactive preview could not preserve source line numbers."],mappings,lines,digest)
    return PreparedInteractive(True,execution,[],mappings,lines,digest)


@dataclasses.dataclass
class InteractiveSession:
    token: str
    execution: str
    conversation_id: str | None = None
    file_id: str | None = None

    @property
    def path(self): return f"/s/{self.token}/index.html"


class InteractivePreviewServer:
    MAX_SESSIONS = 8

    def __init__(self, app_hosts:set[str], *, vendor_dir:Path=VENDOR_DIR):
        self.assets=(load_all_vendor_assets() if vendor_dir == VENDOR_DIR else load_vendor_assets(vendor_dir)); self.lock=threading.Lock(); self._sessions: OrderedDict[str, InteractiveSession] = OrderedDict()
        self.app_hosts=set(app_hosts); self.app_ancestors=" ".join(f"http://{h}" for h in sorted(app_hosts))
        outer=self
        class H(BaseHTTPRequestHandler):
            def log_message(self,*a): pass
            def do_POST(self): self._method_not_allowed()
            def do_PUT(self): self._method_not_allowed()
            def do_DELETE(self): self._method_not_allowed()
            def do_PATCH(self): self._method_not_allowed()
            def do_HEAD(self): self._get(True)
            def do_GET(self): self._get(False)
            def _method_not_allowed(self):
                self.send_response(405); self.send_header("Cache-Control","no-store"); self.end_headers()
            def _get(self,head):
                if self.headers.get("Host")!=f"127.0.0.1:{outer.port}": return self._json(403,"forbidden")
                m=re.fullmatch(r"/s/([A-Za-z0-9_-]+)/(index\.html|vendor/([A-Za-z0-9._/-]+))",self.path)
                if not m: return self._json(404,"not_found")
                token,part,asset=m.group(1),m.group(2),m.group(3)
                with outer.lock: ses=outer._sessions.get(token)
                if ses is None: return self._json(404,"not_found")
                if part=="index.html":
                    if self.headers.get("Sec-Fetch-Dest")!="iframe": return self._json(403,"forbidden")
                    body=ses.execution.encode(); ctype="text/html; charset=utf-8"
                    csp=("sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline' "+outer.origin+
                         "; style-src 'unsafe-inline' "+outer.origin+"; img-src data: blob:; font-src data: "+outer.origin+"; media-src data: blob:; connect-src 'none'; worker-src 'none'; frame-src 'none'; object-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors "+outer.app_ancestors)
                    extra={"Content-Security-Policy":csp,"Permissions-Policy":"camera=(), microphone=(), geolocation=(), payment=(), usb=(), bluetooth=(), midi=(), autoplay=(), clipboard-read=(), clipboard-write=()"}
                else:
                    if asset == "OrbitControls.js" and asset not in outer.assets:
                        asset = "addons/controls/OrbitControls.js"
                    if asset not in outer.assets: return self._json(404,"not_found")
                    body=outer.assets[asset]
                    if asset.endswith((".js", ".mjs")):
                        ctype="text/javascript; charset=utf-8"
                    elif asset.endswith(".css"):
                        ctype="text/css; charset=utf-8"
                    elif asset.endswith(".woff2"):
                        ctype="font/woff2"
                    else:
                        ctype="application/octet-stream"
                    extra={"Access-Control-Allow-Origin":"*"}
                self.send_response(200); self.send_header("Content-Type",ctype); self.send_header("Content-Length",str(len(body)))
                for k,v in {**extra,"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer"}.items(): self.send_header(k,v)
                self.end_headers()
                if not head: self.wfile.write(body)
            def _json(self,code,error):
                body=json.dumps({"error":error}).encode(); self.send_response(code); self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(body))); self.send_header("Cache-Control","no-store"); self.end_headers(); self.wfile.write(body)
        class Server(ThreadingHTTPServer): allow_reuse_address=True; daemon_threads=True
        self.httpd=Server(("127.0.0.1",0),H); self.port=self.httpd.server_address[1]; self.origin=f"http://127.0.0.1:{self.port}"
        self.thread=threading.Thread(target=self.httpd.serve_forever,daemon=True); self.thread.start()
    @property
    def session(self) -> InteractiveSession | None:
        with self.lock:
            return next(reversed(self._sessions.values()), None)
    def start_session(self,execution:str,*,conversation_id=None,file_id=None,token=None):
        token=token or secrets.token_urlsafe(24)
        with self.lock:
            self._sessions.pop(token, None)
            self._sessions[token] = InteractiveSession(token,execution,conversation_id,file_id)
            while len(self._sessions) > self.MAX_SESSIONS:
                self._sessions.popitem(last=False)
        return token,self.origin+f"/s/{token}/index.html"
    def revoke(self,*,token=None,conversation_id=None,file_id=None):
        with self.lock:
            doomed = [
                k for k, s in self._sessions.items()
                if (token is None or s.token == token)
                and (conversation_id is None or s.conversation_id == conversation_id)
                and (file_id is None or s.file_id == file_id)
            ]
            for k in doomed:
                del self._sessions[k]
    def revoke_for_conversation(self,cid): self.revoke(conversation_id=cid) if cid else self.revoke()
    def close(self):
        self.revoke(); self.httpd.shutdown(); self.httpd.server_close()
        if self.thread.is_alive(): self.thread.join(timeout=2)
