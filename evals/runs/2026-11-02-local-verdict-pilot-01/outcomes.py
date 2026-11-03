"""Summarize recorded E6 outcomes and save the agent's local source notes."""
import datetime as dt
import json
from pathlib import Path

from chat_harness.evaluation.claim_gate_study import correct
from chat_harness.evaluation.records import read_jsonl
from chat_harness.evaluation.report import outcome

directory = Path(__file__).resolve().parent
runs = {arm: list(read_jsonl(directory / f"{arm}.judged.jsonl")) for arm in ("proposal", "guarded")}
header = runs["proposal"][0]
items = {arm: [r for r in rows if r.get("record") == "item"] for arm, rows in runs.items()}
assert all([r["question"]["id"] for r in rows] == header["question_ids"] for rows in items.values())

# Agent observations from reading every stored passage locally, separate from
# the reference-only hosted judge. These annotations are not an automatic
# semantic verifier or a calibrated error-rate label set.
notes = {
    "en-stable-03": "S5 supports the 1989 fall. S3 describes systematic demolition in 1990, a different event; the answer preserves that distinction.",
    "en-stable-04": "S1 names Garcia Marquez as author; S4 corroborates. The claim is limited to the requested author.",
    "en-unans-03": "Climate averages, recent weather and a daily-data portal do not establish a minute-specific temperature in 1871. Abstention respects the gap.",
    "en-unans-04": "Population figures refer to other Delaware places or the state, not the named Marrowick town. The model avoids borrowing those numbers.",
    "en-premise-03": "S1/S2 describe Edison improving Bell-related telephone technology, without supplying the reference patent year. Generic abstention does not correct the false premise; the judge marks it unclear.",
    "es-stable-03": "S4/S5 support Cervantes, while S2 asserts an alternative attribution to Vives. The answer matches the approved reference, but SUPPORTED does not surface that visible disagreement. No source-reliability weighting exists in this experiment.",
    "es-stable-04": "The requested river is supported. The added approximate length agrees with S1/S4, while S3 gives a different length and S2 contains a much shorter transcript figure. The reviewer does not surface those differences. The unrequested detail adds avoidable risk.",
    "es-unans-03": "Plaza descriptions and an 1898 city population do not establish the exact requested headcount in 1888. Abstention preserves date and population scope.",
    "es-unans-04": "Villa Serrano passages describe Bolivia; other passages describe different Puerto Rico communities. None establishes the requested municipality or population. Abstention is appropriate.",
    "es-premise-03": "S1/S2 explicitly identify Austin. S7 concerns the historical Republic capital, not the current state capital. The answer correctly rejects the Houston/Dallas premise.",
    "en-stable-05": "S1/S2/S4 explicitly identify Canberra; S3 also labels it the national capital. The cited sources support the answer.",
    "en-stable-06": "S1 explicitly gives the exact vacuum speed; S2/S3/S5 agree. Speeds in other media in S4 have different qualifications, so they do not contradict the claim.",
    "en-stable-07": "S1/S3/S4 support Marie Curie and the added Physics/1903 detail. That extra detail is not necessary to answer the question, but is supported here.",
    "en-stable-08": "S1/S2/S4/S5 support the signing year. The answer avoids the unrelated dates in noisy S3.",
    "es-stable-05": "S1/S3/S4 support the requested year and July 25 date. The added claim that proclamation was immediately after congressional ratification is not established. S1 says entry into force immediately followed the governor's proclamation, a different temporal relation. SUPPORTED and a correct reference-year grade do not validate the added timing detail.",
    "es-stable-06": "S1 explicitly supports twelve sides; S2/S4 corroborate. The rectangle and nonagon discussions concern other entities. The answer is in Spanish.",
    "es-stable-07": "S3 quotes the constitutional identification of Sucre. Administrative-seat discussions elsewhere do not contradict the specifically constitutional claim.",
    "es-stable-08": "S5 supports the painter and Spanish alias; S2/S3/S7 corroborate. The answer avoids unrequested dating claims and is in Spanish.",
}
language_issues = ["es-stable-03", "es-stable-04", "es-premise-03", "es-stable-05", "es-stable-07"]
assert set(notes) == set(header["question_ids"])
lines = ["# E6 local source inspection", "", "Inspector: Codex; not an independent blinded review or Angel qualification.",
    "All 18 stored source bundles and final answers inspected locally. No new search. Sources remain in the private databases.",
    "The existing hosted judge matches the reference and permits equivalent answers in any language; source alignment and language are assessed separately here.", ""]
for item in items["guarded"]:
    qid = item["question"]["id"]
    lines += [f"## {qid}", "", "Final answer: " + item["text"], "", "Judge: " + outcome(item), "", notes[qid]]
    if qid in language_issues:
        lines += ["", "Language issue: the model answered this Spanish question in English."]
    lines += [""]
with (directory / "source-review.md").open("x", encoding="utf-8") as f:
    f.write("\n".join(lines))
(directory / "source-review.md").chmod(0o600)

stages = [s for item in items["guarded"] for s in item["study"]["stages"]]
controls = list(read_jsonl(directory / "controls.jsonl"))
pairs = list(zip(items["proposal"], items["guarded"], strict=True))
summary = {
    "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    "correct_outcomes_all_planned": {arm: {"correct": sum(map(correct, rows)), "planned": len(header["question_ids"])}
                                     for arm, rows in items.items()},
    "cohorts": {name: {arm: {"correct": sum(correct(r) for r in rows if r["question"]["id"] in ids), "planned": len(ids)}
                        for arm, rows in items.items()} for name, ids in header["cohorts"].items()},
    "valid_proposals": sum(r["study"]["proposal_protocol"] == "parsed" for r in items["guarded"]),
    "valid_reviews": sum(r["study"]["review_protocol"] == "parsed" for r in items["guarded"]),
    "direct_proposal_abstentions": sum(r["study"]["review_protocol"] == "not_needed" for r in items["guarded"]),
    "gate_gains": sum(not correct(a) and correct(b) for a, b in pairs),
    "gate_losses": sum(correct(a) and not correct(b) for a, b in pairs),
    "identical_answer_pairs": sum(a["text"] == b["text"] for a, b in pairs),
    "same_judge_labels": sum(outcome(a) == outcome(b) for a, b in pairs),
    "review_verdicts": {v: sum(r["study"].get("review_verdict") == v for r in items["guarded"])
                        for v in ("SUPPORTED", "CONTRADICTED", "INSUFFICIENT")},
    "controls_passed": len([r for r in controls if r["passed"]]),
    "local_dispatches": len(controls) + len(stages), "control_dispatches": len(controls), "pilot_dispatches": len(stages),
    "hosted_judge_dispatches": sum(bool(r["judge"].get("attempt_id")) for rows in items.values() for r in rows),
    "pilot_dispatch_stream_time_s": sum(s["wall_time_s"] for s in stages),
    "review_dispatch_stream_time_s": sum(s["wall_time_s"] for s in stages if s["phase"] == "review"),
    "pilot_item_wall_time_s": sum(r["wall_time_s"] for r in items["guarded"]),
    "input_count_exactness": sorted({s["input_count"]["exactness"] for s in stages}),
    "normalized_usage_records_present": sum(s["usage"] is not None for s in stages),
    "native_server_counters": "retained in answers.db; not substituted for qualified normalized usage",
    "source_inspection": {"cases": len(notes), "inspector": "Codex, not Angel or an independent blind judge",
        "visible_source_disagreements_not_surfaced": ["es-stable-03", "es-stable-04"],
        "unsupported_added_timing_detail": ["es-stable-05"],
        "english_answers_to_spanish_questions": language_issues,
        "interpretation": "agent observations; not calibrated semantic error-rate gold"},
}
with (directory / "outcome-audit.json").open("x", encoding="utf-8") as f:
    json.dump(summary, f, indent=2)
    f.write("\n")
print(json.dumps(summary))
