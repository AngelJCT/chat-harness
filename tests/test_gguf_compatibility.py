"""Synthetic headers and fixture transports; no real weights are opened by these regressions."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest
from test_mlx_models import client
from test_mlx_models import managed as _managed_fixture

from chat_harness import gguf_compatibility as compat
from chat_harness import local_models

pytestmark = pytest.mark.anyio
managed = _managed_fixture


def string(value: str) -> bytes:
    data = value.encode()
    return struct.pack("<Q", len(data)) + data


def gguf(path: Path, architecture: str, *, trellis=False, extra=b"", count=0):
    entries = string("general.architecture") + struct.pack("<I", 8) + string(architecture)
    if trellis:
        entries += string("trellis.version") + struct.pack("<II", 4, 1)
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, 1 + trellis + count) + entries + extra)
    return path


@pytest.mark.parametrize(
    "architecture,trellis,expected",
    [
        ("inkling2_loop", False, "blocked"),
        ("qwen35", True, "blocked"),
        ("llama", False, "recognized"),
        ("new_unlisted_architecture", False, "blocked"),
    ],
)
async def test_header_controls_compatibility_not_the_file_name(tmp_path, architecture, trellis, expected):
    path = gguf(tmp_path / "ordinary-name.gguf", architecture, trellis=trellis)
    result = compat.assess(
        compat.metadata(str(path)), compat.Runtime(architectures=frozenset({"llama", "qwen35"}), trellis=False)
    )
    assert result.status == expected
    if trellis:
        assert "Nari" in result.message


def test_new_runtime_and_nari_capability_are_not_confused_with_load_success(tmp_path):
    p = gguf(tmp_path / "new.gguf", "inkling2_loop")
    assert compat.assess(compat.metadata(str(p)), compat.Runtime()).status == "unknown"
    support = compat.Runtime(architectures=frozenset({"inkling2_loop"}), trellis=True)
    result = compat.assess(compat.metadata(str(p)), support)
    assert result.status == "recognized" and "not yet verified" in result.message
    gguf(p, "inkling2_loop", trellis=True)
    result = compat.assess(compat.metadata(str(p)), support)
    assert result.status == "recognized" and "Trellis v1" in result.message


@pytest.mark.parametrize("bad", ["truncated", "huge-string", "huge-array", "nested-array", "duplicate", "bad-type"])
def test_unreadable_metadata_stays_unknown_and_bounded(tmp_path, bad):
    key = string("tokenizer.ggml.tokens")
    extra, count = b"", 0
    if bad == "huge-string":
        extra = key + struct.pack("<IQ", 8, 2**63)
    if bad == "huge-array":
        extra = key + struct.pack("<IIQ", 9, 8, 2**63)
    if bad == "nested-array":
        extra = key + struct.pack("<IIQ", 9, 9, 1)
    if bad == "duplicate":
        extra = string("general.architecture") + struct.pack("<I", 8) + string("llama")
    if bad == "bad-type":
        extra = key + struct.pack("<I", 999)
    count = int(bool(extra))
    p = gguf(tmp_path / "bad.gguf", "llama", extra=extra, count=count)
    if bad == "truncated":
        p.write_bytes(p.read_bytes()[:-2])
    info = compat.metadata(str(p))
    assert info.problem
    assert compat.assess(info, compat.Runtime(architectures=frozenset({"llama"}))).status == "unknown"


def test_strings_and_numeric_arrays_are_skipped_without_hiding_custom_keys(tmp_path):
    extra = string("vocab") + struct.pack("<IIQ", 9, 8, 2) + string("first") + string("second")
    extra += string("numbers") + struct.pack("<IIQ", 9, 4, 3) + struct.pack("<III", 1, 2, 3)
    extra += string("trellis.version") + struct.pack("<II", 4, 1)
    p = gguf(tmp_path / "a.gguf", "qwen35", extra=extra, count=3)
    assert compat.metadata(str(p)) == compat.Metadata("qwen35", True, 1)


def test_replacing_file_and_retargeting_symlink_invalidates_metadata(tmp_path):
    p = gguf(tmp_path / "a.gguf", "llama")
    link = tmp_path / "link.gguf"
    link.symlink_to(p)
    assert compat.metadata(str(link)).architecture == "llama"
    gguf(p, "qwen35", trellis=True)
    assert compat.metadata(str(link)).trellis
    other = gguf(tmp_path / "other.gguf", "inkling2_loop")
    link.unlink()
    link.symlink_to(other)
    assert compat.metadata(str(link)).architecture == "inkling2_loop"


@pytest.mark.parametrize("current", ["gguf", "mlx"])
@pytest.mark.parametrize("architecture,trellis", [("inkling2_loop", False), ("qwen35", True)])
async def test_refused_api_load_keeps_current_runtime_and_pool(managed, monkeypatch, current, architecture, trellis):
    ctrl, original, mlx, _, _ = managed
    gguf(Path(original), "llama")
    monkeypatch.setattr(
        local_models, "runtime", lambda _: compat.Runtime(architectures=frozenset({"llama", "qwen35"}), trellis=False)
    )
    await ctrl.load_model(original if current == "gguf" else mlx)
    launcher = ctrl.local_models if current == "gguf" else ctrl.mlx_models
    child = launcher.process
    selected = gguf(Path(original).with_name("renamed.gguf"), architecture, trellis=trellis)
    async with client(ctrl) as api:
        listed = (await api.get("/api/local-models")).json()
        record = next(m for m in listed["models"] if m["path"] == str(selected))
        assert record["compatibility"]["status"] == "blocked"
        response = await api.post("/api/local-models/load", json={"path": str(selected)})
        assert response.status_code == 409, response.text
        assert "Nothing was stopped or started" in response.text
    assert launcher.process is child and child.returncode is None
    assert ctrl.pool.loading is None
    assert ctrl.store._conn.execute("select count(*) from attempts").fetchone()[0] == 0


async def test_load_rechecks_metadata_after_listing(managed, monkeypatch):
    ctrl, original, _, _, _ = managed
    monkeypatch.setattr(
        local_models, "runtime", lambda _: compat.Runtime(architectures=frozenset({"llama", "qwen35"}), trellis=False)
    )
    gguf(Path(original), "llama")
    await ctrl.load_model(original)
    child = ctrl.local_models.process
    candidate = gguf(Path(original).with_name("candidate.gguf"), "llama")
    listed = await ctrl.local_models.status()
    assert next(m for m in listed["models"] if m["path"] == str(candidate))["compatibility"]["status"] == "recognized"
    gguf(candidate, "qwen35", trellis=True)
    with pytest.raises(local_models.LoadRefused, match="NariQ"):
        await ctrl.load_model(str(candidate))
    assert ctrl.local_models.process is child and child.returncode is None


async def test_model_changed_during_preflight_never_stops_current(managed, monkeypatch):
    ctrl, original, _, _, _ = managed
    await ctrl.load_model(original)
    child = ctrl.local_models.process
    candidate = gguf(Path(original).with_name("candidate.gguf"), "llama")

    def changing(models):
        gguf(candidate, "inkling2_loop")
        return {str(candidate): compat.Compatibility("recognized", "llama", "fixture")}

    monkeypatch.setattr(ctrl.local_models, "_compatibilities", changing)
    with pytest.raises(local_models.LoadRefused, match="changed during inspection"):
        await ctrl.load_model(str(candidate))
    assert ctrl.local_models.process is child and child.returncode is None


def test_runtime_inspection_failure_or_dynamic_override_is_unknown(monkeypatch, tmp_path):
    p = tmp_path / "llama-server"
    p.write_bytes(b"fixture executable")
    monkeypatch.setattr(compat.sys, "platform", "darwin")

    def fail(_):
        raise ValueError("fixture ABI changed")

    monkeypatch.setattr(compat, "_links", fail)
    assert compat.runtime(str(p)).architectures is None
    monkeypatch.setenv("DYLD_LIBRARY_PATH", "/fixture/override")
    assert compat.runtime(str(p)).architectures is None


def test_runtime_cache_key_changes_with_executable_and_dependency(monkeypatch, tmp_path):
    exe = tmp_path / "server"
    exe.write_bytes(b"first")
    lib = tmp_path / "libllama.1.dylib"
    lib.write_bytes(b"old")
    monkeypatch.setattr(compat.sys, "platform", "darwin")
    monkeypatch.setattr(compat, "_links", lambda _: (str(lib),))
    calls = []

    def query(executable, libraries):
        calls.append((executable, libraries))
        return compat.Runtime(architectures=frozenset({"llama"}))

    monkeypatch.setattr(compat, "_runtime", query)
    compat.runtime(str(exe))
    lib.write_bytes(b"new library")
    compat.runtime(str(exe))
    exe.write_bytes(b"new executable")
    compat.runtime(str(exe))
    assert calls[0][1] != calls[1][1] and calls[1][0] != calls[2][0]


async def test_status_reads_serving_model_after_slow_inspection(managed, monkeypatch):
    import asyncio
    import threading

    ctrl, original, _, _, _ = managed
    await ctrl.load_model(original)
    candidate = gguf(Path(original).with_name("candidate.gguf"), "llama")
    started, release = threading.Event(), threading.Event()
    calls = 0

    def inspect(models):
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            assert release.wait(timeout=10)
        return {m.path: compat.Compatibility("unknown", None, "fixture") for m in models}

    monkeypatch.setattr(ctrl.local_models, "_compatibilities", inspect)
    pending = asyncio.create_task(ctrl.local_models.status())
    try:
        assert await asyncio.to_thread(started.wait, 10)
        await ctrl.load_model(str(candidate))
    finally:
        release.set()
    state = await pending
    assert state["server"]["serving"] == str(candidate)
    assert state["server"]["pid"] == ctrl.local_models.process.pid
    assert next(m for m in state["models"] if m["path"] == str(candidate))["loaded"]
