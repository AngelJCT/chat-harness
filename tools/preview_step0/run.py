"""T51a Step 0: the one entry point. Run from the repository root:

    uv run python tools/preview_step0/run.py [--work DIR] [--record]

It makes a fresh work folder, refuses to start if a port it needs is in use, starts the observer and the harness
as child processes, makes the synthetic conversation and turn through the harness API, runs the driver, and always
stops its children. By default it is a dry run: the record stays in the work folder. With --record, a record with
no error in any case is copied, byte for byte and never over an existing file, to
measurements/<date>-t51a-step0-chrome-<major>.json (with -2, -3, ... when that name exists). It prints the record's
path and each line's verdict, and exits 0 only when no line failed and no case errored.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import fixture  # noqa: E402

HARNESS_PORT, LLAMA_PORT, CDP_PORT = 8791, 18080, 9333
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
PROMPT = "Synthetic prompt for T51a Step 0."


def ports_in_use() -> list[str]:
    """Each port this run needs that something else holds, found by trying to bind it on loopback."""
    busy = []
    tcp = [HARNESS_PORT, LLAMA_PORT, CDP_PORT, *fixture.OBSERVER_TCP]
    for kind, ports in ((socket.SOCK_STREAM, tcp), (socket.SOCK_DGRAM, [fixture.STUN_PORT])):
        for port in ports:
            with socket.socket(socket.AF_INET, kind) as s:
                try:
                    s.bind(("127.0.0.1", port))
                except OSError:
                    busy.append(f"{'tcp' if kind == socket.SOCK_STREAM else 'udp'} {port}")
    return busy


def record_destination(measurements: Path, date: str, major: str) -> Path:
    """measurements/<date>-t51a-step0-chrome-<major>.json, or with -2, -3, ... when that name exists."""
    base = f"{date}-t51a-step0-chrome-{major}"
    path, n = measurements / f"{base}.json", 2
    while path.exists():
        path, n = measurements / f"{base}-{n}.json", n + 1
    return path


def keep_record(record_bytes: bytes, measurements: Path, date: str, major: str) -> Path:
    """Write the record under measurements/ with exclusive creation: an existing file is never overwritten."""
    while True:
        path = record_destination(measurements, date, major)
        try:
            with path.open("xb") as f:
                f.write(record_bytes)
            return path
        except FileExistsError:
            continue


def fresh_work(work: str | None) -> Path:
    if work is None:
        return Path(tempfile.mkdtemp(prefix="t51a-step0-"))
    path = Path(work).resolve()
    if path.exists() and any(path.iterdir()):
        raise SystemExit(f"--work {path} is not empty; Step 0 needs a fresh work folder")
    path.mkdir(parents=True, exist_ok=True)
    return path


def start(argv: list[str], log: Path) -> subprocess.Popen:
    out = log.open("ab")
    # A session of its own, so stopping it stops everything it started (the driver's Chrome among them).
    return subprocess.Popen(argv, stdout=out, stderr=subprocess.STDOUT, cwd=ROOT, start_new_session=True)


def stop(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    for sig, wait in ((signal.SIGTERM, 10), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(wait)
            return
        except subprocess.TimeoutExpired:
            continue


def wait_for_line(proc: subprocess.Popen, log: Path, text: str, seconds: float) -> None:
    for _ in range(int(seconds * 10)):
        if proc.poll() is not None:
            raise SystemExit(f"{log.name}: the process stopped (exit {proc.returncode}); see {log}")
        if log.exists() and text in log.read_text(errors="replace"):
            return
        time.sleep(0.1)
    raise SystemExit(f"{log.name}: no {text!r} after {seconds} s; see {log}")


def wait_for_harness(proc: subprocess.Popen, log: Path, base: str, seconds: float) -> None:
    import httpx

    for _ in range(int(seconds * 4)):
        if proc.poll() is not None:
            raise SystemExit(f"the harness stopped (exit {proc.returncode}); see {log}")
        try:
            if httpx.get(base + "/api/settings", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise SystemExit(f"the harness did not answer after {seconds} s; see {log}")


def make_turn(base: str, work: Path) -> dict:
    """One conversation and one turn in the synthetic store, through the harness API (memory and web off)."""
    import httpx

    with httpx.Client(base_url=base, timeout=60) as c:
        conv = c.post("/api/conversations", json={"memory_enabled": False, "web_mode": "off"})
        conv.raise_for_status()
        body = conv.json()
        cid = body.get("id") or body["conversation"]["id"]
        with c.stream("POST", f"/api/conversations/{cid}/messages", json={"text": PROMPT}) as r:
            stream_status = r.status_code
            "".join(r.iter_text())
        view = c.get(f"/api/conversations/{cid}").json()
    turn = view["turns"][-1]
    if turn.get("answer_text") != fixture.ANSWER:
        raise SystemExit(f"the stored answer is not the fixture as written (stream status {stream_status}); "
                         "Step 0 does not run on anything else")
    ids = {"conversation_id": cid, "turn_id": turn["id"], "answer_message_id": turn["answer_message_id"],
           "answer_chars": len(turn["answer_text"])}
    (work / "ids.json").write_text(json.dumps(ids), encoding="utf-8")
    return ids


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="T51a Step 0: the preview's cleaned copy in Chrome")
    parser.add_argument("--work", help="a new or empty folder for this run (default: a new temporary folder)")
    parser.add_argument("--record", action="store_true",
                        help="copy a record with no case error to measurements/ (default: a dry run)")
    args = parser.parse_args(argv)

    if not CHROME.exists():
        raise SystemExit(f"no Google Chrome at {CHROME}")
    if shutil.which("node") is None:
        raise SystemExit("no node on PATH; the driver needs Node 22")
    busy = ports_in_use()
    if busy:
        raise SystemExit("refusing to start: these ports are in use: " + ", ".join(busy))
    work = fresh_work(args.work)
    print(f"work folder: {work}", flush=True)

    base = f"http://127.0.0.1:{HARNESS_PORT}"
    observer = harness = driver = None
    try:
        observer = start([sys.executable, str(HERE / "observer.py"), str(work / "observer.jsonl")],
                         work / "observer.out")
        wait_for_line(observer, work / "observer.out", "observer listening", 15)
        harness = start([sys.executable, str(HERE / "harness.py"), "--work", str(work), "--port", str(HARNESS_PORT),
                         "--llama-port", str(LLAMA_PORT)], work / "harness.out")
        wait_for_harness(harness, work / "harness.out", base, 60)
        make_turn(base, work)
        driver = subprocess.Popen(["node", str(HERE / "driver.mjs"), "--work", str(work), "--harness-port",
                                   str(HARNESS_PORT), "--cdp-port", str(CDP_PORT)], cwd=ROOT,
                                  start_new_session=True)
        driver.wait()
    finally:
        for proc in (driver, harness, observer):
            stop(proc)

    path = work / "record.json"
    if not path.exists():
        print(f"no record was written (driver exit {driver.returncode if driver else None}); see {work}")
        return 2
    raw = path.read_bytes()
    record = json.loads(raw)
    errors = record.get("errors") or []
    lines = record.get("lines") or []
    if args.record and not errors:
        major = str((record.get("browser") or {}).get("product", "")).partition("/")[2].split(".")[0] or "unknown"
        path = keep_record(raw, ROOT / "measurements", record["date"], major)
    elif args.record:
        print("a case errored: the record stays in the work folder, not in measurements/")
    print(f"record: {path}")
    for line in lines:
        print(f"  {line['verdict']:>8}  {line['line']}")
    for error in errors:
        print(f"  error in {error.get('case')}: {error.get('error')}")
    failed = any(line.get("verdict") == "failed" for line in lines)
    return 0 if lines and not failed and not errors else 1


if __name__ == "__main__":
    sys.exit(main())
