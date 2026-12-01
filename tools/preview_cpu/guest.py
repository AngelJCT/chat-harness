"""T59a guest-side diagnostic driver. Importable for tests; never runs on import.

UNVERIFIED: real Chromium/llvmpipe, sandbox, serial and guest boot behavior await
the no-NIC VM run. Synthetic protocol tests cannot qualify this backend.
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import select
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from cdp import launch
from guest_policy import ENVIRONMENT, FLAGS, policy, verify_policy
from protocol import Channel, Reader, ProtocolError, MAX_TEXT, loads


def guest_guard(seed, *, platform=sys.platform, root=Path("/")):
    if platform != "linux" or os.geteuid() != 0:
        raise RuntimeError("driver requires the disposable Linux guest")
    if (seed / "mode.txt").read_text().strip() != "experiment":
        raise RuntimeError("not an experiment seed")
    if {p.name for p in (root / "sys/class/net").iterdir()} != {"lo"}:
        raise RuntimeError("guest has a network device")
    if (root / "dev/dri").exists():
        raise RuntimeError("unexpected graphics device")
    mounts = (root / "proc/mounts").read_text().splitlines()
    selected = [line.split() for line in mounts if len(line.split()) >= 4 and line.split()[1] == str(seed)]
    if len(selected) != 1 or selected[0][2] != "iso9660" or "ro" not in selected[0][3].split(","):
        raise RuntimeError("seed is not a read-only ISO")


def read_assets(seed, manifest):
    if set(manifest) != {"/index.html", "/three.module.js", "/three.core.js", "/OrbitControls.js"}:
        raise RuntimeError("unexpected asset manifest")
    assets = {}
    for route, record in manifest.items():
        if record["file"] != route[1:]:
            raise RuntimeError("asset path mismatch")
        path = seed / "assets" / record["file"]
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 4 * 1024**2:
            raise RuntimeError("invalid asset")
        data = path.read_bytes()
        if len(data) != record["bytes"] or hashlib.sha256(data).hexdigest() != record["sha256"]:
            raise RuntimeError("asset hash mismatch")
        assets[route] = data
    return assets


def handler_for(assets):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            data = assets.get(self.path)
            if data is None:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8" if self.path == "/index.html" else "text/javascript")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; worker-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass
    return Handler


class Browser:
    def __init__(self, pipe, emit):
        self.pipe, self.emit, self.session = pipe, emit, None
        self.buttons, self.keys, self.width, self.height = set(), set(), 640, 480

    def call(self, method, params=None):
        return self.pipe.call(method, params, self.session)

    def evaluate(self, expression):
        result = self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True})
        if "exceptionDetails" in result:
            raise RuntimeError("page evaluation error: " + json.dumps(result["exceptionDetails"])[:2000])
        return result.get("result", {}).get("value")

    def initialize(self):
        version = self.pipe.call("Browser.getVersion")
        gpu = self.pipe.call("SystemInfo.getInfo").get("gpu", {})
        gpu_text = json.dumps(gpu, sort_keys=True)
        self.emit("diagnostic", {"name": "backend", "text": gpu_text[:MAX_TEXT]})
        # Independent of the fixture's WebGL string. No silent SwiftShader/hardware fallback.
        # UNVERIFIED: these Chromium auxiliary fields on the selected Debian
        # build. Missing fields fail closed and remain in the diagnostic record.
        attributes = gpu.get("auxAttributes", {})
        renderer = attributes.get("glRenderer")
        if not isinstance(renderer, str) or "llvmpipe" not in renderer.lower() or "swiftshader" in renderer.lower():
            raise RuntimeError("browser diagnostics do not establish the selected llvmpipe backend")
        if attributes.get("sandboxed") is not True:
            raise RuntimeError("browser diagnostics do not confirm the GPU-process sandbox")
        target = self.pipe.call("Target.createTarget", {"url": "about:blank"})["targetId"]
        self.session = self.pipe.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        self.call("Page.enable")
        self.call("Runtime.enable")
        self.resize(640, 480)
        self.call("Page.navigate", {"url": "chrome://sandbox"})
        sandbox = self.wait_expression("document.body && document.body.innerText", lambda text: isinstance(text, str) and "Seccomp" in text)
        self.emit("diagnostic", {"name": "sandbox", "text": sandbox[:MAX_TEXT]})
        # UNVERIFIED: exact Debian Chromium sandbox status text. A mismatch refuses.
        import re
        if not re.search(r"Seccomp-BPF sandbox\s+Yes", sandbox):
            raise RuntimeError("sandbox diagnostic did not confirm Seccomp-BPF")
        self.call("Page.navigate", {"url": "about:blank"})
        self.wait_expression("location.href", lambda value: value == "about:blank")
        renderer = self.evaluate("(() => {const g=document.createElement('canvas').getContext('webgl2'); if(!g)return null; const d=g.getExtension('WEBGL_debug_renderer_info'); return {webgl2:true,renderer:d?g.getParameter(d.UNMASKED_RENDERER_WEBGL):null}})()")
        if not isinstance(renderer, dict) or renderer.get("webgl2") is not True:
            raise RuntimeError("WebGL2 unavailable")
        self.emit("diagnostic", {"name": "browser", "text": json.dumps({"version": version, "webgl": renderer})[:MAX_TEXT]})

    def wait_expression(self, expression, predicate):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            value = self.evaluate(expression)
            if predicate(value):
                return value
            time.sleep(0.05)
        raise TimeoutError("page condition unavailable")

    def resize(self, width, height):
        self.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height,
                  "deviceScaleFactor": 1, "mobile": False})
        self.width, self.height = width, height

    def reset(self):
        for button in sorted(self.buttons):
            self.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": 0, "y": 0, "button": button, "buttons": 0})
        for key in sorted(self.keys):
            self.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": key})
        self.buttons.clear()
        self.keys.clear()

    def input(self, body):
        event = body["event"]
        if event == "reset":
            self.reset()
            return
        if event in {"keydown", "keyup"}:
            key = body["key"]
            self.call("Input.dispatchKeyEvent", {"type": "keyDown" if event == "keydown" else "keyUp", "key": key})
            (self.keys.add if event == "keydown" else self.keys.discard)(key)
            return
        button = body["button"]
        if event == "down":
            self.buttons.add(button)
        elif event == "up":
            self.buttons.discard(button)
        buttons = sum({"left": 1, "right": 2, "middle": 4}.get(b, 0) for b in self.buttons)
        params = {"type": {"down": "mousePressed", "up": "mouseReleased", "move": "mouseMoved", "wheel": "mouseWheel"}[event],
                  "x": min(body["x"], self.width - 1), "y": min(body["y"], self.height - 1), "button": button,
                  "buttons": buttons, "clickCount": 1 if event in {"down", "up"} else 0}
        if event == "wheel":
            params.update(deltaX=0, deltaY=body["delta"])
        self.call("Input.dispatchMouseEvent", params)

    def command(self, kind, body, case):
        if kind == "load":
            if body["case"] != case:
                raise ProtocolError("fixture differs from frozen seed")
            self.reset()
            self.call("Page.navigate", {"url": "http://127.0.0.1:8765/index.html"})
            if case == "crash":
                self.call("Page.crash")
        elif kind == "input":
            self.input(body)
        elif kind == "resize":
            self.reset()
            self.resize(body["width"], body["height"])
        elif kind == "sample":
            result = self.evaluate("JSON.stringify({fixture:window.t59??null,url:location.href,errors:window.t59Errors??null})")
            self.emit("sample", {"json": str(result)[:MAX_TEXT]})
        elif kind == "snapshot":
            data = self.call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})["data"]
            self.emit("frame", {"width": self.width, "height": self.height, "png": data})
        elif kind == "stop":
            self.reset()


def main():
    seed = Path("/run/t59-seed")
    if sys.argv[1:] != ["--inside-t59-guest"]:
        raise SystemExit("explicit guest-only entry required")
    guest_guard(seed)
    config = loads((seed / "run.json").read_bytes())
    verify_policy(config["policy"])
    assets = read_assets(seed, config["assets"])
    deadline = time.monotonic() + policy()["guest_lifetime_seconds"]
    import pwd
    import termios
    import tty
    preview = pwd.getpwnam("preview")
    profile = Path(ENVIRONMENT["HOME"])
    profile.mkdir(mode=0o700, exist_ok=False)
    os.chown(profile, preview.pw_uid, preview.pw_gid)
    # UNVERIFIED: the second virtio serial port's hvc1 mapping needs live
    # qualification. There is deliberately no fallback to the kernel console.
    serial = os.open("/dev/hvc1", os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    old_terminal = termios.tcgetattr(serial)
    tty.setraw(serial)
    outgoing = Channel(config["session"], "guest", deadline, time.monotonic)
    incoming = Reader(Channel(config["session"], "host", deadline, time.monotonic))

    def emit(kind, body):
        data = outgoing.encode(kind, body)
        until = min(deadline, time.monotonic() + 5)
        while data:
            if time.monotonic() >= until or not select.select([], [serial], [], max(0, until - time.monotonic()))[1]:
                raise TimeoutError("serial write timeout")
            data = data[os.write(serial, data):]

    xvfb, pipe, server, thread = None, None, None, None
    try:
        identity = {"kernel": (Path("/opt/t59/kernel.txt")).read_text().strip(),
                    "chromium": Path("/opt/t59/chromium-version.txt").read_text().strip(),
                    "package_manifest_sha256": hashlib.sha256(Path("/opt/t59/packages.tsv").read_bytes()).hexdigest(),
                    "policy": policy()}
        emit("diagnostic", {"name": "environment", "text": json.dumps(identity)[:MAX_TEXT]})
        xvfb = subprocess.Popen(["/usr/bin/Xvfb", ":99", "-screen", "0", "800x600x24", "-nolisten", "tcp"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                user=preview.pw_uid, group=preview.pw_gid, extra_groups=(), env=ENVIRONMENT,
                                start_new_session=True)
        # Bounded startup readiness; no Chromium command is dispatched until X exists.
        until = time.monotonic() + 5
        while not Path("/tmp/.X11-unix/X99").exists():
            if time.monotonic() >= until:
                raise RuntimeError("Xvfb unavailable")
            time.sleep(0.05)
        driver = subprocess.run(["/usr/bin/glxinfo", "-B"], env=ENVIRONMENT, capture_output=True, timeout=8,
                                user=preview.pw_uid, group=preview.pw_gid, extra_groups=())
        text = driver.stdout.decode(errors="replace")
        emit("diagnostic", {"name": "backend", "text": text[:MAX_TEXT]})
        if driver.returncode or "llvmpipe" not in text.lower():
            raise RuntimeError("guest GL diagnostics do not establish llvmpipe")
        server = http.server.HTTPServer(("127.0.0.1", 8765), handler_for(assets))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        pipe = launch(["/usr/bin/chromium", *FLAGS, "--user-data-dir=/run/t59-profile", "about:blank"],
                      ENVIRONMENT, preview.pw_uid, preview.pw_gid)
        browser = Browser(pipe, emit)
        browser.initialize()
        emit("ready", {"identity": json.dumps(identity)[:MAX_TEXT]})
        loaded = False
        while time.monotonic() < deadline:
            if not select.select([serial], [], [], min(0.2, max(0, deadline - time.monotonic())))[0]:
                continue
            chunk = os.read(serial, 65536)
            if not chunk:
                raise RuntimeError("host channel closed")
            for message in incoming.feed(chunk):
                kind, body = message["kind"], message["body"]
                if kind != "load" and kind != "stop" and not loaded:
                    raise ProtocolError("input before fixture load")
                browser.command(kind, body, config["case"])
                loaded = loaded or kind == "load"
                if kind == "stop":
                    emit("done", {"reason": "stopped"})
                    return 0
                emit("ack", {"command": message["seq"]})
        raise TimeoutError("guest lifetime limit")
    except Exception as exc:
        try:
            emit("diagnostic", {"name": "error", "text": (type(exc).__name__ + ": " + str(exc))[:4000]})
            emit("done", {"reason": "error"})
        except Exception:
            pass
        return 1
    finally:
        if pipe:
            pipe.close()
        if server:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
        if xvfb:
            try:
                os.killpg(xvfb.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            xvfb.wait(timeout=5)
        termios.tcsetattr(serial, termios.TCSANOW, old_terminal)
        os.close(serial)


if __name__ == "__main__":
    raise SystemExit(main())
