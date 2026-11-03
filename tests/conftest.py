"""Shared fixtures.

Provider-facing compatibility tests use the `provider` fixture: a fixture
transport by default, or a live binding with `pytest --binding=<name>`
(opt-in; reads --harness-config, default config.local.toml). Search-provider
tests use a fixture transport, or the live provider with `pytest --web-live`
(opt-in; reads the config's [web] section). Boundary cases
that cannot be provoked safely against a real provider (disconnects,
malformed streams, timeouts) run against fixtures only (plan §3, 0B).
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx
import pytest

from chat_harness.config import load_config
from chat_harness.providers import make_adapter
from chat_harness.providers.openai_chat import OpenAIChatAdapter
from support import CountingTransport, fake_chat_server, fake_llama_server, make_binding


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--binding", default=None, help="run provider-facing tests live against this binding (opt-in)")
    parser.addoption("--harness-config", default="config.local.toml",
                     help="config file used with --binding and --web-live")
    parser.addoption("--web-live", action="store_true",
                     help="run search-provider tests live against the config's [web] section (opt-in)")
    parser.addoption("--update-ui-fixtures", action="store_true",
                     help="rewrite frontend/src/fixtures from the API instead of checking their shape (T11)")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _private_data_home(tmp_path, monkeypatch):
    # The default conversation store must never land in the real home directory.
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))


@dataclass
class Provider:
    adapter: OpenAIChatAdapter
    transport: CountingTransport
    live: bool


@pytest.fixture
async def provider(request: pytest.FixtureRequest):
    name = request.config.getoption("--binding")
    if name is None:
        binding = make_binding("fixture", capabilities={"stream_usage": "supported"})
        transport = CountingTransport(httpx.MockTransport(fake_chat_server(delay=0.01)))
        yield Provider(OpenAIChatAdapter(binding, transport=transport, environ={}), transport, live=False)
        return
    binding = load_config(request.config.getoption("--harness-config")).binding(name)
    inner = httpx.AsyncHTTPTransport(retries=0)
    transport = CountingTransport(inner)
    try:
        yield Provider(OpenAIChatAdapter(binding, transport=transport), transport, live=True)
    finally:
        await inner.aclose()


@pytest.fixture
async def llama_provider(request: pytest.FixtureRequest):
    """Like `provider`, for the llama-server native extension. A live binding needs a [llama_server] section."""
    name = request.config.getoption("--binding")
    if name is None:
        binding = make_binding("fixture_llama", llama_server={"base_url": "http://fixture.invalid"})
        transport = CountingTransport(httpx.MockTransport(fake_llama_server()))
        yield Provider(make_adapter(binding, transport=transport, environ={}), transport, live=False)
        return
    binding = load_config(request.config.getoption("--harness-config")).binding(name)
    if binding.llama_server is None:
        pytest.skip(f"binding {name!r} has no [llama_server] section")
    inner = httpx.AsyncHTTPTransport(retries=0)
    transport = CountingTransport(inner)
    try:
        yield Provider(make_adapter(binding, transport=transport), transport, live=True)
    finally:
        await inner.aclose()
