"""The CLI drives the shared contract end to end through a fixture binding and a store."""

from __future__ import annotations

import os

import pytest

from chat_harness import cli
from chat_harness.counting import utf8_bytes_estimate
from chat_harness.domain import Message, Role
from chat_harness.storage.store import ConversationStore
from support import adapter_for, crash_mid_attempt, fake_chat_server, make_binding, make_v1_database, respond, transport

BUSY = (b'{"error": {"message": "busy"}}', 503, {"content-type": "application/json"})


def run(adapter, inputs: list[str]) -> str:
    lines = iter(inputs)
    out: list[str] = []
    with ConversationStore.open(":memory:") as store:
        code = cli.run_chat(
            adapter, store, store.create_conversation().id, read_line=lambda prompt: next(lines, None),
            write=out.append, handle_sigint=False,
        )
    assert code == 0
    return "".join(out)


def test_answer_and_follow_up_through_a_fixture_binding():
    t = transport(fake_chat_server())
    adapter = adapter_for(make_binding(capabilities={"stream_usage": "supported"}), t)

    output = run(adapter, ["hello", "and again", "/quit"])

    assert "assistant> fixture reply 1\n" in output
    assert "assistant> fixture reply 2\n" in output
    assert t.bodies[1]["messages"] == [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "fixture reply 1"},
        {"role": "user", "content": "and again"},
    ]
    assert "usage: input 11 (provider_reported, estimate), output 3 (provider_reported, estimate)" in output
    assert "input counting: estimate" in output
    assert "[warning: the input estimate 9 (utf8_bytes, estimate) was below the 11 input tokens" in output


def test_usage_is_shown_as_unknown_when_not_reported():
    output = run(adapter_for(make_binding(), transport(fake_chat_server())), ["hello"])

    assert "usage: unknown" in output


def test_retry_counts_against_the_ceiling():
    t = transport(lambda r: respond(*BUSY))

    output = run(adapter_for(make_binding(), t), ["question", "/retry", "/retry"])

    assert output.count("[failed: http_status: HTTP 503: busy") == 2
    assert "attempt ceiling reached (2/2)" in output
    assert t.count == 2


def test_retry_with_nothing_to_retry():
    t = transport(fake_chat_server())

    assert "[nothing to retry]" in run(adapter_for(make_binding(), t), ["/retry"])
    assert t.count == 0


def test_unanswered_turn_is_left_out_of_later_requests():
    calls = []

    def handler(request):
        calls.append(request)
        return respond(*BUSY) if len(calls) == 1 else fake_chat_server()(request)

    t = transport(handler)
    run(adapter_for(make_binding(), t), ["lost question", "second question"])

    assert t.bodies[1]["messages"] == [{"role": "user", "content": "second question"}]


# --- through main: database, resume, listing ------------------------------------


LOOPBACK, HOSTED = "http://127.0.0.1:9/v1", "https://hosted.fixture.invalid/v1"  # fixture transports connect to neither
BINDING = (
    '[bindings.{name}.connection]\nbase_url = "{url}"\n'
    "connect_timeout_s = 5\nread_timeout_s = 30\n"
    '[bindings.{name}.model]\nmodel_id = "{model}"\ncontext_limit_tokens = 8192\ncontext_limit_source = "fixture"\n'
    "[bindings.{name}.execution]\nmax_attempts_per_turn = {attempts}\nmax_output_tokens = 64\nattempt_deadline_s = 30\n"
    "working_limit_tokens = 4096\nsafety_margin_tokens = 32\n{soft}"
)


def write_config(path, *bindings: tuple[str, str], attempts: int = 2, soft: int | None = None, hosted=(), urls=None,
                 memory: int | None = None, exemplars: int | None = None):
    """Bindings are local (loopback) unless named in `hosted`, or given a URL in `urls`."""
    soft_line = "" if soft is None else f"soft_limit_tokens = {soft}\n"
    soft_line += "" if memory is None else f"memory_limit_tokens = {memory}\n"
    soft_line += "" if exemplars is None else f"exemplar_limit_tokens = {exemplars}\n"
    url = lambda name: (urls or {}).get(name) or (HOSTED if name in hosted else LOOPBACK)
    path.write_text("".join(
        BINDING.format(name=name, model=model, attempts=attempts, soft=soft_line, url=url(name))
        for name, model in bindings
    ))
    return str(path)


@pytest.fixture
def session(tmp_path, monkeypatch, capsys):
    """Runs `main` with scripted input; every adapter it builds uses the same fixture transport."""
    state = {"transport": transport(fake_chat_server()), "db": str(tmp_path / "chat.db")}
    monkeypatch.setattr(cli, "make_adapter", lambda binding: adapter_for(binding, state["transport"]))

    def main(inputs: list[str], *args: str) -> tuple[int, str, str]:
        lines = iter(inputs)
        monkeypatch.setattr(cli, "_read_line", lambda prompt: next(lines, None))
        code = cli.main(["chat", "--db", state["db"], *args])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    state["main"] = main
    return state


def test_a_restarted_session_resumes_with_the_full_history(tmp_path, session):
    config = write_config(tmp_path / "c.toml", ("local", "m"))
    session["main"](["first", "second"], "--config", config, "--system", "be brief")

    code, out, _ = session["main"](["third"], "--config", config, "--resume", "last")

    assert code == 0
    assert "[resumed: 2 answered turns; last 2 shown]" in out
    assert "assistant> fixture reply 2\n" in out
    assert session["transport"].bodies[-1]["messages"] == [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "fixture reply 1"},
        {"role": "user", "content": "second"},
        {"role": "assistant", "content": "fixture reply 2"},
        {"role": "user", "content": "third"},
    ]


def test_retry_after_a_restart_continues_the_turns_ceiling(tmp_path, session):
    session["transport"] = transport(lambda r: respond(*BUSY))
    session["main"](["question"], "--config", write_config(tmp_path / "a.toml", ("local", "m")))

    # The config now allows more attempts; the stored turn keeps the budget it was admitted with.
    raised = write_config(tmp_path / "b.toml", ("local", "m"), attempts=5)
    _, out, _ = session["main"](["/retry", "/retry"], "--config", raised, "--resume", "last")

    assert "attempt 2/2" in out
    assert "attempt ceiling reached (2/2)" in out
    assert session["transport"].count == 2


def test_resuming_on_a_host_without_a_grant_asks_and_sends_nothing_on_no(tmp_path, session):
    config = write_config(tmp_path / "c.toml", ("local", "m"), ("hosted", "m"), hosted={"hosted"})
    session["main"](["private question"], "--config", config, "--binding", "local")
    sent = session["transport"].count

    code, out, _ = session["main"](["n", "more"], "--config", config, "--binding", "hosted", "--resume", "last")

    assert code == 2
    assert "has 1 stored turn not granted for hosted.fixture.invalid" in out
    assert "[not granted; nothing was sent]" in out
    assert session["transport"].count == sent


def test_one_conversation_moves_local_to_hosted_and_back(tmp_path, session):
    config = write_config(tmp_path / "c.toml", ("local", "m"), ("hosted", "m"), hosted={"hosted"})
    session["main"](["first"], "--config", config, "--binding", "local")

    _, out, _ = session["main"](["y", "second"], "--config", config, "--binding", "hosted", "--resume", "last")
    assert "[granted hosted.fixture.invalid for this conversation]" in out
    assert "destination: hosted.fixture.invalid" in out
    _, out, _ = session["main"](["third"], "--config", config, "--binding", "hosted", "--resume", "last")
    assert "not granted" not in out  # the grant is stored with the conversation
    _, out, _ = session["main"](["fourth"], "--config", config, "--binding", "local", "--resume", "last")
    assert "not granted" not in out  # hosted to local is always allowed

    users = [[m["content"] for m in body["messages"] if m["role"] == "user"] for body in session["transport"].bodies]
    assert users == [["first"], ["first", "second"], ["first", "second", "third"], ["first", "second", "third", "fourth"]]
    with ConversationStore.open(session["db"]) as store:
        conversation = store.latest_conversation().id
        assert [t.destination for t in store.turns(conversation)] == ["local", "hosted.fixture.invalid",
                                                                       "hosted.fixture.invalid", "local"]
        [grant] = store.grants(conversation)
        assert (grant.host, grant.granted_by) == ("hosted.fixture.invalid", "user")


def test_retry_on_a_changed_model_is_refused(tmp_path, session):
    session["transport"] = transport(lambda r: respond(*BUSY))
    session["main"](["question"], "--config", write_config(tmp_path / "a.toml", ("local", "model-a")))

    changed = write_config(tmp_path / "b.toml", ("local", "model-b"))
    _, out, _ = session["main"](["/retry"], "--config", changed, "--resume", "last")

    assert "can only be retried there" in out
    assert session["transport"].count == 1


@pytest.mark.skipif(os.name != "posix", reason="POSIX process checks")
def test_resume_offers_to_rerun_a_turn_whose_session_died(tmp_path, session):
    crash_mid_attempt(session["db"])  # on support.make_binding's fixture host
    config = write_config(tmp_path / "c.toml", ("fixture", "fixture-model"), urls={"fixture": "http://fixture.invalid/v1"})

    code, out, _ = session["main"](["/retry", "/retry"], "--config", config, "--resume", "last")

    assert code == 0
    assert (
        "[unanswered: 'question' · its last attempt was abandoned when its session ended · "
        "/retry runs it again as attempt 2/2]"
    ) in out
    assert "assistant> fixture reply 1\n[completed" in out
    assert "attempt ceiling reached (2/2)" in out


def test_a_completion_with_no_text_is_labeled_and_offered_for_retry(tmp_path, session):
    """T14: the CLI says the attempt completed with no answer text, and resume offers /retry."""
    from support import chunk, sse

    config = write_config(tmp_path / "c.toml", ("local", "m"))
    session["transport"] = transport(lambda r: respond(sse(chunk(reasoning_content="..."), chunk(finish="length"), "[DONE]")))
    _, out, _ = session["main"](["question"], "--config", config)
    assert "[completed · no answer text · finish: length" in out

    _, resumed, _ = session["main"]([], "--config", config, "--resume", "last")
    assert ("[unanswered: 'question' · its last attempt completed with no answer text · "
            "/retry runs it again as attempt 2/2]") in resumed


def test_resume_says_when_an_unanswered_turn_has_no_attempts_left(tmp_path, session):
    config = write_config(tmp_path / "c.toml", ("local", "m"))
    session["transport"] = transport(lambda r: respond(*BUSY))
    session["main"](["question", "/retry"], "--config", config)

    _, out, _ = session["main"]([], "--config", config, "--resume", "last")

    assert "its last attempt failed · its attempts are spent (2/2); send a new message]" in out


def test_resume_errors_exit_cleanly(tmp_path, session):
    config = write_config(tmp_path / "c.toml", ("local", "m"))
    session["main"]([], "--config", config)

    code, _, err = session["main"]([], "--config", config, "--resume", "conv_missing")
    assert (code, "no stored conversation 'conv_missing'" in err) == (2, True)

    code, _, err = session["main"]([], "--config", config, "--resume", "last", "--system", "new")
    assert (code, "--system applies to a new conversation" in err) == (2, True)


def test_conversations_are_listed(tmp_path, session, capsys):
    config = write_config(tmp_path / "c.toml", ("local", "m"))
    session["main"](["What is the capital of Peru?\nsecond line"], "--config", config)

    assert cli.main(["conversations", "--db", session["db"]]) == 0
    out = capsys.readouterr().out
    assert "1/1 answered  web auto  What is the capital of Peru?" in out
    assert "second line" not in out


def test_api_only_startup_needs_no_local_runtime(tmp_path, monkeypatch):
    config = tmp_path / "hosted.toml"
    config.write_text(
        '[bindings.api.connection]\nbase_url = "https://api.example.invalid/v1"\napi_key_env = "FIXTURE_API_KEY"\n'
        "connect_timeout_s = 5\nread_timeout_s = 30\n"
        '[bindings.api.model]\nmodel_id = "some/model"\ncontext_limit_tokens = 8192\ncontext_limit_source = "fixture"\n'
        "[bindings.api.execution]\nmax_attempts_per_turn = 2\nmax_output_tokens = 64\nattempt_deadline_s = 30\n"
        "working_limit_tokens = 4096\nsafety_margin_tokens = 32\n"
    )
    monkeypatch.setenv("FIXTURE_API_KEY", "fixture-value")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr("builtins.input", lambda prompt: (_ for _ in ()).throw(EOFError))

    assert cli.main(["chat", "--config", str(config)]) == 0
    assert (tmp_path / "data" / "chat-harness" / "chat.db").is_file()  # default store, outside the repo


def test_startup_errors_are_reported_without_a_traceback(tmp_path, capsys):
    assert cli.main(["chat", "--config", str(tmp_path / "missing.toml")]) == 2
    assert "config file not found" in capsys.readouterr().err


# --- context admission (T6) -----------------------------------------------------------


def body_estimate(body: dict) -> int:
    return utf8_bytes_estimate([Message(Role(m["role"]), m["content"]) for m in body["messages"]]).value


def test_older_exchanges_leave_first_and_every_request_fits_its_limits():
    # Soft input allowance: 196 - reserve 64 - margin 32 = 100 bytes of estimate.
    t = transport(fake_chat_server())
    adapter = adapter_for(make_binding(execution={"soft_limit_tokens": 196}), t)

    output = run(adapter, ["q one", "q two", "q three", "q four", "q five"])

    for body in t.bodies:
        assert body_estimate(body) + 64 + 32 <= 196
    assert [m["content"] for m in t.bodies[-1]["messages"] if m["role"] == "user"] == ["q three", "q four", "q five"]
    assert "2 older exchanges left out" in output
    assert "(utf8_bytes, estimate) of 4000 input allowance" in output


def test_a_message_that_cannot_fit_is_not_stored_or_sent(tmp_path):
    t = transport(fake_chat_server())
    adapter = adapter_for(make_binding(), t)
    lines = iter(["x" * 5000, "short"])
    out: list[str] = []
    with ConversationStore.open(tmp_path / "chat.db") as store:
        conversation_id = store.create_conversation().id
        cli.run_chat(adapter, store, conversation_id, read_line=lambda p: next(lines, None), write=out.append,
                     handle_sigint=False)

        [summary] = store.list_conversations()
        assert (summary.turns, summary.title) == (1, "short")
    output = "".join(out)
    assert "[not sent: this message needs 5004 (utf8_bytes, estimate)" in output
    assert t.count == 1 and t.bodies[0]["messages"] == [{"role": "user", "content": "short"}]


def test_text_reaches_the_provider_byte_for_byte():
    t = transport(fake_chat_server())
    text = "¿Cuál es la capital? 東京 \t trailing  "

    run(adapter_for(make_binding(), t), [text])

    assert t.bodies[0]["messages"][-1]["content"] == text


def test_a_retry_after_a_restart_packs_with_the_turns_own_limits(tmp_path, session):
    server = fake_chat_server()
    session["transport"] = transport(lambda r: respond(*BUSY) if b'"third"' in r.content else server(r))
    session["main"](["first", "second", "third"], "--config", write_config(tmp_path / "a.toml", ("local", "m")))

    tighter = write_config(tmp_path / "b.toml", ("local", "m"), soft=156)  # soft input allowance 60
    session["transport"] = transport(server)
    session["main"](["/retry", "fourth"], "--config", tighter, "--resume", "last")

    retried, fourth = session["transport"].bodies
    users = lambda body: [m["content"] for m in body["messages"] if m["role"] == "user"]
    assert users(retried) == ["first", "second", "third"]  # admitted before the change: nothing left out
    assert users(fourth) == ["third", "fourth"]  # a new turn follows the new limits


def test_a_turn_stored_before_context_admission_cannot_be_retried(tmp_path, session):
    make_v1_database(session["db"])
    config = write_config(tmp_path / "c.toml", ("local", "m"))

    code, out, _ = session["main"](["/retry", "new question"], "--config", config, "--resume", "conv_v1")

    assert code == 0
    assert "stored before context admission (T6) and cannot be retried" in out
    assert session["transport"].bodies[0]["messages"] == [
        {"role": "user", "content": "old question"},
        {"role": "assistant", "content": "old answer"},
        {"role": "user", "content": "new question"},
    ]


def test_chat_refuses_to_start_without_context_limits(tmp_path, session):
    config = tmp_path / "bare.toml"
    config.write_text(
        '[bindings.local.connection]\nbase_url = "http://fixture.invalid/v1"\nconnect_timeout_s = 5\nread_timeout_s = 30\n'
        '[bindings.local.model]\nmodel_id = "m"\n'
        "[bindings.local.execution]\nmax_attempts_per_turn = 2\nmax_output_tokens = 64\nattempt_deadline_s = 30\n"
    )

    code, _, err = session["main"](["hello"], "--config", str(config))

    assert code == 2
    assert "has no context limits" in err and session["transport"].count == 0


# --- memory (T9) ---------------------------------------------------------------------------


def last_user(session) -> str:
    return [m["content"] for m in session["transport"].bodies[-1]["messages"] if m["role"] == "user"][-1]


def short_id(out: str) -> str:
    return out.split("[remembered ", 1)[1].split(" ", 1)[0]


def test_remember_restart_recall_correct_and_forget_from_the_cli(tmp_path, session):
    config = write_config(tmp_path / "c.toml", ("local", "m"), memory=512)
    _, out, _ = session["main"](["/remember My laptop has 24 GB of unified memory", "/memory"], "--config", config)
    mem = short_id(out)
    assert f"[remembered {mem} · General · revision 1]" in out
    assert f"[1 note in scope (General)]\n  {mem} r1 · General · note · My laptop has 24 GB" in out
    assert "memory: on · scope General · memory allowance 512" in out

    _, out, _ = session["main"](["How much memory does my laptop have?"], "--config", config)
    assert "24 GB" in last_user(session) and f"memory: {mem} r1" in out

    _, out, _ = session["main"]([f"/edit {mem} My laptop has 36 GB of unified memory"], "--config", config)
    assert f"[{mem} is now revision 2]" in out
    session["main"](["How much memory does my laptop have?"], "--config", config)
    assert "36 GB" in last_user(session) and "24 GB" not in last_user(session)

    _, out, _ = session["main"]([f"/forget {mem}", f"/forget {mem}", "How much memory does my laptop have?"],
                                "--config", config)
    assert f"[forgot {mem}" in out and "[memory " in out and "was forgotten]" in out
    assert "GB" not in last_user(session) and "memory: none matched" in out


def test_correct_and_mark_good_from_the_cli(tmp_path, session):
    config = write_config(tmp_path / "c.toml", ("local", "m"), memory=2048, exemplars=1024)
    _, out, _ = session["main"](["/good", "When should I water the raised beds?", "/good water raised beds",
                                 "/correct example Early morning, before 8.", "/correct note The beds face north",
                                 "/correct maybe"], "--config", config)
    assert "[no stored answer to give feedback on]" in out
    assert "[marked good: mem_" in out and "applies to requests containing: water raised beds]" in out
    example = out.split("[saved your correction as ", 1)[1].split(" ", 1)[0]
    assert ("applies to requests containing: When should I water the raised beds?; "
            f"/applies {example} <phrase> narrows it]") in out
    assert "[saved your correction as note mem_" in out and "[usage: /correct note <text>" in out
    assert "memory allowance 2048 · exemplar allowance 1024" in out

    _, out, _ = session["main"]([f"/applies {example} raised beds", "/memory", "Do the raised beds need water?"],
                                "--config", config)
    assert f"[{example} r2 applies to requests containing: raised beds]" in out
    assert f"  {example} r2 · General · exemplar (corrected) · applies to: raised beds\n" in out
    assert "    answer: Early morning, before 8.\n" in out
    assert "[Saved examples" in last_user(session) and "Early morning, before 8." in last_user(session)
    assert "examples: mem_" in out and f", {example} r2 · web:" in out  # the three-word phrase ranks first


def test_the_memory_switch_and_project_are_set_per_conversation(tmp_path, session, capsys):
    config = write_config(tmp_path / "c.toml", ("local", "m"), memory=512)
    session["main"](["/remember the garden faces north"], "--config", config)

    _, out, _ = session["main"](["/remember not kept", "the garden?"], "--config", config, "--no-memory",
                                "--project", "home")
    assert "memory: off for this conversation (Remember across chats) · scope General + project home" in out
    assert "Remember across chats is off for conversation" in out and "nothing was saved" in out
    assert last_user(session) == "the garden?" and "memory: off for this conversation" in out

    _, out, _ = session["main"](["/memory on", "/remember the garden has raised beds", "the garden?"],
                                "--config", config, "--resume", "last")
    assert "[remembered " in out and " · project home · revision 1]" in out
    assert "faces north" in last_user(session) and "raised beds" in last_user(session)

    code, _, err = session["main"]([], "--config", config, "--resume", "last", "--project", "work")
    assert code == 2 and "--project applies to a new conversation" in err

    assert cli.main(["conversations", "--db", session["db"]]) == 0
    assert "project home  web auto  the garden?" in capsys.readouterr().out


def test_a_hosted_turn_from_a_real_store_says_its_memory_stayed_local(tmp_path, session):
    config = write_config(tmp_path / "c.toml", ("hosted", "m"), hosted={"hosted"}, memory=512)
    _, out, _ = session["main"](["/remember the garden faces north", "the garden?"], "--config", config)

    assert last_user(session) == "the garden?"
    assert "memory: stays on this machine; not sent to hosted.fixture.invalid" in out


def test_only_a_new_database_can_be_made_synthetic(tmp_path, session):
    config = write_config(tmp_path / "c.toml", ("hosted", "m"), hosted={"hosted"}, memory=512)
    session["main"](["hello"], "--config", config)

    code, _, err = session["main"]([], "--config", config, "--synthetic")
    assert code == 2 and "only a new, empty store can be marked synthetic" in err

    session["db"] = str(tmp_path / "fixtures.db")
    _, out, _ = session["main"](["/remember the garden faces north", "the garden?"], "--config", config, "--synthetic")
    assert "store: synthetic (fixtures only): its memory may go to hosted bindings" in out
    assert "faces north" in last_user(session)


def test_a_new_conversation_takes_its_web_mode_from_the_flag(tmp_path, session):
    config = write_config(tmp_path / "c.toml", ("local", "m"))
    _, out, _ = session["main"](["Who is Tavily?"], "--config", config, "--web", "off")
    assert "web: off · search is not configured (no [web] section)" in out
    assert "web: not searched: off for this conversation" in out
    with ConversationStore.open(session["db"]) as store:
        assert store.latest_conversation().web_mode == "off"
