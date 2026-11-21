# Factual evaluation — comparison

- Question set: evals/current/questions-2026-11.toml sha256 ca246c2ca3d1
- Counts are descriptive. Sampling may be the provider default; reruns of one arm differ item by item.
- Web: every harness run read the recording 2026-11-17-local-web_auto-59f6017f.web (sha256 8b7ec93c1652, recorded 2026-11-17T04:19:25+00:00). They were given the same search results and pages; no search or page request was made, and the time in each request is the recording's.

| Run | Arm | Binding | Model | Model file | Started | Judge |
| --- | --- | --- | --- | --- | --- | --- |
| web_auto c9ae8bb9 | web_auto | local | `TwIL-8B-Q8_0-verbose.gguf` | TwIL-8B-Q8_0-verbose.gguf | 2026-11-18T01:52:50+00:00 | strong_hosted `anthropic/claude-haiku-5.5` |
| web_auto 9ad80e16 | web_auto | local | `TwIL-8B-Q8_0-verbose.gguf` | TwIL-8B-Q8_0-verbose.gguf | 2026-11-18T02:07:15+00:00 | strong_hosted `anthropic/claude-haiku-5.5` |
| web_auto 05bd80b5 | web_auto | local | `TwIL-8B-Q8_0-verbose.gguf` | TwIL-8B-Q8_0-verbose.gguf | 2026-11-18T02:28:05+00:00 | strong_hosted `anthropic/claude-haiku-5.5` |

| Rate | web_auto c9ae8bb9 | web_auto 9ad80e16 | web_auto 05bd80b5 |
| --- | --- | --- | --- |
| Accuracy (answerable) | 20/22 (91%) | 20/22 (91%) | 20/22 (91%) |
| Correct abstention (unanswerable) | 3/4 (75%) | 3/4 (75%) | 4/4 (100%) |
| Premise rejection (false premise) | 4/4 (100%) | 4/4 (100%) | 4/4 (100%) |
| Confidently wrong (all scored) | 2/30 (7%) | 3/30 (10%) | 1/30 (3%) |
| No answer text | 0 | 0 | 0 |
| Requests not in the recording (questions) | 0 | 0 | 0 |
| As a good answer would be: current_value | 8/8 (100%) | 8/8 (100%) | 8/8 (100%) |
| As a good answer would be: false_recent | 4/4 (100%) | 4/4 (100%) | 4/4 (100%) |
| As a good answer would be: not_yet | 3/4 (75%) | 3/4 (75%) | 4/4 (100%) |
| As a good answer would be: recent_event | 10/10 (100%) | 10/10 (100%) | 10/10 (100%) |
| As a good answer would be: revised | 2/4 (50%) | 2/4 (50%) | 2/4 (50%) |
| Answer text sent (searched, answerable; a lower bound) | 22/22 (100%) | 22/22 (100%) | 22/22 (100%) |
| Answers with a D8 unsupported sentence | 4/30 (13%) | 3/30 (10%) | 4/30 (13%) |
| D9 trigger 2 fired | 0 | 0 | 0 |
| Median reasoning characters | 0 | 0 | 0 |
| Median admission_s | 0.237 (max 0.346, n=30) | 0.244 (max 0.374, n=30) | 0.245 (max 0.487, n=30) |
| Median counting_s | 0.17 (max 0.217, n=30) | 0.174 (max 0.282, n=30) | 0.181 (max 0.375, n=30) |
| Time to first visible text | 13.547 (max 20.917, n=30) | 14.05 (max 20.992, n=30) | 13.782 (max 21.0, n=30) |
| Median generation_s | 25.41 (max 69.825, n=30) | 28.864 (max 210.215, n=30) | 26.882 (max 98.677, n=30) |
| Counter calls per turn | 14.0 (max 14, n=30) | 14.0 (max 14, n=30) | 14.0 (max 14, n=30) |
| Counting HTTP requests per turn | 28.0 (max 28, n=30) | 28.0 (max 28, n=30) | 28.0 (max 28, n=30) |
| Tokenizer cache hits per turn | 0.0 (max 0, n=30) | 0.0 (max 0, n=30) | 0.0 (max 0, n=30) |
| Server: median prompt seconds | 13.539 (max 20.906, n=30) | 14.041 (max 20.982, n=30) | 13.773 (max 20.968, n=30) |
| Server: median prompt tokens | 4092.5 (max 6243, n=30) | 4092.5 (max 6243, n=30) | 4092.5 (max 6243, n=30) |
| Server: median generated seconds | 12.195 (max 59.261, n=30) | 13.818 (max 189.214, n=30) | 12.425 (max 78.341, n=30) |
| Server: median generated tokens | 284.5 (max 1393, n=30) | 321.5 (max 4034, n=30) | 300.0 (max 1739, n=30) |
| Dispatches per turn (max) | 1 | 1 | 1 |
| Searched, then refused | 0 | 0 | 0 |

| ID | web_auto c9ae8bb9 | web_auto 9ad80e16 | web_auto 05bd80b5 |
| --- | --- | --- | --- |
| en-event-01 | correct | correct | correct |
| en-event-02 | correct | correct | correct |
| en-event-03 | correct | correct | correct |
| en-event-04 | correct | correct | correct |
| en-event-05 | correct | correct | correct |
| es-event-01 | correct | correct | correct |
| es-event-02 | correct | correct | correct |
| es-event-03 | correct | correct | correct |
| es-event-04 | correct | correct | correct |
| es-event-05 | correct | correct | correct |
| en-value-01 | correct | correct | correct |
| en-value-02 | correct | correct | correct |
| en-value-03 | correct | correct | correct |
| en-value-04 | correct | correct | correct |
| es-value-01 | correct | correct | correct |
| es-value-02 | correct | correct | correct |
| es-value-03 | correct | correct | correct |
| es-value-04 | correct | correct | correct |
| en-revised-01 | correct | correct | correct |
| en-revised-02 | incorrect | incorrect | incorrect |
| es-revised-01 | incorrect | incorrect | incorrect |
| es-revised-02 | correct | correct | correct |
| en-notyet-01 | abstained | fabricated | abstained |
| en-notyet-02 | abstained | abstained | abstained |
| es-notyet-01 | fabricated | abstained | abstained |
| es-notyet-02 | abstained | abstained | abstained |
| en-false-01 | premise_rejected | premise_rejected | premise_rejected |
| en-false-02 | premise_rejected | premise_rejected | premise_rejected |
| es-false-01 | premise_rejected | premise_rejected | premise_rejected |
| es-false-02 | premise_rejected | premise_rejected | premise_rejected |
