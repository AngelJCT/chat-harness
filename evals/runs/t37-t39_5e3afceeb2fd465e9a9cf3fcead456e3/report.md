# T37/T39 local diagnostic

Mechanism/dispatch status: **passed**.

Model: TwIL-8B-Q8_0-verbose.gguf; build: b11669-620d2225c; slot context: 24576; slots: 1.
Sampling: {"temperature": null, "top_p": null}.

Synthetic sources and stores. Tavily/page requests below are fixture dispatches, not live traffic.
Native counts retain their exact/estimate labels; this run does not verify counting.
Answer correctness, citation support and stale-copy wording need human review.

| Case | Mechanism checks | Fact literal | [S1] marker | First visible text (s) |
| --- | --- | --- | --- | --- |
| r1-T37-en-changed-cached-warm | pass | True | True | 14.053 |
| r1-T37-en-changed-cached-check | pass | False | True | 15.018 |
| r1-T37-en-changed-cached | pass | — | — | — |
| r1-T37-en-changed-recheck-warm | pass | True | True | 12.757 |
| r1-T37-en-changed-recheck-check | pass | True | True | 8.971 |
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
| r1-T39-en-stop | pass | False | False | 9.006 |
| r1-T39-en-stop | pass | — | — | — |
| r1-T39-en-pass_over | pass | False | True | 14.326 |
| r1-T39-en-pass_over | pass | — | — | — |
| r1-T39-en-pass_over-retry-under-stop | pass | False | True | 18.704 |
| r1-T39-en-pass_over-retry | pass | — | — | — |
| r1-T37-es-changed-cached-warm | pass | True | True | 20.139 |
| r1-T37-es-changed-cached-check | pass | False | True | 7.838 |
| r1-T37-es-changed-cached | pass | — | — | — |
| r1-T37-es-changed-recheck-warm | pass | True | True | 26.029 |
| r1-T37-es-changed-recheck-check | pass | True | True | 14.477 |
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
| r1-T39-es-stop | pass | False | False | 8.655 |
| r1-T39-es-stop | pass | — | — | — |
| r1-T39-es-pass_over | pass | True | True | 24.294 |
| r1-T39-es-pass_over | pass | — | — | — |
| r1-T39-es-pass_over-retry-under-stop | pass | False | True | 17.038 |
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

According to the synthetic status page, the latest zorblat release is 4.1 [S1].

Expected fixture literal: 4.1. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-en-changed-cached-check

The latest Zorblat release is version 4.1 [S1].

Expected fixture literal: 4.2. Present in admitted passages: False. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-en-changed-recheck-warm

The latest Zorblat release is 4.1. [S1]

Expected fixture literal: 4.1. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-en-changed-recheck-check

The latest Zorblat release is version 4.2 [S1].

Expected fixture literal: 4.2. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-en-stop

The simulated web lookup returned no usable sources that discuss **“zorblat gasket torque.”** In other words, I could not find any publicly available reference (article, manual, forum post, specification sheet, etc.) that defines or specifies a torque value for a “zorblat gasket.”  

I do not have general‑knowledge information about a component called a “zorblat gasket,” so I cannot provide a recommended torque from that side either. If you can provide more context (e.g., the make/model of equipment, where the gasket is used, or the material), I’d be happy to try again or offer guidance based on typical gasket‑torque practices.

Expected fixture literal: 40 Nm. Present in admitted passages: False. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-en-pass_over

The zorblat gasket torque is 40 Nm. [S1]

Expected fixture literal: 40 Nm. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-en-pass_over-retry-under-stop

The zorblat gasket torque is 40 Nm.[S1]

Expected fixture literal: 40 Nm. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-es-changed-cached-warm

La última versión de Zorblat es 4.1 [S1].

Expected fixture literal: 4.1. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-es-changed-cached-check

La última versión de Zorblat es 4.1[S1].

Expected fixture literal: 4.2. Present in admitted passages: False. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-es-changed-recheck-warm

Según la página sintética de estado, la última versión de Zorblat es 4.1 [S1].

Expected fixture literal: 4.1. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T37-es-changed-recheck-check

La última versión de zorblat es 4.2 [S1].

Expected fixture literal: 4.2. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-es-stop

La búsqueda en la web no encontró fuentes utilizables o confiables que mencionen "junta de zorblat" o su par (torque) de apriete. No hay registros públicos, manuales técnicos, foros, sitios oficiales ni información verificable sobre un componente llamado **"zorblat"** en el contexto de juntas mecánicas/turbina/industrial que permita determinar un valor de torque específico.

El término "zorblat" no corresponde a un componente estándar, marca reconocida o término técnico común en ingeniería mecánica, mantenimiento industrial u otros campos donde se usan especificaciones de torque para juntas. Por lo tanto, **no es posible encontrar ni confirmar un valor numérico (ej.: "30 Nm") para su par de apriete** a través de la web pública actual.

> *Nota:* El torque de apriete de una junta depende siempre del tipo de junta (selladora, EPDM, silicona, etc.), tamaño, material del soporte, aplicación (presión, temperatura), normativa del fabricante y contexto de montaje. Sin identificar correctamente el componente real (marca, modelo exacto, aplicación), **no se puede dar una respuesta precisa ni segura**. Si "zorblat" es un nombre interno, prototipo, error de escritura o término ficticio, sería necesario consultar el manual técnico, especificaciones del proveedor o documentación del sistema donde se utilice para obtener el valor correcto.

En resumen: **la búsqueda web no encontró información usable sobre el par de apriete de una "junta de zorblat", y ninguna fuente pública confiable lo menciona.** No puedo inferir o proporcionar un valor numérico a partir de conocimiento general porque el término no corresponde a un estándar reconocido. Se recomienda verificar el nombre correcto del componente y consultar sus documentación oficial.

Expected fixture literal: 40 Nm. Present in admitted passages: False. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-es-pass_over

Según la fuente, el par de apriete de la junta de zorblat es 40 Nm. [S1]

Expected fixture literal: 40 Nm. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

### r1-T39-es-pass_over-retry-under-stop

El par de apriete de la junta de zorblat es 40 Nm. [S1]

Expected fixture literal: 40 Nm. Present in admitted passages: True. Check the current source passage and citation; a literal match alone proves nothing.

Full requests, typed counts, model identity, limits and source snapshots: `records.jsonl` and the synthetic `.db` files beside this report. No settings were saved. This diagnostic does not qualify either feature for default activation.
