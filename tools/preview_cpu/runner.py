"""Opt-in T59a diagnostic runner. No application integration or model dispatch.

Preparing a bundle never launches a VM. Running requires --allow-guest-launch,
a successfully provisioned frozen image and fresh >=20% headroom. A completed
protocol exchange cannot qualify T59b; independent live observations remain due.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import selectors
import shutil
import signal
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import subprocess
from bundle import freeze, prepare_experiment, read_regular
from guest_policy import verify_policy
from preflight import UNEXERCISED, child_environment, digest, write_record
from protocol import Channel, Reader, ProtocolError, CASES, loads, png_bytes
from supervise import memory_observation, signal_owned
from resources import validate_resources, arguments as resource_arguments

OUTPUT_LIMIT = 8 * 1024**2
TIMEBOX_SECONDS = 8 * 3600
MEMORY_POLL_SECONDS = 1
REPLY_SECONDS = 12
STOP_GRACE_SECONDS = 5


def remaining_budget(record):
    if not isinstance(record, dict):
        raise ValueError("invalid cumulative time accounting")
    value = record.get("cumulative_tracked_seconds")
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("invalid cumulative time accounting")
    if record.get("timebox_seconds") != TIMEBOX_SECONDS:
        raise ValueError("timebox differs from approved cap")
    remaining = TIMEBOX_SECONDS - value
    if remaining <= 0:
        raise ValueError("cumulative T59a timebox exhausted")
    return remaining


def headroom(reader):
    value = reader()
    percent = value.get("reported_free_percent") if isinstance(value, dict) else None
    if type(percent) is not int or not 0 <= percent <= 100:
        raise RuntimeError("memory observation unknown or invalid")
    return value


def input_event(event, x=320, y=240, button="none", key="", delta=0):
    return ("input", {"event": event, "x": x, "y": y, "button": button, "key": key, "delta": delta})


def actions(case):
    # Fixed diagnostic workload; no guest-selected path or executable expression.
    result = [("load", {"case": case}), ("delay", 1.0)]
    if case in {"loop", "allocation", "shader", "crash"}:
        return result + [("host_stop", {})]
    result += [("sample", {}), ("snapshot", {}), ("delay", 1.0), ("sample", {}), ("snapshot", {})]
    if case == "pond":
        result += [input_event("down", button="left"), input_event("move", x=400, y=260, button="left"),
                   input_event("up", x=400, y=260, button="left"), input_event("wheel", delta=100),
                   input_event("reset"), ("delay", 0.5), ("sample", {}), ("snapshot", {}),
                   ("resize", {"width": 600, "height": 400}), ("delay", 0.5), ("snapshot", {})]
    return result + [("stop", {})]


def inspect_bundle(work, vm):
    receipt = loads(read_regular(work / "bundle.json", 65536))
    spec = loads(read_regular(work / "spec.json", 16384))
    required = {"policy", "case", "session", "spec_sha256", "seed_sha256", "disk_sha256", "frozen_image"}
    if not isinstance(receipt, dict) or required - receipt.keys():
        raise ValueError("incomplete bundle receipt")
    if not isinstance(receipt["frozen_image"], dict) or "vm_sha256" not in receipt["frozen_image"]:
        raise ValueError("missing frozen launcher identity")
    verify_policy(receipt["policy"])
    if not isinstance(receipt["case"], str) or receipt["case"] not in CASES:
        raise ValueError("unknown diagnostic case")
    selected_resources = validate_resources(receipt.get("resources"))
    if receipt.get("serial_transport") != "hvc0-diagnostics_hvc1-protocol":
        raise ValueError("dedicated protocol transport required")
    expected = {"mode": "experiment", "disk": str((work / "guest.raw").resolve()),
                "seed": str((work / "seed.iso").resolve()), "nvram": str((work / "guest.nvram").resolve()),
                **selected_resources, "cpus": 2, "lifetimeSeconds": 180}
    if spec != expected or (work / "guest.nvram").exists():
        raise ValueError("unexpected or previously used experiment specification")
    for name, field in (("spec.json", "spec_sha256"), ("seed.iso", "seed_sha256"), ("guest.raw", "disk_sha256")):
        path = work / name
        if path.is_symlink() or not path.is_file() or digest(path) != receipt[field]:
            raise ValueError("execution input changed: " + name)
    if digest(vm) != receipt["frozen_image"]["vm_sha256"]:
        raise ValueError("native launcher changed since provisioning")
    return receipt, spec


def discard_inputs(work):
    # Only fixed, test-owned paths. Never delete the frozen source image or a path
    # named by the guest/specification. Retain records and validated output frames.
    for name in ("guest.raw", "seed.iso", "guest.nvram"):
        (work / name).unlink(missing_ok=True)
    seed = work / "seed"
    if seed.is_symlink():
        seed.unlink()
    elif seed.exists():
        shutil.rmtree(seed)


def run(work, vm, budget_record, *, allow_guest_launch=False, stop_event=None,
        memory_reader=memory_observation):
    work, vm = work.resolve(), vm.resolve()
    destination = work / "run"
    destination.mkdir(exist_ok=False)
    started = time.monotonic()
    record = {"schema": 1, "stage": "t59a_experiment_transport", "started_at": datetime.now(timezone.utc).isoformat(),
              "error": None, "launched": False, "exit_code": None, "channel_completed": False,
              "gate": "blocked", "t59b_permitted": False, "guest_isolation_qualified": False,
              "model_dispatches": 0, "memory": [], "messages": [], "frames": [], "command_roundtrips": [],
              "qualification_cases": {name: "unverified" for name in UNEXERCISED},
              "resource_policy": {"start_minimum_free_percent": 20, "stop_below_free_percent": 10,
                                  "memory_poll_seconds": MEMORY_POLL_SECONDS, "output_limit_bytes": OUTPUT_LIMIT},
              "limits_note": "Policy bounds, not measured capacities; guest text/samples are untrusted observations."}
    proc, total, stop_started, killed = None, 0, None, False
    stop_event = stop_event or threading.Event()
    valid_owned_bundle = False
    try:
        if not allow_guest_launch:
            raise RuntimeError("guest launch requires explicit opt-in")
        budget = loads(read_regular(budget_record, 65536))
        remaining = remaining_budget(budget)
        record["prior_tracked_seconds"] = budget["cumulative_tracked_seconds"]
        record["budget_record_sha256"] = digest(budget_record)
        receipt, spec = inspect_bundle(work, vm)
        valid_owned_bundle = True
        record["bundle"] = receipt
        record["specification"] = spec
        deadline = started + min(remaining, spec["lifetimeSeconds"] + 10)
        if time.monotonic() >= deadline:
            raise RuntimeError("timebox exhausted during input verification")
        # LAST expensive preflight step: do not reuse a prior admission sample.
        observation = headroom(memory_reader)
        record["memory"].append(observation)
        if observation["reported_free_percent"] < 20:
            raise RuntimeError("insufficient observed headroom; launch refused")
        if stop_event.is_set():
            raise RuntimeError("run canceled before launch")
        outgoing = Channel(receipt["session"], "host", deadline, time.monotonic)
        incoming = Reader(Channel(receipt["session"], "guest", deadline, time.monotonic))
        proc = subprocess.Popen([str(vm), str(work / "spec.json")], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                                env=child_environment(destination), cwd=destination)
        record["launched"] = True
        record["pid"] = proc.pid  # Diagnostic only; never used to discover/stop another process.
        queue, waiting, ready, stopped, done = bytearray(), None, False, False, False
        viewport = (640, 480)
        schedule, available_at, last_memory = actions(receipt["case"]), time.monotonic(), time.monotonic()
        rate_start, rate_count = time.monotonic(), 0
        eof_started = None
        with (destination / "protocol.log").open("xb") as console, \
             (destination / "diagnostics.log").open("xb") as host, selectors.DefaultSelector() as selector:
            for stream, label in ((proc.stdout, "guest"), (proc.stderr, "native")):
                os.set_blocking(stream.fileno(), False)
                selector.register(stream, selectors.EVENT_READ, label)
            os.set_blocking(proc.stdin.fileno(), False)

            def request_stop(reason):
                nonlocal stop_started
                if stop_started is None:
                    record["stop_reason"] = reason
                    stop_started = time.monotonic()
                    signal_owned(proc, signal.SIGTERM)

            while selector.get_map() or proc.returncode is None:
                now = time.monotonic()
                if stop_started is None:
                    try:
                        if stop_event.is_set():
                            request_stop("operator_stop")
                        elif now >= deadline:
                            raise RuntimeError("host lifetime/timebox limit")
                        elif not ready and now - started > 120:
                            raise RuntimeError("guest readiness deadline")
                        elif waiting and now - waiting[1] > REPLY_SECONDS:
                            raise RuntimeError("guest command response deadline")
                        elif now - last_memory >= MEMORY_POLL_SECONDS:
                            observation = headroom(memory_reader)
                            record["memory"].append(observation)
                            last_memory = now
                            if observation["reported_free_percent"] < 10:
                                raise RuntimeError("host memory crossed the stop threshold")
                        if stop_started is None and ready and not waiting and not queue and not stopped and now >= available_at and schedule:
                            kind, body = schedule.pop(0)
                            if kind == "delay":
                                available_at = now + body
                            elif kind == "host_stop":
                                request_stop("scheduled_independent_stop")
                            else:
                                queue.extend(outgoing.encode(kind, body))
                                waiting = [outgoing.sequence, now, kind, False, body]
                                stopped = kind == "stop"
                        if stop_started is None and queue:
                            try:
                                count = os.write(proc.stdin.fileno(), queue)
                                del queue[:count]
                            except BlockingIOError:
                                pass
                    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                        record["error"] = str(exc)
                        request_stop("host_guard")
                if stop_started is not None and now - stop_started >= STOP_GRACE_SECONDS and not killed:
                    signal_owned(proc, signal.SIGKILL)
                    killed = True
                if stop_started is not None and now - stop_started >= 10:
                    record["error"] = record["error"] or "owned process output did not close after Stop"
                    break
                if not selector.get_map():
                    # EOF is not process exit. Retain ownership while allowing a
                    # bounded clean shutdown; the guards above still run.
                    if eof_started is None:
                        eof_started = now
                    try:
                        proc.wait(timeout=0.05)
                        break
                    except subprocess.TimeoutExpired:
                        if now - eof_started >= STOP_GRACE_SECONDS:
                            record["error"] = record["error"] or "owned process did not exit after closing output"
                            request_stop("exit_deadline")
                            signal_owned(proc, signal.SIGKILL)
                            killed = True
                        continue
                for key, _ in selector.select(0.05):
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    total += len(chunk)
                    if total > OUTPUT_LIMIT:
                        record["error"] = "combined output limit"
                        request_stop("output_limit")
                        continue
                    (console if key.data == "guest" else host).write(chunk)
                    if key.data != "guest" or stop_started is not None:
                        continue
                    try:
                        for message in incoming.feed(chunk):
                            if now - rate_start >= 1:
                                rate_start, rate_count = now, 0
                            rate_count += 1
                            if rate_count > 32:
                                raise ProtocolError("message rate limit")
                            kind, body = message["kind"], message["body"]
                            if kind == "ready":
                                if ready:
                                    raise ProtocolError("duplicate readiness")
                                ready = True
                            elif kind == "ack":
                                if not ready or not waiting or stopped or body["command"] != waiting[0] or queue:
                                    raise ProtocolError("unsolicited or mismatched acknowledgement")
                                if waiting[2] in {"snapshot", "sample"} and not waiting[3]:
                                    raise ProtocolError("acknowledgement without requested output")
                                if waiting[2] == "resize":
                                    viewport = (waiting[4]["width"], waiting[4]["height"])
                                record["command_roundtrips"].append({"sequence": waiting[0], "seconds": now - waiting[1],
                                                                     "meaning": "protocol acknowledgement, not visual input latency"})
                                waiting = None
                            elif kind == "done":
                                done = True
                                if body["reason"] != "stopped" or not stopped:
                                    raise ProtocolError("guest ended before the requested completion")
                                waiting = None
                            elif kind in {"frame", "sample"} and (not ready or not waiting or stopped):
                                raise ProtocolError("unsolicited output")
                            if kind in {"frame", "sample"}:
                                expected = "snapshot" if kind == "frame" else "sample"
                                if waiting[2] != expected or waiting[3]:
                                    raise ProtocolError("duplicate or mismatched output")
                                waiting[3] = True
                            if kind == "frame":
                                if (body["width"], body["height"]) != viewport:
                                    raise ProtocolError("frame dimensions differ from requested viewport")
                                data = png_bytes(body["png"], body["width"], body["height"])
                                name = f"frame-{len(record['frames']) + 1:03}.png"
                                with (destination / name).open("xb") as output:
                                    output.write(data)
                                record["frames"].append({"file": name, "sha256": hashlib.sha256(data).hexdigest(),
                                                         "bytes": len(data), "width": body["width"], "height": body["height"],
                                                         "received_seconds": now - started})
                                body = {k: v for k, v in body.items() if k != "png"}
                            record["messages"].append({"kind": kind, "body": body, "received_seconds": now - started})
                    except (ValueError, OSError) as exc:
                        record["error"] = str(exc)
                        request_stop("invalid_guest_output")
            if stop_started is None:
                incoming.finish()
                if not done:
                    record["error"] = record["error"] or "guest closed before completing the channel"
            record["channel_completed"] = bool(done and record["error"] is None)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        record["error"] = str(exc)
    finally:
        if proc is not None:
            if proc.returncode is None:
                signal_owned(proc, signal.SIGKILL)
            record["exit_code"] = proc.wait(timeout=5)
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                stream.close()
            if record["exit_code"] != 0:
                record["channel_completed"] = False
                record["error"] = record["error"] or f"owned process exited with status {record['exit_code']}"
        if valid_owned_bundle:
            discard_inputs(work)
            record["inputs_removed"] = True
        record["elapsed_seconds"] = time.monotonic() - started
        record["output_bytes"] = min(total, OUTPUT_LIMIT)
        record["output_limit_exceeded"] = total > OUTPUT_LIMIT
        if "prior_tracked_seconds" in record:
            record["cumulative_tracked_seconds"] = record["prior_tracked_seconds"] + record["elapsed_seconds"]
            record["timebox_seconds"] = TIMEBOX_SECONDS
        write_record(record, destination / "record.json")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    freezing = sub.add_parser("freeze")
    freezing.add_argument("--image", type=Path, required=True)
    freezing.add_argument("--provision-record", type=Path, required=True)
    freezing.add_argument("--out", type=Path, required=True)
    prepare = sub.add_parser("prepare")
    for name in ("image", "frozen", "vendor", "work"):
        prepare.add_argument("--" + name, type=Path, required=True)
    prepare.add_argument("--case", choices=sorted(CASES), required=True)
    resource_arguments(prepare)
    running = sub.add_parser("run")
    for name in ("work", "vm", "budget-record"):
        running.add_argument("--" + name, type=Path, required=True)
    running.add_argument("--allow-guest-launch", action="store_true")
    args = parser.parse_args()
    if args.command == "freeze":
        result = freeze(args.image, args.provision_record, args.out)
    elif args.command == "prepare":
        result = prepare_experiment(args.image, args.frozen, args.vendor, args.work, args.case, uuid.uuid4().hex,
                                    memory_mib=args.memory_mib, disk_cache=args.disk_cache)
    else:
        stop = threading.Event()
        previous = {sig: signal.signal(sig, lambda *_: stop.set()) for sig in (signal.SIGINT, signal.SIGTERM)}
        try:
            result = run(args.work, args.vm, args.budget_record, allow_guest_launch=args.allow_guest_launch, stop_event=stop)
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
    print(json.dumps(result, indent=2))
    return 0 if args.command != "run" else (0 if result["channel_completed"] else 2)


if __name__ == "__main__":
    raise SystemExit(main())
