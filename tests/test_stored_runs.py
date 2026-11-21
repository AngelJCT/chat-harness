"""A stored run is a record: the commands that report on it read its database and change nothing beside it.

`coverage-report`, `flags`, `recheck`, and the coverage step of `row` read a finished run's database. Each
case snapshots the run's folder (names, bytes, permissions, modification times) and checks that after the
command the only new files are the command's own reports. Fixture runs under `tmp_path` only; no model is
measured and nothing under evals/ is read or written.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

import pytest

from chat_harness.evaluation.__main__ import main
from chat_harness.evaluation.flags import LABELS_SUFFIX, REVIEW_SUFFIX
from chat_harness.evaluation.row import find_model, run_row
from chat_harness.evaluation.run import ARM_WEB_ON
from chat_harness.evaluation.stored import read_copy
from chat_harness.grounding import RULES
from chat_harness.storage import migrations
from chat_harness.storage.store import ConversationStore
from support import finished_pid
from test_conversation_delete import at_version
from test_coverage_report import without_coverage
from test_eval_harness import harness, run, write_run
from test_row import QUESTIONS, InProcess, config_for, deps, options, read

pytestmark = pytest.mark.anyio

OLDER = 18  # a schema the current code upgrades, with table rebuilds on the way


def snapshot(folder: Path) -> dict[str, tuple[str, int, int]]:
    out = {}
    for path in folder.iterdir():
        if path.is_file():
            st = path.stat()
            out[path.name] = (hashlib.sha256(path.read_bytes()).hexdigest(), stat.S_IMODE(st.st_mode), st.st_mtime_ns)
    return out


def unchanged_but_for(folder: Path, before: dict, after: dict) -> set[str]:
    """The names of the new files, after checking every file that was there is exactly as it was."""
    assert set(before) <= set(after), f"files went away: {sorted(set(before) - set(after))}"
    for name, (digest, mode, mtime) in before.items():
        now = after[name]
        assert now[0] == digest, f"{name} changed bytes"
        assert now[1] == mode, f"{name} changed mode {oct(mode)} -> {oct(now[1])}"
        assert now[2] == mtime, f"{name} changed modification time"
    return set(after) - set(before)


def schema(path: Path) -> int:
    with closing(sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)) as db:
        return db.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]


async def live_run(tmp_path) -> tuple[list[dict], Path]:
    """A harness run's records, without recorded coverage (so the coverage report reads the database), and
    the database the run wrote, in a folder of its own."""
    async with harness(tmp_path / "live") as (controller, _, _):
        records = await run(controller, "hosted", ARM_WEB_ON)
    return without_coverage(records), tmp_path / "live" / "run.db"


def stored_older(tmp_path, records: list[dict], live_db: Path) -> Path:
    """The run stored in its own folder with its database at an older schema. Returns the run file."""
    folder = tmp_path / "stored"
    folder.mkdir()
    at_version(live_db, folder / "run.db", OLDER)
    return write_run(folder, records)


def stored_latest_with_an_orphan(tmp_path, records: list[dict], live_db: Path) -> Path:
    """The run stored at the latest schema, in rollback-journal mode, readable by the group, and holding an
    attempt left dispatched by a process that has ended: opening it read-write would change all three."""
    folder = tmp_path / "stored"
    folder.mkdir()
    db = folder / "run.db"
    with closing(sqlite3.connect(live_db)) as source, closing(sqlite3.connect(db)) as target:
        source.backup(target)
    with closing(sqlite3.connect(db, isolation_level=None)) as conn:
        turn = conn.execute("SELECT id FROM turns ORDER BY seq LIMIT 1").fetchone()[0]
        conn.execute("INSERT INTO attempts (id, turn_id, seq, status, started_at, owner_host, owner_pid) "
                     "VALUES ('att_orphan', ?, 99, 'dispatched', 'then', ?, ?)",
                     (turn, socket.gethostname(), finished_pid()))
        conn.execute("PRAGMA journal_mode = DELETE")
    os.chmod(db, 0o644)
    assert schema(db) == migrations.LATEST
    return write_run(folder, records)


def reports(command: str, run_file: Path) -> set[str]:
    stem = run_file.name.removesuffix(".jsonl")
    return {"coverage-report": {stem + ".coverage.md"},
            "flags": {stem + LABELS_SUFFIX, stem + REVIEW_SUFFIX},
            "recheck": {f"{stem}.d8r{RULES}.jsonl"}}[command]


COMMANDS = ["coverage-report", "flags", "recheck"]


@pytest.mark.parametrize("command", COMMANDS)
async def test_a_command_leaves_a_run_at_an_older_schema_as_it_was(tmp_path, capsys, command):
    records, live_db = await live_run(tmp_path)
    run_file = stored_older(tmp_path, records, live_db)
    folder = run_file.parent
    assert schema(folder / "run.db") == OLDER
    before = snapshot(folder)
    assert main([command, str(run_file)]) == 0
    assert unchanged_but_for(folder, before, snapshot(folder)) == reports(command, run_file)
    assert "store upgraded" not in capsys.readouterr().err  # no notice for a copy that is gone


@pytest.mark.parametrize("command", COMMANDS)
async def test_a_command_neither_marks_nor_reconfigures_a_run_at_the_latest_schema(tmp_path, command):
    records, live_db = await live_run(tmp_path)
    run_file = stored_latest_with_an_orphan(tmp_path, records, live_db)
    folder = run_file.parent
    before = snapshot(folder)
    assert main([command, str(run_file)]) == 0
    assert unchanged_but_for(folder, before, snapshot(folder)) == reports(command, run_file)
    with closing(sqlite3.connect(f"file:{folder / 'run.db'}?mode=ro&immutable=1", uri=True)) as db:
        assert db.execute("SELECT status FROM attempts WHERE id = 'att_orphan'").fetchone() == ("dispatched",)


def needs_database(item: dict) -> bool:
    web = (item.get("harness") or {}).get("web")
    return web is not None and web.get("from_sources") is not None and web.get("coverage") is None


async def a_row(tmp_path) -> tuple[InProcess, Path]:
    """A complete fixture row. Returns the fixture and the baseline's run file."""
    s = InProcess(tmp_path)
    await run_row(config_for(s.binding, s.settings), s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"),
                  QUESTIONS, options(tmp_path), deps(s.make))
    baseline = next(p for p in sorted((tmp_path / "runs").glob("*-web_auto-*.jsonl"))
                    if not p.name.endswith(".judged.jsonl") and read(p)[0]["web"]["coverage_trigger"] == "off")
    return s, baseline


async def again(s: InProcess, tmp_path) -> None:
    await run_row(config_for(s.binding, s.settings), s.binding, s.models, find_model(s.models, "Garden-7B-Q4_K_M"),
                  QUESTIONS, options(tmp_path), deps(s.make))


async def test_the_rows_coverage_step_leaves_a_run_at_an_older_schema_as_it_was(tmp_path):
    s, baseline = await a_row(tmp_path)
    folder, stem = baseline.parent, baseline.name.removesuffix(".jsonl")
    # The baseline as a run stored before coverage was recorded, at an older schema: the step must read it.
    judged = baseline.with_name(stem + ".judged.jsonl")
    lines = [json.loads(line) for line in judged.read_text().splitlines()]
    items = without_coverage([r for r in lines if r.get("record") == "item"])
    assert any(needs_database(i) for i in items)
    judged.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [*lines[:2], *items]) + "\n")
    db = baseline.with_suffix(".db")
    live = tmp_path / "live.db"
    db.rename(live)
    at_version(live, db, OLDER)
    baseline.with_name(stem + ".coverage.md").unlink()
    before = snapshot(folder)
    await again(s, tmp_path)
    assert unchanged_but_for(folder, before, snapshot(folder)) == {stem + ".coverage.md"}
    assert schema(db) == OLDER


async def test_the_rows_coverage_step_does_not_open_a_database_no_item_needs(tmp_path):
    s, baseline = await a_row(tmp_path)
    folder, stem = baseline.parent, baseline.name.removesuffix(".jsonl")
    items = [r for r in read(baseline.with_name(stem + ".judged.jsonl")) if r.get("record") == "item"]
    assert not any(needs_database(i) for i in items)  # every item recorded its coverage, or had no web work
    coverage = baseline.with_name(stem + ".coverage.md")
    written = coverage.read_text()
    coverage.unlink()
    baseline.with_suffix(".db").rename(tmp_path / "away.db")  # an open would create it again; a copy would fail
    before = snapshot(folder)
    await again(s, tmp_path)
    assert unchanged_but_for(folder, before, snapshot(folder)) == {stem + ".coverage.md"}
    assert coverage.read_text() == written


def test_the_copy_is_owner_only_and_goes_when_the_read_ends_even_on_error(tmp_path):
    db = tmp_path / "run.db"
    ConversationStore.open(db).close()
    folders = []
    with pytest.raises(RuntimeError, match="fixture failure"):
        with read_copy(db) as store:
            copy = Path(store._conn.execute("PRAGMA database_list").fetchone()[2])
            folders.append(copy.parent)
            assert copy.parent != tmp_path and stat.S_IMODE(copy.parent.stat().st_mode) == 0o700
            raise RuntimeError("fixture failure")
    assert not folders[0].exists()
