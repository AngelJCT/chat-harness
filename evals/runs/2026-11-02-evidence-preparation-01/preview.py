"""E12: offline selection previews, without searches, tokenizers or model calls.

Run from the repository root with --out pointing to a fresh artifact location.
The seven historical candidate lists must reconstruct exactly before writing.
This is an inspection script using the existing selector, not an eval runner.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import sqlite3
from dataclasses import asdict, replace
from pathlib import Path

from chat_harness.evaluation.evidence_study import load_study, replay_web
from chat_harness.search.passages import Passage, Source, select
from chat_harness.storage.evidence import content_hash

MANIFEST = Path("evals/factual/completion-pilot.toml")
IDS = ("en-stable-03", "en-stable-04", "en-unans-03", "es-stable-03",
       "es-stable-04", "en-stable-08", "es-stable-05")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_hashes(paths: list[Path]) -> dict[str, str]:
    return {str(p): digest(p.read_bytes()) for p in paths if p.is_file()}


def inspect(conn: sqlite3.Connection, case, limit: int) -> tuple[dict, dict, str]:
    refs = list(conn.execute(
        "SELECT t.*, p.evidence_id FROM turn_evidence t JOIN evidence_passages p ON p.id = t.passage_id "
        "WHERE t.turn_id = ? ORDER BY t.rank", (case.source_turn_id,)))
    by_snapshot = {}
    for ref in refs:
        by_snapshot.setdefault(ref["evidence_id"], ref)
    by_passage = {ref["passage_id"]: ref for ref in refs}
    sources, source_records, identities = [], [], {}
    for evidence_id, ref in by_snapshot.items():
        row = conn.execute("SELECT * FROM evidence WHERE id = ?", (evidence_id,)).fetchone()
        passages, records = [], []
        for stored in conn.execute("SELECT * FROM evidence_passages WHERE evidence_id = ? ORDER BY ordinal",
                                   (evidence_id,)):
            passage = Passage(row["url"], row["title"], stored["text"], row["kind"] == "snippet",
                              ref["fetched_at"], row["published"], row["modified"], bool(ref["stale"]),
                              bool(ref["supplied"]), bool(row["truncated"]))
            passages.append(passage)
            old = by_passage.get(stored["id"])
            identity = {"passage_id": stored["id"], "evidence_id": evidence_id, "ordinal": stored["ordinal"],
                        "sha256": digest(json.dumps(asdict(passage), ensure_ascii=False,
                                                    sort_keys=True).encode()),
                        "original_rank": old["rank"] if old else None,
                        "original_alias": old["alias"] if old else None}
            identities[id(passage)] = identity
            records.append({**identity, "passage": asdict(passage)})
        source = Source(row["url"], tuple(passages), bool(ref["supplied"]))
        if content_hash(source) != row["content_hash"]:
            raise ValueError(f"{case.question.id}: snapshot content hash mismatch: {evidence_id}")
        sources.append(source)
        source_records.append({"evidence_id": evidence_id, "url": row["url"],
                               "content_hash": row["content_hash"], "passages": records})

    query = conn.execute("SELECT query FROM turn_web WHERE turn_id = ?", (case.source_turn_id,)).fetchone()[0]
    before = select(query, sources, limit)
    if [identities[id(p)]["passage_id"] for p in before] != [r["passage_id"] for r in refs]:
        raise ValueError(f"{case.question.id}: cannot reproduce original candidate order; stop")
    count = len(case.passages)
    if tuple(before[:count]) != case.passages:
        raise ValueError(f"{case.question.id}: original sent pack is not the candidate prefix; stop")
    after = select(query, sources, limit, context_fields=True)
    before_preview, after_preview = before[:count], after[:count]
    web = replace(replay_web(case, "replay"), sources=tuple(sources))
    before_text, after_text = web.block(before_preview), web.block(after_preview)

    def entries(passages):
        return [{**identities[id(p)], "preview_alias": f"S{n}"} for n, p in enumerate(passages, 1)]

    before_ids = {identities[id(p)]["passage_id"] for p in before_preview}
    after_ids = {identities[id(p)]["passage_id"] for p in after_preview}
    summary = {
        "question_id": case.question.id, "question": case.question.question,
        "source_turn_id": case.source_turn_id, "query": query, "candidate_limit": limit,
        "legacy_reproduced": True, "linked_snapshots": len(sources),
        "linked_passages": sum(len(s.passages) for s in sources),
        "original_sent_count": count, "before_preview": entries(before_preview),
        "after_preview": entries(after_preview), "before_candidates": entries(before),
        "after_candidates": entries(after), "removed_from_preview": sorted(before_ids - after_ids),
        "added_to_preview": sorted(after_ids - before_ids),
        "before_block_characters": len(before_text), "after_block_characters": len(after_text),
        "before_block_sha256": digest(before_text.encode()), "after_block_sha256": digest(after_text.encode()),
    }
    private = {"question_id": case.question.id, "sources": source_records,
               "before_block": before_text, "after_block": after_text}
    lines = [f"## {case.question.id}", "", case.question.question, "",
             "### Passage identities (new aliases apply separately to each preview)", "",
             "| Arm | Alias | Original alias | Snapshot | Passage ordinal |",
             "|---|---|---|---|---:|"]
    for arm, passages in (("Before", before_preview), ("After", after_preview)):
        for n, passage in enumerate(passages, 1):
            ident = identities[id(passage)]
            lines.append(f"| {arm} | S{n} | {ident['original_alias'] or 'not sent'} | "
                         f"{ident['evidence_id']} | {ident['ordinal']} |")
    lines += ["", "### Before", "", "```text", before_text, "```", "",
              "### After", "", "```text", after_text, "```", ""]
    return summary, private, "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    spec, cases, provenance = load_study(MANIFEST)
    database = Path(provenance["source_database"])
    header = json.loads(spec.source_run.read_text().splitlines()[0])
    inputs = [database, Path(str(database) + "-wal"), spec.source_run, spec.question_set, MANIFEST]
    hashes_before = file_hashes(inputs)
    summaries, private_cases, reviews = [], [], []
    by_id = {case.question.id: case for case in cases}
    with contextlib.closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        for qid in IDS:
            summary, private, review = inspect(conn, by_id[qid], header["web"]["max_passages"])
            summaries.append(summary)
            private_cases.append(private)
            reviews.append(review)
    hashes_after = file_hashes(inputs)
    if hashes_before != hashes_after:
        raise ValueError("source artifacts changed during inspection; stop")
    artifact = {
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(), "ticket": "E12",
        "kind": "offline_selection_preview", "question_ids": list(IDS), "model_calls": 0,
        "new_searches": 0, "token_counts": None, "token_admission": "not performed",
        "preview_policy": "first N selected passages; N is this case's original sent count",
        "pool_scope": "complete extracted snapshots linked by original candidate rows; unlinked pages not inferred",
        "source_order": "first original candidate rank; validated by exact baseline reconstruction",
        "inputs_unchanged": True, "input_sha256": hashes_after,
        "implementation_sha256": file_hashes([Path(__file__), Path("src/chat_harness/search/passages.py")]),
        "cases": summaries,
    }
    review = ("# E12 selection previews — private fetched text\n\n"
              "These are offline evidence previews, not model results. Alias numbers belong to each preview.\n"
              "Each before block reproduces the old sent evidence. Each after block takes the same number\n"
              "of selected passages; it has not been token-counted or admitted to a model request.\n"
              "All linked source passages, including omitted ones, are in source-packs.local.json.\n\n"
              + "\n".join(reviews))
    payloads = {
        "selection-summary.json": json.dumps(artifact, ensure_ascii=False, indent=2) + "\n",
        "source-packs.local.json": json.dumps({"cases": private_cases}, ensure_ascii=False, indent=2) + "\n",
        "source-review.md": review,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    if any((args.out / name).exists() for name in payloads):
        raise FileExistsError("preview output already exists; use a fresh --out directory")
    for name, text in payloads.items():
        with (args.out / name).open("x", encoding="utf-8") as stream:
            (args.out / name).chmod(0o600)
            stream.write(text)
    print(json.dumps({"cases": len(summaries), "baseline_reconstructions": len(summaries),
                      "linked_passages": sum(c["linked_passages"] for c in summaries),
                      "model_calls": 0, "output": str(args.out)}, indent=2))


if __name__ == "__main__":
    main()
