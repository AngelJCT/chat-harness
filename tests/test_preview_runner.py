"""VM-free T59a regressions. Child processes are synthetic Python stand-ins only.

No Chromium, VM, provider, model, network request, personal store or real image is
needed. Synthetic timing signals exercise limits; none are performance results.
"""
from __future__ import annotations

import base64
import hashlib
import importlib
import json
import os
import struct
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools/preview_cpu"
sys.path.insert(0, str(TOOL))
try:
    protocol = importlib.import_module("protocol")
    bundle = importlib.import_module("bundle")
    runner = importlib.import_module("runner")
    guest = importlib.import_module("guest")
    guest_policy = importlib.import_module("guest_policy")
    cdp = importlib.import_module("cdp")
finally:
    sys.path.remove(str(TOOL))

SESSION = "a" * 32


def message(kind, body, seq=1, session=SESSION):
    return {"schema": 1, "session": session, "seq": seq, "kind": kind, "body": body}


def channel(direction="guest", clock=lambda: 0):
    return protocol.Channel(SESSION, direction, 10, clock)


def png(width=2, height=2, *, pixels=None):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    raw = pixels if pixels is not None else (b"\0" + b"\x10\x20\x30\xff" * width) * height
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def test_fragmented_guest_message_and_boot_noise_do_not_execute_markup():
    reader = protocol.Reader(channel())
    data = channel().encode("diagnostic", {"name": "fixture", "text": "<script>synthetic</script>"})
    assert reader.feed(b"Linux boot noise\n" + data[:15]) == []
    messages = reader.feed(data[15:])
    assert messages[0]["body"]["text"] == "<script>synthetic</script>"
    reader.finish()


@pytest.mark.parametrize("change", [
    {"session": "b" * 32}, {"schema": True}, {"seq": True}, {"seq": 2},
    {"kind": "execute"}, {"extra": "anything"}, {"body": {"identity": "x", "html": "x"}},
])
def test_forged_envelopes_refuse(change):
    value = message("ready", {"identity": "synthetic"})
    value.update(change)
    with pytest.raises(ValueError):
        channel().accept(value)


def test_replay_expiry_and_post_completion_refuse():
    clock = [0]
    incoming = channel(clock=lambda: clock[0])
    value = message("ready", {"identity": "synthetic"})
    incoming.accept(value)
    with pytest.raises(ValueError, match="replayed"):
        incoming.accept(value)
    clock[0] = 10
    with pytest.raises(ValueError, match="expired"):
        incoming.accept(message("done", {"reason": "stopped"}, 2))
    closed = channel()
    closed.accept(message("done", {"reason": "stopped"}))
    with pytest.raises(ValueError, match="closed"):
        closed.accept(message("ready", {"identity": "x"}, 2))


@pytest.mark.parametrize("raw", [b'{"schema":1,"schema":1}', b'{"x":NaN}', b'\xff', b'[' * 2000])
def test_noncanonical_or_deep_json_refuses(raw):
    with pytest.raises(ValueError):
        protocol.loads(raw)


def test_partial_and_complete_oversized_messages_and_truncation_refuse():
    for data in (b"x" * (protocol.MAX_MESSAGE + 5), b"x" * (protocol.MAX_MESSAGE + 5) + b"\n"):
        with pytest.raises(ValueError, match="too large"):
            protocol.Reader(channel()).feed(data)
    reader = protocol.Reader(channel())
    reader.feed(b'T59:{"schema":')
    with pytest.raises(ValueError, match="truncated"):
        reader.finish()


@pytest.mark.parametrize("change", [{"key": "F12"}, {"key": "Meta"}, {"ctrl": True}, {"event": "navigate"},
                                    {"x": -1}, {"y": 600}, {"delta": 1001}, {"x": True}])
def test_input_rejects_browser_shortcuts_and_out_of_bounds(change):
    _, body = runner.input_event("move")
    body.update(change)
    with pytest.raises(ValueError):
        channel("host").encode("input", body)


@pytest.mark.parametrize("kind,body", [("eval", {"code": "synthetic"}), ("load", {"case": "../private"}),
                                      ("resize", {"width": 800, "height": 601}), ("stop", {"pid": 1})])
def test_no_general_rpc_paths_or_process_ids(kind, body):
    with pytest.raises(ValueError):
        channel("host").encode(kind, body)


def test_frame_validates_dimensions_crc_and_decompression_bound():
    data = png()
    assert protocol.png_bytes(base64.b64encode(data).decode(), 2, 2) == data
    for value, w, h in [(data, 3, 2), (data[:-1] + b"x", 2, 2), (data + b"tail", 2, 2),
                        (png(pixels=b"x" * 2000000), 2, 2), (png(pixels=b"\x05" + b"x" * 17), 2, 2)]:
        with pytest.raises(ValueError):
            protocol.png_bytes(base64.b64encode(value).decode(), w, h)


def synthetic_vendor(tmp_path):
    directory = tmp_path / "vendor"
    directory.mkdir()
    assets = {}
    for name in ("three.module.js", "three.core.js", "OrbitControls.js"):
        data = ("// Synthetic dependency stand-in: " + name).encode()
        (directory / name).write_bytes(data)
        assets[name] = {"url": "synthetic", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    lock = tmp_path / "lock.json"
    lock.write_text(json.dumps({"release": "0.180.0", "source": "synthetic", "assets": assets}))
    return directory, lock


def test_dependency_corruption_and_symlink_refuse_without_resolution(tmp_path):
    directory, lock = synthetic_vendor(tmp_path)
    assert set(bundle.vendor_assets(directory, lock)) == {"/three.module.js", "/three.core.js", "/OrbitControls.js"}
    target = directory / "OrbitControls.js"
    original = target.read_bytes()
    target.write_bytes(original + b"changed")
    with pytest.raises(ValueError, match="mismatch"):
        bundle.vendor_assets(directory, lock)
    target.unlink()
    target.symlink_to(directory / "three.core.js")
    with pytest.raises(ValueError, match="regular"):
        bundle.vendor_assets(directory, lock)


@pytest.mark.parametrize("path", ["/../three.module.js", "/%74hree.module.js", "/three.module.js?v=180", "//three.module.js", "https://synthetic.invalid/three.module.js"])
def test_closed_asset_map_has_no_path_alias_or_network_fallback(path):
    with pytest.raises(ValueError):
        bundle.resolve_asset(path, {"/three.module.js": b"synthetic"})


def test_fixture_mapping_preserves_original_lines_and_bytes():
    path = TOOL / "fixtures/pond.html"
    original = path.read_bytes()
    assets, mapping = bundle.fixture_assets("pond")
    assert path.read_bytes() == original
    assert assets["/index.html"].count(b"\n") == original.count(b"\n")
    assert mapping["original_sha256"] == hashlib.sha256(original).hexdigest()
    assert mapping["execution_sha256"] != mapping["original_sha256"]
    assert b'"three":"/three.module.js"' in assets["/index.html"]


def test_prepare_copies_only_selected_fixture_and_never_mutates_frozen_image(tmp_path, monkeypatch):
    directory, lock = synthetic_vendor(tmp_path)
    monkeypatch.setattr(bundle, "LOCK", lock)
    image = tmp_path / "frozen.raw"
    image.write_bytes(b"synthetic frozen image")
    frozen = tmp_path / "frozen.json"
    frozen.write_text(json.dumps({"image_bytes": image.stat().st_size, "image_sha256": bundle.digest(image), "vm_sha256": "synthetic"}))
    work = tmp_path / "new"
    iso_calls = []
    def iso(source, destination, label):
        iso_calls.append((source, label))
        destination.write_bytes(b"synthetic ISO stand-in")
    receipt = bundle.prepare_experiment(image, frozen, directory, work, "pond", SESSION, iso_builder=iso)
    assert receipt["guest_isolation_qualified"] is False
    assert len(iso_calls) == 1
    assert set(receipt["assets"]) == {"/index.html", "/three.module.js", "/three.core.js", "/OrbitControls.js"}
    assert not (work / "seed/assets/dom.html").exists()
    (work / "guest.raw").write_bytes(b"changed guest copy")
    runner.discard_inputs(work)
    assert image.read_bytes() == b"synthetic frozen image"
    assert not (work / "seed").exists() and not (work / "guest.raw").exists()
    assert (work / "bundle.json").exists()


def test_unprovisioned_image_cannot_be_frozen(tmp_path):
    receipt = tmp_path / "provision.json"
    receipt.write_text(json.dumps({"completed": False, "exit_code": None}))
    with pytest.raises(ValueError, match="provisioning"):
        bundle.freeze(tmp_path / "missing.raw", receipt, tmp_path / "frozen.json")
    assert not (tmp_path / "frozen.json").exists()


def make_run(tmp_path, code="print('synthetic')", *, case="dom", budget=100):
    vm = tmp_path / "synthetic-vm"
    vm.write_text(f"#!{sys.executable}\n{code}\n")
    vm.chmod(0o700)
    work = tmp_path / "work"
    work.mkdir()
    (work / "seed").mkdir()
    (work / "seed.iso").write_bytes(b"synthetic seed")
    (work / "guest.raw").write_bytes(b"synthetic writable image")
    spec = {"mode": "experiment", "disk": str((work / "guest.raw").resolve()), "seed": str((work / "seed.iso").resolve()),
            "nvram": str((work / "guest.nvram").resolve()), "memoryMiB": 2048,
            "diskCaching": "runtime-default", "cpus": 2, "lifetimeSeconds": 180}
    (work / "spec.json").write_text(json.dumps(spec))
    receipt = {"session": SESSION, "case": case, "policy": guest_policy.policy(),
               "resources": {"memoryMiB": 2048, "diskCaching": "runtime-default"},
               "serial_transport": "hvc0-diagnostics_hvc1-protocol",
               "frozen_image": {"vm_sha256": bundle.digest(vm)},
               "spec_sha256": bundle.digest(work / "spec.json"), "seed_sha256": bundle.digest(work / "seed.iso"),
               "disk_sha256": bundle.digest(work / "guest.raw")}
    (work / "bundle.json").write_text(json.dumps(receipt))
    previous = tmp_path / "budget.json"
    previous.write_text(json.dumps({"cumulative_tracked_seconds": budget, "timebox_seconds": 28800}))
    return work, vm, previous


@pytest.mark.parametrize("available", [19, None, True, -1, 101])
def test_low_or_unknown_admission_never_spawns(tmp_path, monkeypatch, available):
    work, vm, budget = make_run(tmp_path)
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *a, **kw: pytest.fail("launched"))
    record = runner.run(work, vm, budget, allow_guest_launch=True, memory_reader=lambda: {"reported_free_percent": available})
    assert record["error"] and record["launched"] is False
    assert record["resource_policy"]["start_minimum_free_percent"] == 20
    assert record["inputs_removed"] is True
    assert json.loads((work / "run/record.json").read_text())["gate"] == "blocked"


def test_opt_in_is_required_even_with_headroom(tmp_path, monkeypatch):
    work, vm, budget = make_run(tmp_path)
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *a, **kw: pytest.fail("launched"))
    record = runner.run(work, vm, budget, memory_reader=lambda: pytest.fail("checked memory"))
    assert "opt-in" in record["error"] and not record["launched"]


@pytest.mark.parametrize("which", ["spec", "seed", "disk", "launcher", "policy"])
def test_changed_inputs_or_policy_refuse_before_admission(tmp_path, which):
    work, vm, budget = make_run(tmp_path)
    if which == "policy":
        path = work / "bundle.json"
        data = json.loads(path.read_text())
        data["policy"]["chromium_flags"].append("--no-sandbox")
        path.write_text(json.dumps(data))
    else:
        path = {"spec": work / "spec.json", "seed": work / "seed.iso", "disk": work / "guest.raw", "launcher": vm}[which]
        path.write_bytes(path.read_bytes() + b"changed")
    record = runner.run(work, vm, budget, allow_guest_launch=True, memory_reader=lambda: pytest.fail("admitted"))
    assert record["error"] and not record["launched"]


@pytest.mark.parametrize("value", [-1, True, float("nan"), float("inf"), 28800, 28801])
def test_timebox_is_not_reset_or_accept_invalid_accounting(value):
    with pytest.raises(ValueError):
        runner.remaining_budget({"cumulative_tracked_seconds": value, "timebox_seconds": 28800})


@pytest.mark.parametrize("filename,value", [("bundle.json", []), ("bundle.json", {}), ("budget.json", None)])
def test_malformed_local_records_refuse_with_a_preserved_result(tmp_path, filename, value):
    work, vm, budget = make_run(tmp_path)
    path = budget if filename == "budget.json" else work / filename
    path.write_text(json.dumps(value))
    record = runner.run(work, vm, budget, allow_guest_launch=True, memory_reader=lambda: pytest.fail("admitted"))
    assert record["error"] and not record["launched"]
    assert (work / "run/record.json").exists()


def fake_exchange(*, wrong_ack=False):
    return f'''
import json,sys,os
sequence=0
def send(kind,body):
 global sequence
 sequence+=1
 print('T59:'+json.dumps({{'schema':1,'session':{SESSION!r},'seq':sequence,'kind':kind,'body':body}}),flush=True)
send('ready',{{'identity':'synthetic stand-in; not a browser'}})
for line in sys.stdin:
 message=json.loads(line[4:])
 if message['kind']=='stop':
  send('done',{{'reason':'stopped'}});break
 send('ack',{{'command':message['seq']+{1 if wrong_ack else 0}}})
'''


def test_synthetic_exchange_at_exactly_twenty_never_qualifies_guest(tmp_path, monkeypatch):
    work, vm, budget = make_run(tmp_path, fake_exchange())
    monkeypatch.setattr(runner, "actions", lambda case: [("load", {"case": case}), ("stop", {})])
    record = runner.run(work, vm, budget, allow_guest_launch=True, memory_reader=lambda: {"reported_free_percent": 20})
    assert record["channel_completed"] and record["exit_code"] == 0
    assert record["guest_isolation_qualified"] is False and record["t59b_permitted"] is False
    assert set(record["qualification_cases"].values()) == {"unverified"}
    assert record["model_dispatches"] == 0 and record["inputs_removed"]


@pytest.mark.parametrize("exit_status", [0, 7])
def test_completed_channel_waits_for_clean_exit_and_records_exit_failure(tmp_path, monkeypatch, exit_status):
    code = fake_exchange() + f"\nimport time\nos.close(1);os.close(2);time.sleep(0.2);os._exit({exit_status})"
    work, vm, budget = make_run(tmp_path, code)
    monkeypatch.setattr(runner, "actions", lambda case: [("load", {"case": case}), ("stop", {})])
    result = runner.run(work, vm, budget, allow_guest_launch=True, memory_reader=lambda: {"reported_free_percent": 20})
    assert result["exit_code"] == exit_status
    assert result["channel_completed"] is (exit_status == 0)
    assert (result["error"] is None) is (exit_status == 0)
    assert result["inputs_removed"] and not result["t59b_permitted"]


def test_memory_guard_still_runs_after_protocol_pipes_close(tmp_path, monkeypatch):
    code = fake_exchange() + "\nimport time\nos.close(1);os.close(2);time.sleep(30)"
    work, vm, budget = make_run(tmp_path, code)
    monkeypatch.setattr(runner, "actions", lambda case: [("stop", {})])
    monkeypatch.setattr(runner, "MEMORY_POLL_SECONDS", 0.02)
    samples = iter([20, 20, 9])
    result = runner.run(work, vm, budget, allow_guest_launch=True,
                        memory_reader=lambda: {"reported_free_percent": next(samples, 9)})
    assert "stop threshold" in result["error"] and not result["channel_completed"]


def test_console_noise_and_forged_messages_never_enter_protocol_stream(tmp_path, monkeypatch):
    code = fake_exchange().replace("print('T59:'", "os.write(2,b'T59:{broken console JSON\\n');print('T59:'")
    work, vm, budget = make_run(tmp_path, code)
    monkeypatch.setattr(runner, "actions", lambda case: [("load", {"case": case}), ("stop", {})])
    result = runner.run(work, vm, budget, allow_guest_launch=True, memory_reader=lambda: {"reported_free_percent": 20})
    assert result["channel_completed"] and result["exit_code"] == 0
    assert b"broken console" in (work / "run/diagnostics.log").read_bytes()
    assert b"broken console" not in (work / "run/protocol.log").read_bytes()


@pytest.mark.parametrize("memory_mib", [512, 1024, 1536, 2048])
def test_experiment_resource_choice_reaches_spec_receipt_and_validation(tmp_path, monkeypatch, memory_mib):
    directory, lock = synthetic_vendor(tmp_path)
    monkeypatch.setattr(bundle, "LOCK", lock)
    image = tmp_path / "frozen.raw"
    image.write_bytes(b"synthetic frozen image")
    vm = tmp_path / "vm"
    vm.write_bytes(b"synthetic launcher identity")
    frozen = tmp_path / "frozen.json"
    frozen.write_text(json.dumps({"image_bytes": image.stat().st_size, "image_sha256": bundle.digest(image), "vm_sha256": bundle.digest(vm)}))
    work = tmp_path / "candidate"
    receipt = bundle.prepare_experiment(image, frozen, directory, work, "dom", SESSION,
        iso_builder=lambda source, destination, label: destination.write_bytes(b"synthetic ISO"),
        memory_mib=memory_mib, disk_cache="uncached-full")
    _, spec = runner.inspect_bundle(work, vm)
    assert spec["memoryMiB"] == memory_mib and spec["diskCaching"] == "uncached-full"
    assert receipt["resources"] == {"memoryMiB": memory_mib, "diskCaching": "uncached-full"}
    spec["memoryMiB"] = 768 if memory_mib != 768 else 1024
    (work / "spec.json").write_text(json.dumps(spec))
    receipt["spec_sha256"] = bundle.digest(work / "spec.json")
    (work / "bundle.json").write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="specification"):
        runner.inspect_bundle(work, vm)


def test_mismatched_ack_stops_only_test_owned_process(tmp_path, monkeypatch):
    work, vm, budget = make_run(tmp_path, fake_exchange(wrong_ack=True))
    monkeypatch.setattr(runner, "actions", lambda case: [("load", {"case": case})])
    record = runner.run(work, vm, budget, allow_guest_launch=True, memory_reader=lambda: {"reported_free_percent": 20})
    assert "acknowledgement" in record["error"]
    with pytest.raises(ProcessLookupError):
        os.kill(record["pid"], 0)
    os.kill(os.getpid(), 0)


@pytest.mark.parametrize("behavior", ["flood", "closed_pipes", "missing_reply"])
def test_child_failure_paths_are_bounded_and_cleanup_owned_inputs(tmp_path, monkeypatch, behavior):
    code = {"flood": "import os,time; os.write(1,b'x'*(9*1024*1024)); time.sleep(30)",
            "closed_pipes": "import os,time; os.close(1); os.close(2); time.sleep(30)",
            "missing_reply": fake_exchange().split('for line in sys.stdin:')[0] + "import time; time.sleep(30)"}[behavior]
    work, vm, budget = make_run(tmp_path, code)
    monkeypatch.setattr(runner, "REPLY_SECONDS", 0.1)
    record = runner.run(work, vm, budget, allow_guest_launch=True, memory_reader=lambda: {"reported_free_percent": 20})
    assert not record["channel_completed"] and record["inputs_removed"]
    assert record["output_bytes"] <= runner.OUTPUT_LIMIT
    with pytest.raises(ProcessLookupError):
        os.kill(record["pid"], 0)


@pytest.mark.parametrize("later", [9, None])
def test_pressure_drop_or_unknown_sample_stops_running_child(tmp_path, monkeypatch, later):
    work, vm, budget = make_run(tmp_path, "import time; time.sleep(30)")
    observations = iter([20, later])
    monkeypatch.setattr(runner, "MEMORY_POLL_SECONDS", 0.05)
    record = runner.run(work, vm, budget, allow_guest_launch=True,
                        memory_reader=lambda: {"reported_free_percent": next(observations)})
    assert record["launched"] and record["error"] and record["stop_reason"] == "host_guard"
    assert record["exit_code"] != 0


def test_explicit_stop_does_not_wait_for_guest_cooperation(tmp_path):
    work, vm, budget = make_run(tmp_path, "import time; time.sleep(30)")
    event = threading.Event()
    timer = threading.Timer(0.1, event.set)
    timer.start()
    try:
        record = runner.run(work, vm, budget, allow_guest_launch=True, stop_event=event,
                            memory_reader=lambda: {"reported_free_percent": 20})
    finally:
        timer.join()
    assert record["stop_reason"] == "operator_stop" and not record["channel_completed"]
    assert record["exit_code"] != 0


def test_spawn_failure_is_recorded_and_private_inputs_removed(tmp_path, monkeypatch):
    work, vm, budget = make_run(tmp_path)
    def fail(*args, **kwargs):
        raise OSError("synthetic launch failure")
    monkeypatch.setattr(runner.subprocess, "Popen", fail)
    record = runner.run(work, vm, budget, allow_guest_launch=True, memory_reader=lambda: {"reported_free_percent": 20})
    assert "synthetic launch failure" in record["error"] and not record["launched"]
    assert record["inputs_removed"]


class FakePipe:
    def __init__(self, gpu="llvmpipe", sandbox="Seccomp-BPF sandbox Yes", webgl=True):
        self.calls, self.gpu, self.sandbox, self.webgl = [], gpu, sandbox, webgl

    def call(self, method, params=None, session=None):
        self.calls.append((method, params, session))
        if method == "SystemInfo.getInfo": return {"gpu": {"auxAttributes": {"glRenderer": self.gpu, "sandboxed": True}}}
        if method == "Target.createTarget": return {"targetId": "synthetic-target"}
        if method == "Target.attachToTarget": return {"sessionId": "synthetic-session"}
        if method == "Runtime.evaluate":
            expression = params["expression"]
            value = self.sandbox if "body.innerText" in expression else "about:blank"
            if "getContext" in expression: value = {"webgl2": True} if self.webgl else None
            return {"result": {"value": value}}
        return {}


@pytest.mark.parametrize("gpu,sandbox,webgl", [("Apple GPU", "Seccomp-BPF sandbox Yes", True),
                                              ("SwiftShader", "Seccomp-BPF sandbox Yes", True),
                                              ("llvmpipe", "Seccomp-BPF sandbox No", True),
                                              ("llvmpipe", "Seccomp-BPF sandbox Yes", False)])
def test_guest_backend_refuses_unexpected_renderer_disabled_sandbox_or_missing_webgl(gpu, sandbox, webgl):
    pipe = FakePipe(gpu, sandbox, webgl)
    browser = guest.Browser(pipe, lambda *args: None)
    with pytest.raises(RuntimeError):
        browser.initialize()
    assert not any(params and params.get("url", "").startswith("http:") for _, params, _ in pipe.calls)


def test_guest_reset_releases_pressed_buttons_and_keys_and_resize_resets():
    pipe = FakePipe()
    browser = guest.Browser(pipe, lambda *args: None)
    browser.input(runner.input_event("down", button="left")[1])
    browser.input(runner.input_event("keydown", key="a")[1])
    browser.command("resize", {"width": 600, "height": 400}, "pond")
    assert browser.buttons == browser.keys == set()
    assert any(params.get("type") == "mouseReleased" for _, params, _ in pipe.calls)
    assert any(params.get("type") == "keyUp" for _, params, _ in pipe.calls)
    assert pipe.calls[-1][0] == "Emulation.setDeviceMetricsOverride"


def test_guest_guard_refuses_host_before_starting_any_process(tmp_path):
    with pytest.raises(RuntimeError, match="Linux guest"):
        guest.guest_guard(tmp_path, platform="darwin")


@pytest.mark.parametrize("value", [False, None, "true"])
def test_gpu_sandbox_is_required_independently_of_renderer_string(value):
    pipe = FakePipe()
    original = pipe.call
    def call(method, params=None, session=None):
        if method == "SystemInfo.getInfo":
            return {"gpu": {"auxAttributes": {"glRenderer": "llvmpipe", "sandboxed": value}}}
        return original(method, params, session)
    pipe.call = call
    with pytest.raises(RuntimeError, match="GPU-process sandbox"):
        guest.Browser(pipe, lambda *args: None).initialize()


def test_cli_help_and_guest_default_entry_never_launch():
    result = subprocess.run([sys.executable, str(TOOL / "runner.py"), "--help"], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0 and "freeze,prepare,run" in result.stdout
    result = subprocess.run([sys.executable, str(TOOL / "guest.py")], capture_output=True, text=True, timeout=5)
    assert result.returncode != 0 and "guest-only" in result.stderr


def test_prelaunch_cancel_does_not_start_a_process(tmp_path, monkeypatch):
    work, vm, budget = make_run(tmp_path)
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *a, **kw: pytest.fail("launched"))
    record = runner.run(work, vm, budget, allow_guest_launch=True, stop_event=stop,
                        memory_reader=lambda: {"reported_free_percent": 20})
    assert not record["launched"] and "canceled" in record["error"]


def test_guard_rechecks_headroom_after_input_verification(tmp_path, monkeypatch):
    work, vm, budget = make_run(tmp_path)
    memory = [20]
    original = runner.inspect_bundle
    def inspect(*args):
        result = original(*args)
        memory[0] = 18  # Synthetic pressure change during hashing, not a measurement.
        return result
    monkeypatch.setattr(runner, "inspect_bundle", inspect)
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *a, **kw: pytest.fail("launched"))
    record = runner.run(work, vm, budget, allow_guest_launch=True,
                        memory_reader=lambda: {"reported_free_percent": memory[0]})
    assert not record["launched"] and record["memory"][0]["reported_free_percent"] == 18


def test_timebox_expiry_stops_a_child_and_carries_prior_work(tmp_path):
    work, vm, budget = make_run(tmp_path, "import time; time.sleep(30)", budget=28799.8)
    record = runner.run(work, vm, budget, allow_guest_launch=True, memory_reader=lambda: {"reported_free_percent": 20})
    assert "timebox" in record["error"] and not record["channel_completed"]
    assert record["cumulative_tracked_seconds"] >= 28800


def test_stop_escalates_for_an_uncooperative_owned_child(tmp_path, monkeypatch):
    code = "import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); print('armed',flush=True); time.sleep(30)"
    work, vm, budget = make_run(tmp_path, code)
    monkeypatch.setattr(runner, "STOP_GRACE_SECONDS", 0.05)
    stop = threading.Event()
    timer = threading.Timer(0.2, stop.set)
    timer.start()
    try:
        record = runner.run(work, vm, budget, allow_guest_launch=True, stop_event=stop,
                            memory_reader=lambda: {"reported_free_percent": 20})
    finally:
        timer.join()
    assert record["stop_reason"] == "operator_stop" and record["exit_code"] == -9


@pytest.mark.parametrize("fault", ["false_done", "replay", "rate", "missing_frame", "wrong_dimensions"])
def test_untrusted_guest_cannot_fake_a_complete_exchange(tmp_path, monkeypatch, fault):
    prefix = fake_exchange().split('for line in sys.stdin:')[0]
    if fault == "false_done":
        code = prefix + "send('done',{'reason':'stopped'})"
    elif fault == "replay":
        code = prefix + "sequence=0; send('ready',{'identity':'replayed'})"
    elif fault == "rate":
        code = prefix + "\nfor _ in range(40): send('diagnostic',{'name':'fixture','text':'synthetic'})"
    elif fault == "missing_frame":
        code = fake_exchange()
    else:
        encoded = base64.b64encode(png()).decode()
        code = prefix + f"\nfor line in sys.stdin:\n m=json.loads(line[4:]);send('frame',{{'width':2,'height':2,'png':{encoded!r}}});send('ack',{{'command':m['seq']}})"
    work, vm, budget = make_run(tmp_path, code)
    monkeypatch.setattr(runner, "actions", lambda case: [("snapshot", {}), ("stop", {})])
    record = runner.run(work, vm, budget, allow_guest_launch=True, memory_reader=lambda: {"reported_free_percent": 20})
    assert record["error"] and not record["channel_completed"]
    assert record["frames"] == [] and record["t59b_permitted"] is False


def test_validated_frame_is_retained_without_guest_path_control(tmp_path, monkeypatch):
    prefix = fake_exchange().split('for line in sys.stdin:')[0]
    encoded = base64.b64encode(png(640, 480)).decode()
    code = prefix + f'''
for line in sys.stdin:
 m=json.loads(line[4:])
 if m['kind']=='stop': send('done',{{'reason':'stopped'}});break
 send('frame',{{'width':640,'height':480,'png':{encoded!r}}})
 send('ack',{{'command':m['seq']}})
'''
    work, vm, budget = make_run(tmp_path, code)
    monkeypatch.setattr(runner, "actions", lambda case: [("snapshot", {}), ("stop", {})])
    record = runner.run(work, vm, budget, allow_guest_launch=True, memory_reader=lambda: {"reported_free_percent": 20})
    assert record["channel_completed"]
    assert (work / "run/frame-001.png").read_bytes() == png(640, 480)
    assert "png" not in record["messages"][1]["body"]
    assert record["gate"] == "blocked"


def test_guest_guard_refuses_nic_and_writable_seed(tmp_path, monkeypatch):
    root = tmp_path / "root"
    network = root / "sys/class/net"
    network.mkdir(parents=True)
    (network / "lo").mkdir()
    (network / "eth0").mkdir()
    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "mode.txt").write_text("experiment")
    monkeypatch.setattr(guest.os, "geteuid", lambda: 0)
    with pytest.raises(RuntimeError, match="network device"):
        guest.guest_guard(seed, platform="linux", root=root)
    (network / "eth0").rmdir()
    (root / "proc").mkdir()
    (root / "proc/mounts").write_text(f"/dev/vdb {seed} iso9660 rw 0 0\n")
    with pytest.raises(RuntimeError, match="read-only"):
        guest.guest_guard(seed, platform="linux", root=root)


def test_asset_server_never_resolves_queries_or_paths(tmp_path):
    import io
    assets = {"/index.html": b"synthetic HTML"}
    cls = guest.handler_for(assets)
    for path, expected in [("/index.html", 200), ("/index.html?x=1", 404), ("/../secret", 404), ("http://example.invalid/", 404)]:
        handler = object.__new__(cls)
        status = []
        handler.path, handler.wfile = path, io.BytesIO()
        handler.send_response = status.append
        handler.send_error = status.append
        handler.send_header = lambda *a: None
        handler.end_headers = lambda: None
        handler.do_GET()
        assert status == [expected]
        assert handler.wfile.getvalue() == (b"synthetic HTML" if expected == 200 else b"")
        handler.wfile.close()


@pytest.mark.parametrize("mode", ["echo", "oversize", "timeout"])
def test_devtools_pipe_framing_limits_and_cleanup_use_only_synthetic_child(tmp_path, mode):
    read_command, write_command = os.pipe()
    read_reply, write_reply = os.pipe()
    code = '''
import os,sys,json,time
r,w=int(sys.argv[1]),int(sys.argv[2]);data=b''
while b'\\0' not in data:data+=os.read(r,4096)
m=json.loads(data.split(b'\\0')[0]);mode=sys.argv[3]
if mode=='timeout':time.sleep(30)
elif mode=='oversize':os.write(w,b'x'*(3*1024*1024));time.sleep(30)
else:
 out=json.dumps({'id':m['id'],'result':{'synthetic':True}}).encode()+b'\\0'
 os.write(w,out[:5]);os.write(w,out[5:]);time.sleep(30)
'''
    proc = subprocess.Popen([sys.executable, "-c", code, str(read_command), str(write_reply), mode],
                            pass_fds=(read_command, write_reply), stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    os.close(read_command)
    os.close(write_reply)
    pipe = cdp.CDP(proc, write_command, read_reply, timeout=0.2)
    try:
        if mode == "echo":
            assert pipe.call("Synthetic.echo") == {"synthetic": True}
        else:
            with pytest.raises((RuntimeError, TimeoutError)):
                pipe.call("Synthetic.failure")
    finally:
        pipe.close()
    assert proc.returncode is not None
    with pytest.raises(ProcessLookupError):
        os.kill(proc.pid, 0)
