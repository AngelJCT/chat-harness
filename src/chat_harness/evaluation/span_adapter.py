"""E11 local-only schema constraints; no default provider/hosted payload changes.

llama.cpp 620d2225c documents response_format schemas as output constraints,
not prompt injection: grammars/README.md, JSON Schemas to GBNF. Input counting
therefore retains the E5 template body and its unqualified ESTIMATE exactness.
"""

import json

from chat_harness.domain import ConfigError
from chat_harness.evaluation.completion_adapter import CompletionAdapter, payload_hash
from chat_harness.evaluation.span_protocol import REVIEW, protocol

MARKER = "Text is losslessly divided into addressable spans. Select IDs; never copy or invent a quote.\n"


def object_schema(properties):
    return {"type":"object", "properties":properties, "required":list(properties), "additionalProperties":False}


def string_schema(limit, *, blank=False):
    return {"type":"string", "minLength":0 if blank else 1, "maxLength":limit}


def response_format(messages, *, kind=None):
    kind = kind or protocol()["response_format"]
    if kind not in ("per_source_json_schema_v1", "fact_slots_json_schema_v1"):
        raise ConfigError("unknown local span output schema")
    content = messages[-1].content
    if MARKER not in content:
        return None  # E8 proposals and the unchanged E9 baseline.
    try:
        rows = json.loads(content.split(MARKER, 1)[1].split("\n", 1)[0])
        properties = {}
        for row in rows:
            ids = [sid for field in ("title", "text") for sid, text in (row[field] or {}).items() if text.strip()]
            if not ids or row["id"] in properties:
                raise ValueError("empty/duplicate catalog source")
            fields = {"span":{"type":"string", "enum":ids}}
            if kind == "per_source_json_schema_v1":
                fields.update(fact=string_schema(200), same_fact={"type":"boolean"}, agrees={"type":"boolean"})
            else:
                fields.update(subject=string_schema(300), property=string_schema(160), time=string_schema(80,blank=True),
                    value={"anyOf":[{"type":"null"},string_schema(1000)]}, denies={"type":"boolean"})
            entry = object_schema(fields)
            properties[row["id"]] = {"anyOf":[{"type":"null"},entry]}
        if not properties:
            raise ValueError("empty source catalog")
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ConfigError("invalid span catalog for local output schema") from exc
    schema = object_schema(properties)
    if kind == "fact_slots_json_schema_v1":
        schema = object_schema({"target":object_schema({"subject":string_schema(300), "property":string_schema(160),
            "time":string_schema(80,blank=True), "value":string_schema(1000)}), "sources":schema})
    return {"type":"json_object", "schema":schema}


class SpanAdapter(CompletionAdapter):
    def _body(self, request):
        body = super()._body(request)
        constraint = response_format(request.messages) if (request.messages[0].content == REVIEW
                     and protocol().get("response_format")) else None
        if constraint is not None:
            body["response_format"] = constraint
            self.request_audits[request.attempt_id]["generation_payload_sha256"] = payload_hash(body)
        return body
