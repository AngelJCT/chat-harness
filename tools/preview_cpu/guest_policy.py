"""One explicit, unqualified CPU candidate. Never silently fall back or add flags."""

# UNVERIFIED: this exact Debian/Chromium/ANGLE/llvmpipe combination has not booted.
# Missing renderer or sandbox evidence must refuse, not select an automatic fallback.
FLAGS = (
    "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
    "--disable-component-update", "--disable-sync", "--disable-extensions",
    "--remote-debugging-pipe", "--use-gl=angle", "--use-angle=gl",
    "--ignore-gpu-blocklist", "--disable-software-rasterizer",
    "--disable-features=Vulkan", "--window-size=640,480",
)
ENVIRONMENT = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "DISPLAY": ":99",
               "HOME": "/run/t59-profile", "LIBGL_ALWAYS_SOFTWARE": "1",
               "GALLIUM_DRIVER": "llvmpipe", "LP_NUM_THREADS": "2"}


def policy():
    return {"schema": 1, "backend": "mesa-llvmpipe", "chromium_flags": list(FLAGS),
            "environment": dict(ENVIRONMENT), "sandbox_required": True,
            "width": 640, "height": 480, "device_scale_factor": 1,
            "browser_call_timeout_seconds": 8, "guest_lifetime_seconds": 150,
            "maximum_frame_bytes": 512 * 1024, "qualified": False}


def verify_policy(value):
    if value != policy():
        raise ValueError("runtime policy changed; new explicit candidate required")
