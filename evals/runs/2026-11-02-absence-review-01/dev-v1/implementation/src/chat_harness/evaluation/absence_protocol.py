"""E15 clarifies absent evidence within E14's unchanged compact response."""

from chat_harness.evaluation.dispute_protocol import (
    FOOTER, REVIEW as DISPUTE_REVIEW, Review, decide, parse_review, validate_proposal,
)
from chat_harness.evaluation.evidence_protocol import digest


REVIEW = DISPUTE_REVIEW + """

Distinguish a NEGATED FACT from a GAP IN KNOWLEDGE before choosing a label.
"Unknown", "unrecorded", "not available", "not documented" and "not given"
describe what a source knows or reports. They do not assert that the proposed
fact is false. Ask whether the proposed fact could be true while that source's
statement is also true. If yes, that statement is not a contradiction.

Examples of this distinction (not additional evidence):
- "The opening year is unrecorded" does NOT deny an opening in 2010.
  A construction-permit date does not establish or refute the opening year.
- "No consta el año de apertura" NO afirma "no abrió en 2010". Si ninguna
  fuente citada da el año de apertura, corresponde INSUFFICIENT.
- "It did not open in 2010; the actual year is unknown" DOES deny 2010.
  The unknown actual year does not cancel this explicit denial: CONTRADICTED.
- "The author is unidentified" alone does not deny any proposed author;
  "A did not write it; the author is unidentified" explicitly denies A.

Only a source actually asserting an incompatible fact or denying the proposed
fact qualifies for CONTRADICTED. If there is no such source, assess support:
use INSUFFICIENT if the necessary fact is absent from the cited evidence;
use SUPPORTED if the cited evidence establishes it. A knowledge gap in another
source does not veto positive support. Do not interpret an unrelated date,
entity or role as either support or contradiction. Return the same single
review form; do not add a second review, explanation, or revised answer."""


def protocol():
    return {"name": "e15_missing_information_v1", "review_instruction_sha256": digest(REVIEW),
            "review_footer_sha256": digest(FOOTER)}
