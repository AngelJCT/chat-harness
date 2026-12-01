"""T52: the same synthetic revalidation sequence on mock and real HTTP.

Only the injected test transport can connect to the loopback fixture. The
production public-address policy is unchanged. No model/provider is called.
"""

import asyncio
import datetime as dt
import gzip
from contextlib import asynccontextmanager

import httpx
import pytest
from web_support import KEY, fake_tavily, result, settings

from chat_harness.search.fetch import Fetcher
from chat_harness.search.pipeline import WebSearch
from chat_harness.search.routing import WebMode, route

pytestmark = pytest.mark.anyio
AS_OF = dt.datetime(2026, 11, 25, 12, tzinfo=dt.UTC)


class PageServer:
    def __init__(self, mode):
        self.mode = mode
        self.version = "4.1"
        self.requests = []
        self.failed = False

    def respond(self, headers):
        self.requests.append(headers)
        validators = (
            {"Last-Modified": "Wed, 25 Nov 2026 12:00:00 GMT"}
            if self.mode == "modified"
            else {"ETag": f'"{self.version}"'}
        )
        if self.failed:
            return 503, {}, b""
        if (
            headers.get("if-none-match") == validators.get("ETag")
            and "ETag" in validators
            or headers.get("if-modified-since") == validators.get("Last-Modified")
            and "Last-Modified" in validators
        ):
            return 304, validators, b""
        text = f"<html><body><p>The latest zorblat release is {self.version}.</p></body></html>"
        return (
            200,
            {"Content-Type": "text/html", "Content-Encoding": "gzip", **validators},
            gzip.compress(text.encode()),
        )

    async def mock(self, request):
        status, headers, body = self.respond(dict(request.headers))
        return httpx.Response(status, headers=headers, content=body)

    async def http(self, reader, writer):
        try:
            data = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5)
            headers = dict(line.split(": ", 1) for line in data.decode().split("\r\n")[1:] if ": " in line)
            status, response, body = self.respond({k.lower(): v for k, v in headers.items()})
            response.update({"Content-Length": str(len(body)), "Connection": "close"})
            head = f"HTTP/1.1 {status} fixture\r\n" + "".join(f"{k}: {v}\r\n" for k, v in response.items())
            writer.write(head.encode() + b"\r\n" + body)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()


@asynccontextmanager
async def endpoint(server, wire):
    if wire == "mock":
        yield "http://fixture.example/status", httpx.MockTransport(server.mock)
    else:
        listener = await asyncio.start_server(server.http, "127.0.0.1", 0)
        async with listener:
            port = listener.sockets[0].getsockname()[1]
            # Deliberately test-only: production Fetcher uses PublicOnlyTransport.
            async with httpx.AsyncHTTPTransport(retries=0) as transport:
                yield f"http://127.0.0.1:{port}/status", transport


@pytest.mark.parametrize("wire", ["mock", "http"])
@pytest.mark.parametrize("mode", ["changed", "etag", "modified", "failed"])
async def test_warm_page_revalidation_over_http(wire, mode):
    server = PageServer(mode)
    async with endpoint(server, wire) as (url, transport):
        cfg = settings(fresh_pages="recheck", page_cache_ttl_s=3600)
        pipeline = WebSearch(
            cfg,
            search_transport=httpx.MockTransport(
                fake_tavily([result(url, "Synthetic release", "zorblat release")])
            ),
            fetch_transport=transport,
            environ={"TAVILY_API_KEY": KEY},
        )
        now = AS_OF
        pipeline.fetcher = Fetcher(cfg, transport=transport, now=lambda: now)
        question = "What is the latest zorblat release?"
        routed = route(question, WebMode.ON, max_query_chars=400)
        warm = await pipeline.run(routed, question, as_of=now)
        assert warm.fetches[0].status == "fetched"
        now += dt.timedelta(seconds=1)  # fixture timestamp; no claim about elapsed time
        if mode == "changed":
            server.version = "4.2"
        elif mode == "failed":
            server.failed = True
        refreshed = await pipeline.run(routed, question, as_of=now)
        assert len(server.requests) == 2
        assert server.requests[1].get("if-modified-since" if mode == "modified" else "if-none-match")
        outcome = refreshed.fetches[0]
        if mode == "changed":
            assert outcome.status == "fetched"
            assert "4.2" in refreshed.block(refreshed.candidates) and "4.1" not in refreshed.block(
                refreshed.candidates
            )
            assert refreshed.candidates[0].fetched_at != warm.candidates[0].fetched_at
        else:
            assert "4.1" in refreshed.block(refreshed.candidates)
            assert refreshed.candidates[0].fetched_at == warm.candidates[0].fetched_at
            if mode == "failed":
                assert outcome.status == "stale" and outcome.reason == "http_503"
                assert refreshed.candidates[0].stale
                assert "rechecking it failed" in refreshed.block(refreshed.candidates)
            else:
                assert outcome.status == "revalidated" and not refreshed.candidates[0].stale
        # No recency word: cached page, zero additional requests, under either setting.
        if mode != "failed":
            plain = "Search the web for the zorblat release."
            again = await pipeline.run(route(plain, WebMode.ON, max_query_chars=400), plain, as_of=now)
            assert again.fetches[0].status == "cached" and len(server.requests) == 2
