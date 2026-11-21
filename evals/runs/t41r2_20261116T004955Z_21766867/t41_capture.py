"""Read-only pytest observer for this authorized T41 run; no request changes."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when != "call":
        return
    model = item.funcargs.get("model")
    record = {
        "test": item.nodeid,
        "outcome": report.outcome,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "duration_s": report.duration,
        "store_dir": str(item.funcargs.get("tmp_path", "")),
        "model_http_requests": [] if model is None else model[1].requests,
        "generation_requests": [] if model is None else model[1].bodies,
    }
    # Only paths/methods and synthetic generation bodies; no auth headers.
    with Path(os.environ["T41_CAPTURE_PATH"]).open("a", encoding="utf-8") as out:
        out.write(json.dumps(record, ensure_ascii=False) + "\n")

