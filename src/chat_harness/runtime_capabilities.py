"""Isolated, metadata-only native registry probe; invoked by gguf_compatibility.

llm_arch_name(int) returns "unknown" for absent enum values in llama.cpp's
llama-arch.cpp (verified b12774); the Itanium symbol is shared by AppleClang
and GCC. Missing/changed interfaces cause the parent to report unknown.
No backend is initialized and no model or tensor is loaded.
"""

import ctypes
import json
import sys


def main() -> None:
    lib = ctypes.CDLL(sys.argv[1])
    name = lib._Z13llm_arch_name8llm_arch
    name.argtypes = [ctypes.c_int]
    name.restype = ctypes.c_char_p
    names = [name(i).decode("ascii") for i in range(4096)]
    if names[-1] != "unknown" or "llama" not in names:
        raise ValueError("unrecognized architecture registry")
    # Nari's documented v1 loader uses this exported validator. Merely having
    # 'nari' in an executable name or version is not evidence of format support.
    trellis = hasattr(lib, "ggml_trellis_desc_supported") if hasattr(lib, "ggml_type_name") else None
    print(json.dumps({"architectures": sorted(set(names) - {"unknown", "(unknown)"}), "trellis": trellis}))


if __name__ == "__main__":
    main()
