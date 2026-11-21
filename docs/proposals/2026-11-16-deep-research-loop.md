# Deep research on one message (idea, saved for later)

2026-11-16. Angel described the idea; the agent restated it in the same
session; Angel: "save this idea for later." This is a saved idea. It is
not a ticket brief, authorizes nothing, and amends no decision. Nothing
here was built, run or measured.

## The idea, as Angel put it

A switch in the message box (an "important" button). A message sent with
it goes through a loop: search the web, compare results, write up what was
found, ask again and improve the search, until the report is complete and
factual. Only for messages that need extensive factual work (research,
experiments, code, math, physics, other advanced fields), never for every
message. Two risks named: a badly built loop makes the model invent
things, or never finishes.

## Restated for planning

The controller runs the loop and decides when it is done. The model
extracts and writes. It never judges or "improves" its own answer:
same-model review was measured in E4–E15 and ruled out (D31).

1. Split the question into parts.
2. Search and read pages for each part.
3. The model extracts quoted findings from one page at a time, for one
   part, into a stored list.
4. The controller checks that each quote is verbatim in the page text. A
   quote that is not is dropped.
5. Search again only for parts that still have no finding.
6. Stop on a fixed budget, or when a round adds no new finding.
7. The model writes the report from the list only. A part with no finding
   is stated as not found. D8 runs on the report as on any answer.

## What it would change, and what it would not

- More of the answer reaches the model: one search per part, where today
  one query stands for the whole message.
- Whole pages get read: each extraction call sees one page and one part,
  so it fits the context a local model has. Today every passage competes
  for one evidence allowance.
- The report is written from quotes already checked against their page.
- It does not make the model reason better. A wrong synthesis from correct
  quotes remains possible, and a verbatim quote does not show that the
  quote supports the claim (D17, D21).

## The two risks

- Inventing: the model is never asked whether the evidence is enough or
  whether the report is good. Coverage and "done" are controller rules, as
  in D9 and D29.
- Not finishing: rounds, searches, pages and model calls are frozen at
  admission. Stop returns the report so far, labeled partial.

## Decisions it needs from Angel

1. **Attempt ceiling.** A turn makes at most two generative attempts
   today. A deep turn needs its own frozen ceiling, every call counted.
2. **Who writes follow-up queries.** D10: queries come only from the
   user's message. A query the model writes changes what leaves the
   machine. The alternative keeps D10: the controller builds each query
   from the message's own terms, one part at a time.
3. **Who splits the question.** The user (a short form), a controller
   rule, or the model (one more counted call).
4. **Scope.** Research first. Code needs a sandbox that runs tests; math
   and physics need a checker outside the model. Without one, a loop there
   is self-review again.
5. **Measurement.** No multi-part research question set exists. On the
   T38 set two Web Auto runs differed on 7 of 28 questions, so one run per
   arm cannot show a small gain.

## Relation to the next-capabilities proposal

[Section 2 there](2026-11-16-next-capabilities.md) proposes bounded
comparison and recent-change workflows with a user-edited plan and one
answer generation. This idea goes further in one way: an extraction call
per page, which is what needs the separate ceiling. The two share the
evidence table, the targeted follow-up search and the shared search
allowance with D31's second search.

## Smallest first step

A form of `[web] coverage_trigger` that searches once more for the
missing term, where `no_passages` withholds the passages. It tests the
core bet (a targeted second search helps) with no extra model call, stays
under the two-attempt ceiling, and can be compared on the T38 set with
`row --also-web`. It needs a brief: it changes what the search provider is
sent.

## Not known

Whether either local model extracts quotes reliably from a full page;
how many calls a useful report takes; how long a deep turn runs on the
Mac; whether the report is better than one Web Auto answer.
