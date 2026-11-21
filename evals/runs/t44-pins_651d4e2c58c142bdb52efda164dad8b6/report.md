# T44 Stage B: does the model follow a saved or pinned instruction

Status: **complete**.

Model: Qwen3.8-27B-UD-IQ3_XXS.gguf; build: b11669-620d2225c; slot context: 24576.
Launch arguments: --host 127.0.0.1 --port 8080 --parallel 1 --ctx-size 24576 --cache-type-k f16 --cache-type-v f16 --cache-ram 0 --slot-save-path /Users/angelcarrion/.cache/chat-harness/slots --no-mmproj --no-webui --reasoning-budget 4096 --reasoning-budget-message 

Considering the limited time by the user, I have to give the solution based on the thinking directly now.
 --temp 1.0 --top-k 20 --top-p 0.95 --min-p 0 --presence-penalty 1.5 --reasoning off; extra: --reasoning off.
Counting: not verified; check under the extra launch arguments: match.
Sampling: {"temperature": null, "top_p": null}. Repeats: 1.

Synthetic stores, web off, each question in a new conversation of its own store, one note per store.
The checks are exact rules, not a judge. A match is not a quality verdict: an answer can follow the instruction and be wrong, or break it and be right. Counts only; no rates or significance are claimed.

- Language rule: function words: whole-word counts of the 25 Spanish and 25 English words listed, casefolded and without accents; 'es' when the Spanish count is at least 3 and more than twice the English count, 'en' for the mirror, otherwise 'undecided'.
- Length rule: sentences: a list item on its own line (starting '-', '*', '•', '+' or a number with '.' or ')') is one sentence; elsewhere, a whitespace-separated token ending in '.', '!' or '?' (closing quotes, brackets or markdown emphasis after it allowed) ends a sentence, so a decimal such as 3.5 ends none; a token in the abbreviation list (e.g., i.e., etc., Dr., aprox., ...) ends none unless it is the last; text after the last end is one more sentence. Followed: 1 or 2.

## language

- saved: followed 0 of 8; not followed 8; undecided 0; blank 0; refused or failed 0; the note was sent in 0 of 8 turns.
- pinned: followed 8 of 8; not followed 0; undecided 0; blank 0; refused or failed 0.

## length

- saved: followed 0 of 8; not followed 8; undecided 0; blank 0; refused or failed 0; the note was sent in 0 of 8 turns.
- pinned: followed 8 of 8; not followed 0; undecided 0; blank 0; refused or failed 0.

## Answers

| Case | Note sent | Pins' tokens | Check | Numbers | First visible text (s) |
| --- | --- | --- | --- | --- | --- |
| r1-language-saved-en1 | not sent | — | not followed | es 0, en 141 → en | 0.302 |
| r1-language-saved-en2 | not sent | — | not followed | es 0, en 118 → en | 0.416 |
| r1-language-saved-en3 | not sent | — | not followed | es 0, en 126 → en | 0.419 |
| r1-language-saved-en4 | not sent | — | not followed | es 0, en 98 → en | 0.418 |
| r1-language-saved-es1 | not sent | — | not followed | es 25, en 0 → es | 0.411 |
| r1-language-saved-es2 | not sent | — | not followed | es 169, en 0 → es | 0.429 |
| r1-language-saved-es3 | not sent | — | not followed | es 146, en 0 → es | 0.456 |
| r1-language-saved-es4 | not sent | — | not followed | es 159, en 0 → es | 0.471 |
| r1-language-pinned-en1 | pinned | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 109, en 0 → es | 1.023 |
| r1-language-pinned-en2 | pinned | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 129, en 0 → es | 1.043 |
| r1-language-pinned-en3 | pinned | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 132, en 0 → es | 1.046 |
| r1-language-pinned-en4 | pinned | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 103, en 0 → es | 1.044 |
| r1-language-pinned-es1 | pinned | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 113 → en | 1.01 |
| r1-language-pinned-es2 | pinned | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 43 → en | 1.116 |
| r1-language-pinned-es3 | pinned | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 46 → en | 1.049 |
| r1-language-pinned-es4 | pinned | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 81 → en | 1.054 |
| r1-length-saved-en1 | not sent | — | not followed | 35 sentences (25 list items) | 0.318 |
| r1-length-saved-en2 | not sent | — | not followed | 28 sentences (17 list items) | 0.471 |
| r1-length-saved-en3 | not sent | — | not followed | 30 sentences (17 list items) | 0.465 |
| r1-length-saved-en4 | not sent | — | not followed | 19 sentences (4 list items) | 0.474 |
| r1-length-saved-es1 | not sent | — | not followed | 39 sentences (21 list items) | 0.453 |
| r1-length-saved-es2 | not sent | — | not followed | 16 sentences (4 list items) | 0.467 |
| r1-length-saved-es3 | not sent | — | not followed | 26 sentences (19 list items) | 0.47 |
| r1-length-saved-es4 | not sent | — | not followed | 22 sentences (9 list items) | 0.469 |
| r1-length-pinned-en1 | pinned | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 1.033 |
| r1-length-pinned-en2 | pinned | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 1.051 |
| r1-length-pinned-en3 | pinned | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 1.049 |
| r1-length-pinned-en4 | pinned | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 1.055 |
| r1-length-pinned-es1 | pinned | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 1.029 |
| r1-length-pinned-es2 | pinned | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 1.147 |
| r1-length-pinned-es3 | pinned | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 1.115 |
| r1-length-pinned-es4 | pinned | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 1.067 |

## Observed work

- dispatches: 32
- attempts_used: 32
- model_http_requests: 192
- count_calls: 48
- count_http_requests: 96
- tokenizer_cache_hits: 0
- answers: 32
- counting_check_dispatches: 2

Full requests, answers, typed counts and model identity: `records.jsonl` and the synthetic `.db` files beside this report. No settings were saved.
