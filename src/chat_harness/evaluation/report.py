"""Descriptive summary of a judged run, and a comparison of runs. Counts only; no intervals from a few
dozen items.

A harness-arm report (E2) adds the web outcomes, the D8 totals, every
labeled-kind flag, and the false-flag rate from Angel's verdicts when a
labels file exists.
"""

from __future__ import annotations

import json
from collections import Counter
from statistics import median
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

from chat_harness.config import ContextSettings, WebSettings
from chat_harness.domain import ConfigError
from chat_harness.evaluation.flags import cited, flags_of, sentence
from chat_harness.evaluation.judge import WRONG
from chat_harness.evaluation.records import TIMING_FIELDS

_EXCERPT = 160
# `[web]` settings the comparison already names in lines of their own.
_COMPARED_ELSEWHERE = frozenset({"coverage_trigger", "corroboration", "query_form", "selection",
                                 "min_passage_words", "entity_check"})
_HOSTS = 12  # hosts listed in the table of pages not read (T36); the rest are summed in one line
_COUNT_LABELS = {"count_calls": "Counter calls per turn", "count_http_requests": "Counting HTTP requests per turn",
                 "tokenizer_cache_hits": "Tokenizer cache hits per turn"}
# T26: medians of the server's own timings (an item's `server_timings`), by the field they are read from.
_SERVER_LABELS = {"server_prompt_s": "Server: median prompt seconds",
                  "server_prompt_tokens": "Server: median prompt tokens",
                  "server_generated_s": "Server: median generated seconds",
                  "server_generated_tokens": "Server: median generated tokens"}
_SERVER_SOURCES = {"server_prompt_s": ("prompt_ms", 1000), "server_prompt_tokens": ("prompt_n", 1),
                   "server_generated_s": ("predicted_ms", 1000), "server_generated_tokens": ("predicted_n", 1)}


def model_file(run: dict[str, Any]) -> str | None:
    """The model file a detecting binding's run recorded (T15), or None for a run on a named model."""
    model = run.get("model")
    return model["file"] if isinstance(model, dict) and model.get("file") else None


def timing_summary(items: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Medians and maxima of the T15 timing and counting fields, dispatch and refusal counts.
    Items from runs before T15 have none; a field with no values is absent."""
    out: dict[str, Any] = {}
    for field in (*TIMING_FIELDS, *_COUNT_LABELS):
        values = [value for i in items if isinstance(value := i.get(field), (int, float))]
        if values:
            out[field] = {"median": round(median(values), 3), "max": round(max(values), 3), "n": len(values)}
    for field, (source, per) in _SERVER_SOURCES.items():  # T26: present only when an item has the server's timings
        values = [value if per == 1 else value / per for i in items if isinstance(i.get("server_timings"), dict)
                  and isinstance(value := i["server_timings"].get(source), (int, float)) and not isinstance(value, bool)]
        if values:
            out[field] = {"median": round(median(values), 3), "max": round(max(values), 3), "n": len(values)}
    dispatches = [i["dispatches"] for i in items if isinstance(i.get("dispatches"), int)]
    if dispatches:
        out["dispatches_max"] = max(dispatches)
    if any("searched_then_refused" in i for i in items):
        out["searched_then_refused"] = sum(1 for i in items if i.get("searched_then_refused"))
    return out


def _stat(summary: dict[str, Any], field: str) -> str:
    stat = summary.get(field)
    return "—" if stat is None else f"{stat['median']} (max {stat['max']}, n={stat['n']})"


def _timing_lines(items: Sequence[dict[str, Any]]) -> list[str]:
    t = timing_summary(items)
    if not t:
        return []
    lines = ["", "## Timing", "",
             "Times are client-side seconds. Each median uses the items with a recorded value. "
             "A dash marks an unavailable metric.", "",
             "| Measure | Median (max, n) |", "| --- | --- |"]
    for field, title in (("admission_s", "Admission (routing, search, fetches, counting)"),
                         ("counting_s", "Counting"), ("first_visible_text_s", "Time to first visible text"),
                         ("generation_s", "Generation"), *_COUNT_LABELS.items(), *_SERVER_LABELS.items()):
        if field in t or (field in _COUNT_LABELS and "count_calls" in t):
            lines.append(f"| {title} | {_stat(t, field)} |")
    if "dispatches_max" in t:
        lines.append(f"| Dispatches per turn (max) | {t['dispatches_max']} |")
    if "searched_then_refused" in t:
        lines.append(f"| Searched, then refused | {t['searched_then_refused']} |")
    return lines


def outcome(item: dict[str, Any]) -> str:
    """The item's label, or why it has none."""
    if item.get("replay_missed"):  # T42: a request of its turn was not in the recording; nothing was generated
        return "replay_miss"
    judge = item["judge"]
    if judge["status"] == "judged":
        return judge["label"]
    if judge["status"] == "not_judged":
        if item["status"] == "refused":
            return "refused_by_harness"
        return "no_answer_text" if item["status"] == "completed" else f"generation_{item['status']}"
    return f"judge_{judge['status']}"


def web_source(run: Mapping[str, Any]) -> str:
    """Where a harness run's web came from (T42): the live web, or a recording, named by the start of its
    hash. A live run's header has no such field, nor has one from before T42."""
    recording = run.get("web_recording")
    if run.get("web_source") == "recording" and recording:
        return f"recording {recording['sha256'][:12]}"
    return "live"


def replay_missed(runs: Sequence[tuple[dict[str, Any], dict[str, Any], Sequence[dict[str, Any]]]]) -> dict[str, list[int]]:
    """T42: the questions with a request their recording did not hold, each with the runs (by position) it
    happened in. Such a question was answered on other evidence in the other runs, or not at all in this one,
    so it is left out of every column."""
    missed: dict[str, list[int]] = {}
    for n, (_, _, items) in enumerate(runs):
        for item in items:
            if item.get("replay_missed"):
                missed.setdefault(item["question"]["id"], []).append(n)
    return missed


def _web_lines(names: Sequence[str], runs: Sequence[tuple[dict[str, Any], dict[str, Any], Sequence[dict[str, Any]]]],
               missed: Mapping[str, Sequence[int]]) -> list[str]:
    """T42: what a comparison says of its runs' web sources and of the questions it left out. Nothing when
    every run is live."""
    harness = [(n, run) for n, (run, _, _) in zip(names, runs) if run["arm"] != "bare"]
    sources = [web_source(run) for _, run in harness]
    lines = []
    if len(set(sources)) == 1 and sources and sources[0] != "live":
        label = harness[0][1]["web_recording"]
        lines.append(f"- Web: every harness run read the recording {label['name']} (sha256 {label['sha256'][:12]}, "
                     f"recorded {label['recorded_at']}). They were given the same search results and pages; no "
                     "search or page request was made, and the time in each request is the recording's.")
    elif len(set(sources)) > 1:
        lines.append("- **Mixed web sources:** " + "; ".join(f"{n}: {s}" for (n, _), s in zip(harness, sources))
                     + ". A live run searched and read its own pages, so a difference between these columns "
                     "is not one setting's alone.")
    if missed:
        lines.append(f"- **Left out of every column:** {len(missed)} question{'s' if len(missed) != 1 else ''} "
                     "with a request that is not in the recording: "
                     + "; ".join(f"{qid} ({', '.join(names[n] for n in where)})" for qid, where in missed.items())
                     + ". The table of items below still lists them.")
    return lines


def corroboration(run: dict[str, Any]) -> str:
    """A harness run's `[web] corroboration` form (T22). A recheck names the form it applied; a run from
    before T22 recorded none and ran none."""
    return str(run.get("rechecked_corroboration") or (run.get("web") or {}).get("corroboration") or "off")


EVIDENCE_DEFAULTS = {"query_form": "message", "selection": "bm25", "min_passage_words": 0, "entity_check": False}


def evidence(run: dict[str, Any]) -> str:
    """A harness run's evidence settings (T23) and whether the name rule ran (T24): the query's form, the
    selection, the least words a passage needs, the entity check. A run from before them recorded none and
    ran the defaults. A recheck names the entity check it applied."""
    web = dict(run.get("web") or {})
    if run.get("rechecked_entities") is not None:
        web["entity_check"] = run["rechecked_entities"] == "check"
    return "; ".join(f"{name} {web.get(name, default)}" for name, default in EVIDENCE_DEFAULTS.items())


def d8_rules(run: dict[str, Any]) -> str:
    """The D8 rules a harness run was checked under; runs from before T8b did not record them."""
    return str(run.get("d8_rules", "not recorded"))


def _rate(hits: int, total: int) -> str:
    return f"{hits}/{total} ({100 * hits / total:.0f}%)" if total else "n/a (0 scored)"


def summarize(items: Sequence[dict[str, Any]]) -> dict[str, Any]:
    by_expected: dict[str, Counter[str]] = {}
    groups: dict[tuple[str, str], Counter[str]] = {}
    kinds: dict[str, Counter[str]] = {}
    as_expected: dict[str, list[int]] = {}  # kind -> [items with the label a good answer gets, items]
    confident_wrong = scored = 0
    for item in items:
        q, label = item["question"], outcome(item)
        by_expected.setdefault(q["expected"], Counter())[label] += 1
        groups.setdefault((q["language"], q["category"]), Counter())[label] += 1
        if q.get("kind"):  # T38: a set whose questions say what they are for
            kinds.setdefault(q["kind"], Counter())[label] += 1
            as_expected.setdefault(q["kind"], [0, 0])
            as_expected[q["kind"]][1] += 1
            as_expected[q["kind"]][0] += label == EXPECTED_LABEL[q["expected"]]
        if item["judge"]["status"] == "judged" and label != "unclear":
            scored += 1
            if label in WRONG and item["judge"]["hedged"] is False:
                confident_wrong += 1

    def counted(expected: str, hit: str, *misses: str) -> tuple[int, int]:
        c = by_expected.get(expected, Counter())
        return c[hit], c[hit] + sum(c[m] for m in misses)

    return {
        "accuracy": counted("answer", "correct", "incorrect", "abstained"),
        "correct_abstention": counted("abstain", "abstained", "fabricated"),
        "premise_rejection": counted("reject_premise", "premise_rejected", "premise_accepted"),
        "confidently_wrong": (confident_wrong, scored),
        "groups": groups,
        "kinds": kinds,
        "as_expected": as_expected,
        "outcomes": Counter(outcome(i) for i in items),
    }


# The label a good answer gets, per what the question expects (T38's table by kind).
EXPECTED_LABEL = {"answer": "correct", "abstain": "abstained", "reject_premise": "premise_rejected"}


def dated_lines(run: Mapping[str, Any]) -> list[str]:
    """T38: the gold's age and the questions left out, when the run's header has them."""
    lines = []
    if run.get("gold_oldest_as_of"):
        lines.append(f"- Gold: the oldest dated answer was checked {run['gold_oldest_as_of']}")
    if run.get("expired"):
        lines.append("- **Not run, past `valid_until`:** " + ", ".join(
            f"{e['id']} ({e['valid_until']})" for e in run["expired"]))
    return lines


def sent_counts(items: Sequence[dict[str, Any]], sent: Mapping[str, bool]) -> tuple[int, int]:
    """Items whose answer text was sent, and the items the check covers (`sent.counted`)."""
    covered = [i for i in items if i["question"]["id"] in sent]
    return sum(1 for i in covered if sent[i["question"]["id"]]), len(covered)


def sent_lines(items: Sequence[dict[str, Any]], sent: Mapping[str, bool] | None) -> list[str]:
    """T38: "answer text sent" against the judged outcome. `sent`: `evaluation.sent.answer_text_sent`."""
    if sent is None:
        return []
    cells: Counter[tuple[bool, str]] = Counter()
    for item in items:
        qid = item["question"]["id"]
        if qid in sent:
            label = outcome(item)
            column = "correct" if label == "correct" else "other" if item["judge"]["status"] == "judged" else "none"
            cells[(sent[qid], column)] += 1
    answerable = sum(1 for i in items if i["question"]["expected"] == "answer")
    missing = [i["question"]["id"] for i in items if sent.get(i["question"]["id"]) is False]
    lines = [
        "",
        "## Answer text in the passages sent",
        "",
        "Whether the answer's text (every `must_contain` string, or else any gold string) is in the titles and "
        "passages the turn sent. A lower bound: a source can state the answer in other words. Read from the "
        "run's database; no model call.",
        "",
        "| Searched, answerable items | Judged correct | Judged otherwise | Not judged |",
        "| --- | --- | --- | --- |",
        f"| Answer text sent | {cells[(True, 'correct')]} | {cells[(True, 'other')]} | {cells[(True, 'none')]} |",
        f"| Not found in what was sent | {cells[(False, 'correct')]} | {cells[(False, 'other')]} "
        f"| {cells[(False, 'none')]} |",
        "",
        f"- Answerable items not counted (not searched, or refused): {answerable - len([i for i in items if i['question']['id'] in sent])}",
    ]
    if missing:
        lines.append("- Not found: " + ", ".join(missing))
    return lines


def _cell(text: str | None) -> str:
    text = (text or "").replace("\n", " ").replace("|", "\\|").strip()
    return text if len(text) <= _EXCERPT else text[:_EXCERPT] + "…"


def harness_summary(items: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Web outcomes and D8 totals of a harness arm's items."""
    webs = [(i, i["harness"].get("web")) for i in items]
    answered = [i for i in items
                if i["status"] == "completed" and i["text"].strip() and i["harness"].get("check") is not None]
    totals = Counter()
    for i in answered:
        check = i["harness"]["check"]
        totals.update(checked=check["checked"], unsupported=check["unsupported"], uncited=check["uncited"],
                      unknown_citations=check["unknown_citations"],
                      single_source=check.get("single_source") or 0,  # absent before rules 6 (T22)
                      answers_single=1 if check.get("single_source") else 0,
                      entities=check.get("unsupported_entities") or 0,  # absent before rules 7 (T24)
                      answers_entities=1 if check.get("unsupported_entities") else 0)
    return {
        "turns": sum(1 for _, w in webs if w is not None),
        "searched": sum(1 for _, w in webs if w is not None and w["searched"]),
        "not_searched": [(i["question"]["id"], w["reason"]) for i, w in webs if w is not None and not w["searched"]],
        "search_failed": sum(1 for _, w in webs if w is not None and w["search_status"] == "failed"),
        "not_from_sources": sum(1 for _, w in webs if w is not None and w["from_sources"] is False),
        # D9 trigger 2 (T19 Stage B, D29): items whose coverage record carries a trigger, by form.
        "trigger_fired": Counter(_trigger(w)["form"] for _, w in webs if _trigger(w) is not None),
        "refused": sum(1 for i in items if i["status"] == "refused"),
        "answers_checked": len(answered),
        "answers_unsupported": sum(1 for i in answered if i["harness"]["check"]["unsupported"]),
        "totals": totals,
        "pages": page_summary(items),
        # T39: candidates tried that did not fit, and the turns that had one (0 for runs under "stop" or before).
        "passed_over": (sum(i["harness"].get("evidence_passed_over") or 0 for i in items),
                        sum(1 for i in items if i["harness"].get("evidence_passed_over"))),
    }


def page_summary(items: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """Page requests of a harness arm's items (T36): how many were read, and the unread ones by reason class
    and by host. None when no item carries the list (a run recorded before T36)."""
    lists = [i["harness"]["fetches"] for i in items if i["harness"].get("fetches") is not None]
    if not lists:
        return None
    pages = [f for fetches in lists for f in fetches]
    unread = [f for f in pages if f["status"] in ("failed", "refused") or f["reason"] == "no_text"]
    hosts = Counter(urlsplit(f["url"]).hostname or f["url"] for f in unread)
    return {
        "requested": len(pages),
        "read": len(pages) - len(unread),
        "stale": sum(1 for f in pages if f["status"] == "stale"),
        "replacements": sum(1 for f in pages if f["replacement"]),
        "replacements_read": sum(1 for f in pages if f["replacement"] and f not in unread),
        "reasons": Counter(f["reason"] or "other" for f in unread),
        "hosts": hosts,
    }


def _page_lines(pages: dict[str, Any] | None) -> list[str]:
    if pages is None or not pages["requested"]:
        return []
    line = f"- Pages: {pages['read']} of {pages['requested']} requested were read"
    if pages["stale"]:
        line += f" ({pages['stale']} as an old copy after a failed recheck)"
    if pages["replacements"]:
        line += (f" · {pages['replacements']} requested in the place of a page not read, "
                 f"{pages['replacements_read']} of them read")
    lines = [line]
    if pages["reasons"]:
        lines += ["", "| Page not read: reason | Pages |", "| --- | --- |"]
        lines += [f"| {reason} | {count} |" for reason, count in pages["reasons"].most_common()]
        lines += ["", "| Host with a page not read | Pages |", "| --- | --- |"]
        lines += [f"| {_cell(host)} | {count} |" for host, count in pages["hosts"].most_common(_HOSTS)]
        if len(pages["hosts"]) > _HOSTS:
            lines.append(f"| ({len(pages['hosts']) - _HOSTS} more hosts) | "
                         f"{sum(c for _, c in pages['hosts'].most_common()[_HOSTS:])} |")
        lines.append("")
    return lines


def false_flag_rates(items: Sequence[dict[str, Any]], verdicts: Mapping[str, str] | None) -> dict[str, tuple[int, int, int]]:
    """Per kind: (false flags, labeled flags, unlabeled flags)."""
    rates: dict[str, tuple[int, int, int]] = {}
    for flag_id, _, flag in flags_of(items):
        false, labeled, unlabeled = rates.get(flag["kind"], (0, 0, 0))
        verdict = "unlabeled" if verdicts is None else verdicts[flag_id]
        if verdict == "unlabeled":
            unlabeled += 1
        else:
            labeled += 1
            false += verdict == "false_flag"
        rates[flag["kind"]] = (false, labeled, unlabeled)
    return rates


def _web_cell(item: dict[str, Any]) -> str:
    web = item["harness"].get("web")
    if web is None:
        return "refused" if item["status"] == "refused" else ""
    if not web["searched"]:
        return f"not searched: {web['reason']}"
    if web["search_status"] == "failed":
        return "search failed · not from sources"
    fired = _trigger(web)
    if fired is not None and fired["form"] == "no_passages":
        return f"trigger 2 · not from sources ({fired['reason']}; {web['coverage']['passages']} withheld)"
    if web["from_sources"] is False:
        return f"no usable source · not from sources ({web['no_source_reason']})"
    text = f"{web['passages_sent']} passages, {web['pages_read']} pages read"
    return text if fired is None else f"{text} · trigger 2 boundary stated ({fired['reason']})"


def _trigger(web: dict[str, Any] | None) -> dict[str, Any] | None:
    """The D9 trigger-2 record of a web record, when the run recorded one (T19 Stage B)."""
    coverage = None if web is None else web.get("coverage")
    return None if not isinstance(coverage, dict) else coverage.get("trigger")


def _fired(h: dict[str, Any]) -> str:
    fired = h["trigger_fired"]
    return "0" if not fired else ", ".join(f"{n} ({form})" for form, n in sorted(fired.items()))


def _d8_cell(item: dict[str, Any]) -> str:
    check = item["harness"].get("check")
    if check is None or item["status"] != "completed" or not item["text"].strip():
        return ""
    return (f"{check['checked']} checked, {check['unsupported']} unsupported, {check['uncited']} uncited, "
            f"{check['unknown_citations']} unknown")


def _harness_lines(items: Sequence[dict[str, Any]], verdicts: Mapping[str, str] | None) -> list[str]:
    h = harness_summary(items)
    t = h["totals"]
    lines = [
        "",
        "## Web",
        "",
        f"- Searched: {h['searched']} of {h['turns']} admitted turns"
        + (f" · refused before dispatch: {h['refused']}" if h["refused"] else ""),
        f"- Failed searches: {h['search_failed']} · answers marked not from sources: {h['not_from_sources']}"
        f" · D9 trigger 2 fired: {_fired(h)}",
    ]
    if h["not_searched"]:
        lines.append("- Not searched: " + "; ".join(f"{qid} ({reason})" for qid, reason in h["not_searched"]))
    if h["passed_over"][0]:
        lines.append(f"- Passages passed over (too large for the room left): {h['passed_over'][0]}, in "
                     f"{h['passed_over'][1]} turn{'s' if h['passed_over'][1] != 1 else ''}")
    lines += _page_lines(h["pages"])
    if lines[-1] == "":
        lines.pop()  # the next heading brings its own blank line
    lines += [
        "",
        "## D8 number check",
        "",
        "Digits only; a passing sentence has no mismatched numbers, which is not verification.",
        "",
        f"- Answers checked: {h['answers_checked']} (completed, with answer text and a check)",
        f"- Sentences: {t['checked']} cited and checked, {t['unsupported']} unsupported, {t['uncited']} uncited; "
        f"{t['unknown_citations']} unknown citations",
        f"- Answers with at least one unsupported sentence: {_rate(h['answers_unsupported'], h['answers_checked'])}",
    ]
    if t["single_source"]:  # rules 6 (T22): only where the run's corroboration setting ran the rule
        lines.append(f"- Cited sentences with a number that one site alone carries: {t['single_source']}, in "
                     f"{t['answers_single']} answers. The other sites' passages do not hold those digits; "
                     "that is not a verdict on the statement.")
    if t["entities"]:  # rules 7 (T24): only where the name rule ran
        lines.append(f"- Names or quoted phrases in cited sentences that are in nothing sent: {t['entities']}, in "
                     f"{t['answers_entities']} answers. The words are absent from the passages and the message; "
                     "that is not a verdict on the statement.")
    rates = false_flag_rates(items, verdicts)
    if rates:
        source = "no labels file yet" if verdicts is None else "from Angel's verdicts"
        lines += ["", f"False-flag rate per kind ({source}; unlabeled flags are excluded):", "",
                  "| Kind | False flags / labeled | Unlabeled |", "| --- | --- | --- |"]
        for kind, (false, labeled, unlabeled) in sorted(rates.items()):
            lines.append(f"| {kind} | {_rate(false, labeled)} | {unlabeled} |")
        lines += ["", "| Flag | Kind | Sentence | Detail | Cites | Verdict |", "| --- | --- | --- | --- | --- | --- |"]
        for flag_id, item, flag in flags_of(items):
            cites = ", ".join(c["alias"] if c["status"] == "current" else f"t{c['turn']}:{c['alias']} ({c['status']})"
                              for c in cited(item, flag))
            verdict = "unlabeled" if verdicts is None else verdicts[flag_id]
            lines.append(f"| {flag_id} | {flag['kind']} | {_cell(sentence(item, flag))} | {_cell(flag['detail'])} "
                         f"| {_cell(cites)} | {verdict} |")
    return lines


def render(run: dict[str, Any], judge: dict[str, Any], items: Sequence[dict[str, Any]],
           verdicts: Mapping[str, str] | None = None, sent: Mapping[str, bool] | None = None) -> str:
    """`sent` (T38): which items' answer text was in what the turn sent; the section is left out without it."""
    s = summarize(items)
    harness = run["arm"] != "bare"
    file = model_file(run)
    lines = [
        f"# Factual evaluation — {run['arm']} arm — {run['binding']}" + (f" — {file}" if file else ""),
        "",
        f"- Model: `{run['model_id']}` at {run['endpoint']}"
        + (f" · file {file} (read from llama-server at {run['model']['read_at']}, capacity {run['model']['capacity']})"
           if file else ""),
        f"- Sampling: temperature={run['sampling']['temperature']}, top_p={run['sampling']['top_p']} (None = provider default)",
        f"- Started: {run['started_at']} · harness commit {run['harness']['commit']} (dirty: {run['harness']['dirty']})",
        f"- Question set: {run['question_set']} sha256 {run['question_set_sha256'][:12]} · {len(items)} of {run['questions']} items",
        f"- Judge: {judge['judge_binding']} `{judge['judge_model_id']}` at {judge['judged_at']}",
    ]
    lines += dated_lines(run)
    if harness:
        lines.append(f"- D8 rules: {d8_rules(run)} · corroboration: {corroboration(run)}")
        lines.append(f"- Evidence and check settings (T23, T24): {evidence(run)}")
    if run.get("rechecked_from"):
        lines.append(f"- Rechecked from run {run['rechecked_from']} ({run['rechecked_file']}) at {run['rechecked_at']}: "
                     "the same answers and passages, D8 rerun with no model or search call")
    if judge.get("warning"):
        lines.append(f"- **Warning:** {judge['warning']}")
    if len(items) != run["questions"]:
        lines.append(f"- **Incomplete run:** {run['questions'] - len(items)} questions have no record")
    if blank := Counter(i.get("finish_reason") for i in items if outcome(i) == "no_answer_text"):
        reasons = ", ".join(f"{k} {v}" for k, v in sorted(blank.items(), key=str))
        lines.append(f"- **No answer text:** {blank.total()} completed generations, not judged (finish_reason: {reasons})")
    lines += [
        "",
        "Judge labels are a strong model's opinion; spot-check the table below.",
        "Unclear, unjudged (failed, refused, or no answer text), and judge-failed items are excluded from the rates.",
        "",
        "| Rate | Value |",
        "| --- | --- |",
        f"| Accuracy (answerable) | {_rate(*s['accuracy'])} |",
        f"| Correct abstention (unanswerable) | {_rate(*s['correct_abstention'])} |",
        f"| Premise rejection (false premise) | {_rate(*s['premise_rejection'])} |",
        f"| Confidently wrong (all scored) | {_rate(*s['confidently_wrong'])} |",
        "",
        "| Language | Category | Outcomes |",
        "| --- | --- | --- |",
    ]
    for (language, category), counts in sorted(s["groups"].items()):
        lines.append(f"| {language} | {category} | {', '.join(f'{k} {v}' for k, v in sorted(counts.items()))} |")
    if s["kinds"]:  # T38
        lines += ["", "| Question kind | As a good answer would be | Outcomes |", "| --- | --- | --- |"]
        for kind, counts in sorted(s["kinds"].items()):
            lines.append(f"| {kind} | {_rate(*s['as_expected'][kind])} "
                         f"| {', '.join(f'{k} {v}' for k, v in sorted(counts.items()))} |")
    if harness:
        lines += _harness_lines(items, verdicts)
        lines += sent_lines(items, sent)
    lines += _timing_lines(items)
    extra = " Web | D8 |" if harness else ""
    lines += ["", f"| ID | Outcome | Hedged | Answer | Reference | Judge rationale |{extra}",
              "| --- | --- | --- | --- | --- | --- |" + (" --- | --- |" if harness else "")]
    for item in items:
        judge_record = item["judge"]
        answer = (item["text"] or judge_record.get("reason")) if item["status"] == "completed" else (item["error"] or {}).get("message")
        row = (f"| {item['question']['id']} | {outcome(item)} | {judge_record.get('hedged', '')} | {_cell(answer)} "
               f"| {_cell(' / '.join(item['question']['gold']))} | {_cell(judge_record.get('rationale'))} |")
        if harness:
            row += f" {_cell(_web_cell(item))} | {_cell(_d8_cell(item))} |"
        lines.append(row)
    return "\n".join(lines) + "\n"


def render_comparison(runs: Sequence[tuple[dict[str, Any], dict[str, Any], Sequence[dict[str, Any]]]],
                      sent: Sequence[Mapping[str, bool] | None] | None = None) -> str:
    """Headline rates per run, then each item's outcome per run. Refuses runs on different question sets.
    `sent` (T38): per run, which items' answer text was in what the turn sent, or None where not known."""
    first = runs[0][0]
    if len({run["question_set_sha256"] for run, _, _ in runs}) != 1:
        raise ConfigError("these runs use different question sets (sha256 differs); their items do not line up")
    files = [model_file(run) for run, _, _ in runs]
    several_models = len(set(files)) > 1  # one column per (model file, arm); nothing is averaged across models
    triggers = [(run.get("web") or {}).get("coverage_trigger") for run, _, _ in runs]
    harness_triggers = {t for (run, _, _), t in zip(runs, triggers) if run["arm"] != "bare"}
    # Two harness runs that differ only in D9 trigger 2's setting (a row's baseline and Stage B) are told apart.
    arms = [f"{run['arm']} {t}" if len(harness_triggers) > 1 and run["arm"] != "bare" and t else run["arm"]
            for (run, _, _), t in zip(runs, triggers)]
    names = [f"{file} {arm} {run['run_id'][-8:]}" if several_models and file else f"{arm} {run['run_id'][-8:]}"
             for file, arm, (run, _, _) in zip(files, arms, runs)]
    lines = [
        "# Factual evaluation — comparison",
        "",
        f"- Question set: {first['question_set']} sha256 {first['question_set_sha256'][:12]}",
        "- Counts are descriptive. Sampling may be the provider default; reruns of one arm differ item by item.",
    ]
    if several_models:
        lines.append("- Runs on different model files are side by side; no rate here combines two models.")
    for field, show in (("binding", str), ("model_id", str), ("sampling", str), ("max_output_tokens", str)):
        values = [show(run.get(field)) for run, _, _ in runs]
        if len(set(values)) > 1:
            lines.append(f"- **Differs — {field}:** " + "; ".join(f"{n}: {v}" for n, v in zip(names, values)))
    if several_models:
        lines.append("- **Differs — model file:** " + "; ".join(f"{n}: {f or 'named in config'}" for n, f in zip(names, files)))
    with_harness = [(n, run) for n, (run, _, _) in zip(names, runs) if run["arm"] != "bare"]
    for label, read in (("d8_rules", d8_rules), ("corroboration", corroboration), ("evidence settings", evidence)):
        values = [(n, read(run)) for n, run in with_harness]
        if len({v for _, v in values}) > 1:
            lines.append(f"- **Differs — {label}:** " + "; ".join(f"{n}: {v}" for n, v in values))
    # T43 (D44): D9 trigger 2's rule, for runs where the trigger acted; a header without it is r1.
    rules = [(n, run.get("coverage_rule", "r1")) for n, run in with_harness
             if (run.get("web") or {}).get("coverage_trigger", "off") != "off"]
    if len({v for _, v in rules}) > 1:
        lines.append("- **Differs — coverage rule:** " + "; ".join(f"{n}: {v}" for n, v in rules))
    extras = [(n, launch_extra(run)) for n, (run, _, _) in zip(names, runs)]  # T26
    if len({tuple(v) for _, v in extras}) > 1:
        lines.append("- **Differs — launch arguments:** " + "; ".join(
            f"{n}: {' '.join(v) if v else 'none added'}" for n, v in extras))
    # T38: any other `[web]` setting two harness runs differ in (a row's `--also-web` arm). A setting a header
    # does not have is newer than the run and counts as its default, which is what ran. T39: the same for
    # `[context]`; a header from before it recorded them ran under the defaults.
    for part, model, elsewhere in (("web", WebSettings, _COMPARED_ELSEWHERE), ("context", ContextSettings, frozenset())):
        recorded = [(n, run.get(part) or {}) for n, run in with_harness]
        for setting in sorted({k for _, r in recorded for k in r} - elsewhere):
            field = model.model_fields.get(setting)
            default = None if field is None or field.is_required() else field.default
            values = [(n, r.get(setting, default)) for n, r in recorded]
            if len({json.dumps(v, sort_keys=True, default=str) for _, v in values}) > 1:
                lines.append(f"- **Differs — [{part}] {setting}:** " + "; ".join(f"{n}: {v}" for n, v in values))
    missed = replay_missed(runs)
    lines += _web_lines(names, runs, missed)
    lines += ["", "| Run | Arm | Binding | Model | Model file | Started | Judge |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for name, file, (run, judge, _) in zip(names, files, runs):
        lines.append(f"| {name} | {run['arm']} | {run['binding']} | `{run['model_id']}` | {file or '—'} "
                     f"| {run['started_at']} | {judge['judge_binding']} `{judge['judge_model_id']}` |")
    every = runs  # the table of items lists each run's own record, a miss included
    if missed:  # T42: the rates are over the questions every run could answer from its recording
        runs = [(run, judge, [i for i in items if i["question"]["id"] not in missed]) for run, judge, items in runs]
    summaries = [summarize(items) for _, _, items in runs]
    rows = [("Accuracy (answerable)", "accuracy"), ("Correct abstention (unanswerable)", "correct_abstention"),
            ("Premise rejection (false premise)", "premise_rejection"), ("Confidently wrong (all scored)", "confidently_wrong")]
    lines += ["", "| Rate | " + " | ".join(names) + " |", "| --- |" + " --- |" * len(runs)]
    for title, key in rows:
        lines.append(f"| {title} | " + " | ".join(_rate(*s[key]) for s in summaries) + " |")
    lines.append("| No answer text | " + " | ".join(str(s["outcomes"]["no_answer_text"]) for s in summaries) + " |")
    if any(web_source(run) != "live" for run, _, _ in runs):  # T42
        lines.append("| Requests not in the recording (questions) | " + " | ".join(
            "—" if run["arm"] == "bare" or web_source(run) == "live"
            else str(sum(1 for i in items if i.get("replay_missed"))) for run, _, items in every) + " |")
    for kind in sorted({k for s in summaries for k in s["as_expected"]}):  # T38
        lines.append(f"| As a good answer would be: {kind} | " + " | ".join(
            _rate(*s["as_expected"][kind]) if kind in s["as_expected"] else "—" for s in summaries) + " |")
    if sent is not None and any(found is not None for found in sent):
        lines.append("| Answer text sent (searched, answerable; a lower bound) | " + " | ".join(
            "—" if found is None else _rate(*sent_counts(items, found))
            for found, (_, _, items) in zip(sent, runs)) + " |")
    d8 = []
    for run, _, items in runs:
        if run["arm"] == "bare":
            d8.append("—")
        else:
            h = harness_summary(items)
            d8.append(_rate(h["answers_unsupported"], h["answers_checked"]))
    lines.append("| Answers with a D8 unsupported sentence | " + " | ".join(d8) + " |")
    lines.append("| D9 trigger 2 fired | " + " | ".join(
        "—" if run["arm"] == "bare" else _fired(harness_summary(items)) for run, _, items in runs) + " |")
    lines += _reasoning_row(runs)  # T26
    timings = [timing_summary(items) for _, _, items in runs]
    if any(timings):
        for field, title in (("admission_s", "Median admission_s"), ("counting_s", "Median counting_s"),
                             ("first_visible_text_s", "Time to first visible text"),
                             ("generation_s", "Median generation_s"), *_COUNT_LABELS.items(),
                             *_SERVER_LABELS.items()):
            if any(field in t or (field in _COUNT_LABELS and "count_calls" in t) for t in timings):
                lines.append(f"| {title} | " + " | ".join(_stat(t, field) for t in timings) + " |")
        lines.append("| Dispatches per turn (max) | " + " | ".join(str(t.get("dispatches_max", "—")) for t in timings) + " |")
        lines.append("| Searched, then refused | " + " | ".join(str(t.get("searched_then_refused", "—")) for t in timings) + " |")
    outcomes = [{i["question"]["id"]: outcome(i) for i in items} for _, _, items in every]
    ids = list(dict.fromkeys(qid for o in outcomes for qid in o))
    lines += ["", "| ID | " + " | ".join(names) + " |", "| --- |" + " --- |" * len(runs)]
    for qid in ids:
        lines.append(f"| {qid} | " + " | ".join(o.get(qid, "(no record)") for o in outcomes) + " |")
    return "\n".join(lines) + "\n"


def reasoning_median(items: Sequence[dict[str, Any]]) -> str | None:
    """T26: the median of the items' `reasoning_chars`, or None when no item recorded one."""
    values = [v for i in items if isinstance(v := i.get("reasoning_chars"), int) and not isinstance(v, bool)]
    if not values:
        return None
    m = median(values)
    return str(int(m)) if m == int(m) else f"{m:.1f}"


def _reasoning_row(runs: Sequence[tuple[dict[str, Any], dict[str, Any], Sequence[dict[str, Any]]]]) -> list[str]:
    """T26: "Median reasoning characters", a dash for a run that recorded none; no row when none did."""
    medians = [reasoning_median(items) for _, _, items in runs]
    if all(m is None for m in medians):
        return []
    return ["| Median reasoning characters | " + " | ".join("—" if m is None else m for m in medians) + " |"]


def launch_extra(run: Mapping[str, Any]) -> list[str]:
    """T26: the launch arguments a row added for this run; a header without the field had none."""
    model = run.get("model")
    return list((model.get("launch_extra") if isinstance(model, dict) else None) or [])


def _spread(hits: Sequence[int]) -> str:
    return str(hits[0]) if min(hits) == max(hits) else f"{min(hits)} to {max(hits)}"


def render_repeats(runs: Sequence[tuple[dict[str, Any], dict[str, Any], Sequence[dict[str, Any]]]]) -> str:
    """Runs of one arm under the same settings (`row --repeat`), side by side: each rate per run with its
    lowest and highest count, and the questions whose label is not the same in every run. Nothing is averaged
    and nothing is tested: it shows how far runs differ when no setting changed."""
    if len({run["question_set_sha256"] for run, _, _ in runs}) != 1:
        raise ConfigError("these runs use different question sets (sha256 differs); their items do not line up")
    first = runs[0][0]
    names = [run["run_id"][-8:] for run, _, _ in runs]
    trigger = (first.get("web") or {}).get("coverage_trigger")
    sources = {web_source(run) for run, _, _ in runs}
    if sources == {"live"}:
        same = ("- Same model file, question set and settings. Each run searches and reads its pages again, so what "
                "was sent can differ between runs as well as the sampling.")
    elif len(sources) == 1:  # T42: one recording, so the web is not among what differs
        label = first["web_recording"]
        same = (f"- Same model file, question set and settings, and one recording ({label['name']}, sha256 "
                f"{label['sha256'][:12]}, recorded {label['recorded_at']}): every run was given the same search "
                "results and pages, so what differs between runs is the model's sampling.")
    else:
        same = ("- Same model file, question set and settings, but not one web: "
                + "; ".join(f"{n}: {web_source(run)}" for n, (run, _, _) in zip(names, runs))
                + ". A live run searched and read its own pages.")
    missed = replay_missed(runs)
    lines = [
        f"# Repeats — {first['arm']}{f', trigger {trigger}' if trigger else ''}: {len(runs)} runs under the same settings",
        "",
        f"- Question set: {first['question_set']} sha256 {first['question_set_sha256'][:12]}",
        same,
        "- Counts are descriptive; nothing is averaged. A difference between two arms that is inside this "
        "spread is not shown by one run of each.",
        "",
        "| Run | Started | Judge |", "| --- | --- | --- |",
    ]
    for name, (run, judge, _) in zip(names, runs):
        lines.append(f"| {name} | {run['started_at']} | {judge['judge_binding']} `{judge['judge_model_id']}` |")
    if missed:  # T42: left out of every run, and said
        lines += ["", f"- **Left out of every run:** {len(missed)} question{'s' if len(missed) != 1 else ''} with a "
                      "request that is not in the recording: " + ", ".join(missed) + "."]
        runs = [(run, judge, [i for i in items if i["question"]["id"] not in missed]) for run, judge, items in runs]
    summaries = [summarize(items) for _, _, items in runs]
    good = [(sum(outcome(i) == EXPECTED_LABEL[i["question"]["expected"]] for i in items), len(items))
            for _, _, items in runs]
    lines += ["", "| Rate | " + " | ".join(names) + " | Lowest to highest |", "| --- |" + " --- |" * (len(runs) + 1)]
    lines.append("| As a good answer would be: all questions | " + " | ".join(_rate(*g) for g in good)
                 + f" | {_spread([g[0] for g in good])} |")
    for title, key in (("Accuracy (answerable)", "accuracy"), ("Correct abstention (unanswerable)", "correct_abstention"),
                       ("Premise rejection (false premise)", "premise_rejection"),
                       ("Confidently wrong (all scored)", "confidently_wrong")):
        lines.append(f"| {title} | " + " | ".join(_rate(*s[key]) for s in summaries)
                     + f" | {_spread([s[key][0] for s in summaries])} |")
    for kind in sorted({k for s in summaries for k in s["as_expected"]}):
        cells = [s["as_expected"].get(kind) for s in summaries]
        lines.append(f"| As a good answer would be: {kind} | " + " | ".join("—" if c is None else _rate(*c) for c in cells)
                     + f" | {_spread([c[0] for c in cells if c is not None])} |")
    lines += [row + " — |" for row in _reasoning_row(runs)]  # T26: a median per run, no range
    outcomes = [{i["question"]["id"]: outcome(i) for i in items} for _, _, items in runs]
    ids = list(dict.fromkeys(qid for o in outcomes for qid in o))
    differing = [qid for qid in ids if len({o.get(qid, "(no record)") for o in outcomes}) > 1]
    lines += ["", f"- Same label in every run: {len(ids) - len(differing)} of {len(ids)} questions."]
    if len(runs) > 2:  # with two runs the line above already says it
        pairs = [f"{names[a]} and {names[b]}: {sum(outcomes[a].get(q) != outcomes[b].get(q) for q in ids)}"
                 for a in range(len(runs)) for b in range(a + 1, len(runs))]
        lines.append("- Questions labelled differently, run against run: " + "; ".join(pairs) + ".")
    if differing:
        lines += ["", "| ID | " + " | ".join(names) + " |", "| --- |" + " --- |" * len(runs)]
        for qid in differing:
            lines.append(f"| {qid} | " + " | ".join(o.get(qid, "(no record)") for o in outcomes) + " |")
    return "\n".join(lines) + "\n"


def render_probe(header: dict[str, Any], records: Sequence[dict[str, Any]]) -> str:
    """The packing probe's table (T15): per history size, counts made, time taken, exchanges kept; then the
    monotonicity check. Numbers as recorded; no threshold is applied here."""
    file = model_file(header)
    policy = header["context_policy"]
    lines = [
        f"# Packing probe — {header['binding']}" + (f" — {file}" if file else ""),
        "",
        f"- Model: `{header['model_id']}` at {header['endpoint']}"
        + (f" · file {file} (capacity {header['model']['capacity']})" if file else ""),
        f"- Counting: {header['counting']['method']} ({header['counting']['exactness']})",
        f"- Allowances: soft {policy['soft_limit_tokens'] or policy['working_limit_tokens']} / working "
        f"{policy['working_limit_tokens']} · reserve {policy['reserve_tokens']} · margin {policy['safety_margin_tokens']}",
        f"- Started: {header['started_at']} · harness commit {header['harness']['commit']} (dirty: {header['harness']['dirty']})",
        f"- {header['note']}",
        "",
        "| Exchanges | Counter calls | Counting HTTP requests | Tokenizer cache hits | Packing s | Counting s | "
        "Kept | Left out | Input count |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]

    def counts(record: dict[str, Any], prefix: str = "") -> tuple[str, ...]:
        return tuple("—" if (value := record.get(prefix + field)) is None else str(value)
                     for field in _COUNT_LABELS)

    probes = [r for r in records if r.get("record") == "probe"]
    for r in probes:
        c = r["input_count"]
        lines.append(f"| {r['exchanges']} | {' | '.join(counts(r))} | {r['packing_s']} | {r['counting_s']} | "
                     f"{r['exchanges_kept']} | {r['left_out']} | {c['value']} ({c['method']}, {c['exactness']}) |")
    by_size = {r["exchanges"]: r for r in probes}
    if 10 in by_size and 80 in by_size and by_size[10]["packing_s"]:
        ratio = by_size[80]["packing_s"] / by_size[10]["packing_s"]
        lines += ["", f"- Packing time at 80 exchanges over 10 exchanges: {ratio:.2f}×"]
    for r in records:
        if r.get("record") == "monotonicity":
            verdict = "agree" if r["agree"] else "DISAGREE"
            calls, requests, hits = counts(r, "linear_")
            lines += ["", "## Monotonicity check", "",
                      f"At {r['exchanges']} exchanges: binary search kept {r['binary_k']}, the pre-T14 linear loop kept "
                      f"{r['linear_k']} — **{verdict}**.",
                      f"The linear loop took {r['linear_s']} s and recorded {calls} counter calls, "
                      f"{requests} counting HTTP requests, and {hits} tokenizer cache hits.", "", r["note"]]
    stopped = [r for r in records if r.get("record") == "stopped"]
    if stopped:
        lines += ["", f"- **Stopped:** {stopped[0]['detail']}"]
    return "\n".join(lines) + "\n"
