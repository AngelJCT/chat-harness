"""Narrow T59a diagnostic channel. Guest claims are never qualification evidence.

No shell, URL, filename, HTML, DevTools method or model action is a command.
Policy bounds below are chosen limits, not measured renderer capacities.
"""
from __future__ import annotations

import base64
import binascii
import json
import math
import re
import struct
import zlib

MAX_MESSAGE = 768 * 1024
MAX_FRAME = 512 * 1024
MAX_WIDTH, MAX_HEIGHT = 800, 600
MAX_TEXT = 16384
MAX_MESSAGES = 256
PREFIX = b"T59:"
CASES = {"dom", "object", "pond", "egress", "loop", "allocation", "shader", "context_loss", "crash"}
KEYS = {"ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", " ", *"abcdefghijklmnopqrstuvwxyz0123456789"}


class ProtocolError(ValueError):
    pass


def reject_constant(value):
    raise ProtocolError("non-finite JSON number")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError("duplicate JSON field")
        result[key] = value
    return result


def loads(data):
    try:
        return json.loads(data, parse_constant=reject_constant, object_pairs_hook=unique_object)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ProtocolError("invalid JSON") from exc


def fields(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ProtocolError("unexpected fields")


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ProtocolError("integer outside policy")


def number(value, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ProtocolError("number outside policy")


def text_value(value, limit=MAX_TEXT):
    if not isinstance(value, str) or len(value.encode("utf-8")) > limit:
        raise ProtocolError("text outside policy")


def png_bytes(encoded, width, height):
    """Validate bounded RGB(A) PNG structure AND decompression before retaining it."""
    integer(width, 1, MAX_WIDTH)
    integer(height, 1, MAX_HEIGHT)
    text_value(encoded, ((MAX_FRAME + 2) // 3) * 4)
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ProtocolError("invalid frame encoding") from exc
    if len(raw) > MAX_FRAME or raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ProtocolError("invalid PNG")
    pos, compressed, color, ended = 8, bytearray(), None, False
    while pos < len(raw):
        if pos + 12 > len(raw):
            raise ProtocolError("truncated PNG")
        length = struct.unpack_from(">I", raw, pos)[0]
        kind, payload = raw[pos + 4:pos + 8], raw[pos + 8:pos + 8 + length]
        if pos + length + 12 > len(raw):
            raise ProtocolError("truncated PNG chunk")
        crc = struct.unpack_from(">I", raw, pos + length + 8)[0]
        if zlib.crc32(kind + payload) & 0xffffffff != crc:
            raise ProtocolError("PNG checksum mismatch")
        if color is None:
            if kind != b"IHDR" or length != 13:
                raise ProtocolError("missing PNG header")
            w, h, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", payload)
            if (w, h) != (width, height) or depth != 8 or color not in (2, 6) or any((compression, filtering, interlace)):
                raise ProtocolError("unsupported PNG header")
        elif kind == b"IDAT":
            compressed.extend(payload)
        elif kind == b"IEND":
            if length or pos + 12 != len(raw):
                raise ProtocolError("invalid PNG ending")
            ended = True
        elif kind not in (b"sRGB", b"gAMA", b"cHRM", b"pHYs"):
            raise ProtocolError("unsupported PNG chunk")
        pos += length + 12
    if not ended:
        raise ProtocolError("incomplete PNG")
    stride = width * (3 if color == 2 else 4) + 1
    expected = height * stride
    try:
        decoder = zlib.decompressobj()
        pixels = decoder.decompress(bytes(compressed), expected + 1)
    except zlib.error as exc:
        raise ProtocolError("invalid compressed PNG") from exc
    if len(pixels) != expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ProtocolError("PNG pixel length outside policy")
    if any(pixels[offset] > 4 for offset in range(0, len(pixels), stride)):
        raise ProtocolError("invalid PNG filter")
    return raw


def validate_body(kind, body, direction):
    if direction == "host":
        if kind == "load":
            fields(body, {"case"})
            if body["case"] not in CASES:
                raise ProtocolError("unknown fixture")
        elif kind == "input":
            fields(body, {"event", "x", "y", "button", "key", "delta"})
            if body["event"] not in {"down", "up", "move", "wheel", "keydown", "keyup", "reset"}:
                raise ProtocolError("unknown input")
            integer(body["x"], 0, MAX_WIDTH - 1)
            integer(body["y"], 0, MAX_HEIGHT - 1)
            if body["button"] not in {"none", "left", "middle", "right"}:
                raise ProtocolError("invalid button")
            if body["key"] not in KEYS | {""}:
                raise ProtocolError("browser shortcut or unsupported key")
            integer(body["delta"], -1000, 1000)
        elif kind == "resize":
            fields(body, {"width", "height"})
            integer(body["width"], 1, MAX_WIDTH)
            integer(body["height"], 1, MAX_HEIGHT)
        elif kind in {"snapshot", "sample", "stop"}:
            fields(body, set())
        else:
            raise ProtocolError("unknown command")
    elif direction == "guest":
        if kind == "ready":
            fields(body, {"identity"})
            text_value(body["identity"])
        elif kind == "diagnostic":
            fields(body, {"name", "text"})
            if body["name"] not in {"backend", "sandbox", "environment", "browser", "fixture", "error"}:
                raise ProtocolError("unknown diagnostic")
            text_value(body["text"])
        elif kind == "ack":
            fields(body, {"command"})
            integer(body["command"], 1, MAX_MESSAGES)
        elif kind == "frame":
            fields(body, {"width", "height", "png"})
            png_bytes(body["png"], body["width"], body["height"])
        elif kind == "sample":
            fields(body, {"json"})
            # Opaque page-reported diagnostics, stored as text, never interpreted as instructions.
            text_value(body["json"])
        elif kind == "done":
            fields(body, {"reason"})
            if body["reason"] not in {"stopped", "unavailable", "error"}:
                raise ProtocolError("unknown completion reason")
        else:
            raise ProtocolError("unknown guest message")
    else:
        raise ProtocolError("unknown direction")


class Channel:
    def __init__(self, session, direction, deadline, clock):
        if not isinstance(session, str) or not re.fullmatch(r"[a-f0-9]{32}", session):
            raise ProtocolError("invalid session")
        number(deadline, 0, 1e15)
        self.session, self.direction, self.deadline, self.clock = session, direction, deadline, clock
        self.sequence = 0
        self.finished = False

    def accept(self, value):
        if self.finished or self.clock() >= self.deadline:
            raise ProtocolError("closed or expired channel")
        fields(value, {"schema", "session", "seq", "kind", "body"})
        if type(value["schema"]) is not int or value["schema"] != 1 or value["session"] != self.session:
            raise ProtocolError("wrong schema or session")
        integer(value["seq"], 1, MAX_MESSAGES)
        if value["seq"] != self.sequence + 1:
            raise ProtocolError("replayed or out-of-order message")
        if not isinstance(value["kind"], str):
            raise ProtocolError("invalid message kind")
        try:
            validate_body(value["kind"], value["body"], self.direction)
        except (TypeError, KeyError) as exc:
            raise ProtocolError("invalid typed body") from exc
        self.sequence = value["seq"]
        self.finished = value["kind"] in {"stop", "done"}
        return value

    def encode(self, kind, body):
        value = {"schema": 1, "session": self.session, "seq": self.sequence + 1, "kind": kind, "body": body}
        raw = json.dumps(value, separators=(",", ":"), allow_nan=False).encode()
        if len(raw) > MAX_MESSAGE:
            raise ProtocolError("message too large")
        self.accept(value)
        return PREFIX + raw + b"\n"


class Reader:
    def __init__(self, channel):
        self.channel, self.pending = channel, bytearray()

    def feed(self, chunk):
        # Caller bounds aggregate bytes/rate; this bounds a partial line too.
        self.pending.extend(chunk)
        messages = []
        while b"\n" in self.pending:
            line, _, rest = self.pending.partition(b"\n")
            self.pending = bytearray(rest)
            if len(line) > MAX_MESSAGE + len(PREFIX):
                raise ProtocolError("message too large")
            if line.startswith(PREFIX):
                messages.append(self.channel.accept(loads(line[len(PREFIX):])))
        if len(self.pending) > MAX_MESSAGE + len(PREFIX):
            raise ProtocolError("unterminated message too large")
        return messages

    def finish(self):
        if self.pending.startswith(PREFIX):
            raise ProtocolError("truncated protocol message")
