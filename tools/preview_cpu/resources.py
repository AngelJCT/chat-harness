"""Recorded T59a candidates; defaults and admission thresholds are unchanged."""

DISK_CACHING = ("runtime-default", "uncached-full")


def resources(memory_mib=2048, disk_cache="runtime-default"):
    if type(memory_mib) is not int or not 512 <= memory_mib <= 2048:
        raise ValueError("guest memory must be an integer from 512 through 2048 MiB")
    if not isinstance(disk_cache, str) or disk_cache not in DISK_CACHING:
        raise ValueError("unknown disk caching candidate")
    return {"memoryMiB": memory_mib, "diskCaching": disk_cache}


def validate_resources(value):
    if not isinstance(value, dict) or set(value) != {"memoryMiB", "diskCaching"}:
        raise ValueError("missing or invalid recorded resources")
    return resources(value["memoryMiB"], value["diskCaching"])


def arguments(parser):
    parser.add_argument("--memory-mib", type=int, default=2048)
    parser.add_argument("--disk-cache", choices=DISK_CACHING, default="runtime-default")
