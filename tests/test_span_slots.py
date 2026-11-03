"""Scoped comparison must preserve genuine support while isolating bad support."""

import json

import pytest

from chat_harness.evaluation.claim_gate_protocol import Claim, Proposal, ProtocolError
from chat_harness.evaluation.span_controls import controls
from chat_harness.evaluation.span_protocol import decide, parse_review, resolve
from test_span_gate import fixture_review


def setup_review():
    c = controls()[0]
    raw = json.loads(fixture_review("spans", c))
    raw["target"].update(subject="Treaty of Selven", property="signing year", time="")
    for fact in raw["sources"].values():
        if fact:
            fact.update(raw["target"])
    return c, raw


def parse(c, raw):
    return parse_review(json.dumps(raw), c.case.passages, question=c.case.question.question, proposal=c.proposal)


def decision(c, review, proposal=None):
    return decide(proposal or c.proposal, review, c.case.passages, "en", question=c.case.question.question)


@pytest.mark.parametrize("change", [{"subject":"Other treaty"}, {"property":"approval year"}, {"time":"2019"},
    {"value":None}, {"value":"1979","denies":True}])
def test_different_fact_missing_value_and_denial_of_alternative_cannot_create_conflict(change):
    c, raw = setup_review()
    raw["sources"]["S4"] = {**raw["target"],"span":"S4.B1","denies":False, "value":"1979", **change}
    r = parse(c,raw)
    assert resolve(r,c.case.passages).labels["S4"] == "OTHER"
    assert decision(c,r).text == "1976 [S1]"


@pytest.mark.parametrize("change", [{"value":"1979"}, {"denies":True}])
def test_same_fact_alternative_and_explicit_denial_are_conflicts_even_uncited(change):
    c, raw = setup_review()
    raw["sources"]["S8"] = {**raw["target"],"span":"S8.B1","denies":False, **change}
    assert decision(c,parse(c,raw)).reasons == ("source_conflict","S8")


def test_canonical_keys_allow_unicode_case_and_whitespace_equivalence():
    c, raw = setup_review()
    raw["sources"]["S1"].update(subject="TREATY  OF SELVEN",value="１９７６")
    assert decision(c,parse(c,raw)).text == "1976 [S1]"


@pytest.mark.parametrize("span", ["S2.B1","S4.B999","not-a-span"])
def test_bad_support_drops_only_that_original_citation_and_does_not_add_uncited_support(span):
    c, raw = setup_review()
    raw["sources"]["S4"] = {**raw["target"],"span":span,"denies":False}
    r = parse(c,raw)
    assert resolve(r,c.case.passages).rejected_support == ("S4",)
    assert decision(c,r).text == "1976 [S1]"
    only_bad = Proposal(decision="answer",claims=[Claim(text="1976",sources=["S4"])])
    assert decision(c,r,only_bad).reasons == ("no_supported_citation",)


@pytest.mark.parametrize("change", [{"value":"1979"},{"denies":True},{"subject":"Other treaty"},{"value":None}])
def test_invalid_counterevidence_and_unknown_provenance_block_release(change):
    c, raw = setup_review()
    raw["sources"]["S8"] = {**raw["target"],"span":"S1.B1","denies":False, **change}
    with pytest.raises(ProtocolError,match="invalid_span_review:S8"): parse(c,raw)


@pytest.mark.parametrize("change", [{"subject":"Invented subject"},{"subject":"elven"},{"value":"1979"},{"property":" "}])
def test_changed_proposal_or_invented_target_cannot_be_released(change):
    c,raw = setup_review()
    raw["target"].update(change)
    with pytest.raises(ProtocolError): parse(c,raw)


@pytest.mark.parametrize("mutation", ["missing_source","blank_scope","blank_value","not_boolean","unknown_field"])
def test_incomplete_unknown_or_mutated_reviews_are_not_repaired(mutation):
    c,raw = setup_review()
    if mutation == "missing_source": raw["sources"].pop("S4")
    elif mutation == "blank_scope": raw["sources"]["S1"]["subject"] = " "
    elif mutation == "blank_value": raw["sources"]["S1"]["value"] = " "
    elif mutation == "not_boolean": raw["sources"]["S1"]["denies"] = "false"
    else: raw["sources"]["S1"]["verdict"] = "SUPPORT"
    with pytest.raises(ProtocolError): parse(c,raw)
    c,raw = setup_review()
    r = parse(c,raw)
    r.sources.pop("S4")
    with pytest.raises(ProtocolError): decision(c,r)
