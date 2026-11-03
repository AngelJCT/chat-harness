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


def response_format(messages):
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
            entry = {"type":"object", "properties":{
                "span":{"type":"string", "enum":ids},
                "fact":{"type":"string", "minLength":1, "maxLength":200},
                "same_fact":{"type":"boolean"}, "agrees":{"type":"boolean"}},
                "required":["span","fact","same_fact","agrees"], "additionalProperties":False}
            properties[row["id"]] = {"anyOf":[{"type":"null"},entry]}
        if not properties:
            raise ValueError("empty source catalog")
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ConfigError("invalid span catalog for local output schema") from exc
    return {"type":"json_object", "schema":{"type":"object", "properties":properties,
            "required":list(properties), "additionalProperties":False}}


class SpanAdapter(CompletionAdapter):
    def _body(self, request):
        body = super()._body(request)
        constraint = response_format(request.messages) if (request.messages[0].content == REVIEW
                     and protocol().get("response_format")) else None
        if constraint is not None:
            body["response_format"] = constraint
            self.request_audits[request.attempt_id]["generation_payload_sha256"] = payload_hash(body)
        return body
