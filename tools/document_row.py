"""T51c paired synthetic row on one measured D46 GGUF. Output directory must be new."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

import httpx

from chat_harness.api import create_app
from chat_harness.config import ContinueQualification, load_config
from chat_harness.continuation import digest
from chat_harness.controller import Controller
from chat_harness.evaluation.row import extra_launch_args
from chat_harness.local_models import LocalModels
from chat_harness.storage.store import ConversationStore, default_db_path

CASES = Path(__file__).resolve().parents[1] / "evals/documents/t51c.json"


async def pair(client, store, fixture, spec, binding, arm):
    async def call(method, url, **body):
        r = await client.request(method, url, json=body or None)
        r.raise_for_status()
        if r.headers["content-type"].startswith("text/event-stream"):
            return [
                json.loads(block.split("\ndata: ", 1)[1])
                for block in r.text.strip().split("\n\n")
                if block.startswith(("event: failed\n", "event: refused\n", "event: error\n"))
            ]
        return r.json()

    task = spec["task"]
    errors = []
    actions = []
    if arm == "job":
        doc = await call("POST", "/api/documents", binding=binding, task=task)
        cid = doc["id"]
        url = f"/api/documents/{cid}"

        async def step(action):
            actions.append(action)
            errors.extend(await call("POST", url + "/step", revision=doc["revision"], action=action))
            return await call("GET", url)

        doc = await step("resume")
        outline = doc["draft"]
        doc = await call("PUT", url + "/outline", revision=doc["revision"], draft=spec["outline"], approve=True)
        while doc["actions"]:
            action = next(a for a in ("resume", "continue", "retry") if a in doc["actions"])
            doc = await step(action)
        answer = doc["markdown"]
        complete = doc["state"] == "complete"
    else:
        cid = (await call("POST", "/api/conversations", web_mode="off", memory_enabled=False))["id"]
        errors.extend(await call("POST", f"/api/conversations/{cid}/messages", text=task, binding=binding))
        outline = None
    conv = await call("GET", f"/api/conversations/{cid}")
    if arm == "baseline":
        answer = conv["turns"][0]["answer_text"]
        complete = conv["turns"][0]["answer_finish_reason"] == "stop"
    turns = []
    for t in conv["turns"]:
        d = await call("GET", f"/api/turns/{t['id']}/diagnostics")
        messages = dict(
            store._conn.execute(
                "SELECT attempt_id,content FROM messages WHERE turn_id=? AND role='assistant'", (t["id"],)
            )
        )
        for attempt in d["attempts"]:
            attempt["saved_answer"] = messages.get(attempt["id"])
        turns.append({"id": t["id"], "kept": t["answer_text"], "attempts": d["attempts"]})
    used = sum(len(t["attempts"]) for t in turns)
    assert used <= (fixture["job_attempts"] if arm == "job" else 1)
    assert all(not t["memory_used"] and not t["sources"] for t in conv["turns"])
    if arm == "job":
        assert used == doc["used"] and (await call("GET", url))["markdown"] == answer
        if complete:
            exported = await client.get(url + f"/export/{doc['revision']}")
            assert exported.raise_for_status().text == answer
    return {
        "conversation": cid,
        "arm": arm,
        "outline": outline,
        "approved": spec["outline"] if arm == "job" else None,
        "answer": answer,
        "complete": complete,
        "actions": actions,
        "errors": errors,
        "turns": turns,
    }


async def run(args):
    cfg = load_config(args.config)
    fixture = json.loads(CASES.read_text())
    row = json.loads(args.qualification.read_text())
    if not row["form_a"] or not all(
        r["count_equals_server_total"] is True and r["join"]["join_clean"] is True for r in row["form_a"]
    ):
        raise ValueError("A passing Form A row-launch qualification is required.")
    ident = row["identity"]["model_identity"]
    q = ContinueQualification(
        form="A",
        adapter="llama-server",
        measurement=str(args.qualification),
        **{k: ident[k] for k in ("model_path", "file_size", "file_mtime", "build", "template_sha256")},
        launch_args_sha256=digest(row["launch"]["argv"][3:]),
    )
    _, settings = extra_launch_args(cfg.local_models, "--reasoning off")
    binding = cfg.binding(settings.binding)
    binding = binding.model_copy(
        update={
            "llama_server": binding.llama_server.model_copy(update={"continuations": (q,)}),
            "execution": binding.execution.model_copy(
                update={
                    "max_continuations_per_turn": 1,
                    "max_document_attempts_per_job": fixture["job_attempts"],
                    "max_output_tokens": fixture["cap"],
                }
            ),
        }
    )
    work = args.out
    work.mkdir(mode=0o700, parents=True, exist_ok=False)
    launcher = LocalModels(settings, binding, data_dir=work)
    peers = [LocalModels(s, cfg.binding(s.binding), data_dir=work) for s in (cfg.mlx_models, cfg.lamq_models) if s]
    shared = LocalModels(settings, binding, data_dir=default_db_path().parent)
    with shared.switch_lock(), ConversationStore.open(work / "chat.db", synthetic=True) as store:
        ctl = Controller(
            store,
            {binding.name: binding},
            default_binding=binding.name,
            local_models=launcher,
            mlx_models=next((p for p in peers if p.runtime == "mlx"), None),
            lamq_models=next((p for p in peers if p.runtime == "lamq"), None),
            source_guards=True,
        )
        app = create_app(ctl, port=18765)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:18765") as c,
        ):
            (await c.post("/api/local-models/load", json={"path": q.model_path})).raise_for_status()
            if not ctl.continuation_model(binding.name):
                raise ValueError("The loaded GGUF and launch do not match the supplied record.")
            for repeat in range(1, fixture["repetitions"] + 1):
                for language, spec in fixture["tasks"].items():
                    for arm in ("baseline", "job") if repeat == 1 else ("job", "baseline"):
                        record = await pair(c, store, fixture, spec, binding.name, arm)
                        record.update(
                            model=Path(q.model_path).name,
                            build=q.build,
                            qualification=str(args.qualification),
                            fixture_sha256=hashlib.sha256(CASES.read_bytes()).hexdigest(),
                            repeat=repeat,
                            language=language,
                        )
                        file = work / f"{language}-{repeat}-{arm}.json"
                        file.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
                        print(file.name, record["conversation"], record["complete"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("config.local.toml"))
    parser.add_argument("--qualification", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
