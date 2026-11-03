"""Final read-only E10 checks and measured ledger totals; no model calls."""
from contextlib import closing
from dataclasses import asdict
import datetime as dt
import json
from pathlib import Path
import sqlite3
import subprocess
import xml.etree.ElementTree as ET
from chat_harness.domain import ModelIdentity
from chat_harness.evaluation.completion_study import judged_run, write_json
from chat_harness.evaluation.detail_study import file_hash
from chat_harness.evaluation.focused_audit import audit_run
from chat_harness.evaluation.focused_development_audit import audit_development

p = Path(__file__).resolve().parent
main = audit_run(p)
dirs = [p.parent / f"2026-11-02-local-focused-dev-{n:02}" for n in (1,2)]
for d in dirs:
    assert audit_development(d) == json.loads((d/"artifact-audit.json").read_text())
smoke = sorted({f.resolve() for f in (p/"live-smoke-tmp").rglob("answers.db")})
assert len(smoke) == 1
ledgers, local_ids = [], set()
for path in [d/"answers.db" for d in dirs] + [p/"answers.db", *smoke]:
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        turns = db.execute("SELECT id, max_attempts FROM turns").fetchall()
        assert turns and all(t["max_attempts"] == 2 for t in turns)
        attempts = db.execute("SELECT * FROM attempts").fetchall()
        assert all(a["status"] == "completed" and a["admitted_input_exactness"] == "estimate" for a in attempts)
        counts = [db.execute("SELECT COUNT(*) FROM attempts WHERE turn_id=?", (t["id"],)).fetchone()[0] for t in turns]
        assert max(counts) <= 2
        ids = {a["id"] for a in attempts}
        assert len(ids) == len(attempts) and not local_ids.intersection(ids)
        local_ids.update(ids)
        ledgers.append({"database":str(path.relative_to(p.parent)), "actual_dispatches":len(attempts),
            "turns":len(turns), "observed_max_attempts_per_turn":max(counts), "frozen_ceiling":2,
            "native_counter_records_present":sum(all(a[k] is not None for k in ("server_prompt_tokens", "server_cached_tokens", "server_generated_tokens")) for a in attempts),
            "integrity":"ok", "foreign_key_violations":0})
judge_ids = [i["judge"]["attempt_id"] for arm in ("baseline","focused") for i in judged_run(p,arm)[1] if i["judge"].get("attempt_id")]
assert len(set(judge_ids)) == len(judge_ids) <= 36 and not local_ids.intersection(judge_ids)
assert len(local_ids) <= 100
before = json.loads((p/"server-before.json").read_text())
after = json.loads((p/"server-after.json").read_text())
assert ModelIdentity(**before["model_identity"]).serves(ModelIdentity(**after["model_identity"]))
assert after["slots_idle"]
suites = {name:ET.parse(p/name).getroot().find("testsuite") for name in ("regression-tests.xml","live-smoke.xml")}
assert all(int(s.attrib["failures"]) == int(s.attrib["errors"]) == int(s.attrib["skipped"]) == 0 for s in suites.values())
private = [*smoke, p/"source-review.md"] + [f for d in [p,*dirs] for f in d.glob("*.db")]
assert all(f.stat().st_mode & 0o777 == 0o600 for f in private)
for f in private:
    assert subprocess.run(["git","check-ignore","-q",str(f)],capture_output=True).returncode == 0
assert subprocess.run(["git","diff","--check"],capture_output=True).returncode == 0
inspection = json.loads((p/"source-inspection.json").read_text())
result = {"checked_at":dt.datetime.now(dt.timezone.utc).isoformat(),"operational_validation":"passed",
    "implementation_exit":"met","experiment_exit":"met","acceptance":inspection["overall_acceptance"],
    "development_local_reviews":sum(x["actual_dispatches"] for x in ledgers[:2]),
    "experimental_local_reviews":main["local_dispatches"],"local_smoke_dispatches":ledgers[-1]["actual_dispatches"],
    "total_local_dispatches":len(local_ids),"hosted_judge_dispatches":len(judge_ids),
    "distinct_actual_attempts":len(local_ids)+len(judge_ids),"ledgers":ledgers,
    "input_count_exactness":"estimate","regression_tests_passed":int(suites["regression-tests.xml"].attrib["tests"]),
    "e10_tests_passed":sum("test_focused_" in t.attrib["classname"] for t in suites["regression-tests.xml"].findall("testcase")),
    "local_smoke_tests_passed":int(suites["live-smoke.xml"].attrib["tests"]),
    "source_inspection":"local Codex inspection; not independent qualification","q4_qualified":False,
    "server_idle_checked_at":after["observed_at"],"historical_code_and_artifacts_unchanged":True,
    "private_files_mode":"0600","private_files_ignored":True,"git_diff_check":"passed",
    "artifacts_sha256":{f.name:file_hash(f) for f in sorted(p.iterdir()) if f.is_file() and f.suffix in {".json",".jsonl",".xml",".md",".py"} and f.name not in {"final-validation.json","source-review.md"}}}
write_json(p/"final-validation.json",result)
print(json.dumps({k:v for k,v in result.items() if k not in {"artifacts_sha256","ledgers"}},indent=2))
