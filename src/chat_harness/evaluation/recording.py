"""A recorded web for evaluation rows (T42, DECISIONS D43).

Record: a wrapper around the search and page transports of one arm keeps each response it passes on.
Replay: a transport that answers only from such a recording, so no request leaves the process.

A recording is a folder beside its run file:

    entries.jsonl    one line per request: the request, then the status, the headers the pipeline reads and
                     the body's sha256, or the error the request ended in
    bodies/<sha256>  the transport's bytes, or the decoded and redacted body if it echoed a key
    manifest.json    written last, when the arm finished: when it was recorded, the entry count, and the
                     sha256 of entries.jsonl

A folder without a manifest is an interrupted recording and is refused, as is one whose files do not match
their hashes.

A request is its method, its URL and, for a request with a body, that body (as JSON when it is JSON). Request
headers are never written. Response bodies, retained headers and transport errors have the provider key
redacted. An encoded body that cannot be inspected safely is withheld. The first response to a request is
the recording's: a later response to the same request is counted and not kept.

Replay answers a recorded request with what was recorded, an error included. A request that is not in the
recording is sent nowhere: it is kept in `WebRecording.misses`, and the runner leaves that item out.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import zlib
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Mapping, Sequence

import httpx

from chat_harness.config import WebSettings
from chat_harness.domain import ConfigError
from chat_harness.search.pipeline import WebSearch

ENTRIES = "entries.jsonl"
MANIFEST = "manifest.json"
BODIES = "bodies"
VERSION = 1
# What the pipeline reads of a response, and what httpx needs to decode its body.
KEPT_HEADERS = ("content-type", "content-encoding", "location", "etag", "last-modified")
_REDACTED = b"[key]"  # what search/tavily.py puts in place of the key in its own messages
_MAX_DECODED_BYTES = 16 * 1024 * 1024  # bounds the recorder's second pass over a compressed response


def recording_folder(run_file: Path) -> Path:
    """Where the recording of the arm in `run_file` lives: beside it, as its database is."""
    return run_file.with_suffix(".web")


def request_fields(request: httpx.Request) -> dict[str, Any]:
    """What identifies a request: its method, URL and body. The body must have been read."""
    fields: dict[str, Any] = {"method": request.method, "url": str(request.url)}
    content = request.content
    if content:
        try:
            fields["json"] = json.loads(content)
        except (ValueError, UnicodeDecodeError):
            fields["body_sha256"] = hashlib.sha256(content).hexdigest()
    return fields


def request_key(fields: Mapping[str, Any]) -> str:
    return json.dumps([fields["method"], fields["url"], fields.get("json"), fields.get("body_sha256")],
                      sort_keys=True, ensure_ascii=False)


def _error(exc: BaseException) -> dict[str, str]:
    # A request cut off by its deadline is cancelled inside the transport. It is recorded as the timeout the
    # caller reports, so a replay ends the same way. An interrupted arm writes no manifest, so a cancel that
    # was not a deadline is never replayed.
    # UNVERIFIED: that a deadline is the only cancel inside a finished arm's requests; seen on fixtures only.
    if isinstance(exc, (asyncio.CancelledError, TimeoutError)):
        return {"type": "TimeoutError", "message": ""}
    return {"type": type(exc).__name__, "message": str(exc)}


def _decode_for_redaction(body: bytes, encoding: str, complete: bool) -> bytes | None:
    """Decode a single HTTP coding within the inspection limit. Never retain uninspected trailing members."""
    encoding = encoding.strip().lower()
    if encoding == "identity":
        return body
    windows = {"gzip": (16 + zlib.MAX_WBITS,), "deflate": (zlib.MAX_WBITS, -zlib.MAX_WBITS)}
    for window in windows.get(encoding, ()):
        decoder = zlib.decompressobj(window)
        try:
            plain = decoder.decompress(body, _MAX_DECODED_BYTES + 1)
        except zlib.error:
            continue  # HTTP deflate can also be a raw deflate stream
        if len(plain) > _MAX_DECODED_BYTES or decoder.unused_data or (complete and not decoder.eof):
            return None
        return plain  # a page reader can stop early after its byte cap
    return None


class Recorder:
    """Writes one arm's recording. `secrets`: values that must be in no file (the search provider's key)."""

    def __init__(self, folder: Path, *, secrets: Sequence[str] = ()) -> None:
        folder.mkdir(parents=True)  # never into an existing recording
        (folder / BODIES).mkdir()
        self.folder = folder
        self.recorded_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        self.repeats = 0
        self._secrets = tuple(s.encode() for s in secrets if s)
        self._seen: set[str] = set()
        self._file = (folder / ENTRIES).open("x", encoding="utf-8")

    def _redact(self, data: bytes) -> bytes:
        for secret in self._secrets:
            data = data.replace(secret, _REDACTED)
        return data

    def _redact_text(self, value: str) -> str:
        return self._redact(value.encode()).decode()

    def _safe_body(self, body: bytes, headers: dict[str, str], *, provider_error: bool, complete: bool) -> bytes | None:
        encoding = headers.get("content-encoding")
        if not self._secrets or encoding is None:
            return self._redact(body)
        if provider_error:
            return None  # T42 already withholds encoded errors from the provider
        if not body:
            return body  # e.g. a page refused on its Content-Type before any bytes were read
        plain = _decode_for_redaction(body, encoding, complete)
        if plain is None:
            return None
        clean = self._redact(plain)
        if clean == plain and all(secret not in body for secret in self._secrets):
            return body  # the inspected wire representation is safe to replay as received
        del headers["content-encoding"]
        return clean

    def add(self, fields: Mapping[str, Any], *, status: int | None = None, headers: Mapping[str, str] | None = None,
            body: bytes = b"", complete: bool = True, error: Mapping[str, str] | None = None) -> None:
        # A recorded result or redirect can supply the URL of the next request. Replay sees its redacted URL.
        entry: dict[str, Any] = {**fields, "url": self._redact_text(fields["url"])}
        key = request_key(entry)
        if key in self._seen:
            self.repeats += 1
            return
        self._seen.add(key)
        if status is not None:
            kept = {name.lower(): value for name, value in (headers or {}).items() if name.lower() in KEPT_HEADERS}
            saved = self._safe_body(body, kept, provider_error=fields["method"] != "GET" and status != 200,
                                    complete=complete)
            if saved is None:
                saved = b""
                kept.pop("content-encoding", None)
                entry["withheld"] = True
            kept = {name: self._redact_text(value) for name, value in kept.items()}
            digest = hashlib.sha256(saved).hexdigest()
            path = self.folder / BODIES / digest
            if not path.exists():
                path.write_bytes(saved)
            entry.update(status=status, headers=kept, body=digest, bytes=len(saved), complete=complete)
        if error is not None:
            entry["error"] = {name: self._redact_text(value) for name, value in error.items()}
        self._file.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
        self._file.flush()

    def close(self) -> None:
        """Without `finish`, the folder has no manifest: an interrupted recording."""
        self._file.close()

    def finish(self, **about: Any) -> dict[str, Any]:
        """The arm finished: write the manifest. `about`: what the run records of itself (run id, question
        set, `[web]` settings, harness revision)."""
        self.close()
        manifest = {
            "record": "web_recording", "version": VERSION,
            "recorded_at": self.recorded_at.isoformat(), "entries": len(self._seen),
            "repeat_requests": self.repeats,
            "entries_sha256": hashlib.sha256((self.folder / ENTRIES).read_bytes()).hexdigest(),
            **about,
        }
        with (self.folder / MANIFEST).open("x", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=1, default=str)
        return manifest


class _Tee(httpx.AsyncByteStream):
    """A response body that keeps what its reader took. The reader may stop early (the page byte cap)."""

    def __init__(self, inner: Any, done: Callable[[bytes, bool, dict[str, str] | None], None]) -> None:
        self._inner = inner
        self._done = done
        self._parts: list[bytes] = []
        self._complete = False
        self._failed: dict[str, str] | None = None
        self._closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        try:
            async for part in self._inner:
                self._parts.append(part)
                yield part
            self._complete = True
        except GeneratorExit:  # the reader stopped before the end
            raise
        except BaseException as exc:
            self._failed = _error(exc)
            raise

    async def aclose(self) -> None:
        try:
            await self._inner.aclose()
        finally:
            if not self._closed:
                self._closed = True
                self._done(b"".join(self._parts), self._complete, self._failed)


class RecordingTransport(httpx.AsyncBaseTransport):
    """Passes each request to `inner` and records what came back."""

    # UNVERIFIED: that a transport's response stream is the body before httpx decodes it, and that a replayed
    # body with the same `content-encoding` is decoded to the same bytes. Seen for gzip on fixture transports
    # (httpx 0.28.1); no recording has been made from the live provider or a live page.

    def __init__(self, inner: httpx.AsyncBaseTransport, recorder: Recorder) -> None:
        self._inner = inner
        self._recorder = recorder

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        fields = request_fields(request)
        try:
            response = await self._inner.handle_async_request(request)
        except BaseException as exc:
            self._recorder.add(fields, error=_error(exc))
            raise
        headers = {name.lower(): value for name, value in response.headers.items()}

        def done(body: bytes, complete: bool, failed: dict[str, str] | None) -> None:
            self._recorder.add(fields, status=response.status_code, headers=headers, body=body,
                               complete=complete, error=failed)

        return httpx.Response(response.status_code, headers=response.headers, stream=_Tee(response.stream, done),
                              extensions=response.extensions, request=request)

    async def aclose(self) -> None:
        await self._inner.aclose()


class ReplayMiss(httpx.TransportError):
    """A request that is not in the recording. Nothing was sent."""


class WebRecording:
    """A finished recording, checked against its hashes when loaded."""

    def __init__(self, folder: Path, manifest: Mapping[str, Any], entries: Mapping[str, Mapping[str, Any]]) -> None:
        self.folder = folder
        self.manifest = manifest
        self.entries = entries
        self.recorded_at = dt.datetime.fromisoformat(manifest["recorded_at"])
        self.sha256: str = manifest["entries_sha256"]
        self.misses: list[dict[str, Any]] = []  # requests a replay asked for that are not here, in order

    @classmethod
    def load(cls, folder: Path) -> WebRecording:
        folder = Path(folder)
        if not folder.is_dir():
            raise ConfigError(f"{folder} is not a recording folder; `row --record` writes one beside its run file")
        try:
            manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ConfigError(f"{folder} has no {MANIFEST}: the arm that recorded it did not finish, so it "
                              "is not replayed") from None
        except ValueError:
            raise ConfigError(f"{folder / MANIFEST} is not JSON") from None
        if not isinstance(manifest, dict) or manifest.get("record") != "web_recording":
            raise ConfigError(f"{folder / MANIFEST} is not a recording's manifest")
        if manifest.get("version") != VERSION:
            raise ConfigError(f"{folder} is recording version {manifest.get('version')}; this harness reads {VERSION}")
        try:
            raw = (folder / ENTRIES).read_bytes()
        except OSError:
            raise ConfigError(f"{folder} has no {ENTRIES}") from None
        if hashlib.sha256(raw).hexdigest() != manifest.get("entries_sha256"):
            raise ConfigError(f"{folder / ENTRIES} does not match its manifest (sha256 differs); the recording "
                              "was changed or is incomplete")
        entries: dict[str, dict[str, Any]] = {}
        for line in raw.decode("utf-8").splitlines():
            entry = json.loads(line)
            entries[request_key(entry)] = entry
            if "body" in entry:
                try:
                    body = (folder / BODIES / entry["body"]).read_bytes()
                except OSError:
                    raise ConfigError(f"{folder} lacks the body of {entry['method']} {entry['url']}") from None
                if hashlib.sha256(body).hexdigest() != entry["body"]:
                    raise ConfigError(f"{folder}: the body of {entry['method']} {entry['url']} was changed "
                                      "(sha256 differs)")
        if len(entries) != manifest.get("entries"):
            raise ConfigError(f"{folder} holds {len(entries)} entries and its manifest says {manifest.get('entries')}")
        return cls(folder, manifest, entries)

    def label(self) -> dict[str, Any]:
        """What a run header records of the recording it read."""
        return {"name": self.folder.name, "sha256": self.sha256, "recorded_at": self.manifest["recorded_at"]}

    def date(self) -> dt.date:
        """The recording's day on this machine's clock, as `date.today()` was when it was made."""
        return self.recorded_at.astimezone().date()

    def body(self, entry: Mapping[str, Any]) -> bytes:
        return (self.folder / BODIES / entry["body"]).read_bytes()


def _raise(error: Mapping[str, str]) -> None:
    if error["type"] == "TimeoutError":
        raise TimeoutError(error["message"])
    kind = getattr(httpx, error["type"], None)
    if not (isinstance(kind, type) and issubclass(kind, httpx.TransportError)):
        kind = httpx.TransportError
    raise kind(error["message"])


class _Replayed(httpx.AsyncByteStream):
    """A recorded body, ending in the error its reading ended in, if any."""

    def __init__(self, body: bytes, error: Mapping[str, str] | None) -> None:
        self._body = body
        self._error = error

    async def __aiter__(self) -> AsyncIterator[bytes]:
        if self._body:
            yield self._body
        if self._error is not None:
            _raise(self._error)


class ReplayTransport(httpx.AsyncBaseTransport):
    """Answers from a recording and from nothing else: there is no transport behind it."""

    def __init__(self, recording: WebRecording) -> None:
        self.recording = recording

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        fields = request_fields(request)
        entry = self.recording.entries.get(request_key(fields))
        if entry is None or (entry.get("withheld") and entry["status"] == 200 and "error" not in entry):
            self.recording.misses.append(fields)
            reason = "not in the recording" if entry is None else "body withheld from the recording"
            raise ReplayMiss(f"{reason}: {fields['method']} {fields['url']}")
        if "status" not in entry:
            _raise(entry["error"])
        return httpx.Response(entry["status"], headers=entry["headers"],
                              stream=_Replayed(self.recording.body(entry), entry.get("error")), request=request)


def replayed_web(settings: WebSettings, recording: WebRecording) -> WebSearch:
    """The pipeline of a replayed arm. Both transports answer from the recording; the clocks stand at the
    recording's time, so a page's "Fetched" time and the cache lifetimes do not depend on when the replay
    runs. The search client refuses to run without a key, so it is given a placeholder: with no transport
    behind the replay, it is sent nowhere."""
    return WebSearch(settings, search_transport=ReplayTransport(recording), fetch_transport=ReplayTransport(recording),
                     environ={settings.api_key_env: f"replay-{recording.sha256}"},
                     clock=lambda: 0.0, now=lambda: recording.recorded_at)


def missed_text(missed: Sequence[Mapping[str, Any]]) -> str:
    listed = "; ".join(f"{m['method']} {m['url']}" for m in missed[:3])
    more = f"; and {len(missed) - 3} more" if len(missed) > 3 else ""
    return (f"{len(missed)} request{'s' if len(missed) != 1 else ''} of this turn "
            f"{'are' if len(missed) != 1 else 'is'} not in the recording ({listed}{more}); nothing was generated")
