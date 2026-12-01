"""Bounded trusted guest setup diagnostics, never an application/fixture RPC."""
from __future__ import annotations

import json
import math
import os
import re
import select
import selectors
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

OUTPUT_LIMIT = 64 * 1024  # Per stage; the host also caps all streams together.
STAGE_SECONDS = 900
SAMPLE_SECONDS = 5


def bounded_read(path, size=16384):
    with path.open("rb") as source:
        return source.read(size).decode("utf-8", "replace")


def memory_snapshot(root=Path("/proc")):
    fields = {"MemTotal", "MemAvailable", "Cached", "Dirty", "Shmem", "AnonPages", "SwapTotal", "SwapFree"}
    values = {}
    for line in bounded_read(root / "meminfo").splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0].rstrip(":") in fields and parts[1].isdigit() and parts[2] == "kB":
            values[parts[0][:-1]] = int(parts[1])
    largest = []
    # Names/RSS only: never arguments or environment; cap directory and file reads.
    with os.scandir(root) as entries:
        for index, entry in enumerate(entries):
            if index >= 512:
                break
            if not entry.name.isdigit():
                continue
            try:
                lines = bounded_read(Path(entry.path) / "status", 8192).splitlines()
                name = next(line.split(":", 1)[1].strip()[:40] for line in lines if line.startswith("Name:"))
                rss = next(int(line.split()[1]) for line in lines if line.startswith("VmRSS:"))
                largest.append({"name": name, "rss_kib": rss})
            except (OSError, StopIteration, ValueError):
                continue
    return {"memory_kib": values, "largest_sampled_processes": sorted(largest, key=lambda p: -p["rss_kib"])[:5],
            "process_sample_limit": 512}


def emit(value, console=Path("/dev/hvc0")):
    data = b"T59_SETUP:" + json.dumps({"at_utc": datetime.now(timezone.utc).isoformat(), **value},
        ensure_ascii=True, separators=(",", ":")).encode() + b"\n"
    if len(data) > 4096:
        raise ValueError("setup diagnostic record too large")
    fd = os.open(console, os.O_WRONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_APPEND)
    try:
        deadline = time.monotonic() + 1
        while data:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([], [fd], [], remaining)[1]:
                raise TimeoutError("setup diagnostic output stalled")
            try:
                data = data[os.write(fd, data):]
            except BlockingIOError:
                continue
    finally:
        os.close(fd)


def run_stage(name, argv, *, output=emit, snapshot=memory_snapshot, seconds=STAGE_SECONDS):
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,40}", name) or not argv or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("invalid setup stage")
    output({"event": "stage_start", "stage": name})
    deadline = time.monotonic() + seconds
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            start_new_session=True)
    total, retained, next_sample = 0, 0, 0
    tail = bytearray()
    try:
        with selectors.DefaultSelector() as selector:
            for stream in (proc.stdout, proc.stderr):
                os.set_blocking(stream.fileno(), False)
                selector.register(stream, selectors.EVENT_READ)
            while selector.get_map() or proc.returncode is None:
                now = time.monotonic()
                if now >= deadline:
                    raise TimeoutError("setup stage deadline")
                if now >= next_sample:
                    try:
                        observation = snapshot()
                    except (OSError, ValueError):
                        observation = {"memory_unavailable": True}
                    output({"event": "memory", "stage": name, **observation})
                    next_sample = now + SAMPLE_SECONDS
                if not selector.get_map():
                    try:
                        proc.wait(timeout=min(0.05, max(0, deadline - now)))
                    except subprocess.TimeoutExpired:
                        pass
                    continue
                for key, _ in selector.select(min(0.1, max(0, deadline - now))):
                    data = os.read(key.fd, 512)
                    if not data:
                        selector.unregister(key.fileobj)
                        continue
                    total += len(data)
                    tail.extend(data)
                    del tail[:-512]
                    keep = data[:max(0, OUTPUT_LIMIT - retained)]
                    if keep:
                        output({"event": "output", "stage": name, "text": keep.decode("utf-8", "replace")})
                        retained += len(keep)
        output({"event": "stage_end", "stage": name, "status": proc.returncode,
                "output_bytes": total, "output_truncated": total > retained,
                "output_tail": bytes(tail).decode("utf-8", "replace") if total > retained or proc.returncode else ""})
        return proc.returncode
    except (OSError, ValueError, TimeoutError) as exc:
        try:
            output({"event": "stage_error", "stage": name, "error": str(exc)[:200]})
        except (OSError, ValueError, TimeoutError):
            pass
        return 1
    finally:
        if proc.returncode is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=3)
        proc.stdout.close()
        proc.stderr.close()


def verify_tmp():
    path = Path(os.environ["TMPDIR"])
    result = subprocess.run(["findmnt", "-n", "-o", "FSTYPE", "-T", str(path)],
                            capture_output=True, text=True, timeout=2)
    # UNVERIFIED: the selected image's filesystem/mount layout needs a live check.
    if result.returncode or result.stdout.strip() not in {"ext4", "ext3", "xfs", "btrfs", "f2fs"}:
        raise RuntimeError("installer TMPDIR is not on an accepted disk filesystem")
    print(json.dumps({"temporary_directory": str(path), "filesystem": result.stdout.strip()}))


def wait_apt():
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        active = False
        for unit in ("apt-daily.service", "apt-daily-upgrade.service"):
            result = subprocess.run(["systemctl", "is-active", "--quiet", unit], timeout=2)
            if result.returncode not in (0, 3, 4):
                raise RuntimeError("automatic apt job state unavailable")
            active |= result.returncode == 0
        if not active:
            return
        time.sleep(0.2)
    raise TimeoutError("existing automatic apt job did not finish; it was not killed")


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify-tmp"]:
        verify_tmp()
    elif sys.argv[1:] == ["--wait-apt"]:
        wait_apt()
    else:
        raise SystemExit(run_stage(sys.argv[1], sys.argv[2:]))
