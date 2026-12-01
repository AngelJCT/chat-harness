"""Offline, synthetic-only execution inputs; no dependency resolver or downloader."""
from __future__ import annotations

import hashlib
import json
import shutil
import stat
from pathlib import Path

from preflight import digest, write_record
from prepare import make_iso
from protocol import CASES, Channel, ProtocolError, fields, loads
from resources import resources

HERE = Path(__file__).resolve().parent
LOCK = HERE.parents[1] / "measurements/2026-11-28-t59a-three-r180-manifest.json"
SOURCE_FILES = ("guest.py", "protocol.py", "cdp.py", "guest_policy.py")
ASSET_LIMIT = 4 * 1024**2


def read_regular(path, limit):
    if path.is_symlink() or not stat.S_ISREG(path.stat().st_mode) or path.stat().st_size > limit:
        raise ValueError("expected bounded regular file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("file grew beyond limit")
    return data


def vendor_assets(directory, lock=None):
    lock = loads(read_regular(LOCK if lock is None else lock, 16384))
    fields(lock, {"release", "source", "assets"})
    expected_names = {"three.module.js", "three.core.js", "OrbitControls.js"}
    if lock["release"] != "0.180.0" or set(lock["assets"]) != expected_names:
        raise ValueError("unexpected dependency lock")
    result = {}
    for name in sorted(expected_names):
        entry = lock["assets"][name]
        data = read_regular(directory / name, ASSET_LIMIT)
        if len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError(f"dependency mismatch: {name}")
        result["/" + name] = data
    return result


def fixture_assets(case):
    if case not in CASES:
        raise ValueError("unknown synthetic fixture")
    source = read_regular(HERE / "fixtures" / f"{case}.html", 128 * 1024)
    # Only repository-owned diagnostic fixtures are supported here. General saved
    # HTML/import-map transformation belongs to the unstarted product work.
    if b'<script type="importmap"' in source or b'<body>' not in source:
        raise ValueError("unexpected diagnostic fixture form")
    mapping = b'<script type="importmap">{"imports":{"three":"/three.module.js","three/addons/controls/OrbitControls.js":"/OrbitControls.js"}}</script>'
    # No added newline: fixture line numbers remain unchanged. Columns are NOT mapped.
    errors = b'<script>window.t59Errors=[];addEventListener("error",e=>{if(window.t59Errors.length<8)window.t59Errors.push({message:String(e.message).slice(0,1000),line:e.lineno,url:e.filename})});addEventListener("unhandledrejection",e=>{if(window.t59Errors.length<8)window.t59Errors.push({message:String(e.reason).slice(0,1000),line:null})});</script>'
    execution = source.replace(b"<body>", b"<body>" + mapping + errors, 1)
    return {"/index.html": execution}, {
        "original_sha256": hashlib.sha256(source).hexdigest(),
        "execution_sha256": hashlib.sha256(execution).hexdigest(),
        "line_mapping": "unchanged; inserted import map contains no newline",
        "column_mapping": "unavailable on insertion line",
    }


def resolve_asset(path, assets):
    # No URL decoding, filesystem joining, redirects, query aliases or network.
    if not isinstance(path, str) or path not in assets:
        raise ProtocolError("non-manifest asset")
    return assets[path]


def freeze(image, provision_record, out):
    receipt = loads(read_regular(provision_record, 256 * 1024))
    if not isinstance(receipt, dict) or receipt.get("completed") is not True or type(receipt.get("exit_code")) is not int or receipt["exit_code"] != 0 or receipt.get("error") is not None:
        raise ValueError("successful trusted provisioning required")
    if receipt.get("specification", {}).get("mode") != "provision":
        raise ValueError("not a provisioning record")
    if image.resolve() != Path(receipt["specification"]["disk"]).resolve():
        raise ValueError("provisioned image path mismatch")
    if image.is_symlink() or not image.is_file() or not 0 < image.stat().st_size <= 8 * 1024**3:
        raise ValueError("invalid frozen image")
    record = {"schema": 1, "image_sha256": digest(image), "image_bytes": image.stat().st_size,
              "image_allocated_bytes": image.stat().st_blocks * 512,
              "provision_record_sha256": digest(provision_record), "vm_sha256": receipt["vm_sha256"],
              "provision_specification": receipt["specification"],
              "guest_isolation_qualified": False}
    write_record(record, out)
    return record


def prepare_experiment(image, frozen, vendor, work, case, session, *, iso_builder=make_iso,
                       memory_mib=2048, disk_cache="runtime-default"):
    selected_resources = resources(memory_mib, disk_cache)
    from guest_policy import policy
    identity = loads(read_regular(frozen, 16384))
    Channel(session, "host", 1, lambda: 0)
    if type(identity["image_bytes"]) is not int or not 0 < identity["image_bytes"] <= 8 * 1024**3:
        raise ValueError("frozen image outside disk capacity policy")
    if image.is_symlink() or not image.is_file() or image.stat().st_size != identity["image_bytes"]:
        raise ValueError("frozen image size mismatch")
    if digest(image) != identity["image_sha256"]:
        raise ValueError("frozen image changed")
    assets = vendor_assets(vendor)
    selected, mapping = fixture_assets(case)
    assets.update(selected)
    work.mkdir(exist_ok=False)
    seed = work / "seed"
    seed.mkdir()
    asset_dir = seed / "assets"
    asset_dir.mkdir()
    manifest = {}
    for route, data in assets.items():
        name = route[1:]
        (asset_dir / name).write_bytes(data)
        manifest[route] = {"file": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    for name in SOURCE_FILES:
        shutil.copyfile(HERE / name, seed / name)
    (seed / "mode.txt").write_text("experiment\n")
    config = {"schema": 1, "session": session, "case": case, "policy": policy(), "assets": manifest}
    write_record(config, seed / "run.json")
    iso_builder(seed, work / "seed.iso", "t59seed")
    # The frozen original is NEVER writable by the VM. This is a bounded sparse
    # copy, not an in-place overlay whose changes could reach the original.
    disk = work / "guest.raw"
    with image.open("rb") as src, disk.open("xb") as dst:
        while chunk := src.read(1024**2):
            if chunk.count(0) == len(chunk):
                dst.seek(len(chunk), 1)
            else:
                dst.write(chunk)
        dst.truncate(image.stat().st_size)
    if digest(disk) != identity["image_sha256"]:
        raise ValueError("frozen image changed while copying")
    spec = {"mode": "experiment", "disk": str(disk.resolve()), "seed": str((work / "seed.iso").resolve()),
            "nvram": str((work / "guest.nvram").resolve()), **selected_resources, "cpus": 2,
            "lifetimeSeconds": 180}
    write_record(spec, work / "spec.json")
    receipt = {"schema": 1, "session": session, "case": case, "frozen_image": identity,
               "resources": selected_resources, "serial_transport": "hvc0-diagnostics_hvc1-protocol",
               "spec_sha256": digest(work / "spec.json"), "seed_sha256": digest(work / "seed.iso"),
               "disk_sha256": digest(disk), "policy": policy(), "source_mapping": mapping,
               "guest_sources": {name: digest(seed / name) for name in SOURCE_FILES},
               "assets": manifest, "guest_isolation_qualified": False}
    write_record(receipt, work / "bundle.json")
    return receipt
