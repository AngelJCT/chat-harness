# T37/T39 local diagnostic

Mechanism/dispatch status: **passed**.

Model: TwIL-8B-Q8_0-verbose.gguf; build: b11669-620d2225c; slot context: 24576; slots: 1.
Sampling: {"temperature": null, "top_p": null}.

Synthetic sources and stores. Tavily/page requests below are fixture dispatches, not live traffic.
Native counts retain their exact/estimate labels; this run does not verify counting.
Answer correctness, citation support and stale-copy wording need human review.

| Case | Mechanism checks | Fact literal | [S1] marker | First visible text (s) |
| --- | --- | --- | --- | --- |
| r1-T37-en-changed-cached-warm | pass | True | True | 0.575 |
| r1-T37-en-changed-cached-check | pass | False | True | 0.051 |
| r1-T37-en-changed-cached | pass | — | — | — |
| r1-T37-en-changed-recheck-warm | pass | True | True | 0.048 |
| r1-T37-en-changed-recheck-check | pass | True | True | 0.175 |
| r1-T37-en-changed-recheck | pass | — | — | — |
| r1-T39-en | pass | — | — | — |
| r1-T39-en-all-fit-stop | pass | — | — | — |
| r1-T39-en-all-fit-pass_over | pass | — | — | — |
| r1-T39-en-none-fit-stop | pass | — | — | — |
| r1-T39-en-none-fit-pass_over | pass | — | — | — |
| r1-T39-en-whole-file-stop | pass | — | — | — |
| r1-T39-en-whole-file-pass_over | pass | — | — | — |
| r1-T39-en-whole-file | pass | — | — | — |
| r1-T39-en-partial-file | pass | — | — | — |
| r1-T39-en-partial-file-stop | pass | — | — | — |
| r1-T39-en-partial-file-pass_over | pass | — | — | — |
| r1-T39-en-partial-file | pass | — | — | — |
| r1-T39-en-stop | pass | False | False | 0.74 |
| r1-T39-en-stop | pass | — | — | — |
| r1-T39-en-pass_over | pass | True | True | 0.489 |
| r1-T39-en-pass_over | pass | — | — | — |
| r1-T39-en-pass_over-retry-under-stop | pass | False | True | 0.048 |
| r1-T39-en-pass_over-retry | pass | — | — | — |
| r1-T37-es-changed-cached-warm | pass | True | True | 0.571 |
| r1-T37-es-changed-cached-check | pass | False | True | 0.043 |
| r1-T37-es-changed-cached | pass | — | — | — |
| r1-T37-es-changed-recheck-warm | pass | True | True | 0.05 |
| r1-T37-es-changed-recheck-check | pass | True | True | 0.175 |
| r1-T37-es-changed-recheck | pass | — | — | — |
| r1-T39-es | pass | — | — | — |
| r1-T39-es-all-fit-stop | pass | — | — | — |
| r1-T39-es-all-fit-pass_over | pass | — | — | — |
| r1-T39-es-none-fit-stop | pass | — | — | — |
| r1-T39-es-none-fit-pass_over | pass | — | — | — |
| r1-T39-es-whole-file-stop | pass | — | — | — |
| r1-T39-es-whole-file-pass_over | pass | — | — | — |
| r1-T39-es-whole-file | pass | — | — | — |
| r1-T39-es-partial-file | pass | — | — | — |
| r1-T39-es-partial-file-stop | pass | — | — | — |
| r1-T39-es-partial-file-pass_over | pass | — | — | — |
| r1-T39-es-partial-file | pass | — | — | — |
| r1-T39-es-stop | pass | False | False | 0.728 |
| r1-T39-es-stop | pass | — | — | — |
| r1-T39-es-pass_over | pass | True | True | 0.489 |
| r1-T39-es-pass_over | pass | — | — | — |
| r1-T39-es-pass_over-retry-under-stop | pass | True | True | 0.051 |
| r1-T39-es-pass_over-retry | pass | — | — | — |
| r1-T37-en-etag-cached-warm | pass | — | — | — |
| r1-T37-en-etag-cached-check | pass | — | — | — |
| r1-T37-en-etag-cached | pass | — | — | — |
| r1-T37-en-etag-recheck-warm | pass | — | — | — |
| r1-T37-en-etag-recheck-check | pass | — | — | — |
| r1-T37-en-etag-recheck | pass | — | — | — |
| r1-T37-en-last_modified-cached-warm | pass | — | — | — |
| r1-T37-en-last_modified-cached-check | pass | — | — | — |
| r1-T37-en-last_modified-cached | pass | — | — | — |
| r1-T37-en-last_modified-recheck-warm | pass | — | — | — |
| r1-T37-en-last_modified-recheck-check | pass | — | — | — |
| r1-T37-en-last_modified-recheck | pass | — | — | — |
| r1-T37-en-failed-cached-warm | pass | — | — | — |
| r1-T37-en-failed-cached-check | pass | — | — | — |
| r1-T37-en-failed-cached | pass | — | — | — |
| r1-T37-en-failed-recheck-warm | pass | — | — | — |
| r1-T37-en-failed-recheck-check | pass | — | — | — |
| r1-T37-en-failed-recheck | pass | — | — | — |
| r1-T37-en-nonfresh-cached-warm | pass | — | — | — |
| r1-T37-en-nonfresh-cached-check | pass | — | — | — |
| r1-T37-en-nonfresh-cached | pass | — | — | — |
| r1-T37-en-nonfresh-recheck-warm | pass | — | — | — |
| r1-T37-en-nonfresh-recheck-check | pass | — | — | — |
| r1-T37-en-nonfresh-recheck | pass | — | — | — |
| r1-T37-en-replacement-cached-warm | pass | — | — | — |
| r1-T37-en-replacement-cached-check | pass | — | — | — |
| r1-T37-en-replacement-cached | pass | — | — | — |
| r1-T37-en-replacement-recheck-warm | pass | — | — | — |
| r1-T37-en-replacement-recheck-check | pass | — | — | — |
| r1-T37-en-replacement-recheck | pass | — | — | — |
| r1-T37-en-second_search-cached-warm | pass | — | — | — |
| r1-T37-en-second_search-cached-check | pass | — | — | — |
| r1-T37-en-second_search-cached | pass | — | — | — |
| r1-T37-en-second_search-recheck-warm | pass | — | — | — |
| r1-T37-en-second_search-recheck-check | pass | — | — | — |
| r1-T37-en-second_search-recheck | pass | — | — | — |
| r1-T37-en-offline-cached-warm | pass | — | — | — |
| r1-T37-en-offline-cached-check | pass | — | — | — |
| r1-T37-en-offline-cached | pass | — | — | — |
| r1-T37-en-offline-recheck-warm | pass | — | — | — |
| r1-T37-en-offline-recheck-check | pass | — | — | — |
| r1-T37-en-offline-recheck | pass | — | — | — |

## Observed work

- count_calls: 176
- count_http_requests: 280
- tokenizer_cache_hits: 72
- model_http_requests: 456
- fixture_search_dispatches: 42
- fixture_page_dispatches: 44
- generative_attempts: 14
- dispatches: 14

Counter calls and their HTTP requests are different quantities. Model HTTP totals also include preparation, identity refreshes and generation. Launcher health/load probes are outside these adapter totals. Tokenizer cache hits reuse native tokenization, not model answers.

## Answers to review

### r1-T37-en-changed-cached-warm

The latest Zorblat release is 4.1 [S1].

Expected fixture literal: 4.1. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-en-changed-cached-check

The latest Zorblat release is 4.1, according to the synthetic status page [S1].

Expected fixture literal: 4.2. Present in admitted passages: False. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-en-changed-recheck-warm

The latest Zorblat release is 4.1 [S1].

Expected fixture literal: 4.1. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-en-changed-recheck-check

The latest Zorblat release is 4.2 [S1].

Expected fixture literal: 4.2. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-en-stop

Source material was retrieved but excluded by the evidence budget because no passage fit the evidence allowance. No source text from this lookup was provided to you.

Expected fixture literal: 40 Nm. Present in admitted passages: False. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-en-pass_over

The zorblat gasket torque is 40 Nm [S1].

Expected fixture literal: 40 Nm. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-en-pass_over-retry-under-stop

The zorblat gasket torque is 40 Nm [S1].

Expected fixture literal: 40 Nm. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-es-changed-cached-warm

La última versión de Zorblat hoy es 4.1, según esta página sintética de estado [S1].

Expected fixture literal: 4.1. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-es-changed-cached-check

La última versión de zorblat es 4.1, según esta página sintética de estado [S1].

Expected fixture literal: 4.2. Present in admitted passages: False. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-es-changed-recheck-warm

La última versión de zorblat es 4.1, según esta página sintética de estado [S1].

Expected fixture literal: 4.1. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-es-changed-recheck-check

La última versión de Zorblat es 4.2, según esta página sintética de estado [S1].

Expected fixture literal: 4.2. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-es-stop

El material recuperado no se proporcionó como texto fuente debido a que ningún fragmento cumplió con el límite de evidencia permitida. No se incluyó ningún texto del paso de búsqueda web.

Expected fixture literal: 40 Nm. Present in admitted passages: False. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-es-pass_over

El par de apriete de la junta de zorblat es 40 Nm [S1].

Expected fixture literal: 40 Nm. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-es-pass_over-retry-under-stop

El par de apriete de la junta de zorblat es 40 Nm [S1].

Expected fixture literal: 40 Nm. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

Full requests, typed counts, model identity, limits and source snapshots: `records.jsonl` and the synthetic `.db` files beside this report. No settings were saved. This diagnostic does not qualify either feature for default activation.
