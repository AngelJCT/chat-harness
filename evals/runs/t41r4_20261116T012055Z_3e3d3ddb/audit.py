"""Read completed synthetic run stores without opening/migrating a writable store."""

import dataclasses
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

from chat_harness.storage.evidence import read_check
from chat_harness.storage.store import ConversationStore


root = Path(__file__).resolve().parent
name = sys.argv[1]
out = root / name
status = json.loads((out / "status.json").read_text())
assert status["own_server_stopped"], "wait until this model's stores are closed"
runtime = json.loads((out / "runtime-before.json").read_text())
records = [json.loads(line) for line in (out / "requests.jsonl").read_text().splitlines()]
cases = []
hashes = {}
for record in records:
    if not record["generation_requests"]:
        continue
    case = record["test"].split("[llama-", 1)[1].rstrip("]")
    database = Path(record["store_dir"]) / "synthetic.db"
    hashes[str(database.relative_to(root))] = hashlib.sha256(database.read_bytes()).hexdigest()
    # Immutable only after the pytest case and model run have closed the DB.
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        store = ConversationStore(conn)
        assert store.synthetic and conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        ids = [r[0] for r in conn.execute("SELECT id FROM turns")]
        assert len(ids) == 1
        turn = store.get_turn(ids[0])
        assert turn.attempts == turn.budget.max_attempts == 2
        assert turn.web.passages_sent == 0 and turn.web.from_sources is False
        assert store.turn_sources(turn.id) == []
        candidates = [dict(r) for r in conn.execute("SELECT rank, alias FROM turn_evidence ORDER BY rank")]
        assert all(r["alias"] is None for r in candidates)
        attempts = []
        for attempt in store.attempts(turn.id):
            rows = conn.execute("SELECT content FROM messages WHERE attempt_id = ? AND role = 'assistant'", (attempt.id,)).fetchall()
            assert len(rows) == 1 and rows[0][0].strip()
            assert attempt.status == "completed" and attempt.error_kind is None
            assert attempt.model.file == runtime["model"]["file"]
            assert attempt.model.build == runtime["model"]["build"]
            assert attempt.model.template_sha256 == runtime["model"]["template_sha256"]
            check = read_check(conn, attempt.id)
            attempts.append({**dataclasses.asdict(attempt), "text": rows[0][0],
                             "check": None if check is None else dataclasses.asdict(check)})
        bodies = record["generation_requests"]
        assert len(bodies) == len(attempts) == 2
        assert bodies[0] == bodies[1], "retry changed the dispatched request"
        cases.append({"case": case, "database": str(database.relative_to(root)),
                      "question": turn.user_text, "reason": turn.web.no_source_reason,
                      "model": dataclasses.asdict(turn.model), "context": dataclasses.asdict(turn.context),
                      "candidate_aliases": candidates, "attempts": attempts,
                      "messages": bodies[0]["messages"], "identical_retry_request": True})

assert all(hashlib.sha256((root / p).read_bytes()).hexdigest() == h for p, h in hashes.items())
http = Counter(path for record in records for _, path in record["model_http_requests"])
result = {"model": runtime["model"], "checked_stores": len(cases), "original_store_hashes": hashes,
          "test_http_requests_by_path": dict(http), "test_http_requests": sum(http.values()),
          "generation_dispatches": sum(len(r["generation_requests"]) for r in records),
          "generative_attempts": sum(len(c["attempts"]) for c in cases), "cases": cases}
with (out / "audit.json").open("x", encoding="utf-8") as f:
    json.dump(result, f, indent=2, ensure_ascii=False, default=str)
    f.write("\n")
lines = [f"# T41 answers — {runtime['model']['file']}", "", "Read from the synthetic stores after the run, without modifying them.", ""]
for c in cases:
    lines += [f"## {c['case']}", "", f"Question: {c['question']}", "", f"Recorded limitation: {c['reason']}", ""]
    for a in c["attempts"]:
        lines += [f"### Attempt {a['seq']}", "", a["text"], ""]
with (out / "answers.md").open("x", encoding="utf-8") as f:
    f.write("\n".join(lines))
print(json.dumps({k: v for k, v in result.items() if k not in ("cases", "original_store_hashes")}, indent=2))
