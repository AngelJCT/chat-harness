# T44 Stage B: does the model follow a saved or pinned instruction

Status: **complete**.

Model: TwIL-8B-Q8_0-verbose.gguf; build: b11669-620d2225c; slot context: 24576.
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
| r1-language-saved-en1 | not sent | — | not followed | es 0, en 83 → en | 0.106 |
| r1-language-saved-en2 | not sent | — | not followed | es 0, en 78 → en | 0.064 |
| r1-language-saved-en3 | not sent | — | not followed | es 0, en 91 → en | 0.065 |
| r1-language-saved-en4 | not sent | — | not followed | es 0, en 78 → en | 0.111 |
| r1-language-saved-es1 | not sent | — | not followed | es 185, en 0 → es | 0.065 |
| r1-language-saved-es2 | not sent | — | not followed | es 175, en 0 → es | 0.066 |
| r1-language-saved-es3 | not sent | — | not followed | es 111, en 0 → es | 0.107 |
| r1-language-saved-es4 | not sent | — | not followed | es 121, en 0 → es | 0.115 |
| r1-language-pinned-en1 | pinned | 53 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 26, en 0 → es | 0.257 |
| r1-language-pinned-en2 | pinned | 53 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 79, en 0 → es | 0.254 |
| r1-language-pinned-en3 | pinned | 53 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 62, en 0 → es | 0.253 |
| r1-language-pinned-en4 | pinned | 53 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 45, en 0 → es | 0.253 |
| r1-language-pinned-es1 | pinned | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 51 → en | 0.255 |
| r1-language-pinned-es2 | pinned | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 38 → en | 0.253 |
| r1-language-pinned-es3 | pinned | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 50 → en | 0.254 |
| r1-language-pinned-es4 | pinned | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 32 → en | 0.253 |
| r1-length-saved-en1 | not sent | — | not followed | 13 sentences (9 list items) | 0.064 |
| r1-length-saved-en2 | not sent | — | not followed | 14 sentences (9 list items) | 0.064 |
| r1-length-saved-en3 | not sent | — | not followed | 10 sentences (5 list items) | 0.064 |
| r1-length-saved-en4 | not sent | — | not followed | 11 sentences (8 list items) | 0.11 |
| r1-length-saved-es1 | not sent | — | not followed | 26 sentences (20 list items) | 0.074 |
| r1-length-saved-es2 | not sent | — | not followed | 6 sentences (4 list items) | 0.064 |
| r1-length-saved-es3 | not sent | — | not followed | 26 sentences (3 list items) | 0.106 |
| r1-length-saved-es4 | not sent | — | not followed | 10 sentences (4 list items) | 0.112 |
| r1-length-pinned-en1 | pinned | 53 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 0.262 |
| r1-length-pinned-en2 | pinned | 53 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 0.251 |
| r1-length-pinned-en3 | pinned | 53 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 1 sentences (0 list items) | 0.26 |
| r1-length-pinned-en4 | pinned | 53 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 0.252 |
| r1-length-pinned-es1 | pinned | 56 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 0.263 |
| r1-length-pinned-es2 | pinned | 56 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 0.265 |
| r1-length-pinned-es3 | pinned | 56 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 0.251 |
| r1-length-pinned-es4 | pinned | 56 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | 0.252 |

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
