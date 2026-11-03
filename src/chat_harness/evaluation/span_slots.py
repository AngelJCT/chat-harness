"""E11 v3: compare explicit model-extracted scope keys, not verdict booleans.

Exact equality is the declared canonical-key contract, not a lexical score
or entailment threshold. Extraction/alias mistakes can still cause bad outcomes.
"""

from dataclasses import dataclass
import re
import unicodedata

from pydantic import Field

from chat_harness.evaluation.claim_gate_protocol import ProtocolError, Strict
from chat_harness.evaluation.span_evidence import catalog


class Target(Strict):
    subject: str = Field(min_length=1, max_length=300)
    property: str = Field(min_length=1, max_length=160)
    time: str = Field(max_length=80)
    value: str = Field(min_length=1, max_length=1000)


class Fact(Strict):
    span: str = Field(min_length=1, max_length=64)
    subject: str = Field(min_length=1, max_length=300)
    property: str = Field(min_length=1, max_length=160)
    time: str = Field(max_length=80)
    value: str | None = Field(max_length=1000)
    denies: bool


class SlotsReview(Strict):
    target: Target
    sources: dict[str, Fact | None]


@dataclass(frozen=True)
class Resolved:
    labels: dict[str,str]
    selected: dict[str,str]
    rejected_support: tuple[str,...]


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC",value).casefold().split())


def validate_target(review, question, proposal):
    if not question or proposal is None or proposal.decision != "answer" or len(proposal.claims) != 1:
        raise ProtocolError("missing_fact_target_context")
    subject = normalize(review.target.subject)
    if not subject or not re.search(r"(?<!\w)"+re.escape(subject)+r"(?!\w)",normalize(question)):
        raise ProtocolError("fact_subject_not_in_question")
    if normalize(review.target.value) != normalize(proposal.claims[0].text):
        raise ProtocolError("fact_target_changed_proposal")
    if not normalize(review.target.property):
        raise ProtocolError("blank_fact_property")


def scope(value):
    return tuple(normalize(getattr(value,key)) for key in ("subject","property","time"))


def resolve_slots(review, passages):
    expected = {f"S{n}" for n in range(1,len(passages)+1)}
    if not expected or set(review.sources) != expected:
        raise ProtocolError("span_source_coverage")
    spans = {s.id:s for s in catalog(passages)}
    labels,selected,rejected = {},{},[]
    for sid,fact in review.sources.items():
        label = "OTHER"
        if fact is None:
            labels[sid] = label
            continue
        if not normalize(fact.subject) or not normalize(fact.property):
            raise ProtocolError(f"unknown_fact_scope:{sid}")
        if fact.value is not None and not normalize(fact.value):
            raise ProtocolError(f"blank_fact_value:{sid}")
        if scope(fact) == scope(review.target) and fact.value is not None:
            same_value = normalize(fact.value) == normalize(review.target.value)
            if fact.denies:
                label = "CONFLICT" if same_value else "OTHER"
            else:
                label = "SUPPORT" if same_value else "CONFLICT"
        span = spans.get(fact.span)
        if span is None or span.source != sid or not span.text.strip():
            if label == "SUPPORT":
                rejected.append(sid)
                label = "OTHER"
            else:
                raise ProtocolError(f"invalid_span_review:{sid}")
        else:
            selected[sid] = span.id
        labels[sid] = label
    return Resolved(labels,selected,tuple(sorted(rejected)))
