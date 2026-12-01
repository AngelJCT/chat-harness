"""Prepare only the approved trusted Debian builder disk and cloud-init seed.

Downloads must already be in --work. No fixture or browser execution is involved.
The base archive is checked against the official HTTPS checksum file before any
bytes are extracted. Only its single regular disk.raw entry is accepted.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import subprocess
import tarfile
from pathlib import Path
from resources import resources, arguments

HERE = Path(__file__).resolve().parent


def make_iso(source: Path, destination: Path, label: str) -> None:
    if destination.exists():
        raise FileExistsError(destination)
    subprocess.run(["/usr/bin/hdiutil", "makehybrid", "-iso", "-joliet",
                    "-default-volume-name", label, "-o", str(destination), str(source)],
                   check=True, timeout=60, capture_output=True)


def provisioning_config(*, lean=False) -> dict:
    if type(lean) is not bool:
        raise ValueError("lean provisioning must be explicitly boolean")
    # UNVERIFIED: full provisioning and experiment service startup have not run.
    return {
        "hostname": "t59-builder", "manage_etc_hosts": True,
        "write_files": [{"path": "/root/t59-provision.sh", "permissions": "0700",
                         "content": guest_script("provision.sh", "PROVISION")},
                        {"path": "/opt/t59/boot.sh", "permissions": "0700",
                         "content": guest_script("boot.sh", "BOOT")},
                        {"path": "/opt/t59/setup_stage.py", "permissions": "0700",
                         "content": (HERE / "setup_stage.py").read_text()},
                        {"path": "/etc/systemd/system/t59-experiment.service", "permissions": "0644",
                         "content": "[Unit]\nDescription=T59 synthetic CPU experiment\nAfter=local-fs.target\n"
                                    "[Service]\nType=oneshot\nExecStart=/opt/t59/boot.sh\n"
                                    "StandardInput=null\nStandardOutput=journal+console\n"
                                    "StandardError=journal+console\n[Install]\nWantedBy=multi-user.target\n"}],
        "runcmd": [["/bin/sh", "/root/t59-provision.sh", "lean" if lean else "standard"]],
    }


def guest_script(name, kind):
    # Install the trap before any fallible command, including helper-file access.
    return "#!/bin/sh\nT59_KIND=" + kind + "\n" + (HERE / "lifecycle.sh").read_text() + "\n" + (HERE / name).read_text()


def prepare(work: Path, *, memory_mib=2048, disk_cache="runtime-default", lean=False) -> dict:
    selected = resources(memory_mib, disk_cache)
    config = provisioning_config(lean=lean)
    archive_path = work / "image.tar.xz"
    sums = (work / "SHA512SUMS").read_text().splitlines()
    expected = [line.split()[0] for line in sums if line.endswith("  debian-13-generic-arm64.tar.xz")]
    if len(expected) != 1:
        raise ValueError("expected one official archive digest")
    with archive_path.open("rb") as source:
        actual = hashlib.file_digest(source, "sha512").hexdigest()
    if actual != expected[0]:
        raise ValueError("image archive checksum mismatch")
    disk = work / "builder.raw"
    with disk.open("xb") as output, tarfile.open(archive_path, "r:xz") as archive:
        seen = False
        for member in archive:
            if seen or member.name != "disk.raw" or not member.isfile() or member.size > 4 * 1024**3:
                raise ValueError("unexpected archive entry")
            seen = True
            with archive.extractfile(member) as source:
                remaining = member.size
                while remaining:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ValueError("truncated raw disk")
                    # Keep the private disk sparse. Never extract archive paths/links.
                    if chunk.count(0) == len(chunk):
                        output.seek(len(chunk), 1)
                    else:
                        output.write(chunk)
                    remaining -= len(chunk)
        if not seen:
            raise ValueError("archive has no disk.raw")
        output.truncate(8 * 1024**3)  # Chosen disposable disk capacity, not observed use.
    seed = work / "provision-seed"
    seed.mkdir()
    (seed / "user-data").write_text("#cloud-config\n" + json.dumps(config))
    (seed / "meta-data").write_text("instance-id: t59-approved-builder-20261128\nlocal-hostname: t59-builder\n")
    (seed / "network-config").write_text(json.dumps({
        "version": 2, "ethernets": {"t59net": {
            "match": {"macaddress": "02:59:00:00:00:01"}, "set-name": "eth0", "dhcp4": True}}}))
    make_iso(seed, work / "provision.iso", "cidata")
    spec = {"mode": "provision", "disk": str(disk), "seed": str(work / "provision.iso"),
            "nvram": str(work / "provision.nvram"), **selected, "cpus": 2,
            "lifetimeSeconds": 1200}
    (work / "provision-spec.json").write_text(json.dumps(spec, indent=2) + "\n")
    receipt = {"archive_url": "https://cloud.debian.org/images/cloud/trixie/latest/debian-13-generic-arm64.tar.xz",
               "archive_bytes": archive_path.stat().st_size, "archive_sha512": actual,
               "checksum_source": "official HTTPS SHA512SUMS; not independently signature-verified",
               "provision_script_sha256": hashlib.sha256((HERE / "provision.sh").read_bytes()).hexdigest(),
               "resources": selected, "lean_provisioning": lean,
               "seed_sha256": hashlib.sha256((work / "provision.iso").read_bytes()).hexdigest(),
               "spec_sha256": hashlib.sha256((work / "provision-spec.json").read_bytes()).hexdigest(),
               "setup_sources": {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest()
                                 for name in ("provision.sh", "boot.sh", "lifecycle.sh", "setup_stage.py")},
               "guest_disk_capacity_bytes": disk.stat().st_size, "specification": spec}
    with (work / "preparation.json").open("x") as output:
        json.dump(receipt, output, indent=2)
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    arguments(parser)
    parser.add_argument("--lean-provisioning", action="store_true")
    args = parser.parse_args()
    print(json.dumps(prepare(args.work.resolve(), memory_mib=args.memory_mib,
                             disk_cache=args.disk_cache, lean=args.lean_provisioning), indent=2))
