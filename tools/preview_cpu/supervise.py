"""Bounded trusted-provisioning supervisor; never launches an experiment with a NIC."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import selectors
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from preflight import child_environment, write_record
from resources import resources

MEMORY_POLL_SECONDS = 5
OUTPUT_LIMIT = 8 * 1024**2


def signal_owned(proc, sig):
    if proc.returncode is not None:
        return
    try:
        os.killpg(proc.pid, sig)
    except ProcessLookupError:
        pass
    except PermissionError as exc:
        # During macOS process exit, killpg may return EPERM just before waitpid
        # can reap the child. Wait only for this Popen child, with a strict bound;
        # a genuinely live/unsignalable child remains an error.
        try:
            proc.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            raise exc


def stop_and_drain(proc, destination, total):
    """Keep bounded final native Stop/guest messages after an admission guard fires."""
    signal_owned(proc, signal.SIGTERM)
    deadline = time.monotonic() + 7
    truncated = False
    forced_kill = False
    with (destination / "console.log").open("ab") as console, \
         (destination / "host.jsonl").open("ab") as host, selectors.DefaultSelector() as selector:
        for stream, output in ((proc.stdout, console), (proc.stderr, host)):
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ, output)
        while selector.get_map() and time.monotonic() < deadline and not truncated:
            for key, _ in selector.select(min(0.1, max(0, deadline - time.monotonic()))):
                chunk = os.read(key.fd, 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                available = max(0, OUTPUT_LIMIT - total)
                key.data.write(chunk[:available])
                total += len(chunk)
                if total > OUTPUT_LIMIT:
                    truncated = True
                    break
        if selector.get_map():
            signal_owned(proc, signal.SIGKILL)
            forced_kill = True
    try:
        proc.wait(timeout=max(0.1, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        signal_owned(proc, signal.SIGKILL)
        forced_kill = True
        proc.wait(timeout=5)
    return total, {"forced_kill": forced_kill, "output_truncated": truncated}


def memory_observation() -> dict:
    result = subprocess.run(["/usr/bin/memory_pressure", "-Q"], capture_output=True,
                            text=True, timeout=5, env={"PATH": "/usr/bin:/bin"})
    match = re.search(r"System-wide memory free percentage: (\d+)%", result.stdout)
    if result.returncode or not match or not 0 <= int(match[1]) <= 100:
        raise RuntimeError("memory pressure/headroom observation unavailable")
    return {"at": datetime.now(timezone.utc).isoformat(), "reported_free_percent": int(match[1])}


def run(vm: Path, specification: Path, destination: Path) -> dict:
    destination.mkdir(exist_ok=False)
    spec = json.loads(specification.read_text())
    if spec["mode"] != "provision":
        raise ValueError("this supervisor is for trusted provisioning only")
    record = {"started_at": datetime.now(timezone.utc).isoformat(), "specification": spec,
              "vm_sha256": hashlib.sha256(vm.read_bytes()).hexdigest(),
              "spec_sha256": hashlib.sha256(specification.read_bytes()).hexdigest(),
              "memory": [], "exit_code": None, "error": None,
              "guest_isolation_qualified": False, "fixtures_executed": False}
    # These thresholds and the 2 GiB guest ceiling are policy, not measurements.
    record["resource_policy"] = {"start_minimum_free_percent": 20, "stop_below_free_percent": 10,
                                 "output_limit_bytes": OUTPUT_LIMIT, "poll_seconds": MEMORY_POLL_SECONDS}
    try:
        record["resources"] = resources(spec.get("memoryMiB"), spec.get("diskCaching"))
        first = memory_observation()
        if type(first.get("reported_free_percent")) is not int or not 0 <= first["reported_free_percent"] <= 100:
            raise RuntimeError("invalid headroom observation")
        record["memory"].append(first)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        record["error"] = str(exc)
        write_record(record, destination / "record.json")
        return record
    if first["reported_free_percent"] < 20:
        record["error"] = "insufficient observed headroom for the bounded builder"
        write_record(record, destination / "record.json")
        return record
    proc = subprocess.Popen([str(vm), str(specification)], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                            env=child_environment(destination), cwd=destination)
    started = time.monotonic()
    last_memory = started
    total = 0
    try:
        with (destination / "console.log").open("xb") as console, \
             (destination / "host.jsonl").open("xb") as host, selectors.DefaultSelector() as selector:
            for stream, output in ((proc.stdout, console), (proc.stderr, host)):
                os.set_blocking(stream.fileno(), False)
                selector.register(stream, selectors.EVENT_READ, output)
            while selector.get_map():
                now = time.monotonic()
                if now - started > spec["lifetimeSeconds"] + 10:
                    raise RuntimeError("supervisor lifetime limit")
                if now - last_memory >= MEMORY_POLL_SECONDS:
                    observation = memory_observation()
                    record["memory"].append(observation)
                    last_memory = now
                    if observation["reported_free_percent"] < 10:
                        raise RuntimeError("host memory crossed the stop threshold")
                for key, _ in selector.select(0.2):
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    total += len(chunk)
                    if total > OUTPUT_LIMIT:
                        raise RuntimeError("combined VM output exceeded policy")
                    key.data.write(chunk)
                    key.data.flush()
            record["exit_code"] = proc.wait(timeout=5)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        record["error"] = str(exc)
    finally:
        if proc.returncode is None:
            total, record["shutdown_capture"] = stop_and_drain(proc, destination, total)
        proc.stdout.close()
        proc.stderr.close()
        record["exit_code"] = proc.returncode
        record["elapsed_seconds"] = time.monotonic() - started
        record["output_bytes"] = total
        lines = (destination / "console.log").read_bytes().splitlines()
        failures = [line for line in lines if line.startswith(b"T59_PROVISION_FAILED ")]
        if failures:
            record["error"] = record["error"] or failures[-1][:512].decode("utf-8", "replace")
        if proc.returncode != 0:
            record["error"] = record["error"] or f"VM owner exited with status {proc.returncode}"
        if lines.count(b"T59_PROVISION_COMPLETE") != 1:
            record["error"] = record["error"] or "provisioning completion marker missing or duplicated"
        record["completed"] = (record["error"] is None and proc.returncode == 0 and
                               lines.count(b"T59_PROVISION_COMPLETE") == 1)
        write_record(record, destination / "record.json")
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vm", type=Path, required=True)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.vm.resolve(), args.spec.resolve(), args.out.resolve())
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result.get("completed") else 2)
