"""E11 lossless addressing and the boundaries of source-local failure isolation."""

from dataclasses import replace
import json

import pytest

from chat_harness.evaluation.claim_gate_protocol import Claim, Proposal, ProtocolError
from chat_harness.evaluation.span_controls import controls
from chat_harness.evaluation.span_evidence import catalog, catalog_hash
from chat_harness.evaluation.span_protocol import decide, parse_review as parse_current, resolve
from test_span_gate import fixture_review as current_fixture


def parse_review(raw, passages):
    return parse_current(raw, passages, version="e11_scoped_spans_v2")


def fixture_review(arm, control):
    return current_fixture(arm, control, version="v2")


@pytest.mark.parametrize("raw", ["", "null", "[]", "{}", '{"S1":"SUPPORT"}',
    '{"S1":{"span":"S1.B1","fact":"Synthetic fixture fact.", "same_fact":"true","agrees":true}}',
    '{"S1":{"span":"S1.B1","fact":"Synthetic fixture fact.", "same_fact":1,"agrees":true}}',
    '{"S1":{"span":"S1.B1","fact":"Synthetic fixture fact.", "same_fact":true,"agrees":true,"extra":1}}',
    '{"S1":{"span":"S1.B1","fact":"Synthetic fixture fact.", "same_fact":true}}', '{"S1":null,"S1":null}',
    '{"S1":null,"S2":null}', '{"S1":null} approved'])
def test_malformed_unknown_scope_or_incomplete_reviews_are_not_repaired(raw):
    with pytest.raises(ProtocolError): parse_review(raw, controls()[0].case.passages[:1])


@pytest.mark.parametrize("title,text", [(None,"x"), ("", "   \n"),
    ("A title. Year 2014", "[0:01] Opened [0:08] in 2014.\nNext sentence.  Still here!\n"),
    ("¿Pregunta?", "Sí. 1.007 km. 引用。\n\nEnd without punctuation"),
    ("Heading", "A very long unpunctuated text " * 100)])
def test_spans_preserve_all_characters_and_offsets(title, text):
    p = replace(controls()[0].case.passages[0], title=title, text=text)
    spans = catalog((p,))
    assert len({s.id for s in spans}) == len(spans)
    for field in ("title", "text"):
        selected = [s for s in spans if s.field == field]
        original = getattr(p, field) or ""
        assert "".join(s.text for s in selected) == original
        assert all(original[s.start:s.end] == s.text for s in selected)
        assert all(a.end == b.start for a,b in zip(selected,selected[1:]))
    assert catalog_hash((p,)) != catalog_hash((replace(p,text=text+"!"),))


def test_different_fact_cannot_create_conflict_and_title_support_is_available():
    c = controls()[14]  # Title-only answer from E10.
    raw = json.loads(fixture_review("spans", c))
    raw["S4"] = {"span":"S4.B1", "fact":"Synthetic fixture fact.", "same_fact":False, "agrees":False}
    r = parse_review(json.dumps(raw), c.case.passages)
    assert resolve(r,c.case.passages).labels["S4"] == "OTHER"
    assert decide(c.proposal,r,c.case.passages,"en").text == "2017 [S1]"


@pytest.mark.parametrize("span", ["S2.B1", "S4.B999", "not-a-span"])
def test_invalid_support_is_local_and_cannot_supply_a_citation(span):
    c = controls()[0]
    raw = json.loads(fixture_review("spans", c))
    raw["S4"] = {"span":span,"fact":"Synthetic fixture fact.", "same_fact":True,"agrees":True}
    review = parse_review(json.dumps(raw), c.case.passages)
    resolved = resolve(review,c.case.passages)
    assert resolved.labels["S4"] == "OTHER" and resolved.rejected_support == ("S4",)
    assert decide(c.proposal,review,c.case.passages,"en").text == "1976 [S1]"
    only_bad = Proposal(decision="answer",claims=[Claim(text="1976",sources=["S4"])])
    assert decide(only_bad,review,c.case.passages,"en").reasons == ("no_supported_citation",)


@pytest.mark.parametrize("same_fact,agrees", [(True,False),(False,False),(False,True)])
def test_invalid_counterevidence_or_other_provenance_blocks_release(same_fact,agrees):
    c = controls()[0]
    raw = json.loads(fixture_review("spans",c))
    raw["S8"] = {"span":"S1.B1","fact":"Synthetic fixture fact.", "same_fact":same_fact,"agrees":agrees}
    with pytest.raises(ProtocolError,match="invalid_span_review:S8"):
        parse_review(json.dumps(raw),c.case.passages)


def test_valid_uncited_conflict_survives_bad_support_and_mutation_is_rechecked():
    c = controls()[1]
    raw = json.loads(fixture_review("spans",c))
    raw["S4"] = {"span":"S4.B999","fact":"Synthetic fixture fact.", "same_fact":True,"agrees":True}
    review = parse_review(json.dumps(raw),c.case.passages)
    assert decide(c.proposal,review,c.case.passages,"en").reasons == ("source_conflict","S8")
    review.root.pop("S4")
    with pytest.raises(ProtocolError): decide(c.proposal,review,c.case.passages,"en")
