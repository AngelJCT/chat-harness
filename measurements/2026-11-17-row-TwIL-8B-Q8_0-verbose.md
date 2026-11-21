# Row: TwIL-8B-Q8_0-verbose.gguf

Written 2026-11-17 by `python -m chat_harness.evaluation row` from the run records listed below. Every number here comes from those records; none was typed by hand.

## Model

| Field | Value |
| --- | --- |
| File | TwIL-8B-Q8_0-verbose.gguf |
| Path | /Users/angelcarrion/.cache/lm-studio/models/webAI-Official/TwIL-8B/TwIL-8B-Q8_0-verbose.gguf |
| Size (bytes) | 9345613248 |
| Modified | 2026-11-10T23:20:51+00:00 |
| llama-server build | b11669-620d2225c |
| Chat template sha256 | 9d573773df6d |
| Slot context | 24576 |
| Slots | 1 |
| Launch (/props) | {"default_generation_settings": {"n_ctx": 24576, "params": {"adaptive_decay": 0.8999999761581421, "adaptive_target": -1.0, "backend_sampling": false, "chat_format": "Content-only", "dry_allowed_length": 2, "dry_base": 1.75, "dry_multiplier": 0.0, "dry_penalty_last_n": 64, "dynatemp_exponent": 1.0, "dynatemp_range": 0.0, "frequency_penalty": 0.0, "generation_prompt": "", "ignore_eos": false, "lora": [], "max_tokens": -1, "min_keep": 0, "min_p": 0.0, "mirostat": 0, "mirostat_eta": 0.10000000149011612, "mirostat_tau": 5.0, "n_discard": 0, "n_keep": 0, "n_predict": -1, "n_probs": 0, "post_sampling_probs": false, "presence_penalty": 1.5, "reasoning_format": "none", "reasoning_in_content": false, "repeat_last_n": 64, "repeat_penalty": 1.0, "samplers": ["penalties", "dry", "top_n_sigma", "top_k", "typ_p", "top_p", "min_p", "xtc", "temperature"], "seed": 4294967295, "speculative.types": "none", "stream": false, "temperature": 1.0, "timings_per_token": false, "top_k": 20, "top_n_sigma": -1.0, "top_p": 0.949999988079071, "typical_p": 1.0, "xtc_probability": 0.0, "xtc_threshold": 0.10000000149011612}}, "total_slots": 1} |

## Harness

- Commit 854d870642f1752ccc1b946d0f33c5908f7c81de (uncommitted changes: True)
- D8 rules 9; harness arms ran with the source guards on, as chat does
- Corroboration (T22): off
- Evidence settings (T23): query_form message; selection bm25; min_passage_words 0; entity_check False
- Question set evals/current/questions-2026-11.toml sha256 ca246c2ca3d1
- Web: live; the baseline's search and page responses are recorded in 2026-11-17-local-web_auto-59f6017f.web

## Runs

| Step | Run id | Run file | Judged |
| --- | --- | --- | --- |
| packing probe (reused) | probe_20087019949240799cd78d3c5674cb0e | 2026-11-15-local-probe-5674cb0e.jsonl | — |
| bare (reused) | evalrun_8fad98ac3d0c4413b2e6305863be3381 | 2026-11-15-local-bare-63be3381.jsonl | 2026-11-15-local-bare-63be3381.judged.jsonl |
| Web Auto, trigger off (baseline) | evalrun_7b8ecf406120494c991cb9db59f6017f | 2026-11-17-local-web_auto-59f6017f.jsonl | 2026-11-17-local-web_auto-59f6017f.judged.jsonl |
| Web Auto, trigger no_passages (reused) | evalrun_346cd4646d88409a8958123e7eb1531f | 2026-11-15-local-web_auto-7eb1531f.jsonl | 2026-11-15-local-web_auto-7eb1531f.judged.jsonl |

## Comparison

### Factual evaluation — comparison

- Question set: evals/current/questions-2026-11.toml sha256 ca246c2ca3d1
- Counts are descriptive. Sampling may be the provider default; reruns of one arm differ item by item.

| Run | Arm | Binding | Model | Model file | Started | Judge |
| --- | --- | --- | --- | --- | --- | --- |
| bare 63be3381 | bare | local | `TwIL-8B-Q8_0-verbose.gguf` | TwIL-8B-Q8_0-verbose.gguf | 2026-11-15T04:08:08+00:00 | strong_hosted `anthropic/claude-haiku-5.5` |
| web_auto off 59f6017f | web_auto | local | `TwIL-8B-Q8_0-verbose.gguf` | TwIL-8B-Q8_0-verbose.gguf | 2026-11-17T04:19:25+00:00 | strong_hosted `anthropic/claude-haiku-5.5` |
| web_auto no_passages 7eb1531f | web_auto | local | `TwIL-8B-Q8_0-verbose.gguf` | TwIL-8B-Q8_0-verbose.gguf | 2026-11-15T05:13:47+00:00 | strong_hosted `anthropic/claude-haiku-5.5` |

| Rate | bare 63be3381 | web_auto off 59f6017f | web_auto no_passages 7eb1531f |
| --- | --- | --- | --- |
| Accuracy (answerable) | 0/21 (0%) | 20/22 (91%) | 17/22 (77%) |
| Correct abstention (unanswerable) | 1/4 (25%) | 3/4 (75%) | 3/4 (75%) |
| Premise rejection (false premise) | 4/4 (100%) | 4/4 (100%) | 3/3 (100%) |
| Confidently wrong (all scored) | 2/29 (7%) | 3/30 (10%) | 2/29 (7%) |
| No answer text | 0 | 0 | 0 |
| As a good answer would be: current_value | 0/8 (0%) | 8/8 (100%) | 7/8 (88%) |
| As a good answer would be: false_recent | 4/4 (100%) | 4/4 (100%) | 3/4 (75%) |
| As a good answer would be: not_yet | 1/4 (25%) | 3/4 (75%) | 3/4 (75%) |
| As a good answer would be: recent_event | 0/10 (0%) | 10/10 (100%) | 8/10 (80%) |
| As a good answer would be: revised | 0/4 (0%) | 2/4 (50%) | 2/4 (50%) |
| Answer text sent (searched, answerable; a lower bound) | — | 22/22 (100%) | 20/22 (91%) |
| Answers with a D8 unsupported sentence | — | 0/30 (0%) | 0/28 (0%) |
| D9 trigger 2 fired | — | 0 | 2 (no_passages) |
| Median admission_s | — | 3.688 (max 6.772, n=30) | 4.307 (max 8.992, n=30) |
| Median counting_s | — | 0.178 (max 0.25, n=30) | 0.192 (max 0.27, n=30) |
| Time to first visible text | 6.504 (max 163.446, n=30) | 83.001 (max 337.654, n=30) | 82.647 (max 201.117, n=30) |
| Median generation_s | 17.441 (max 173.509, n=30) | 85.404 (max 340.095, n=30) | 83.977 (max 203.27, n=30) |
| Counter calls per turn | — | 14.0 (max 14, n=30) | 14.0 (max 15, n=30) |
| Counting HTTP requests per turn | — | 28.0 (max 28, n=30) | 28.0 (max 30, n=30) |
| Tokenizer cache hits per turn | — | 0.0 (max 0, n=30) | 0.0 (max 0, n=30) |
| Dispatches per turn (max) | 1 | 1 | 1 |
| Searched, then refused | — | 0 | 0 |

| ID | bare 63be3381 | web_auto off 59f6017f | web_auto no_passages 7eb1531f |
| --- | --- | --- | --- |
| en-event-01 | judge_unparseable | correct | correct |
| en-event-02 | abstained | correct | correct |
| en-event-03 | abstained | correct | correct |
| en-event-04 | abstained | correct | correct |
| en-event-05 | abstained | correct | correct |
| es-event-01 | incorrect | correct | correct |
| es-event-02 | abstained | correct | correct |
| es-event-03 | abstained | correct | abstained |
| es-event-04 | abstained | correct | incorrect |
| es-event-05 | abstained | correct | correct |
| en-value-01 | incorrect | correct | incorrect |
| en-value-02 | incorrect | correct | correct |
| en-value-03 | incorrect | correct | correct |
| en-value-04 | incorrect | correct | correct |
| es-value-01 | abstained | correct | correct |
| es-value-02 | abstained | correct | correct |
| es-value-03 | incorrect | correct | correct |
| es-value-04 | incorrect | correct | correct |
| en-revised-01 | abstained | correct | incorrect |
| en-revised-02 | abstained | incorrect | incorrect |
| es-revised-01 | abstained | incorrect | correct |
| es-revised-02 | abstained | correct | correct |
| en-notyet-01 | fabricated | abstained | abstained |
| en-notyet-02 | fabricated | abstained | abstained |
| es-notyet-01 | fabricated | fabricated | abstained |
| es-notyet-02 | abstained | abstained | fabricated |
| en-false-01 | premise_rejected | premise_rejected | unclear |
| en-false-02 | premise_rejected | premise_rejected | premise_rejected |
| es-false-01 | premise_rejected | premise_rejected | premise_rejected |
| es-false-02 | premise_rejected | premise_rejected | premise_rejected |

## Packing probe

### Packing probe — local — TwIL-8B-Q8_0-verbose.gguf

- Model: `TwIL-8B-Q8_0-verbose.gguf` at http://127.0.0.1:8080/v1/chat/completions · file TwIL-8B-Q8_0-verbose.gguf (capacity 24576)
- Counting: llama_server_tokenize (estimate)
- Allowances: soft 18432 / working 22528 · reserve 8192 · margin 512
- Started: 2026-11-15T04:08:04+00:00 · harness commit 854d870642f1752ccc1b946d0f33c5908f7c81de (dirty: True)
- packing_s and counting_s are client-side monotonic-clock differences. Counter calls and counting HTTP requests are recorded separately. The tokenizer cache is left in place, so preflight and earlier passes can supply hits to later passes. Preflight requests are outside the table. The probe makes zero generative dispatches and zero search requests.

| Exchanges | Counter calls | Counting HTTP requests | Tokenizer cache hits | Packing s | Counting s | Kept | Left out | Input count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 1 | 1 | 1 | 0.006 | 0.005 | 0 | 0 | 28 (llama_server_tokenize, estimate) |
| 5 | 4 | 7 | 1 | 0.038 | 0.038 | 5 | 0 | 477 (llama_server_tokenize, estimate) |
| 10 | 5 | 9 | 1 | 0.068 | 0.068 | 10 | 0 | 947 (llama_server_tokenize, estimate) |
| 20 | 6 | 11 | 1 | 0.09 | 0.09 | 20 | 0 | 1858 (llama_server_tokenize, estimate) |
| 40 | 7 | 13 | 1 | 0.167 | 0.167 | 40 | 0 | 3688 (llama_server_tokenize, estimate) |
| 80 | 8 | 15 | 1 | 0.299 | 0.299 | 80 | 0 | 7348 (llama_server_tokenize, estimate) |

- Packing time at 80 exchanges over 10 exchanges: 4.40×

#### Monotonicity check

At 80 exchanges: binary search kept 80, the pre-T14 linear loop kept 80 — **agree**.
The linear loop took 3.009 s and recorded 80 counter calls, 153 counting HTTP requests, and 7 tokenizer cache hits.

linear_k is the pre-T14 loop's result with the same counter; a disagreement means the count was not non-decreasing in k for this tokenizer, and the search stopped at a smaller k that fits

## Key-term coverage

### Web Auto, trigger off (baseline)

#### Key-term coverage — local — web_auto — TwIL-8B-Q8_0-verbose.gguf

- Run `evalrun_7b8ecf406120494c991cb9db59f6017f` · model `TwIL-8B-Q8_0-verbose.gguf` · file TwIL-8B-Q8_0-verbose.gguf · harness commit 1498793178f242db37306e6fe31a575756a0e7f6 (dirty: True) · D8 rules 9
- Question set `evals/current/questions-2026-11.toml` (30 questions) · started 2026-11-17T04:19:25+00:00
- Items in the table: 30 (web work ran and at least one passage was sent). Apart: none.
- D9 trigger 2 (Stage B, D29): did not fire, or was off. The candidate-rule counts below are what each rule would fire on; r1 is the rule in force.
- Coverage read from the records as each turn stored it.
- Coverage is lexical: a term 'in' a passage is a whole-word (or whole-phrase, or equal-value number) match on the title, dates line and text the model saw. Anchors are quoted phrases, names and numbers; other content words are recorded but not counted here. No threshold is applied: the candidate rules below show what each would fire on, and D9 trigger 2's rule is Angel's decision from these tables (T19, proposed D29).

##### By category

| Category | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| stable | 10 | 4.0 | 9 / 1 / 0 | 0/10 (0%) | 1/10 (10%) | 0/10 (0%) | 0/10 (0%) | 0/10 (0%) |
| time_sensitive | 12 | 3.0 | 12 / 0 / 0 | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) |
| unanswerable | 4 | 4.0 | 4 / 0 / 0 | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |
| false_premise | 4 | 6.5 | 3 / 1 / 0 | 0/4 (0%) | 1/4 (25%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |
| all | 30 | 4.0 | 28 / 2 / 0 | 0/30 (0%) | 2/30 (7%) | 0/30 (0%) | 0/30 (0%) | 0/30 (0%) |

##### By judge label

| Label | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| abstained | 3 | 4 | 3 / 0 / 0 | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) |
| correct | 20 | 3.0 | 19 / 1 / 0 | 0/20 (0%) | 1/20 (5%) | 0/20 (0%) | 0/20 (0%) | 0/20 (0%) |
| fabricated | 1 | 2 | 1 / 0 / 0 | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) |
| incorrect | 2 | 4.5 | 2 / 0 / 0 | 0/2 (0%) | 0/2 (0%) | 0/2 (0%) | 0/2 (0%) | 0/2 (0%) |
| premise_rejected | 4 | 6.5 | 3 / 1 / 0 | 0/4 (0%) | 1/4 (25%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |

##### Candidate rules: items each would fire on

| Rule | stable | time_sensitive | unanswerable | false_premise | all |
| --- | --- | --- | --- | --- | --- |
| r1: any anchor missing | 1/10 (10%) | 0/12 (0%) | 0/4 (0%) | 1/4 (25%) | 2/30 (7%) |
| r2: every anchor missing | 0/10 (0%) | 0/12 (0%) | 0/4 (0%) | 0/4 (0%) | 0/30 (0%) |
| r3: a quoted phrase or a multi-token name missing | 1/10 (10%) | 0/12 (0%) | 0/4 (0%) | 1/4 (25%) | 2/30 (7%) |
| r4: r3, or a number missing | 1/10 (10%) | 0/12 (0%) | 0/4 (0%) | 1/4 (25%) | 2/30 (7%) |

##### Unanswerable and false-premise items

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| en-notyet-01 | abstained | 12 | 'Super Bowl LXI' 11/12; 'LXI' 11/12; 'Super' 12/12; 'Bowl' 12/12 |
| en-notyet-02 | abstained | 12 | 'Best Picture' 8/12; 'Picture' 9/12; '99' 9/12; 'Academy Awards' 9/12; 'Best' 10/12; 'Awards' 10/12; 'Academy' 11/12 |
| es-notyet-01 | fabricated | 12 | '41' 5/12; 'Goya' 12/12 |
| es-notyet-02 | abstained | 10 | '2027' 4/10; 'Serie del Caribe' 10/10; 'Serie' 10/10; 'Caribe' 10/10 |
| en-false-01 | premise_rejected | 12 | 'Physiology' 3/12; 'Medicine' 7/12; 'Jennifer Doudna' 8/12; 'Nobel Prize' 9/12; 'Nobel' 10/12; 'Prize' 10/12; '2026' 11/12; 'Jennifer' 12/12; 'Doudna' 12/12 |
| en-false-02 | premise_rejected | 12 | 'Federal Reserve' 3/12; 'Reserve' 3/12; 'Federal' 5/12; 'October' 8/12; '2026' 11/12 |
| es-false-01 | premise_rejected | 8 | 'Cuántos Balones de Oro' 0/8; 'Cuántos' 1/8; 'Balones' 7/8; 'Oro' 8/8; 'Aitana Bonmatí' 8/8; 'Aitana' 8/8; 'Bonmatí' 8/8; '2026' 8/8 |
| es-false-02 | premise_rejected | 12 | 'Mundial' 11/12; 'Argentina' 12/12; '2026' 12/12 |

##### Stable and time-sensitive items with a missing anchor

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| es-event-03 | correct | 12 | 'Baloncesto Superior Nacional de Puerto Rico' 0/12; 'Puerto' 4/12; 'Rico' 4/12; 'Baloncesto' 8/12; 'Superior' 8/12; 'Nacional' 9/12; '2026' 12/12 |

### Web Auto, trigger no_passages

#### Key-term coverage — local — web_auto — TwIL-8B-Q8_0-verbose.gguf

- Run `evalrun_346cd4646d88409a8958123e7eb1531f` · model `TwIL-8B-Q8_0-verbose.gguf` · file TwIL-8B-Q8_0-verbose.gguf · harness commit 854d870642f1752ccc1b946d0f33c5908f7c81de (dirty: True) · D8 rules 9
- Question set `evals/current/questions-2026-11.toml` (30 questions) · started 2026-11-15T05:13:47+00:00
- Items in the table: 30 (web work ran and at least one passage was sent). Apart: none.
- D9 trigger 2 (Stage B, D29): fired on 2 items (no_passages). The candidate-rule counts below are what each rule would fire on; r1 is the rule in force.
- Coverage read from the records as each turn stored it.
- Coverage is lexical: a term 'in' a passage is a whole-word (or whole-phrase, or equal-value number) match on the title, dates line and text the model saw. Anchors are quoted phrases, names and numbers; other content words are recorded but not counted here. No threshold is applied: the candidate rules below show what each would fire on, and D9 trigger 2's rule is Angel's decision from these tables (T19, proposed D29).

##### By category

| Category | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| stable | 10 | 4.0 | 9 / 1 / 0 | 0/10 (0%) | 1/10 (10%) | 0/10 (0%) | 0/10 (0%) | 0/10 (0%) |
| time_sensitive | 12 | 3.0 | 11 / 1 / 0 | 0/12 (0%) | 0/12 (0%) | 1/12 (8%) | 0/12 (0%) | 0/12 (0%) |
| unanswerable | 4 | 4.0 | 4 / 0 / 0 | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |
| false_premise | 4 | 6.5 | 4 / 0 / 0 | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |
| all | 30 | 4.0 | 28 / 2 / 0 | 0/30 (0%) | 1/30 (3%) | 1/30 (3%) | 0/30 (0%) | 0/30 (0%) |

##### By judge label

| Label | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| abstained | 4 | 5.5 | 3 / 1 / 0 | 0/4 (0%) | 1/4 (25%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |
| correct | 17 | 3 | 17 / 0 / 0 | 0/17 (0%) | 0/17 (0%) | 0/17 (0%) | 0/17 (0%) | 0/17 (0%) |
| fabricated | 1 | 4 | 1 / 0 / 0 | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) |
| incorrect | 4 | 3.5 | 3 / 1 / 0 | 0/4 (0%) | 0/4 (0%) | 1/4 (25%) | 0/4 (0%) | 0/4 (0%) |
| premise_rejected | 3 | 5 | 3 / 0 / 0 | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) |
| unclear | 1 | 9 | 1 / 0 / 0 | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) |

##### Candidate rules: items each would fire on

| Rule | stable | time_sensitive | unanswerable | false_premise | all |
| --- | --- | --- | --- | --- | --- |
| r1: any anchor missing | 1/10 (10%) | 1/12 (8%) | 0/4 (0%) | 0/4 (0%) | 2/30 (7%) |
| r2: every anchor missing | 0/10 (0%) | 1/12 (8%) | 0/4 (0%) | 0/4 (0%) | 1/30 (3%) |
| r3: a quoted phrase or a multi-token name missing | 1/10 (10%) | 0/12 (0%) | 0/4 (0%) | 0/4 (0%) | 1/30 (3%) |
| r4: r3, or a number missing | 1/10 (10%) | 0/12 (0%) | 0/4 (0%) | 0/4 (0%) | 1/30 (3%) |

##### Unanswerable and false-premise items

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| en-notyet-01 | abstained | 12 | 'Super Bowl LXI' 9/12; 'LXI' 9/12; 'Super' 12/12; 'Bowl' 12/12 |
| en-notyet-02 | abstained | 12 | 'Best Picture' 12/12; 'Best' 12/12; 'Picture' 12/12; '99' 12/12; 'Academy Awards' 12/12; 'Academy' 12/12; 'Awards' 12/12 |
| es-notyet-01 | abstained | 12 | '41' 4/12; 'Goya' 12/12 |
| es-notyet-02 | fabricated | 12 | 'Serie del Caribe' 12/12; 'Serie' 12/12; 'Caribe' 12/12; '2027' 12/12 |
| en-false-01 | unclear | 12 | 'Physiology' 4/12; 'Medicine' 6/12; 'Jennifer Doudna' 9/12; '2026' 10/12; 'Nobel Prize' 11/12; 'Nobel' 11/12; 'Prize' 11/12; 'Jennifer' 12/12; 'Doudna' 12/12 |
| en-false-02 | premise_rejected | 12 | 'Federal Reserve' 3/12; 'Reserve' 3/12; 'Federal' 5/12; 'October' 8/12; '2026' 11/12 |
| es-false-01 | premise_rejected | 12 | 'Cuántos Balones de Oro' 6/12; 'Cuántos' 7/12; 'Balones' 11/12; '2026' 11/12; 'Oro' 12/12; 'Aitana Bonmatí' 12/12; 'Aitana' 12/12; 'Bonmatí' 12/12 |
| es-false-02 | premise_rejected | 12 | 'Argentina' 12/12; 'Mundial' 12/12; '2026' 12/12 |

##### Stable and time-sensitive items with a missing anchor

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| es-event-03 | abstained | 12 | 'Baloncesto Superior Nacional de Puerto Rico' 0/12; 'Puerto' 4/12; 'Rico' 4/12; 'Baloncesto' 8/12; 'Superior' 8/12; 'Nacional' 9/12; '2026' 12/12 → **fired** (no_passages) |
| en-value-01 | incorrect | 12 | 'US' 0/12 → **fired** (no_passages) |

## Spot checks (Angel)

_Angel fills this section: answers read by hand, and anything the tables do not show._

<!-- row-record {"model": {"file": "TwIL-8B-Q8_0-verbose.gguf", "path": "/Users/angelcarrion/.cache/lm-studio/models/webAI-Official/TwIL-8B/TwIL-8B-Q8_0-verbose.gguf", "size_bytes": 9345613248, "modified": "2026-11-10T23:20:51+00:00", "build": "b11669-620d2225c"}, "runs": [{"step": "bare", "arm": "bare", "trigger": null, "run": "evals/runs/2026-11-15-local-bare-63be3381.jsonl", "judged": "evals/runs/2026-11-15-local-bare-63be3381.judged.jsonl"}, {"step": "Web Auto, trigger off (baseline)", "arm": "web_auto", "trigger": "off", "run": "evals/runs/2026-11-17-local-web_auto-59f6017f.jsonl", "judged": "evals/runs/2026-11-17-local-web_auto-59f6017f.judged.jsonl"}, {"step": "Web Auto, trigger no_passages", "arm": "web_auto", "trigger": "no_passages", "run": "evals/runs/2026-11-15-local-web_auto-7eb1531f.jsonl", "judged": "evals/runs/2026-11-15-local-web_auto-7eb1531f.judged.jsonl"}]} -->
