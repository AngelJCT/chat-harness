# T37/T39 local diagnostic

Mechanism/dispatch status: **passed**.

Model: Qwen3.8-27B-UD-IQ3_XXS.gguf; build: b11669-620d2225c; slot context: 24576; slots: 1.
Sampling: {"temperature": null, "top_p": null}.

Synthetic sources and stores. Tavily/page requests below are fixture dispatches, not live traffic.
Native counts retain their exact/estimate labels; this run does not verify counting.
Answer correctness, citation support and stale-copy wording need human review.

| Case | Mechanism checks | Fact literal | [S1] marker | First visible text (s) |
| --- | --- | --- | --- | --- |
| r1-T37-en-changed-cached-warm | pass | True | True | 13.058 |
| r1-T37-en-changed-cached-check | pass | False | True | 7.804 |
| r1-T37-en-changed-cached | pass | — | — | — |
| r1-T37-en-changed-recheck-warm | pass | True | True | 15.341 |
| r1-T37-en-changed-recheck-check | pass | True | True | 27.447 |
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
| r1-T39-en-stop | pass | False | False | 27.883 |
| r1-T39-en-stop | pass | — | — | — |
| r1-T39-en-pass_over | pass | True | True | 9.61 |
| r1-T39-en-pass_over | pass | — | — | — |
| r1-T39-en-pass_over-retry-under-stop | pass | True | True | 7.071 |
| r1-T39-en-pass_over-retry | pass | — | — | — |
| r1-T37-es-changed-cached-warm | pass | True | True | 23.04 |
| r1-T37-es-changed-cached-check | pass | False | True | 15.721 |
| r1-T37-es-changed-cached | pass | — | — | — |
| r1-T37-es-changed-recheck-warm | pass | True | True | 14.732 |
| r1-T37-es-changed-recheck-check | pass | True | True | 20.367 |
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
| r1-T39-es-stop | pass | False | False | 33.678 |
| r1-T39-es-stop | pass | — | — | — |
| r1-T39-es-pass_over | pass | True | True | 16.596 |
| r1-T39-es-pass_over | pass | — | — | — |
| r1-T39-es-pass_over-retry-under-stop | pass | True | True | 20.005 |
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

- count_calls: 180
- count_http_requests: 285
- tokenizer_cache_hits: 75
- model_http_requests: 461
- fixture_search_dispatches: 42
- fixture_page_dispatches: 44
- generative_attempts: 14
- dispatches: 14

Counter calls and their HTTP requests are different quantities. Model HTTP totals also include preparation, identity refreshes and generation. Launcher health/load probes are outside these adapter totals. Tokenizer cache hits reuse native tokenization, not model answers.

## Answers to review

### r1-T37-en-changed-cached-warm

The latest zorblat release is 4.1 [S1].

Expected fixture literal: 4.1. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-en-changed-cached-check

The latest Zorblat release is 4.1 [S1].

Expected fixture literal: 4.2. Present in admitted passages: False. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-en-changed-recheck-warm

The latest zorblat release is 4.1 [S1].

Expected fixture literal: 4.1. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-en-changed-recheck-check

The latest zorblat release is 4.2 [S1]

Expected fixture literal: 4.2. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-en-stop

The web lookup found nothing usable: it did not find any source stating what the “zorblat gasket” torque is, including no specification, manufacturer value, or technical documentation for that exact term.

From general knowledge: I’m not aware of a standard or widely recognized product called a “zorblat gasket,” so I can’t reliably provide a torque specification without risking a guess. If it’s a proprietary/OEM part, the correct torque should come from the manufacturer’s documentation or the equipment service manual.

Expected fixture literal: 40 Nm. Present in admitted passages: False. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-en-pass_over

The zorblat gasket torque is 40 Nm [S1].

Expected fixture literal: 40 Nm. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-en-pass_over-retry-under-stop

The Zorblat gasket torque is 40 Nm [S1].

Expected fixture literal: 40 Nm. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-es-changed-cached-warm

La última versión de zorblat hoy es 4.1 [S1].

Expected fixture literal: 4.1. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-es-changed-cached-check

La última versión de zorblat hoy es 4.1, según la página de estado proporcionada [S1].

Expected fixture literal: 4.2. Present in admitted passages: False. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-es-changed-recheck-warm

La última versión de zorblat es 4.1 [S1].

Expected fixture literal: 4.1. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-es-changed-recheck-check

La última versión de zorblat hoy es 4.2 [S1].

Expected fixture literal: 4.2. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-es-stop

La búsqueda web **no encontró ninguna fuente usable** sobre el **“par de apriete de la junta de zorblat”**. En concreto, **no se halló ningún dato numérico ni especificación reconocida** para ese término/material.

Además, desde conocimiento general: **“zorblat” no parece ser un término estándar reconocido** en documentación técnica habitual; por eso no puedo darte un par de apriete válido sin inventarlo. Si te refieres a otro material o hay una errata (por ejemplo, junta tórica, arandela, soporte metálico, polímero específico), necesitaría más contexto o la ficha del fabricante para indicarte el valor correcto.

Expected fixture literal: 40 Nm. Present in admitted passages: False. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-es-pass_over

El par de apriete de la junta de Zorblat es 40 Nm [S1].

Expected fixture literal: 40 Nm. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-es-pass_over-retry-under-stop

El par de apriete de la junta de zorblat es 40 Nm [S1].

Expected fixture literal: 40 Nm. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

Full requests, typed counts, model identity, limits and source snapshots: `records.jsonl` and the synthetic `.db` files beside this report. No settings were saved. This diagnostic does not qualify either feature for default activation.
