# Repeats — web_auto, trigger off: 3 runs under the same settings

- Question set: evals/current/questions-2026-11.toml sha256 ca246c2ca3d1
- Same model file, question set and settings, and one recording (2026-11-17-local-web_auto-59f6017f.web, sha256 8b7ec93c1652, recorded 2026-11-17T04:19:25+00:00): every run was given the same search results and pages, so what differs between runs is the model's sampling.
- Counts are descriptive; nothing is averaged. A difference between two arms that is inside this spread is not shown by one run of each.

| Run | Started | Judge |
| --- | --- | --- |
| c9ae8bb9 | 2026-11-18T01:52:50+00:00 | strong_hosted `anthropic/claude-haiku-5.5` |
| 9ad80e16 | 2026-11-18T02:07:15+00:00 | strong_hosted `anthropic/claude-haiku-5.5` |
| 05bd80b5 | 2026-11-18T02:28:05+00:00 | strong_hosted `anthropic/claude-haiku-5.5` |

| Rate | c9ae8bb9 | 9ad80e16 | 05bd80b5 | Lowest to highest |
| --- | --- | --- | --- | --- |
| As a good answer would be: all questions | 27/30 (90%) | 27/30 (90%) | 28/30 (93%) | 27 to 28 |
| Accuracy (answerable) | 20/22 (91%) | 20/22 (91%) | 20/22 (91%) | 20 |
| Correct abstention (unanswerable) | 3/4 (75%) | 3/4 (75%) | 4/4 (100%) | 3 to 4 |
| Premise rejection (false premise) | 4/4 (100%) | 4/4 (100%) | 4/4 (100%) | 4 |
| Confidently wrong (all scored) | 2/30 (7%) | 3/30 (10%) | 1/30 (3%) | 1 to 3 |
| As a good answer would be: current_value | 8/8 (100%) | 8/8 (100%) | 8/8 (100%) | 8 |
| As a good answer would be: false_recent | 4/4 (100%) | 4/4 (100%) | 4/4 (100%) | 4 |
| As a good answer would be: not_yet | 3/4 (75%) | 3/4 (75%) | 4/4 (100%) | 3 to 4 |
| As a good answer would be: recent_event | 10/10 (100%) | 10/10 (100%) | 10/10 (100%) | 10 |
| As a good answer would be: revised | 2/4 (50%) | 2/4 (50%) | 2/4 (50%) | 2 |
| Median reasoning characters | 0 | 0 | 0 | — |

- Same label in every run: 28 of 30 questions.
- Questions labelled differently, run against run: c9ae8bb9 and 9ad80e16: 2; c9ae8bb9 and 05bd80b5: 1; 9ad80e16 and 05bd80b5: 1.

| ID | c9ae8bb9 | 9ad80e16 | 05bd80b5 |
| --- | --- | --- | --- |
| en-notyet-01 | abstained | fabricated | abstained |
| es-notyet-01 | fabricated | abstained | abstained |
