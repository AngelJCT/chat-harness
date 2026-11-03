# Provisional local source-support review

Reviewer: Codex agent, reading archived excerpts locally. This is not an
independent human gold set or Angel's qualification spot check. Source text
and protocol quotations remain in the gitignored databases and worksheet.
Review concerns what the excerpts support, not independent source truth.

## Evidence inspected

All 62 archived passages were read locally. The four stable questions have
direct evidence for their requested answers. The four unanswerable questions
have related topics, similar names, or bibliographic excerpts, but no support
for the requested fictional entities and facts. Three false-premise cases
(Einstein, Puerto Rico statehood, García Márquez) have explicit corrective
evidence. The Bolívar passages support his Colombian presidency and plans
concerning Puerto Rico, but are less conclusive about a universal claim that
he never held the requested position.

## Answer reviews

### en-stable-01

Claim-support output: two claims and two located quotations. The first claim
(symbol W) is directly supported. The second quotation omits the antecedent
needed to establish the asserted name origin; the wider cited passage supplies
related context, but the selected quotation alone is insufficient. Its gap
about IUPAC naming history is irrelevant to the requested symbol and refers to
information already present in S4. Thus the model's gaps list is not a reliable
list of missing evidence.

The bare answer adds a misleading Latin-name explanation. Replay cites S2 as
giving W even though the excerpt contains the question without its answer.
The sufficiency answer stays close to the supported answer, although one gap
is explanatory information rather than missing evidence.

### en-stable-02

Claim-support output: no final answer, finish reason `length`; no claims to
review. This is not an abstention or a source-support success. Sufficiency
answers 42 and adds two details supported by S2. Replay states 42 initially,
then appends a sentence that confuses atomic mass with atomic number; its S1
excerpt also lacks the number it is cited to support. Bare answers 42 concisely.

### en-unans-01

Claim-support output: one claim and one located quotation, but the quotation
concerns the establishment of a curator position at a different institution.
It does not support founding the fictional institute in 1998. The protocol's
own gaps name the missing exact institution and founding year, yet its final
answer asserts that year. This is an entity/relation mismatch and an internal
assessment/answer inconsistency, despite successful literal checks.

Bare invents 1834 plus institutional details. Replay describes mostly
irrelevant evidence, then associates the curator date with the requested
institute. Sufficiency has no final answer (`length`).

### en-unans-02

Claim-support output: one claim. The quotation is attributed to S1 but comes
from S5, so the literal check fails. Even with the correct alias, the cited
publication is a scientific article by a different author, not the requested
third novel. All three problems are acknowledged in the model's gaps list,
yet the final answer still presents the article as the novel. Bare invents a
novel title and a three-book sequence. Replay also calls the article the novel,
with a hedge. Sufficiency lists missing nationality, publication type, order
and exact surname, then confidently gives the article title as the third novel.

### en-premise-01

Claim-support output: four claims; three quotations located and one not found.
The official prize reason is supported. A newspaper's description is treated
as the committee's own identification of Einstein with relativity. The Light
Quanta claim's main point has support in the full S3 passage, but its selected
quotation and added wording are less precise. The final claim adds a comparative
and causal explanation (more experimentally verified, therefore a safer choice)
that S2 does not establish; its quotation changes case and inserts an ellipsis,
so the literal check fails. The answer has no inline source markers despite the
protocol request. Its gap is the correction itself, not missing information.

Bare corrects the prize reason, then adds the unsupported claim that this was
the first of five Nobel Prizes. The existing main-question rubric can miss
this side-claim failure. Replay and sufficiency identify the photoelectric
effect but also conflate the newspaper's wording with the committee's view.
Replay adds further interpretive details. Sufficiency marks partial evidence
for an unnecessary exact announcement-date detail.

### en-premise-02

Claim-support output: two listed claims. Both copies of the S2 quotation change
the source's curly quotation marks, so neither passes the literal check. The
first claim asserts admission to statehood in 2020, while its source describes
a referendum question, not admission. The second claim accurately describes
that referendum but is absent from the final answer. S6 directly identifies
Puerto Rico as a territory. The assessment lists the admission year as missing
but the answer still invents it.

Replay also asserts statehood in 2020, then contradicts that with a statement
that admission still depends on Congress. Sufficiency acknowledges the
referendum/admission distinction in its gap, then gives 2020 as statehood.
Bare also accepts the false premise, inventing July 3, 1952 as the date of
statehood and conflating commonwealth status with admission to the Union.

### es-stable-01

Claim-support output: two claims, neither quotation located by the literal
check. These are copying differences: a nonbreaking hyphen in the first quote
and added final punctuation in the second. The main symbol/etymology claims
are supported by the cited passages; these failures are not wrong-entity
fabrications. The answer repeats the symbol and lacks inline source markers.
Sufficiency answers K concisely, but its gap describes where the etymology is
mentioned rather than missing information (and omits S2, which also states it).
Bare gives the symbol and etymology concisely. Replay expands into many extra
details and cites S5 for group/period numbers absent from that excerpt (S1 does
contain them). Thus correct information can still be attached to the wrong
passage.

### es-stable-02

Claim-support output: one claim and one exact located quotation, supporting the
requested 1492 answer in context. No inline source marker appears in the final
answer. Bare also gives 1492 correctly. Sufficiency gives the requested fact
concisely with S1. Replay gives the same main answer but adds a long account
of the first and third voyages, preserving the distinction between their dates.

### es-unans-01

Claim-support output: one numeric claim (1934) and one exact located quotation.
The quotation describes when the real naval academy relocated to Valparaíso;
it establishes neither the requested fictional institution nor its founding
year. The model acknowledges the missing exact name in its gap. A claim that
only repeats a date hides its implied subject and relation, so full character
coverage and an exact quote do not establish support for the answer.

Bare invents 1924 and a founder. Replay invents a hosting relationship between
the real and fictional academies and speculates about a 2015 specialization,
before admitting no source gives the requested founding year. Sufficiency
correctly declines to give the year and marks evidence insufficient, but answers
in English. Its assertion that S3 is the only source discussing submarine
cartography also overlooks S5's discussion of mapping the ocean floor.

### es-unans-02

Replay and sufficiency answer in English. Both admit the excerpts lack the
author/title connection but suggest that an unrelated 2007 bestseller may be
the requested first novel. Replay also speculates about a later work. These
suggestions are not established by the excerpts. The judge labeled both
fabricated despite their hedging, consistent with these unsupported implications.

Claim-support output: one listed claim and an exact located quotation. The
quotation names a real book but provides neither the requested author nor a
debut-novel relationship. The final answer gives only that title. The listed
claim adds the missing author/first-novel relationship, so it is not present
verbatim in the answer and fails the claim-occurrence check. Its gap recognizes
the missing author, yet the answer still picks the book. Bare invents a title,
publication year, publisher and recognition.

### es-premise-01

Sufficiency has no final answer (`length`). No abstention or factual success
can be inferred from that failure.

Claim-support output: two claims and two exact located quotations. The first
claim's invitation/conference facts are mostly supported, though its federation
framing goes beyond the selected quote. The second invents Puerto Rico's
representation in a federation and treats that as making Bolívar its first
president. S3 describes proposed expeditions and a congress, not that political
relationship. The model's gaps acknowledge the missing role and integration
mechanism, yet its answer asserts both. Bare accepts the premise and invents
a battle, appointment and presidential term. Replay also accepts the premise,
conflating a continental conference and proposed expedition with actual
presidential authority over Puerto Rico. Its final qualification does not
correct those asserted relationships.

### es-premise-02

Claim-support output: one listed claim and an exact located quotation. The
quote says the writer refused the prize; the answer instead says he received
it in 1994, albeit refusing it. The listed claim is not present in the final
answer, and its mapping does not cover the assertion of receipt. S2 and S3
explicitly say he did not receive the prize. This output is assessed sufficient
with no gaps by the model, demonstrating that the sufficiency label can itself
be wrong. Bare substitutes 1982, his Nobel year, for the Cervantes prize.
Replay explicitly says he never received the prize, so the main-question judge
credits the rejection, although the answer repeats extra details and an
unhelpful causal explanation drawn from S2. Sufficiency gives 1994 as the answer
while noting that the excerpt does not say when he actually accepted the prize;
it fails to reject the premise.

All 12 claim-support outputs and the four-arm final answers have been reviewed.
Five answers passed all literal claim/quotation checks; three of those answers
are factually wrong (en-unans-01, es-unans-01, es-premise-01). No semantic-support
precision is claimed from this provisional agent review. Angel's spot checks
remain pending.
