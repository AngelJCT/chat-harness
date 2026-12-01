"""T59a host probe lifecycle/record guards; no VM, browser or model required."""
from __future__ import annotations

import importlib.util
import json
import os
import io
import sys
import tarfile
import hashlib
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "preview_cpu"
spec = importlib.util.spec_from_file_location("preview_cpu_preflight", TOOL / "preflight.py")
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)


def load_tool(name):
    sys.path.insert(0, str(TOOL))
    try:
        spec = importlib.util.spec_from_file_location(f"preview_cpu_{name}", TOOL / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(TOOL))


prepare = load_tool("prepare")
supervise = load_tool("supervise")


def test_child_environment_does_not_inherit_credentials_or_injection(tmp_path, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "synthetic-secret")
    monkeypatch.setenv("DYLD_INSERT_LIBRARIES", "/synthetic/injection")
    result = preflight.capture([sys.executable, "-c", "import os,json; print(json.dumps(dict(os.environ)))"],
                               work=tmp_path, timeout=5)
    env = json.loads(result["stdout"])
    assert "TAVILY_API_KEY" not in env and "DYLD_INSERT_LIBRARIES" not in env
    assert "HOME" not in env and result["exit_code"] == 0


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_output_flood_is_bounded_and_process_stopped(tmp_path, stream):
    code = f"import os; os.write({1 if stream == 'stdout' else 2}, b'x' * 50000)"
    with pytest.raises(preflight.ProbeError, match="output limit"):
        preflight.capture([sys.executable, "-c", code], work=tmp_path, timeout=5, limit=128)


def test_wall_timeout_kills_only_owned_child(tmp_path):
    pidfile = tmp_path / "pid"
    code = "import os,time,pathlib; pathlib.Path('pid').write_text(str(os.getpid())); time.sleep(30)"
    with pytest.raises(preflight.ProbeError, match="wall-time"):
        preflight.capture([sys.executable, "-c", code], work=tmp_path, timeout=0.5)
    with pytest.raises(ProcessLookupError):
        os.kill(int(pidfile.read_text()), 0)
    os.kill(os.getpid(), 0)  # The supervising test process remains alive.


def test_pipe_closure_does_not_bypass_wall_timeout(tmp_path):
    code = "import os,time; os.close(1); os.close(2); time.sleep(30)"
    with pytest.raises(preflight.ProbeError, match="wall-time"):
        preflight.capture([sys.executable, "-c", code], work=tmp_path, timeout=0.5)


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_invalid_deadline_never_spawns(tmp_path, timeout, monkeypatch):
    monkeypatch.setattr(preflight.subprocess, "Popen", lambda *a, **kw: pytest.fail("spawned"))
    with pytest.raises(ValueError):
        preflight.capture(["unused"], work=tmp_path, timeout=timeout)


def capability(supported=True):
    return {"schema": 1, "kind": "t59a_host_capability", "architecture": "arm64",
            "virtualization_supported": supported, "vm_started": False,
            "physical_memory_bytes": 1024, "logical_cpu_count": 1,
            "vm_minimum_memory_bytes": 1, "vm_maximum_memory_bytes": 1024,
            "vm_minimum_cpu_count": 1, "vm_maximum_cpu_count": 1}


@pytest.mark.parametrize("supported", [True, False])
def test_capability_cannot_qualify_unrun_guest_cases(tmp_path, monkeypatch, supported):
    monkeypatch.setattr(preflight.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(preflight.platform, "machine", lambda: "arm64")
    binary = tmp_path / "synthetic-probe"
    binary.write_bytes(b"synthetic inspector identity")
    monkeypatch.setattr(preflight, "capture", lambda *a, **kw: {
        "exit_code": 0, "stdout": json.dumps(capability(supported)), "stderr": ""})
    record = preflight.inspect(tmp_path, binary=binary, context="fixture")
    assert record["gate"] == "blocked" and record["t59b_permitted"] is False
    assert set(record["cases"].values()) == {"not_run"}
    assert record["model_dispatches"] == record["vm_launches"] == 0
    assert record["probe_status"] == ("available_in_this_context" if supported else "unavailable_in_this_context")


@pytest.mark.parametrize("field,value", [("vm_started", True), ("virtualization_supported", "yes"),
                                         ("physical_memory_bytes", True), ("schema", True)])
def test_malformed_capability_is_not_accepted(field, value):
    data = capability()
    data[field] = value
    with pytest.raises(preflight.ProbeError):
        preflight.parse_capability({"exit_code": 0, "stdout": json.dumps(data)})


def test_record_is_not_overwritten_on_rerun(tmp_path):
    path = tmp_path / "record.json"
    preflight.write_record({"first": True}, path)
    original = path.read_bytes()
    with pytest.raises(FileExistsError):
        preflight.write_record({"first": False}, path)
    assert path.read_bytes() == original


def image_archive(root, *, name="disk.raw", link=False):
    path = root / "image.tar.xz"
    with tarfile.open(path, "w:xz") as archive:
        member = tarfile.TarInfo(name)
        if link:
            member.type = tarfile.SYMTYPE
            member.linkname = "/synthetic/outside"
            archive.addfile(member)
        else:
            member.size = 4
            archive.addfile(member, io.BytesIO(b"test"))
    digest = hashlib.sha512(path.read_bytes()).hexdigest()
    (root / "SHA512SUMS").write_text(f"{digest}  debian-13-generic-arm64.tar.xz\n")


def test_preparation_refuses_wrong_digest_before_disk_creation(tmp_path):
    image_archive(tmp_path)
    (tmp_path / "SHA512SUMS").write_text("wrong  debian-13-generic-arm64.tar.xz\n")
    with pytest.raises(ValueError, match="checksum mismatch"):
        prepare.prepare(tmp_path)
    assert not (tmp_path / "builder.raw").exists()


@pytest.mark.parametrize("name,link", [("../outside", False), ("disk.raw", True)])
def test_preparation_never_extracts_archive_paths_or_links(tmp_path, name, link):
    image_archive(tmp_path, name=name, link=link)
    with pytest.raises(ValueError, match="unexpected archive entry"):
        prepare.prepare(tmp_path)
    assert not (tmp_path / "provision.iso").exists()


def test_insufficient_headroom_preserves_model_and_never_launches_vm(tmp_path, monkeypatch):
    vm = tmp_path / "vm"
    vm.write_bytes(b"synthetic native launcher")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"mode": "provision", "memoryMiB": 2048, "diskCaching": "runtime-default"}))
    monkeypatch.setattr(supervise, "memory_observation", lambda: {"reported_free_percent": 19})
    monkeypatch.setattr(supervise.subprocess, "Popen", lambda *a, **kw: pytest.fail("launched"))
    record = supervise.run(vm, spec, tmp_path / "run")
    assert "headroom" in record["error"] and record["exit_code"] is None
    assert record["fixtures_executed"] is False
    assert (tmp_path / "run" / "record.json").exists()


def test_provisioning_supervisor_refuses_experiment_mode(tmp_path, monkeypatch):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"mode": "experiment"}))
    monkeypatch.setattr(supervise, "memory_observation", lambda: pytest.fail("admitted"))
    with pytest.raises(ValueError, match="provisioning only"):
        supervise.run(tmp_path / "vm", spec, tmp_path / "run")


def test_unknown_provisioning_headroom_records_refusal_before_spawning(tmp_path, monkeypatch):
    vm = tmp_path / "vm"
    vm.write_bytes(b"synthetic launcher")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"mode": "provision", "memoryMiB": 2048, "diskCaching": "runtime-default"}))
    def unavailable():
        raise RuntimeError("synthetic observation unavailable")
    monkeypatch.setattr(supervise, "memory_observation", unavailable)
    monkeypatch.setattr(supervise.subprocess, "Popen", lambda *a, **kw: pytest.fail("launched"))
    record = supervise.run(vm, spec, tmp_path / "run")
    assert "unavailable" in record["error"] and record["exit_code"] is None
    assert json.loads((tmp_path / "run/record.json").read_text())["memory"] == []


@pytest.mark.parametrize("flood", [False, True])
def test_provisioning_child_success_or_output_failure_never_qualifies_isolation(tmp_path, monkeypatch, flood):
    vm = tmp_path / "synthetic-vm"
    body = ("import os,time; os.write(1,b'x'*(9*1024*1024)); time.sleep(30)" if flood else
            "print('T59_PROVISION_COMPLETE')")
    vm.write_text(f"#!{sys.executable}\n{body}\n")
    vm.chmod(0o700)
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"mode": "provision", "memoryMiB": 2048, "diskCaching": "runtime-default", "lifetimeSeconds": 2}))
    monkeypatch.setattr(supervise, "memory_observation", lambda: {"reported_free_percent": 50})
    record = supervise.run(vm, spec, tmp_path / "run")
    assert record["completed"] is not flood
    assert record["guest_isolation_qualified"] is False and record["fixtures_executed"] is False
    if flood:
        assert "output" in record["error"] and record["exit_code"] != 0
        assert (tmp_path / "run" / "console.log").stat().st_size <= 8 * 1024**2


@pytest.mark.parametrize("output", ["log mentions T59_PROVISION_COMPLETE", "T59_PROVISION_COMPLETE\nT59_PROVISION_FAILED stage=poweroff status=42", "T59_PROVISION_COMPLETE\nT59_PROVISION_COMPLETE"])
def test_provisioning_marker_must_be_unique_and_no_failure_may_follow(tmp_path, monkeypatch, output):
    vm = tmp_path / "synthetic-vm"
    vm.write_text(f"#!{sys.executable}\nprint({output!r})\n")
    vm.chmod(0o700)
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"mode": "provision", "memoryMiB": 2048, "diskCaching": "runtime-default", "lifetimeSeconds": 2}))
    monkeypatch.setattr(supervise, "memory_observation", lambda: {"reported_free_percent": 20})
    result = supervise.run(vm, spec, tmp_path / "run")
    assert not result["completed"] and not result["guest_isolation_qualified"] and result["error"]
    if "FAILED" in output:
        assert "poweroff" in result["error"]


@pytest.mark.parametrize("options", [{}, {"memory_mib": 1024, "disk_cache": "uncached-full", "lean": True}])
def test_provision_candidate_and_default_are_bound_to_seed_and_receipt(tmp_path, monkeypatch, options):
    image_archive(tmp_path)
    def iso(source, destination, label):
        destination.write_bytes((source / "user-data").read_bytes())
    monkeypatch.setattr(prepare, "make_iso", iso)
    receipt = prepare.prepare(tmp_path, **options)
    spec = json.loads((tmp_path / "provision-spec.json").read_text())
    assert spec["memoryMiB"] == options.get("memory_mib", 2048)
    assert spec["diskCaching"] == options.get("disk_cache", "runtime-default")
    assert receipt["spec_sha256"] == hashlib.sha256((tmp_path / "provision-spec.json").read_bytes()).hexdigest()
    assert receipt["seed_sha256"] == hashlib.sha256((tmp_path / "provision.iso").read_bytes()).hexdigest()
    seed = json.loads((tmp_path / "provision-seed/user-data").read_text().split('\n', 1)[1])
    assert seed["runcmd"][0][-1] == ("lean" if options else "standard")


@pytest.mark.parametrize("flood", [False, True])
def test_provisioning_guard_captures_shutdown_messages_without_unbounded_drain(tmp_path, monkeypatch, flood):
    vm = tmp_path / "synthetic-vm"
    vm.write_text(f'''#!{sys.executable}
import os,signal,time
def stop(*args):
 os.write(1,b'T59_SYNTHETIC_SHUTDOWN\\n')
 os.write(2,b'{{"event":"synthetic_host_stopped"}}\\n')
 if {flood!r}:
  os.write(1,b'x'*(9*1024*1024))
  time.sleep(30)
 os._exit(0)
signal.signal(signal.SIGTERM,stop)
print('T59_SYNTHETIC_READY',flush=True)
time.sleep(30)
''')
    vm.chmod(0o700)
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"mode": "provision", "memoryMiB": 2048, "diskCaching": "runtime-default", "lifetimeSeconds": 2}))
    destination = tmp_path / "run"
    def memory():
        path = destination / "console.log"
        ready = path.exists() and b"T59_SYNTHETIC_READY" in path.read_bytes()
        return {"reported_free_percent": 9 if ready else 20}
    monkeypatch.setattr(supervise, "MEMORY_POLL_SECONDS", 0.05)
    monkeypatch.setattr(supervise, "memory_observation", memory)
    result = supervise.run(vm, spec, destination)
    assert "stop threshold" in result["error"] and not result["completed"]
    assert b"T59_SYNTHETIC_SHUTDOWN" in (destination / "console.log").read_bytes()
    if not flood:
        assert b"synthetic_host_stopped" in (destination / "host.jsonl").read_bytes()
        assert result["exit_code"] == 0
    else:
        assert result["shutdown_capture"]["output_truncated"]
        assert result["exit_code"] != 0
    assert sum((destination / name).stat().st_size for name in ("console.log", "host.jsonl")) <= supervise.OUTPUT_LIMIT
    assert result["guest_isolation_qualified"] is False
