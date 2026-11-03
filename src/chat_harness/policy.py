"""Data policy for conversation history (T5).

A binding is local when every URL it uses has a literal loopback host
(`localhost`, 127.0.0.0/8, ::1). Any other binding is external, and its
destination is the connection's host name. Host names are never resolved to
decide: a LAN server counts as external.

A local turn is always allowed. An external turn needs an active grant for
its host in that conversation. A conversation's first turn on an external
binding creates the grant; otherwise the user grants it explicitly. Grants
can be revoked, and the store enforces them inside the admission transaction.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit

from chat_harness.config import Binding
from chat_harness.domain import ConfigError, HarnessError

LOCAL = "local"


class DestinationNotGranted(HarnessError):
    def __init__(self, conversation_id: str, host: str) -> None:
        super().__init__(
            f"conversation {conversation_id} has no grant to send its history to {host}; "
            "grant that host for this conversation first"
        )
        self.conversation_id = conversation_id
        self.host = host


@dataclass(frozen=True)
class Destination:
    host: str | None  # None for a local binding

    @property
    def local(self) -> bool:
        return self.host is None

    @property
    def label(self) -> str:
        """`local`, or the external host: what a turn records as its destination."""
        return LOCAL if self.host is None else self.host


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def destination_of(binding: Binding) -> Destination:
    urls = [binding.connection.base_url]
    if binding.llama_server is not None:
        urls.append(binding.llama_server.base_url)
    hosts = []
    for url in urls:
        host = urlsplit(url).hostname
        if not host:
            raise ConfigError(f"binding {binding.name!r} has a URL without a host: {url}")
        hosts.append(host.lower())
    if all(_is_loopback(h) for h in hosts):
        return Destination(None)
    if len(set(hosts)) > 1:
        raise ConfigError(
            f"binding {binding.name!r} sends to more than one host ({', '.join(sorted(set(hosts)))}); "
            "point connection.base_url and llama_server.base_url at the same server"
        )
    return Destination(hosts[0])
