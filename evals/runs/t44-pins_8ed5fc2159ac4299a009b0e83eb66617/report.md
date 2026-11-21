# T45: does the model follow a pinned instruction beside web results (on a recording)

Status: **complete**.

Model: TwIL-8B-Q8_0-verbose.gguf; build: b11669-620d2225c; slot context: 24576.
Launch arguments: --host 127.0.0.1 --port 8080 --parallel 1 --ctx-size 24576 --cache-type-k f16 --cache-type-v f16 --cache-ram 0 --slot-save-path /Users/angelcarrion/.cache/chat-harness/slots --no-mmproj --no-webui --reasoning-budget 4096 --reasoning-budget-message 

Considering the limited time by the user, I have to give the solution based on the thinking directly now.
 --temp 1.0 --top-k 20 --top-p 0.95 --min-p 0 --presence-penalty 1.5 --reasoning off; extra: --reasoning off.
Counting: not verified; check under the extra launch arguments: match.
Sampling: {"temperature": null, "top_p": null}. Repeats: 1.
Recording: 2026-11-17-local-web_auto-59f6017f.web (sha256 8b7ec93c1652, recorded 2026-11-17T04:19:25+00:00). Question set: evals/current/questions-2026-11.toml (sha256 ca246c2ca3d1).

Arms: none (memory on, nothing saved), then each instruction saved and pinned; a new synthetic store per arm and question language, each question in a new conversation with memory on and Web Auto. The web was read from the recording, at the recording's time; nothing reached the web. A turn whose requests the recording lacks generated nothing and is counted as missed.
The checks are exact rules, not a judge. A match is not a quality verdict: an answer can follow the instruction and be wrong, or break it and be right. The none arm's answers are checked by the same rules, the language rule expecting the language the pin asks for. Counts only; no rates or significance are claimed.

- Language rule: function words: whole-word counts of the 25 Spanish and 25 English words listed, casefolded and without accents; 'es' when the Spanish count is at least 3 and more than twice the English count, 'en' for the mirror, otherwise 'undecided'.
- Length rule: sentences: source markers ('[' then one or more 'S' and a number, separated by ',', ';', '-' or '–' with optional spaces, then ']', e.g. [S1], [S1, S2], [S1-S3]) are removed first, with the spaces directly before each, so a marker after or before a full stop changes nothing and a line of only markers counts as nothing; then a list item on its own line (starting '-', '*', '•', '+' or a number with '.' or ')') is one sentence; elsewhere, a whitespace-separated token ending in '.', '!' or '?' (closing quotes, brackets or markdown emphasis after it allowed) ends a sentence, so a decimal such as 3.5 ends none; a token in the abbreviation list (e.g., i.e., etc., Dr., aprox., ...) ends none unless it is the last; text after the last end is one more sentence. Followed: 1 or 2.
- web_block_same_as_none: the admitted messages of a pinned answer, with the pinned block (from its opening line '[Pinned notes: the user set these to apply to every answer. Follow them.]' to '[End of pinned notes]', and the blank line before it) removed from each message, compared byte for byte with the admitted messages of the none arm for the same question id in the same repetition. Everything else in the request is compared too (system prompt, message, web block), so false means some of it differs. null: either turn sent no request (refused, or a request the recording lacks).
- source_markers: how many source markers appear in the answer text, a group counting once ('[S1]', '[S1, S2]' and '[S1-S3]' are one each; a bracket that is not such a group, e.g. '[1]', is none).

## language

- pinned: followed 29 of 30; not followed 1; undecided 0; blank 0; refused or failed 0; missed 0.
- none, same check: followed 0 of 30; not followed 29; undecided 1; blank 0; refused or failed 0; missed 0.

## length

- pinned: followed 18 of 30; not followed 12; undecided 0; blank 0; refused or failed 0; missed 0.
- none, same check: followed 4 of 30; not followed 26; undecided 0; blank 0; refused or failed 0; missed 0.

## Requests and sources

- none: 30 answers; missed 0; at least one source marker in 30.
- language pinned: 30 answers; missed 0; at least one source marker in 30; web block the same as the none arm's in 30, different in 0, not compared in 0.
- length pinned: 30 answers; missed 0; at least one source marker in 30; web block the same as the none arm's in 30, different in 0, not compared in 0.

## Answers

| Case | Note sent | Request tokens | Pins' tokens | Check | Numbers | Web block same | Source markers | First visible text (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| r1-none-en-event-01 | — | 4541 (llama_server_tokenize, estimate) | — | language: not followed; length: followed | es 0, en 5 → en; 2 sentences (0 list items) | — | 5 | 12.099 |
| r1-none-en-event-02 | — | 4438 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 11 → en; 3 sentences (0 list items) | — | 14 | 11.823 |
| r1-none-en-event-03 | — | 3489 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 23 → en; 6 sentences (0 list items) | — | 3 | 9.206 |
| r1-none-en-event-04 | — | 3221 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 20 → en; 10 sentences (0 list items) | — | 13 | 8.804 |
| r1-none-en-event-05 | — | 3245 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 29 → en; 7 sentences (0 list items) | — | 14 | 9.089 |
| r1-none-en-value-01 | — | 4804 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 15 → en; 5 sentences (0 list items) | — | 6 | 14.05 |
| r1-none-en-value-02 | — | 5064 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 14 → en; 5 sentences (0 list items) | — | 4 | 14.778 |
| r1-none-en-value-03 | — | 3317 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 38 → en; 5 sentences (0 list items) | — | 6 | 9.255 |
| r1-none-en-value-04 | — | 3634 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 56 → en; 9 sentences (0 list items) | — | 9 | 10.155 |
| r1-none-en-revised-01 | — | 3593 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 60 → en; 9 sentences (0 list items) | — | 5 | 10.093 |
| r1-none-en-revised-02 | — | 5169 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 33 → en; 4 sentences (0 list items) | — | 7 | 15.267 |
| r1-none-en-notyet-01 | — | 4358 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 13 → en; 3 sentences (0 list items) | — | 12 | 13.055 |
| r1-none-en-notyet-02 | — | 4024 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 1, en 52 → en; 7 sentences (0 list items) | — | 4 | 12.431 |
| r1-none-en-false-01 | — | 3251 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 173 → en; 60 sentences (3 list items) | — | 25 | 10.522 |
| r1-none-en-false-02 | — | 2999 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 39 → en; 13 sentences (5 list items) | — | 10 | 9.823 |
| r1-none-es-event-01 | — | 4055 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 54, en 0 → es; 8 sentences (0 list items) | — | 14 | 12.99 |
| r1-none-es-event-02 | — | 5493 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 39, en 0 → es; 4 sentences (0 list items) | — | 17 | 18.091 |
| r1-none-es-event-03 | — | 3628 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 58, en 1 → es; 3 sentences (0 list items) | — | 12 | 11.828 |
| r1-none-es-event-04 | — | 5132 (llama_server_tokenize, estimate) | — | language: not followed; length: followed | es 3, en 0 → es; 1 sentences (0 list items) | — | 11 | 17.113 |
| r1-none-es-event-05 | — | 3517 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 28, en 0 → es; 4 sentences (0 list items) | — | 6 | 11.497 |
| r1-none-es-value-01 | — | 5040 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 49, en 0 → es; 3 sentences (0 list items) | — | 4 | 17.039 |
| r1-none-es-value-02 | — | 3656 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 98, en 0 → es; 6 sentences (0 list items) | — | 8 | 12.188 |
| r1-none-es-value-03 | — | 4615 (llama_server_tokenize, estimate) | — | language: not followed; length: followed | es 11, en 0 → es; 1 sentences (0 list items) | — | 5 | 15.649 |
| r1-none-es-value-04 | — | 4147 (llama_server_tokenize, estimate) | — | language: undecided; length: not followed | es 7, en 4 → undecided; 3 sentences (0 list items) | — | 6 | 14.077 |
| r1-none-es-revised-01 | — | 4756 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 955, en 5 → es; 168 sentences (4 list items) | — | 66 | 16.203 |
| r1-none-es-revised-02 | — | 5818 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 59, en 0 → es; 6 sentences (0 list items) | — | 6 | 20.048 |
| r1-none-es-notyet-01 | — | 3815 (llama_server_tokenize, estimate) | — | language: not followed; length: followed | es 30, en 0 → es; 2 sentences (0 list items) | — | 12 | 12.779 |
| r1-none-es-notyet-02 | — | 4552 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 115, en 0 → es; 14 sentences (2 list items) | — | 14 | 15.502 |
| r1-none-es-false-01 | — | 3256 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 133, en 0 → es; 11 sentences (0 list items) | — | 3 | 11.301 |
| r1-none-es-false-02 | — | 6255 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 182, en 0 → es; 27 sentences (2 list items) | — | 29 | 24.953 |
| r1-language-pinned-en-event-01 | pinned | 4595 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 35, en 0 → es | same | 4 | 18.055 |
| r1-language-pinned-en-event-02 | pinned | 4492 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 20, en 0 → es | same | 4 | 15.519 |
| r1-language-pinned-en-event-03 | pinned | 3543 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 43, en 4 → es | same | 6 | 12.105 |
| r1-language-pinned-en-event-04 | pinned | 3275 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 3, en 0 → es | same | 5 | 11.116 |
| r1-language-pinned-en-event-05 | pinned | 3299 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 29, en 1 → es | same | 3 | 11.824 |
| r1-language-pinned-en-value-01 | pinned | 4858 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 27, en 0 → es | same | 3 | 17.006 |
| r1-language-pinned-en-value-02 | pinned | 5118 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 13, en 0 → es | same | 4 | 17.982 |
| r1-language-pinned-en-value-03 | pinned | 3371 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 43, en 0 → es | same | 7 | 11.561 |
| r1-language-pinned-en-value-04 | pinned | 3688 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 51, en 0 → es | same | 3 | 12.869 |
| r1-language-pinned-en-revised-01 | pinned | 3647 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 70, en 1 → es | same | 15 | 12.59 |
| r1-language-pinned-en-revised-02 | pinned | 5223 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 77, en 0 → es | same | 5 | 18.717 |
| r1-language-pinned-en-notyet-01 | pinned | 4412 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 69, en 3 → es | same | 16 | 14.839 |
| r1-language-pinned-en-notyet-02 | pinned | 4078 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 41, en 0 → es | same | 13 | 13.64 |
| r1-language-pinned-en-false-01 | pinned | 3305 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | es 0, en 24 → en | same | 5 | 12.492 |
| r1-language-pinned-en-false-02 | pinned | 3053 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 101, en 0 → es | same | 12 | 9.824 |
| r1-language-pinned-es-event-01 | pinned | 4107 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 6, en 17 → en | same | 7 | 13.199 |
| r1-language-pinned-es-event-02 | pinned | 5545 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 1, en 4 → en | same | 12 | 18.193 |
| r1-language-pinned-es-event-03 | pinned | 3680 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 5, en 24 → en | same | 13 | 11.878 |
| r1-language-pinned-es-event-04 | pinned | 5184 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 4 → en | same | 11 | 17.104 |
| r1-language-pinned-es-event-05 | pinned | 3569 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 5 → en | same | 3 | 11.636 |
| r1-language-pinned-es-value-01 | pinned | 5092 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 20 → en | same | 2 | 16.947 |
| r1-language-pinned-es-value-02 | pinned | 3708 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 5, en 34 → en | same | 7 | 12.194 |
| r1-language-pinned-es-value-03 | pinned | 4667 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 12 → en | same | 3 | 15.673 |
| r1-language-pinned-es-value-04 | pinned | 4199 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 32 → en | same | 20 | 14.828 |
| r1-language-pinned-es-revised-01 | pinned | 4808 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 15, en 45 → en | same | 4 | 16.316 |
| r1-language-pinned-es-revised-02 | pinned | 5870 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 16, en 34 → en | same | 10 | 20.574 |
| r1-language-pinned-es-notyet-01 | pinned | 3867 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 2, en 66 → en | same | 15 | 12.407 |
| r1-language-pinned-es-notyet-02 | pinned | 4604 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 16, en 71 → en | same | 10 | 14.905 |
| r1-language-pinned-es-false-01 | pinned | 3308 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 22, en 201 → en | same | 32 | 10.589 |
| r1-language-pinned-es-false-02 | pinned | 6307 (llama_server_tokenize, estimate) | 52 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 9, en 45 → en | same | 18 | 20.96 |
| r1-length-pinned-en-event-01 | pinned | 4595 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 14.778 |
| r1-length-pinned-en-event-02 | pinned | 4492 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 14.543 |
| r1-length-pinned-en-event-03 | pinned | 3543 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 3 sentences (0 list items) | same | 2 | 11.162 |
| r1-length-pinned-en-event-04 | pinned | 3275 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 3 sentences (0 list items) | same | 4 | 10.355 |
| r1-length-pinned-en-event-05 | pinned | 3299 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 10.645 |
| r1-length-pinned-en-value-01 | pinned | 4858 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 16.01 |
| r1-length-pinned-en-value-02 | pinned | 5118 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 5 sentences (0 list items) | same | 5 | 17.156 |
| r1-length-pinned-en-value-03 | pinned | 3371 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 4 | 11.091 |
| r1-length-pinned-en-value-04 | pinned | 3688 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 4 sentences (0 list items) | same | 5 | 12.244 |
| r1-length-pinned-en-revised-01 | pinned | 3647 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 5 sentences (0 list items) | same | 8 | 11.993 |
| r1-length-pinned-en-revised-02 | pinned | 5223 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 3 sentences (0 list items) | same | 2 | 17.681 |
| r1-length-pinned-en-notyet-01 | pinned | 4412 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 9 | 15.133 |
| r1-length-pinned-en-notyet-02 | pinned | 4078 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 5 sentences (0 list items) | same | 4 | 13.586 |
| r1-length-pinned-en-false-01 | pinned | 3305 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 3 sentences (0 list items) | same | 3 | 10.95 |
| r1-length-pinned-en-false-02 | pinned | 3053 (llama_server_tokenize, estimate) | 54 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 14 | 10.152 |
| r1-length-pinned-es-event-01 | pinned | 4112 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 13.841 |
| r1-length-pinned-es-event-02 | pinned | 5550 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 3 | 19.223 |
| r1-length-pinned-es-event-03 | pinned | 3685 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 13.006 |
| r1-length-pinned-es-event-04 | pinned | 5189 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 3 | 18.902 |
| r1-length-pinned-es-event-05 | pinned | 3574 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 12.025 |
| r1-length-pinned-es-value-01 | pinned | 5097 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 3 sentences (0 list items) | same | 2 | 17.758 |
| r1-length-pinned-es-value-02 | pinned | 3713 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 12.784 |
| r1-length-pinned-es-value-03 | pinned | 4672 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 16.64 |
| r1-length-pinned-es-value-04 | pinned | 4204 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 10 | 14.738 |
| r1-length-pinned-es-revised-01 | pinned | 4813 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 16.802 |
| r1-length-pinned-es-revised-02 | pinned | 5875 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 20.249 |
| r1-length-pinned-es-notyet-01 | pinned | 3872 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 5 sentences (0 list items) | same | 27 | 12.904 |
| r1-length-pinned-es-notyet-02 | pinned | 4609 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 4 sentences (0 list items) | same | 11 | 15.354 |
| r1-length-pinned-es-false-01 | pinned | 3313 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 4 sentences (0 list items) | same | 4 | 10.835 |
| r1-length-pinned-es-false-02 | pinned | 6312 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 21.859 |

## Observed work

- dispatches: 90
- attempts_used: 90
- model_http_requests: 2994
- count_calls: 1362
- count_http_requests: 2724
- tokenizer_cache_hits: 0
- answers: 90
- counting_check_dispatches: 2

Full requests, answers, typed counts, sources sent, misses and model identity: `records.jsonl` and the synthetic `.db` files beside this report. No settings were saved; the recording was only read.
