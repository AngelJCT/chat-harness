"""T40: opt-in local T37/T39 diagnostics, with synthetic evidence and stores.

Only the model adapter uses real HTTP. Counts keep their native exactness;
this runner does not import counting qualifications from a personal store.
Mechanism checks are not answer-quality verdicts. Interrupted runs remain
reviewable, and no prior run or saved configuration is overwritten.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict, replace
from pathlib import Path
from typing import Callable
from unittest.mock import patch

import httpx

from chat_harness.attachment import read_attachment
from chat_harness.config import Binding, ContextSettings
from chat_harness.context import pack_context
from chat_harness.controller import Controller
from chat_harness.domain import AttemptCeilingReached, ConfigError, HarnessError, Message, Role, new_id
from chat_harness.evaluation.counting import CountingProbe
from chat_harness.evaluation.diagnostic_sources import AS_OF, LARGE, MODIFIED, OTHER, PAGE, QUESTIONS, Sources
from chat_harness.evaluation.records import (
    JsonlWriter, attempt_fields, count_to_dict, harness_revision, identity_fields, launch_fields, seconds,
)
from chat_harness.evaluation.run import TIMING_NOTE, _generate, harness_fields
from chat_harness.policy import destination_of
from chat_harness.providers import make_adapter
from chat_harness.providers.llama_server import METHOD, LlamaServerAdapter
from chat_harness.search.pipeline import WebTurn
from chat_harness.search.routing import WebMode, route, skipped
from chat_harness.storage.store import ConversationStore


def validate_binding(binding: Binding) -> None:
    """Before probing, loading, reading any store or creating an adapter."""
    if not destination_of(binding).local or not binding.detects:
        raise ConfigError("diagnose requires a detecting llama-server binding with loopback URLs only")
    chat, native = httpx.URL(binding.connection.base_url), httpx.URL(binding.llama_server.base_url)
    if (chat.scheme, chat.host, chat.port) != (native.scheme, native.host, native.port):
        raise ConfigError("diagnose requires generation and native counting on the same loopback origin")
    if binding.execution.evidence_limit_tokens is None:
        raise ConfigError("diagnose requires execution.evidence_limit_tokens")
    if binding.execution.max_attempts_per_turn != 2:
        raise ConfigError("diagnose requires the frozen two-attempt ceiling (initial answer and one retry)")
    binding.check_limits()


class DiagnosticStopped(HarnessError):
    pass


@contextmanager
def observe(adapter: LlamaServerAdapter):
    """Observe real HTTP dispatches, including failures; never record headers/credentials."""
    requests: list[dict] = []
    original = adapter._client

    async def sent(request: httpx.Request) -> None:
        entry = {"method": request.method, "path": request.url.path}
        if request.url.path.endswith("/chat/completions"):
            entry["body"] = json.loads(request.content)
        requests.append(entry)

    def client():
        http = original()
        http.event_hooks["request"].append(sent)
        return http

    probe = CountingProbe(adapter)
    with patch.object(adapter, "_client", client), patch.object(adapter, "count_input", probe):
        yield requests, probe


class Session:
    def __init__(self, controller, requests, probe, sources):
        self.controller, self.requests, self.probe, self.sources = controller, requests, probe, sources
        self.adapter = controller.adapter(controller.default_binding)

    def start(self):
        self.probe.reset()
        self.mark = len(self.requests)
        self.source_mark = self.sources.snapshot()
        self.started = time.monotonic()

    def fields(self):
        requests = self.requests[self.mark:]
        return {**self.probe.fields(), "model_http_requests": len(requests), "model_requests": requests,
                **self.sources.traffic(self.source_mark), "wall_time_s": seconds(self.started, time.monotonic())}


class DiagnosticRun:
    def __init__(self, binding: Binding, folder: Path, out: JsonlWriter, make: Callable, echo: Callable,
                 expected_model: str | None):
        self.binding, self.folder, self.out, self.make, self.echo = binding, folder, out, make, echo
        self.identity = None
        self.expected_model = expected_model
        self.records: list[dict] = []

    def write(self, record: dict):
        self.records.append(record)
        self.out.write(record)
        if "checks" in record:
            failed = [key for key, passed in record["checks"].items() if not passed]
            self.echo(f"{record['case']}: " + ("FAIL: " + ", ".join(failed) if failed else "mechanism checks passed"))
        return record

    def same_model(self, adapter):
        if self.expected_model is not None and (adapter.identity is None or adapter.identity.model_path != self.expected_model):
            raise DiagnosticStopped("llama-server does not report the requested model file")
        if self.identity is None:
            self.identity = adapter.identity
        if adapter.identity is None or not adapter.identity.serves(self.identity):
            raise DiagnosticStopped("model, runtime, template or slot capacity changed; start a new diagnostic run")

    @asynccontextmanager
    async def session(self, name, sources, *, fit="stop", allowance=None, database=None, **web):
        binding = self.binding
        if allowance is not None:
            binding = binding.model_copy(update={"execution": binding.execution.model_copy(
                update={"evidence_limit_tokens": allowance})})
        database = database or self.folder / f"{name}.db"
        with ConversationStore.open(database, synthetic=True) as store:
            pipeline = sources.pipeline(**web)
            controller = Controller(store, {binding.name: binding}, default_binding=binding.name,
                                    make=self.make, web=pipeline, source_guards=True,
                                    context=ContextSettings(evidence_fit=fit))
            adapter = controller.adapter(binding.name)
            if not isinstance(adapter, LlamaServerAdapter):
                raise ConfigError("diagnose needs the llama-server native counter")
            try:
                with observe(adapter) as (requests, probe):
                    session = Session(controller, requests, probe, sources)
                    session.start()
                    try:
                        await controller.prepare(binding.name)
                        self.same_model(adapter)
                    finally:
                        self.write({"record": "preparation", "case": name, "database": str(database),
                                    "model": identity_fields(adapter.identity),
                                    "launch": launch_fields(adapter.last_props), "notes": adapter.notes,
                                    "counting_basis": adapter.counting_basis,
                                    "context_policy": asdict(adapter.binding.context_policy())
                                        if adapter.identity and adapter.unfit is None else None,
                                    "web": pipeline.settings.model_dump(mode="json", exclude={"api_key_env"}),
                                    "context": controller.context.model_dump(mode="json"), **session.fields()})
                    yield session
            finally:
                await controller.shutdown()

    async def turn(self, session, case, question, *, generate, expected=None, retry=None):
        controller, adapter = session.controller, session.adapter
        store = controller.store
        conversation = retry or store.create_conversation(memory_enabled=False, web_mode="auto").id
        session.start()
        turn = None
        prior_attempts = 0
        record = {"record": "turn", "case": case, "question": question, "retry": retry is not None,
                  "conversation_id": conversation, "answer_review": "not generated"}
        try:
            turn = (await controller.retry_turn(conversation) if retry else
                    await controller.new_turn(conversation, question, self.binding.name))
            prior_attempts = store.get_turn(turn.turn_id).attempts
            self.same_model(adapter)
            pack = turn.context
            stored = store.turn_sources(turn.turn_id)
            messages = [{"role": m.role.value, "content": m.content} for m in pack.messages]
            record.update({"turn_id": turn.turn_id, "messages": messages,
                           "input": count_to_dict(pack.input_count), "policy": asdict(pack.policy),
                           "sources": [{"alias": s.alias, **asdict(s.passage)} for s in stored],
                           "candidates": [asdict(p) for p in pack.web.candidates],
                           "passed_over": pack.passed_over, "from_sources": pack.from_sources,
                           "label": pack.label(), "admission_s": seconds(session.started, time.monotonic()),
                           "fetches": [{"url": f.url, "status": f.status, "replacement": f.replacement}
                                       for f in pack.web.fetches]})
            record["checks"] = {
                "admission_bound": pack.input_count.value is not None and
                    pack.input_count.value <= pack.policy.hard_input_allowance,
                "stored_passages_match": [s.passage for s in stored] == list(pack.evidence),
                "contiguous_aliases": [s.alias for s in stored] == [f"S{i}" for i in range(1, len(stored) + 1)],
                "native_count": pack.input_count.method == METHOD,
                "evidence_within_soft_allowance": not pack.evidence or
                    pack.input_count.value <= pack.policy.soft_input_allowance,
            }
            if pack.input_count.method != METHOD:
                raise DiagnosticStopped("native counting unavailable; this diagnostic cannot use the byte-estimate fallback")
            if generate:
                result, timing = await _generate(turn.dispatch())
                record.update({**attempt_fields(result), **timing, "answer_review": "pending human review",
                               "harness": harness_fields(store, turn, result),
                               "answer_observations": {"expected_literal": expected,
                                   "contains_expected_literal": None if expected is None else expected in result.text,
                                   "literal_in_admitted_sources": None if expected is None else
                                       any(expected in p.text for p in pack.evidence),
                                   "contains_S1_marker": "[S1]" in result.text,
                                   "note": "literal observations only; not correctness or citation-entailment judgments"}})
                record["checks"]["generation_completed"] = str(result.status) == "completed"
                record["checks"]["visible_answer"] = result.has_answer
            record["attempts_used"] = store.get_turn(turn.turn_id).attempts
            record["attempt_ceiling"] = store.get_turn(turn.turn_id).budget.max_attempts
            record["checks"]["attempt_ceiling"] = record["attempts_used"] <= record["attempt_ceiling"]
            await adapter.refresh()  # also detect a switch during the final generation of a run
            self.same_model(adapter)
        except HarnessError as exc:
            record.setdefault("checks", {})["turn_completed"] = False
            record["error"] = str(exc)
            raise
        finally:
            if turn is not None:
                controller.release(turn)
                record["generative_attempts"] = store.get_turn(turn.turn_id).attempts - prior_attempts
            else:
                record["generative_attempts"] = 0
            fields = session.fields()
            dispatched = [r["body"] for r in fields["model_requests"] if "body" in r]
            record["dispatches"] = len(dispatched)
            if "messages" in record:
                record["checks"]["dispatched_messages_match"] = all(b["messages"] == record["messages"] for b in dispatched)
                record["checks"]["dispatch_count"] = len(dispatched) == int(generate)
            record.update(fields)
            self.write(record)
        return record

    async def fresh(self, language, repetition, *, case="changed", generate=True):
        question = QUESTIONS[language]["plain" if case == "nonfresh" else "fresh"]
        for form in ("cached", "recheck"):
            name = f"r{repetition}-T37-{language}-{case}-{form}"
            sources = Sources(case, language)
            async with self.session(name, sources, fresh_pages=form) as session:
                first = await self.turn(session, name + "-warm", question, generate=generate, expected="4.1")
                sources.advance()
                if case == "offline":
                    pipeline = session.controller.web
                    pipeline.apply(pipeline.settings.model_copy(update={"enabled": False}))
                second = await self.turn(session, name + "-check", question, generate=generate,
                                         expected="4.2" if case == "changed" else "4.1")
                target = OTHER if case == "second_search" else PAGE
                sent = [s for s in second["sources"] if s["url"] == target]
                changes = case in ("changed", "replacement", "second_search") and form == "recheck"
                version = "4.2" if changes else "4.1"
                searches = 0 if case in ("nonfresh", "offline") else 2 if case == "second_search" else 1
                checks = {"warm_fixture_present": any("4.1" in s["text"] for s in first["sources"]),
                          "fresh_route_control": second["fixture_search_dispatches"] == searches,
                          "expected_evidence": bool(sent) and all(version in s["text"] for s in sent),
                          "page_requests": second["fixture_page_dispatches"] == (
                              0 if case in ("nonfresh", "offline") else
                              (2 if form == "recheck" else 1) if case == "replacement" else
                              (2 if form == "recheck" else 0) if case == "second_search" else
                              int(form == "recheck"))}
                if case == "offline":
                    checks["expected_evidence"] = not second["sources"]
                    before = sources.snapshot()
                    refused = await session.controller.web.fetcher.fetch_all([PAGE, OTHER], recheck=True)
                    checks["offline_refuses_cached_and_uncached"] = (
                        sources.snapshot() == before and all(f.status == "refused" and f.body is None for f in refused))
                if form == "recheck" and case in ("etag", "last_modified"):
                    request = next(iter(second["fixture_page_requests"]), {})
                    checks["conditional_request"] = (request.get("if_none_match") == '"4.1"' if case == "etag" else
                                                     request.get("if_modified_since") == MODIFIED)
                    checks["original_fetch_time"] = bool(sent and first["sources"]) and (
                        sent[0]["fetched_at"] == first["sources"][0]["fetched_at"])
                    checks["revalidated"] = any(f["url"] == target and f["status"] == "revalidated"
                                                for f in second["fetches"])
                if form == "recheck" and case == "failed":
                    checks["stale_fallback"] = bool(sent) and all(s["stale"] for s in sent)
                    checks["stale_label"] = "rechecking it failed" in second["messages"][-1]["content"]
                self.write({"record": "comparison", "case": name, "checks": checks,
                            "turns": [first["turn_id"], second["turn_id"]]})

    async def calibrate(self, session, name, question, web):
        """Count complete rendered requests; never infer model tokens from fixture word counts."""
        session.start()
        variants = {"required": (), "first": (web.candidates[0],), "later": (web.candidates[1],)}
        counts, messages = {}, {}
        for key, passages in variants.items():
            payload = (Message(Role.USER, question + "\n\n" + web.block(
                passages, why_none="no passage fit the evidence allowance")),)
            messages[key] = [{"role": m.role.value, "content": m.content} for m in payload]
            counts[key] = await session.adapter.count_input(payload)
        valid = all(c.method == METHOD and c.value is not None for c in counts.values())
        allowance = None
        if valid:
            small = counts["later"].value - counts["required"].value
            large = counts["first"].value - counts["required"].value
            allowance = min(session.adapter.binding.execution.evidence_limit_tokens, max(1, (small + large) // 2))
            valid = (small <= allowance < large and counts["later"].value <=
                     session.adapter.binding.context_policy().soft_input_allowance)
        self.write({"record": "calibration", "case": name, "counts": {k: count_to_dict(v) for k, v in counts.items()},
                    "messages": messages, "evidence_allowance": allowance, "checks": {"native_gap_found": valid},
                    **session.fields()})
        if not valid:
            raise DiagnosticStopped("could not establish a native-counted oversized-first/later-fit gap within the configured limits")
        return allowance

    async def evidence(self, language, repetition):
        name = f"r{repetition}-T39-{language}"
        question = QUESTIONS[language]["fit"]
        sources = Sources("fit", language)
        async with self.session(name + "-calibration", sources) as session:
            session.start()
            web = await session.controller.web.run(route(question, WebMode.AUTO, max_query_chars=400), question, as_of=AS_OF)
            self.write({"record": "fixture_setup", "case": name, **session.fields()})
            if len(web.candidates) != 2 or [p.url for p in web.candidates] != [LARGE, PAGE]:
                raise DiagnosticStopped("the controlled T39 candidate order was not constructed")
            allowance = await self.calibrate(session, name, question, web)
            await self.pack_controls(session, name, question, web, allowance)
        for form in ("stop", "pass_over"):
            arm = name + "-" + form
            sources = Sources("fit", language)
            async with self.session(arm, sources, fit=form, allowance=allowance) as session:
                record = await self.turn(session, arm, question, generate=True, expected="40 Nm")
                self.write({"record": "comparison", "case": arm, "checks": {
                    "expected_selection": ([s["url"] for s in record["sources"]] == ([PAGE] if form == "pass_over" else [])),
                    "pass_over_exercised": record["passed_over"] == int(form == "pass_over"),
                }})
            if form == "pass_over":
                # A new controller, adapter, pipeline and SQLite connection. Only the admitted sources survive.
                async with self.session(arm + "-restart", Sources("fit", language), allowance=allowance,
                                        database=self.folder / f"{arm}.db") as session:
                    retried = await self.turn(session, arm + "-retry-under-stop", question, generate=True,
                                              expected="40 Nm", retry=record["conversation_id"])
                    session.start()
                    refused = False
                    try:
                        extra = await session.controller.retry_turn(record["conversation_id"])
                    except AttemptCeilingReached:
                        refused = True
                    else:
                        session.controller.release(extra)  # never dispatch a third attempt to test the ceiling
                    self.write({"record": "retry_control", "case": arm + "-retry", "checks": {
                        "same_admitted_messages": retried["messages"] == record["messages"],
                        "same_sources": retried["sources"] == record["sources"],
                        "no_retrieval": retried["fixture_search_dispatches"] == retried["fixture_page_dispatches"] == 0,
                        "two_attempts": retried["attempts_used"] == 2,
                        "third_attempt_refused_without_http": refused and not session.fields()["model_http_requests"],
                    }, **session.fields()})

    async def pack_controls(self, session, name, question, web, allowance):
        policy = replace(session.adapter.binding.context_policy(), evidence_limit_tokens=allowance)

        async def check(case, source, limits, asked, expect, *, attached=False):
            packs = []
            for form in ("stop", "pass_over"):
                session.start()
                control_name = name + "-" + case + "-" + form
                try:
                    pack = await pack_context(session.adapter.count_input, limits, system=None, history=(), current=asked,
                                              web=source, evidence_fit=form,
                                              coverage_trigger="no_passages" if attached else "off")
                except HarnessError as exc:
                    self.write({"record": "packing_control", "case": control_name, "error": str(exc),
                                "checks": {"packing_completed": False}, **session.fields()})
                    raise
                packs.append(pack)
                self.write({"record": "packing_control", "case": control_name,
                            "messages": [{"role": m.role.value, "content": m.content} for m in pack.messages],
                            "input": count_to_dict(pack.input_count), "policy": asdict(limits),
                            "passages": [asdict(p) for p in pack.evidence], "passed_over": pack.passed_over,
                            "whole_file": pack.whole_file, "label": pack.label(),
                            "checks": {"expected_selection": len(pack.evidence) == expect[form],
                                       "admission_bound": pack.input_count.value <= limits.hard_input_allowance,
                                       "native_count": pack.input_count.method == METHOD,
                                       "attachment_exemption": not attached or pack.trigger is None}, **session.fields()})
            return packs

        await check("all-fit", replace(web, candidates=(web.candidates[1],)), policy, question,
                    {"stop": 1, "pass_over": 1})
        await check("none-fit", replace(web, candidates=(web.candidates[0],)), policy, question,
                    {"stop": 0, "pass_over": 0})
        for whole in (True, False):
            large = "Zorblat assembly instructions." if whole else "Zorblat archive " + "archived-record " * 128
            data = f"# First\n\n{large}\n\n# Second\n\nThe zorblat gasket torque is 40 Nm.\n".encode()
            file = read_attachment("synthetic.md", data, passage_words=250, max_bytes=100_000)
            source = WebTurn(skipped(WebMode.OFF, "a synthetic file is attached"), AS_OF, "UTC",
                             sources=(file.source,), candidates=file.source.passages,
                             attached=file.source.passages, attachment=file.info)
            asked = "Summarize this for Zanzibarite"  # missing anchor: attached files must remain exempt from D29
            if whole:
                # The full file must win even when its first section is outside the ranked pool.
                source = replace(source, candidates=(source.attached[1],))
                limits = session.adapter.binding.context_policy()
            else:
                limit = await self.calibrate(session, name + "-partial-file", asked, source)
                limits = replace(policy, evidence_limit_tokens=limit)
            packs = await check("whole-file" if whole else "partial-file", source, limits, asked,
                                {"stop": 2 if whole else 0, "pass_over": 2 if whole else 1}, attached=True)
            self.write({"record": "comparison", "case": name + ("-whole-file" if whole else "-partial-file"),
                        "checks": {"file_order_and_selection": all(p.evidence == source.attached for p in packs) if whole else
                                   packs[1].evidence == (source.attached[1],),
                                   "whole_file_flag": all(p.whole_file == whole for p in packs)}})


def report(records: list[dict]) -> str:
    summary = records[-1]
    model = summary["model"] or {}
    lines = ["# T37/T39 local diagnostic", "", f"Mechanism/dispatch status: **{summary['status']}**.", "",
             f"Model: {model.get('file', 'unknown')}; build: {model.get('build') or 'unknown'}; "
             f"slot context: {model.get('capacity', 'unknown')}; slots: {model.get('slots', 'unknown')}.",
             f"Sampling: {json.dumps(records[0]['sampling'])}.", "",
             "Synthetic sources and stores. Tavily/page requests below are fixture dispatches, not live traffic.",
             "Native counts retain their exact/estimate labels; this run does not verify counting.",
             "Answer correctness, citation support and stale-copy wording need human review.", "",
             "| Case | Mechanism checks | Fact literal | [S1] marker | First visible text (s) |",
             "| --- | --- | --- | --- | --- |"]
    for r in records:
        if "checks" not in r:
            continue
        failed = [k for k, value in r["checks"].items() if not value]
        obs = r.get("answer_observations", {})
        lines.append(f"| {r['case']} | {'FAIL: ' + ', '.join(failed) if failed else 'pass'} | "
                     f"{obs.get('contains_expected_literal', '—')} | {obs.get('contains_S1_marker', '—')} | "
                     f"{r.get('first_visible_text_s', '—')} |")
    totals = summary["totals"]
    lines += ["", "## Observed work", "", *(f"- {k}: {v}" for k, v in totals.items()), "",
              "Counter calls and their HTTP requests are different quantities. Model HTTP totals also include preparation, "
              "identity refreshes and generation. Launcher health/load probes are outside these adapter totals. "
              "Tokenizer cache hits reuse native tokenization, not model answers.", "",
              "## Answers to review", ""]
    for r in records:
        if "answer_observations" in r:
            lines += [f"### {r['case']}", "", r.get("text") or "(no visible answer)", "",
                      f"Expected fixture literal: {r['answer_observations']['expected_literal']}. "
                      f"Present in admitted passages: {r['answer_observations']['literal_in_admitted_sources']}. "
                      "Check the current source passage and citation; a literal match alone proves nothing.", ""]
    if summary.get("error"):
        lines += ["## Stopped", "", summary["error"], ""]
    lines += ["Full requests, typed counts, model identity, limits and source snapshots: `records.jsonl` and the "
              "synthetic `.db` files beside this report. No settings were saved. This diagnostic does not qualify "
              "either feature for default activation.", ""]
    return "\n".join(lines)


async def run_diagnostics(binding: Binding, out_dir: Path, *, repo_root: Path, repeat: int = 1,
                          expected_model: str | None = None, make: Callable = make_adapter,
                          echo: Callable = print) -> tuple[Path, bool]:
    validate_binding(binding)
    if repeat < 1:
        raise ConfigError("--repeat must be at least 1; it repeats both feature arms")
    folder = out_dir / new_id("t37-t39")
    folder.mkdir(parents=True, exist_ok=False)
    echo(f"Diagnostic artifacts: {folder}")
    with JsonlWriter(folder / "records.jsonl") as out:
        run = DiagnosticRun(binding, folder, out, make, echo, expected_model)
        run.write({"record": "run", "kind": "t37_t39_diagnostic", "run_id": folder.name,
                   "started_at": dt.datetime.now(dt.timezone.utc).isoformat(), "harness": harness_revision(repo_root),
                   "binding": binding.name, "expected_model": expected_model, "repeat": repeat,
                   "sampling": {"temperature": binding.model.temperature, "top_p": binding.model.top_p},
                   "execution": binding.execution.model_dump(mode="json"), "synthetic": True,
                   "provider": "tavily", "search_transport": "fixture", "page_transport": "fixture",
                   "memory": "off", "library": None, "judge": None, "timing_note": TIMING_NOTE,
                   "fixture_time": AS_OF.isoformat(), "note": "fixture cache time/dates are inputs, not measured timings"})
        stopped = None
        try:
            for repetition in range(1, repeat + 1):
                for language in QUESTIONS:
                    await run.fresh(language, repetition)
                    await run.evidence(language, repetition)
            # Admission/counting controls; no additional generative attempts.
            for case in ("etag", "last_modified", "failed", "nonfresh", "replacement", "second_search", "offline"):
                await run.fresh("en", 1, case=case, generate=False)
        except (HarnessError, OSError) as exc:
            stopped = str(exc)
        except BaseException as exc:
            stopped = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            checked = [r for r in run.records if "checks" in r]
            passed = bool(checked) and stopped is None and all(all(r["checks"].values()) for r in checked)
            keys = ("count_calls", "count_http_requests", "tokenizer_cache_hits", "model_http_requests",
                    "fixture_search_dispatches", "fixture_page_dispatches", "generative_attempts", "dispatches")
            totals = {key: sum(r.get(key, 0) for r in run.records) for key in keys}
            run.write({"record": "summary", "status": "stopped" if stopped else "passed" if passed else "failed",
                       "mechanisms_passed": passed, "answer_review": "pending human review", "error": stopped,
                       "totals": totals, "model": identity_fields(run.identity)})
            with (folder / "report.md").open("x", encoding="utf-8") as file:
                file.write(report(run.records))
    echo(f"Diagnostic report: {folder / 'report.md'}")
    return folder / "report.md", passed
