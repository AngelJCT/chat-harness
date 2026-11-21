"""One-off, authorized T41 local validation using the existing launcher/tests."""

import asyncio
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from chat_harness.config import ContextSettings, load_config
from chat_harness.evaluation.diagnostics import validate_binding
from chat_harness.evaluation.records import harness_revision, identity_fields, launch_fields
from chat_harness.evaluation.row import ensure_loaded, find_model
from chat_harness.local_models import LocalModels
from chat_harness.providers import make_adapter


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[2]
CONFIG = REPO / "config.local.toml"
MODELS = [("twil", "TwIL-8B-Q8_0-verbose.gguf"), ("qwen", "Qwen3.8-27B-UD-IQ3_XXS.gguf")]


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    with path.open("x", encoding="utf-8") as out:
        json.dump(value, out, indent=2, ensure_ascii=False)
        out.write("\n")


async def snapshot(models, binding, model):
    answering, props = await models.probe()
    if not answering or props is None or props.get("model_path") != model.path:
        raise RuntimeError("the requested model is not the one reported by llama-server")
    adapter = make_adapter(binding)
    notes = await adapter.prepare()
    identity = identity_fields(adapter.identity)
    if identity["path"] != model.path:
        raise RuntimeError("adapter model identity differs from the requested model")
    return {"at": now(), "model": identity, "launch": launch_fields(props), "preparation_notes": notes,
            "command": None if models.started is None else models.started.argv}


async def main():
    config = load_config(CONFIG)
    binding = config.binding("local")
    validate_binding(binding)
    assert config.web.provider == "tavily" and config.web.fresh_pages == "cached"
    assert config.web.result_dates == "off" and (config.context or ContextSettings()).evidence_fit == "stop"
    before_hash = digest(CONFIG)
    sources = sorted([*REPO.glob("src/**/*.py"), *REPO.glob("tests/**/*.py"), REPO / "pyproject.toml", REPO / "uv.lock"])
    manifest = {str(p.relative_to(REPO)): digest(p) for p in sources if p.is_file()}
    write_json(ROOT / "run.json", {
        "started_at": now(), "authorization": "Angel: fix the remaining T41 wording issues, add synthetic regressions, and rerun both models; keep Tavily and both defaults unchanged",
        "purpose": "T41 final missing-term instruction: no relevance conclusions; focused synthetic coverage lifecycle and answer review; not Phase 0 or a D12 row",
        "harness": harness_revision(REPO), "source_hashes": manifest, "config_sha256": before_hash,
        "models": [name for _, name in MODELS], "binding": binding.name,
        "chat_url": binding.connection.base_url, "native_url": binding.llama_server.base_url,
        "configured_execution": binding.execution.model_dump(),
        "saved_settings": {"provider": "tavily", "fresh_pages": "cached", "evidence_fit": "stop", "result_dates": "off"},
        "scope": "Focused follow-up after the complete r4 run: two English coverage cases (model-name and numeric missing term), initial/reopened retry, plus count-only bound and pre-search refusal checks per model. Four live checks, four duplicate-adapter skips and ten deselected cases per model. Budget, empty, failed and no-match generations are not repeated on this final revision. No runtime tuning.",
        "metrics_scope": "Captured HTTP requests are test adapter calls only; launcher/identity probes are excluded. No counter-call total or speed comparison is inferred.",
    })
    results = []
    for key, name in MODELS:
        out = ROOT / key
        out.mkdir()
        launcher = LocalModels(config.local_models, binding, data_dir=out / "launcher")
        child = None
        status = {"model": name, "started_at": now(), "status": "starting"}
        try:
            model = find_model(launcher, name)
            print(f"Loading {name}", flush=True)
            owned = await ensure_loaded(launcher, model, replace=False, echo=lambda line: print(line, flush=True))
            status["started_own_server"] = owned
            first = await snapshot(launcher, binding, model)
            write_json(out / "runtime-before.json", first)
            command = [sys.executable, "-u", "-m", "pytest", "-q", "-s", "-p", "no:cacheprovider", "-p", "t41_capture",
                       "-W", "error", str(REPO / "tests/test_no_evidence.py"), "--binding=local",
                       "-k", "coverage or pre_search_bound or instruction_is_required",
                       f"--harness-config={CONFIG}", f"--basetemp={out / 'stores'}", f"--junitxml={out / 'results.xml'}"]
            write_json(out / "command.json", {"argv": command, "cwd": str(REPO)})
            env = dict(os.environ)
            env["T41_CAPTURE_PATH"] = str(out / "requests.jsonl")
            env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
            print(f"Running T41 on {name}; answers: {out / 'answers.log'}", flush=True)
            with (out / "answers.log").open("x", encoding="utf-8") as log:
                child = await asyncio.create_subprocess_exec(*command, cwd=REPO, env=env,
                                                             stdout=log, stderr=asyncio.subprocess.STDOUT)
                status["test_exit_code"] = await child.wait()
            last = await snapshot(launcher, binding, model)
            write_json(out / "runtime-after.json", last)
            stable_keys = ("path", "size_bytes", "modified", "build", "template_sha256", "capacity", "slots")
            status["identity_stable"] = all(first["model"][k] == last["model"][k] for k in stable_keys)
            status["launch_stable"] = first["launch"] == last["launch"]
            status["status"] = "passed" if status["test_exit_code"] == 0 and status["identity_stable"] and status["launch_stable"] else "failed"
            print(f"{name}: {status['status']} (pytest exit {status['test_exit_code']})", flush=True)
        except Exception as exc:
            status.update(status="error", error=f"{type(exc).__name__}: {exc}")
            print(status["error"], flush=True)
        finally:
            if child is not None and child.returncode is None:
                child.terminate()
                await child.wait()
            await launcher.shutdown()
            status["finished_at"] = now()
            status["own_server_stopped"] = not launcher.running()
            write_json(out / "status.json", status)
            results.append(status)
        if status["status"] == "error":
            break
    unchanged = digest(CONFIG) == before_hash and all(digest(REPO / p) == h for p, h in manifest.items())
    write_json(ROOT / "status.json", {"finished_at": now(), "results": results, "config_and_sources_unchanged": unchanged})
    assert unchanged, "configuration or tested code changed during evaluation"
    print(f"Artifacts: {ROOT}", flush=True)
    return 0 if len(results) == len(MODELS) and all(r["status"] == "passed" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
