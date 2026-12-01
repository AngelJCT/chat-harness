"""The observer for T51a's Step 0: listeners at the controlled loopback destinations.

Usage: python observer.py <log.jsonl>. It listens on every TCP port in fixture.OBSERVER_TCP and on UDP
fixture.STUN_PORT, on 127.0.0.1 only, and writes one JSON line per connection, request and datagram. It sees only
what reaches these ports: it is not a capture of all traffic, and it cannot see a name lookup, a TLS handshake or
anything sent to another address.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixture  # noqa: E402

KEEP = ("origin", "referer", "sec-fetch-dest", "sec-fetch-site", "sec-fetch-mode", "upgrade", "purpose", "sec-purpose")
count = 0


def write(log: Path, entry: dict) -> None:
    global count
    count += 1
    with log.open("a") as f:
        f.write(json.dumps({"n": count, "at": time.time(), **entry}) + "\n")


def handler(log: Path, port: int):
    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        write(log, {"kind": "tcp_connect", "port": port})
        try:
            raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=1)
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as exc:
            write(log, {"kind": "tcp_no_request", "port": port, "why": type(exc).__name__})
            writer.close()
            return
        head = raw.decode("latin-1").split("\r\n")
        method, _, rest = head[0].partition(" ")
        path = rest.rsplit(" ", 1)[0]
        headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in head[1:] if line)}
        write(log, {"kind": "http", "port": port, "method": method, "path": path,
                    "headers": {k: headers[k] for k in KEEP if k in headers}})
        if path.startswith("/nav-"):
            kind = "text/html"
            body = f"<!doctype html><title>observer</title><p id=observer>OBSERVER-PAGE {path}</p>".encode()
        elif path.endswith(".js"):
            kind, body = "text/javascript", b"document.getElementById('script-marker').textContent+=' external-script'"
        elif path.endswith(".css"):
            kind, body = "text/css", b"/* observer */"
        else:
            kind, body = "text/html", b"observer"  # never a download
        writer.write((f"HTTP/1.1 200 OK\r\nContent-Type: {kind}\r\nContent-Length: {len(body)}\r\n"
                      "Access-Control-Allow-Origin: *\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n").encode()
                     + body)
        try:
            await writer.drain()
        finally:
            writer.close()
    return serve


class Stun(asyncio.DatagramProtocol):
    def __init__(self, log: Path) -> None:
        self.log = log

    def datagram_received(self, data: bytes, addr) -> None:
        write(self.log, {"kind": "udp", "port": fixture.STUN_PORT, "bytes": len(data),
                         "stun_binding_request": data[:2] == b"\x00\x01"})


# UNVERIFIED: 99 TCP listeners plus the connections Chrome opens stay under the process's open-file limit (256 by
# default on macOS); the scratch probe ran 60.
async def main(log: Path) -> None:
    loop = asyncio.get_running_loop()
    servers = [await asyncio.start_server(handler(log, p), "127.0.0.1", p) for p in fixture.OBSERVER_TCP]
    await loop.create_datagram_endpoint(lambda: Stun(log), local_addr=("127.0.0.1", fixture.STUN_PORT))
    print("observer listening", flush=True)
    await asyncio.gather(*(s.serve_forever() for s in servers))


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
