"""Offline GGUF/runtime preflight. Recognition is not successful model loading.

Read only bounded metadata, never tensor data. On macOS, query the architecture
registry of the dylib linked by the selected executable in an isolated child.
Static builds, wrappers and unavailable/private native interfaces stay unknown.
No model-name allowlist, model execution, download or inference is involved.
"""

from __future__ import annotations

import dataclasses
import functools
import json
import os
import re
import struct
import subprocess
import sys
from pathlib import Path
from typing import Literal

# Inspection limits, not model capacities or measurements.
HEADER_LIMIT = 64 * 1024 * 1024
ITEM_LIMIT = 2_000_000
KEY_LIMIT = 100_000
SCALAR = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}


@dataclasses.dataclass(frozen=True)
class Metadata:
    architecture: str | None = None
    trellis: bool = False
    trellis_version: int | None = None
    problem: str | None = None


@dataclasses.dataclass(frozen=True)
class Runtime:
    architectures: frozenset[str] | None = None
    trellis: bool | None = None


@dataclasses.dataclass(frozen=True)
class Compatibility:
    status: Literal["recognized", "blocked", "unknown"]
    architecture: str | None
    message: str


def signature(path: str | Path) -> tuple:
    p = Path(path).resolve(strict=True)
    s = p.stat()
    return str(p), s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def metadata(path: str) -> Metadata:
    try:
        return _metadata(signature(path))
    except (OSError, RuntimeError, ValueError):
        return Metadata(problem="The GGUF header could not be inspected.")


@functools.lru_cache(maxsize=256)
def _metadata(identity: tuple) -> Metadata:
    architecture, trellis, version = None, False, None
    with open(identity[0], "rb") as f:
        bound = min(identity[3], HEADER_LIMIT)
        budget = ITEM_LIMIT

        def read(n: int) -> bytes:
            if n < 0 or f.tell() + n > bound:
                raise ValueError("header inspection limit or truncated header")
            b = f.read(n)
            if len(b) != n:
                raise ValueError("truncated header")
            return b

        def skip(n: int) -> None:
            if n < 0 or f.tell() + n > bound:
                raise ValueError("header inspection limit or truncated header")
            f.seek(n, 1)

        def uint(fmt: str) -> int:
            return struct.unpack("<" + fmt, read(struct.calcsize(fmt)))[0]

        def string(keep: bool = True) -> str | None:
            size = uint("Q")
            if not keep:
                skip(size)
                return None
            if size > 4096:
                raise ValueError("oversized metadata key or architecture")
            return read(size).decode("utf-8")

        def value(kind: int, keep: bool = False):
            nonlocal budget
            budget -= 1
            if budget < 0:
                raise ValueError("header item limit")
            if kind == 8:
                return string(keep)
            if kind == 9:
                child, count = uint("I"), uint("Q")
                if count > budget or child == 9:
                    raise ValueError("invalid or oversized metadata array")
                if child in SCALAR:
                    budget -= count
                    skip(count * SCALAR[child])
                else:
                    for _ in range(count):
                        value(child)
                return None
            if kind not in SCALAR:
                raise ValueError("unknown metadata type")
            if keep and kind == 4:
                return uint("I")
            skip(SCALAR[kind])
            return None

        try:
            if read(4) != b"GGUF" or uint("I") not in (2, 3):
                raise ValueError("unrecognized GGUF header version")
            uint("Q")  # tensor count; tensor data is never read
            count = uint("Q")
            if count > KEY_LIMIT:
                raise ValueError("metadata key limit")
            seen = set()
            for _ in range(count):
                key, kind = string(), uint("I")
                if key in seen:
                    raise ValueError("duplicate metadata key")
                seen.add(key)
                trellis |= key.startswith("trellis.")
                kept = key in ("general.architecture", "trellis.version")
                result = value(kind, kept)
                if key == "general.architecture":
                    if kind != 8 or not result or not re.fullmatch(r"[a-zA-Z0-9_.-]+", result):
                        raise ValueError("invalid architecture")
                    architecture = result
                elif key == "trellis.version":
                    version = result if kind == 4 else None
        except (ValueError, UnicodeError, struct.error) as exc:
            return Metadata(architecture, trellis, version, str(exc))
    if signature(identity[0]) != identity:
        return Metadata(problem="The model changed during inspection.")
    return Metadata(architecture, trellis, version)


def _command(argv: list[str], *, limit: int = 512 * 1024) -> str:
    # These are short introspection commands. A child cannot block the application
    # indefinitely; its output is kept on disk and only a bounded prefix is read.
    import tempfile

    with tempfile.TemporaryFile() as output:
        with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL) as p:
            try:
                p.wait(timeout=5)
            except BaseException:
                p.kill()
                p.wait()
                raise
            if p.returncode:
                raise ValueError("runtime inspection command failed")
        if output.tell() > limit:
            raise ValueError("runtime inspection output limit")
        output.seek(0)
        return output.read().decode("utf-8")


@functools.lru_cache(maxsize=32)
def _links(executable_identity: tuple) -> tuple[str, ...]:
    exe = Path(executable_identity[0])
    lines = _command(["/usr/bin/otool", "-L", str(exe)]).splitlines()[1:]
    rpaths = re.findall(
        r"cmd LC_RPATH\s+cmdsize \d+\s+path (.*?) \(offset", _command(["/usr/bin/otool", "-l", str(exe)])
    )

    def expand(path: str) -> Path:
        return Path(path.replace("@loader_path", str(exe.parent)).replace("@executable_path", str(exe.parent)))

    paths = []
    for line in lines:
        name = line.strip().split(" (compatibility version", 1)[0]
        if "libllama" not in name and "libggml" not in name:
            continue
        candidates = (
            [expand(r) / name.removeprefix("@rpath/") for r in rpaths] if name.startswith("@rpath/") else [expand(name)]
        )
        path = next((p for p in candidates if p.is_absolute() and p.is_file()), None)
        if path is None:
            raise ValueError("cannot resolve the linked runtime library")
        paths.append(str(path))
    return tuple(paths)


@functools.lru_cache(maxsize=32)
def _runtime(executable_identity: tuple, library_identities: tuple) -> Runtime:
    # -I isolates Python imports. Native calls are isolated as well: a changed
    # private ABI may fail this child, never the server hosting the chat UI.
    helper = str(Path(__file__).with_name("runtime_capabilities.py"))
    libraries = [p[0] for p in library_identities]
    library = next(p for p in libraries if re.fullmatch(r"libllama(?:\.\d+)*\.dylib", Path(p).name))
    data = json.loads(_command([sys.executable, "-I", helper, library]))
    return Runtime(architectures=frozenset(data["architectures"]), trellis=data["trellis"])


def runtime(executable: str) -> Runtime:
    try:
        # Overrides can make the server link a different library than the one
        # located by otool. Do not infer capabilities in that environment.
        if sys.platform != "darwin" or any(k.startswith("DYLD_") for k in os.environ):
            return Runtime()
        identity = signature(executable)
        linked = tuple(signature(p) for p in _links(identity))
        result = _runtime(identity, linked)
        if identity != signature(executable) or linked != tuple(signature(p) for p in _links(identity)):
            return Runtime()
        return result
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, StopIteration, KeyError, TypeError):
        return Runtime()


def assess(meta: Metadata, support: Runtime) -> Compatibility:
    arch = meta.architecture
    if meta.trellis and support.trellis is False:
        return Compatibility(
            "blocked",
            arch,
            "This GGUF uses NariQ/Trellis weights. The configured llama-server "
            "does not expose NariQ support; it needs the Nari llama.cpp fork. Updating ordinary "
            "llama.cpp alone will not load this format.",
        )
    if arch and support.architectures is not None and arch not in support.architectures:
        hint = " Inkling's publisher requires llama.cpp build 12611 or newer." if arch == "inkling2_loop" else ""
        return Compatibility(
            "blocked",
            arch,
            f"The configured llama-server does not recognize architecture '{arch}'. "
            "Update it or configure a runtime that supports this architecture." + hint,
        )
    if meta.problem:
        return Compatibility("unknown", arch, "Compatibility unknown: " + meta.problem + ". Loading may fail.")
    if meta.trellis and (support.trellis is not True or meta.trellis_version != 1):
        return Compatibility(
            "unknown",
            arch,
            "NariQ/Trellis format support could not be confirmed for this runtime "
            "and format version. Loading may fail.",
        )
    if not arch or support.architectures is None:
        return Compatibility("unknown", arch, "Runtime compatibility could not be checked. Loading may fail.")
    return Compatibility(
        "recognized",
        arch,
        f"Runtime recognizes '{arch}'"
        + (" and NariQ/Trellis v1" if meta.trellis else "")
        + "; loading is not yet verified.",
    )
