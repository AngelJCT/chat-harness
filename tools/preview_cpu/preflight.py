"""T59a prerequisite probe. No guest, browser, model, downloads or app changes.

Builds a small capability inspector with the installed Apple SDK, signs only that
test-owned executable, and records what the current execution context reports.
This is the first checkpoint, not a rendering/containment qualification. It always
leaves the T59b gate closed. A sandbox-limited result must not be called unsupported
hardware; rerun the same probe in an authorized host context to distinguish them.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import selectors
import signal
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX_OUTPUT = 128 * 1024  # Policy limit, not a measured requirement.
UNEXERCISED = (
    "linux_guest_boot", "software_webgl2", "browser_sandbox", "dom_marker",
    "three_object", "three_pond_orbit", "independent_egress_observation",
    "host_filesystem_isolation", "bounded_guest_protocol", "runaway_guest_stop",
    "resident_model", "active_inference_overlap", "performance_acceptance",
)


class ProbeError(RuntimeError):
    pass


def child_environment(work: Path) -> dict[str, str]:
    """No inherited keys, user startup paths, profile or loader injection variables."""
    cache = work / "tmp"
    cache.mkdir(exist_ok=True)
    return {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": str(cache), "LANG": "C"}


def stop_owned(proc: subprocess.Popen) -> None:
    """The child owns its process group; never discover/kill processes by name."""
    if proc.returncode is None:  # Do not signal a PID after wait() has reaped it.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.wait(timeout=5)


def capture(argv: list[str], *, work: Path, timeout: float, limit: int = MAX_OUTPUT) -> dict:
    """Bound both streams together and terminate our running group on failure."""
    if not math.isfinite(timeout) or timeout <= 0 or limit <= 0:
        raise ValueError("positive finite timeout and output limit required")
    started = time.monotonic()
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, cwd=work, env=child_environment(work),
                            start_new_session=True)
    output = {"stdout": bytearray(), "stderr": bytearray()}
    total = 0
    try:
        with selectors.DefaultSelector() as selector:
            for name, stream in (("stdout", proc.stdout), ("stderr", proc.stderr)):
                os.set_blocking(stream.fileno(), False)
                selector.register(stream, selectors.EVENT_READ, name)
            while selector.get_map():
                remaining = timeout - (time.monotonic() - started)
                if remaining <= 0:
                    raise ProbeError("child exceeded its wall-time limit")
                for key, _ in selector.select(min(remaining, 0.1)):
                    chunk = os.read(key.fd, min(65536, limit + 1 - total))
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    total += len(chunk)
                    if total > limit:
                        raise ProbeError("child exceeded its combined output limit")
                    output[key.data].extend(chunk)
            remaining = timeout - (time.monotonic() - started)
            try:
                code = proc.wait(timeout=max(0, remaining))
            except subprocess.TimeoutExpired as exc:
                raise ProbeError("child exceeded its wall-time limit") from exc
        return {"exit_code": code,
                "elapsed_seconds": time.monotonic() - started,
                **{name: bytes(value).decode("utf-8", errors="replace")
                   for name, value in output.items()}}
    finally:
        stop_owned(proc)
        proc.stdout.close()
        proc.stderr.close()


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def parse_capability(result: dict) -> dict:
    if result["exit_code"] != 0:
        raise ProbeError("capability inspector exited unsuccessfully")
    try:
        value = json.loads(result["stdout"])
    except (ValueError, TypeError) as exc:
        raise ProbeError("capability inspector returned invalid JSON") from exc
    if not isinstance(value, dict) or value.get("kind") != "t59a_host_capability":
        raise ProbeError("capability inspector returned the wrong record kind")
    if type(value.get("schema")) is not int or value["schema"] != 1:
        raise ProbeError("capability inspector schema mismatch")
    if type(value.get("virtualization_supported")) is not bool or value.get("vm_started") is not False:
        raise ProbeError("capability inspector did not report a non-launching inspection")
    for name in ("physical_memory_bytes", "logical_cpu_count", "vm_minimum_memory_bytes",
                 "vm_maximum_memory_bytes", "vm_minimum_cpu_count", "vm_maximum_cpu_count"):
        if type(value.get(name)) is not int or value[name] < 0:
            raise ProbeError(f"invalid {name}")
    return value


def inspect(work: Path, *, binary: Path | None = None, context: str = "unspecified") -> dict:
    record = {"schema": 1, "stage": "t59a_prerequisites",
              "created_at": datetime.now(timezone.utc).isoformat(),
              "execution_context": context,
              "host": {"system": platform.system(), "machine": platform.machine()},
              "source_sha256": digest(HERE / "host_probe.swift"),
              "entitlements_sha256": digest(HERE / "probe.entitlements"),
              "commands": [], "host_capability": None, "probe_status": "unverified",
              "gate": "blocked", "t59b_permitted": False,
              "vm_launches": 0, "model_dispatches": 0,
              "cases": {name: "not_run" for name in UNEXERCISED},
              "blockers": ["No pinned, approved Linux guest/browser/Three.js bundle is provisioned."]}
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        record["blockers"].append("This checkpoint requires an Apple Silicon macOS host.")
        return record
    try:
        if binary is None:
            binary = work / "host-probe"
            steps = [
                (["/usr/bin/xcrun", "swiftc", str(HERE / "host_probe.swift"),
                  "-module-cache-path", str(work / "module-cache"), "-o", str(binary)], 120),
                (["/usr/bin/codesign", "--sign", "-", "--entitlements",
                  str(HERE / "probe.entitlements"), str(binary)], 20),
            ]
            for argv, timeout in steps:
                result = capture(argv, work=work, timeout=timeout)
                record["commands"].append({"argv": argv, **result})
                if result["exit_code"] != 0:
                    raise ProbeError(f"{Path(argv[0]).name} failed; inspect recorded output")
        record["binary_sha256"] = digest(binary)
        result = capture([str(binary)], work=work, timeout=20)
        record["commands"].append({"argv": [str(binary)], **result})
        record["host_capability"] = capability = parse_capability(result)
        if capability["virtualization_supported"]:
            record["probe_status"] = "available_in_this_context"
        else:
            record["probe_status"] = "unavailable_in_this_context"
            record["blockers"].append("Virtualization framework reports unavailable in this execution context.")
        # Physical memory is not free/headroom memory. Never admit a VM from it.
    except (ProbeError, OSError) as exc:
        record["probe_status"] = "error"
        record["blockers"].append(str(exc))
    return record


def write_record(record: dict, path: Path) -> None:
    """Exclusive creation: an observation is never overwritten by a rerun."""
    with path.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, help="new directory for this probe")
    parser.add_argument("--binary", type=Path, help="rerun a previously built host inspector")
    parser.add_argument("--context", default="unspecified", help="label the actual execution context")
    parser.add_argument("--record", type=Path, help="also preserve the exact record at a new path")
    args = parser.parse_args()
    if args.work is None:
        work = Path(tempfile.mkdtemp(prefix="t59a-preflight-"))
    else:
        work = args.work.resolve()
        work.mkdir(parents=True, exist_ok=False)
    binary = args.binary.resolve() if args.binary else None
    record = inspect(work, binary=binary, context=args.context)
    destination = work / "record.json"
    write_record(record, destination)
    if args.record:
        with args.record.open("xb") as stream:
            stream.write(destination.read_bytes())
    print(json.dumps({"record": str(destination), "probe_status": record["probe_status"],
                      "gate": record["gate"], "blockers": record["blockers"]}, indent=2))
    return 2  # Prerequisite inspection alone never qualifies interactive preview.


if __name__ == "__main__":
    raise SystemExit(main())
