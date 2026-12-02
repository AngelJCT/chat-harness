"""Configuration validation: what must be rejected, and what must not be required."""

from __future__ import annotations

from pathlib import Path

import pytest

from chat_harness.config import load_config, parse_config
from chat_harness.domain import ConfigError
from chat_harness.providers.openai_chat import OpenAIChatAdapter

ROOT = Path(__file__).resolve().parent.parent


def hosted(**overrides) -> dict:
    binding = {
        "connection": {"base_url": "https://api.example.invalid/v1", "api_key_env": "K", "connect_timeout_s": 5, "read_timeout_s": 30},
        "model": {"model_id": "some/model"},
        "execution": {"max_attempts_per_turn": 2, "max_output_tokens": 512, "attempt_deadline_s": 60},
    }
    for section, values in overrides.items():
        binding[section] = {**binding[section], **values}
    return {"bindings": {"api": binding}}


def test_hosted_only_config_needs_no_local_runtime_or_hardware_fields():
    config = parse_config(hosted())

    assert config.binding().name == "api"


def test_example_config_validates():
    config = load_config(ROOT / "config.example.toml")

    assert set(config.bindings) == {"strong_hosted", "small_hosted", "local"}


def test_misspelled_setting_is_rejected_not_ignored():
    with pytest.raises(ConfigError, match="max_output_token"):
        parse_config(hosted(execution={"max_output_token": 100}))


def test_a_configured_limit_needs_a_source():
    with pytest.raises(ConfigError, match="context_limit_source"):
        parse_config(hosted(model={"context_limit_tokens": 32768}))

    parse_config(hosted(model={"context_limit_tokens": 32768, "context_limit_source": "provider model page, 2026-10-24"}))


def test_output_cap_must_fit_known_limits():
    with pytest.raises(ConfigError, match="exceeds"):
        parse_config(hosted(
            model={"max_output_tokens_limit": 256, "max_output_tokens_limit_source": "docs"},
            execution={"max_output_tokens": 512},
        ))
    with pytest.raises(ConfigError, match="no input room"):
        parse_config(hosted(
            model={"context_limit_tokens": 512, "context_limit_source": "docs"},
            execution={"max_output_tokens": 512},
        ))


def test_policy_limits_are_required():
    data = hosted()
    del data["bindings"]["api"]["execution"]["attempt_deadline_s"]

    with pytest.raises(ConfigError, match="attempt_deadline_s"):
        parse_config(data)


def test_default_binding_must_exist():
    data = {**hosted(), "default_binding": "nope"}

    with pytest.raises(ConfigError, match="nope"):
        parse_config(data)


def test_placeholder_model_id_is_refused_before_any_request():
    binding = load_config(ROOT / "config.example.toml").binding("local")

    with pytest.raises(ConfigError, match="model_id"):
        OpenAIChatAdapter(binding, environ={})


CAPACITY = {"context_limit_tokens": 8192, "context_limit_source": "provider model page, 2026-10-25"}
LIMITS = {"working_limit_tokens": 4096, "safety_margin_tokens": 128}


@pytest.mark.parametrize(
    ("model", "execution", "message"),
    [
        (CAPACITY, {**LIMITS, "working_limit_tokens": 9000}, "exceeds model.context_limit_tokens"),
        (CAPACITY, {"working_limit_tokens": 4096}, "needs safety_margin_tokens"),
        (CAPACITY, {"soft_limit_tokens": 2048}, "need working_limit_tokens"),
        (CAPACITY, {"memory_limit_tokens": 512}, "need working_limit_tokens"),
        (CAPACITY, {"evidence_limit_tokens": 512}, "need working_limit_tokens"),
        (CAPACITY, {**LIMITS, "soft_limit_tokens": 5000}, "exceeds working_limit_tokens"),
        (CAPACITY, {**LIMITS, "working_limit_tokens": 640}, "no input room"),  # reserve 512 + margin 128
        (CAPACITY, {**LIMITS, "soft_limit_tokens": 600}, "no input room"),
    ],
)
def test_context_limits_must_fit_together(model, execution, message):
    with pytest.raises(ConfigError, match=message):
        parse_config(hosted(model=model, execution=execution))


def test_chat_needs_context_limits_and_says_which():
    with pytest.raises(ConfigError, match="working_limit_tokens"):
        parse_config(hosted()).binding().context_policy()

    policy = parse_config(hosted(model=CAPACITY, execution={**LIMITS, "soft_limit_tokens": 3072})).binding().context_policy()
    assert (policy.hard_input_allowance, policy.soft_input_allowance) == (4096 - 512 - 128, 3072 - 512 - 128)


def test_limits_can_wait_for_a_capacity_but_chat_cannot():
    binding = parse_config(hosted(execution=LIMITS)).binding()

    with pytest.raises(ConfigError, match="no known capacity.*context_limit_tokens"):
        binding.context_policy()


def test_example_hosted_bindings_carry_the_blueprint_limits_and_wait_for_a_capacity():
    config = load_config(ROOT / "config.example.toml")

    for name in ("strong_hosted", "small_hosted"):
        execution = config.binding(name).execution
        limits = (execution.working_limit_tokens, execution.soft_limit_tokens, execution.safety_margin_tokens)
        assert limits == (16384, 12288, 512)
        with pytest.raises(ConfigError, match="no known capacity"):
            config.binding(name).context_policy()
    assert config.binding("local").context_policy().hard_input_allowance == 16384 - 2048 - 512


def test_a_larger_model_capacity_alone_does_not_raise_an_allowance():
    small = parse_config(hosted(model=CAPACITY, execution=LIMITS)).binding().context_policy()
    large = parse_config(hosted(model={**CAPACITY, "context_limit_tokens": 131072}, execution=LIMITS)).binding()

    assert large.context_policy() == small


WEB = {"max_results": 5, "max_pages": 4, "concurrent_fetches": 3, "search_timeout_s": 15, "fetch_timeout_s": 10,
       "max_page_bytes": 2_000_000, "max_redirects": 3, "max_query_chars": 400, "passage_words": 250,
       "max_passages": 12, "search_cache_ttl_s": 3600, "page_cache_ttl_s": 21600}  # policy values, not measurements


@pytest.mark.parametrize("web, message", [
    ({**WEB, "timezone": "Mars/Olympus_Mons"}, "not a known IANA time zone"),
    ({**WEB, "base_url": "api.tavily.com"}, "must start with http"),
    ({k: v for k, v in WEB.items() if k != "max_pages"}, "max_pages"),
    ({**WEB, "provider": "searxng"}, "provider"),
])
def test_web_settings_are_checked(web, message):
    with pytest.raises(ConfigError, match=message):
        parse_config({**hosted(), "web": web})


def test_the_example_web_section_validates_and_names_its_key_variable():
    web = load_config(Path(__file__).parent.parent / "config.example.toml").web
    assert (web.provider, web.api_key_env, web.timezone, web.max_pages, web.concurrent_fetches) == (
        "tavily", "TAVILY_API_KEY", "America/Puerto_Rico", 4, 3)


def test_config_rejects_bad_urls_secret_env_values_nonfinite_floats_bool_ints_and_duplicate_flags(tmp_path):
    model = tmp_path / "m.gguf"
    model.write_bytes(b"gguf")
    detect_model = {"model_id": None, "context_limit_tokens": None, "context_limit_source": None, "detect": True}
    base_lm = {
        "binding": "api",
        "executable": "/bin/echo",
        "folders": [str(tmp_path)],
        "startup_deadline_s": 5,
        "stop_deadline_s": 5,
    }
    secret = "sk-secret-value-should-not-echo"
    for secret_cfg in (
        hosted(connection={"api_key_env": secret}),
        {**hosted(), "web": {**WEB, "api_key_env": secret}},
        hosted(connection={"base_url": f"https://user:{secret}@api.example.invalid/v1"}),
    ):
        with pytest.raises(ConfigError) as secret_err:
            parse_config(secret_cfg)
        assert secret not in str(secret_err.value)

    detect_binding = {
        "connection": {"base_url": "http://127.0.0.1:8080/v1", "connect_timeout_s": 5, "read_timeout_s": 30},
        "model": detect_model,
        "llama_server": {"base_url": "http://127.0.0.1:8080"},
        "execution": {"max_attempts_per_turn": 2, "max_output_tokens": 512, "attempt_deadline_s": 60},
    }
    for bad in (
        hosted(connection={"base_url": "https://user:pass@api.example.invalid/v1"}),
        hosted(connection={"base_url": "https://api.example.invalid:0/v1"}),
        hosted(connection={"base_url": "https://api.example.invalid:99999/v1"}),
        hosted(connection={"connect_timeout_s": float("inf")}),
        hosted(execution={"attempt_deadline_s": float("nan"), "max_attempts_per_turn": 2, "max_output_tokens": 64}),
        hosted(execution={"max_attempts_per_turn": True, "max_output_tokens": 64, "attempt_deadline_s": 10}),
        {**hosted(), "web": {**WEB, "max_pages": True}},
        {"bindings": {"api": detect_binding},
         "local_models": {**base_lm, "args": ["--host", "127.0.0.1", "--host", "127.0.0.1", "--port", "8080"]}},
        {"bindings": {"api": detect_binding},
         "local_models": {**base_lm, "args": ["--host", "127.0.0.1", "--port", "8080", "--port", "8081"]}},
        {"bindings": {"api": detect_binding},
         "local_models": {**base_lm, "args": ["--host", "127.0.0.1", "--port", "١٢٣"]}},
    ):
        with pytest.raises(ConfigError):
            parse_config(bad)
