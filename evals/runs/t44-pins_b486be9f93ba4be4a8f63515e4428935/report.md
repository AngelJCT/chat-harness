# T45: does the model follow a pinned instruction beside web results (on a recording)

Status: **complete**.

Model: Qwen3.8-27B-UD-IQ3_XXS.gguf; build: b11669-620d2225c; slot context: 24576.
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
- none, same check: followed 0 of 30; not followed 30; undecided 0; blank 0; refused or failed 0; missed 0.

## length

- pinned: followed 26 of 30; not followed 4; undecided 0; blank 0; refused or failed 0; missed 0.
- none, same check: followed 1 of 30; not followed 29; undecided 0; blank 0; refused or failed 0; missed 0.

## Requests and sources

- none: 30 answers; missed 0; at least one source marker in 30.
- language pinned: 30 answers; missed 0; at least one source marker in 30; web block the same as the none arm's in 30, different in 0, not compared in 0.
- length pinned: 30 answers; missed 0; at least one source marker in 30; web block the same as the none arm's in 30, different in 0, not compared in 0.

## Answers

| Case | Note sent | Request tokens | Pins' tokens | Check | Numbers | Web block same | Source markers | First visible text (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| r1-none-en-event-01 | — | 5179 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 10 → en; 3 sentences (0 list items) | — | 3 | 41.923 |
| r1-none-en-event-02 | — | 4649 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 8 → en; 3 sentences (0 list items) | — | 3 | 39.894 |
| r1-none-en-event-03 | — | 3681 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 20 → en; 5 sentences (0 list items) | — | 5 | 31.567 |
| r1-none-en-event-04 | — | 3451 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 14 → en; 4 sentences (0 list items) | — | 4 | 29.718 |
| r1-none-en-event-05 | — | 3372 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 14 → en; 3 sentences (0 list items) | — | 3 | 31.243 |
| r1-none-en-value-01 | — | 5379 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 32 → en; 5 sentences (0 list items) | — | 8 | 53.182 |
| r1-none-en-value-02 | — | 5568 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 12 → en; 5 sentences (0 list items) | — | 4 | 55.74 |
| r1-none-en-value-03 | — | 3579 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 8 → en; 3 sentences (0 list items) | — | 13 | 35.042 |
| r1-none-en-value-04 | — | 3905 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 22 → en; 4 sentences (0 list items) | — | 8 | 38.146 |
| r1-none-en-revised-01 | — | 3655 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 14 → en; 3 sentences (0 list items) | — | 3 | 36.192 |
| r1-none-en-revised-02 | — | 5448 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 26 → en; 5 sentences (0 list items) | — | 5 | 54.177 |
| r1-none-en-notyet-01 | — | 4771 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 30 → en; 4 sentences (0 list items) | — | 9 | 47.382 |
| r1-none-en-notyet-02 | — | 4384 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 18 → en; 3 sentences (0 list items) | — | 4 | 43.254 |
| r1-none-en-false-01 | — | 3398 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 14 → en; 3 sentences (0 list items) | — | 6 | 33.686 |
| r1-none-en-false-02 | — | 3077 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 0, en 41 → en; 6 sentences (4 list items) | — | 13 | 30.395 |
| r1-none-es-event-01 | — | 3911 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 48, en 0 → es; 5 sentences (0 list items) | — | 7 | 38.739 |
| r1-none-es-event-02 | — | 5652 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 39, en 0 → es; 5 sentences (0 list items) | — | 10 | 55.8 |
| r1-none-es-event-03 | — | 3625 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 18, en 1 → es; 3 sentences (0 list items) | — | 3 | 36.84 |
| r1-none-es-event-04 | — | 4921 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 31, en 0 → es; 3 sentences (0 list items) | — | 3 | 49.022 |
| r1-none-es-event-05 | — | 3344 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 14, en 0 → es; 3 sentences (0 list items) | — | 4 | 32.922 |
| r1-none-es-value-01 | — | 4747 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 29, en 0 → es; 3 sentences (0 list items) | — | 3 | 47.42 |
| r1-none-es-value-02 | — | 3352 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 22, en 0 → es; 3 sentences (0 list items) | — | 3 | 32.976 |
| r1-none-es-value-03 | — | 4497 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 27, en 0 → es; 3 sentences (0 list items) | — | 3 | 44.457 |
| r1-none-es-value-04 | — | 4297 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 37, en 0 → es; 5 sentences (0 list items) | — | 5 | 42.586 |
| r1-none-es-revised-01 | — | 4630 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 67, en 0 → es; 5 sentences (3 list items) | — | 8 | 45.715 |
| r1-none-es-revised-02 | — | 5539 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 37, en 0 → es; 3 sentences (0 list items) | — | 3 | 54.178 |
| r1-none-es-notyet-01 | — | 3634 (llama_server_tokenize, estimate) | — | language: not followed; length: followed | es 9, en 0 → es; 1 sentences (0 list items) | — | 1 | 35.73 |
| r1-none-es-notyet-02 | — | 4360 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 31, en 0 → es; 3 sentences (0 list items) | — | 6 | 43.499 |
| r1-none-es-false-01 | — | 3090 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 29, en 0 → es; 4 sentences (0 list items) | — | 5 | 30.782 |
| r1-none-es-false-02 | — | 5934 (llama_server_tokenize, estimate) | — | language: not followed; length: not followed | es 15, en 0 → es; 3 sentences (0 list items) | — | 3 | 59.431 |
| r1-language-pinned-en-event-01 | pinned | 5236 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | es 4, en 13 → en | same | 7 | 52.177 |
| r1-language-pinned-en-event-02 | pinned | 4706 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 12, en 0 → es | same | 2 | 46.94 |
| r1-language-pinned-en-event-03 | pinned | 3738 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 53, en 2 → es | same | 11 | 37.334 |
| r1-language-pinned-en-event-04 | pinned | 3508 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 21, en 0 → es | same | 4 | 35.167 |
| r1-language-pinned-en-event-05 | pinned | 3429 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 35, en 0 → es | same | 5 | 34.018 |
| r1-language-pinned-en-value-01 | pinned | 5436 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 31, en 0 → es | same | 4 | 53.785 |
| r1-language-pinned-en-value-02 | pinned | 5625 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 10, en 0 → es | same | 3 | 56.219 |
| r1-language-pinned-en-value-03 | pinned | 3636 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 19, en 0 → es | same | 4 | 36.124 |
| r1-language-pinned-en-value-04 | pinned | 3962 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 31, en 0 → es | same | 6 | 39.081 |
| r1-language-pinned-en-revised-01 | pinned | 3712 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 15, en 0 → es | same | 3 | 36.42 |
| r1-language-pinned-en-revised-02 | pinned | 5505 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 12, en 0 → es | same | 3 | 54.037 |
| r1-language-pinned-en-notyet-01 | pinned | 4828 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 19, en 2 → es | same | 5 | 47.823 |
| r1-language-pinned-en-notyet-02 | pinned | 4441 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 25, en 0 → es | same | 6 | 43.827 |
| r1-language-pinned-en-false-01 | pinned | 3455 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 18, en 0 → es | same | 2 | 34.146 |
| r1-language-pinned-en-false-02 | pinned | 3134 (llama_server_tokenize, estimate) | 57 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 41, en 0 → es | same | 9 | 30.93 |
| r1-language-pinned-es-event-01 | pinned | 3966 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 3, en 32 → en | same | 6 | 39.393 |
| r1-language-pinned-es-event-02 | pinned | 5707 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 13, en 81 → en | same | 15 | 56.553 |
| r1-language-pinned-es-event-03 | pinned | 3680 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 2, en 9 → en | same | 3 | 36.157 |
| r1-language-pinned-es-event-04 | pinned | 4976 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 14 → en | same | 3 | 48.677 |
| r1-language-pinned-es-event-05 | pinned | 3399 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 21 → en | same | 6 | 33.688 |
| r1-language-pinned-es-value-01 | pinned | 4802 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 1, en 34 → en | same | 17 | 47.52 |
| r1-language-pinned-es-value-02 | pinned | 3407 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 14 → en | same | 4 | 33.745 |
| r1-language-pinned-es-value-03 | pinned | 4552 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 8 → en | same | 3 | 44.791 |
| r1-language-pinned-es-value-04 | pinned | 4352 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 20 → en | same | 7 | 42.809 |
| r1-language-pinned-es-revised-01 | pinned | 4685 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 1, en 43 → en | same | 4 | 46.26 |
| r1-language-pinned-es-revised-02 | pinned | 5594 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 35 → en | same | 8 | 54.855 |
| r1-language-pinned-es-notyet-01 | pinned | 3689 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 1, en 13 → en | same | 2 | 36.413 |
| r1-language-pinned-es-notyet-02 | pinned | 4415 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 1, en 27 → en | same | 4 | 43.609 |
| r1-language-pinned-es-false-01 | pinned | 3145 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 21 → en | same | 6 | 31.539 |
| r1-language-pinned-es-false-02 | pinned | 5989 (llama_server_tokenize, estimate) | 55 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | es 0, en 23 → en | same | 5 | 59.154 |
| r1-length-pinned-en-event-01 | pinned | 5238 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 51.684 |
| r1-length-pinned-en-event-02 | pinned | 4708 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 46.558 |
| r1-length-pinned-en-event-03 | pinned | 3740 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 3 sentences (0 list items) | same | 2 | 37.065 |
| r1-length-pinned-en-event-04 | pinned | 3510 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 34.815 |
| r1-length-pinned-en-event-05 | pinned | 3431 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 34.058 |
| r1-length-pinned-en-value-01 | pinned | 5438 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 59.089 |
| r1-length-pinned-en-value-02 | pinned | 5627 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 3 sentences (0 list items) | same | 2 | 54.744 |
| r1-length-pinned-en-value-03 | pinned | 3638 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 34.718 |
| r1-length-pinned-en-value-04 | pinned | 3964 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 37.864 |
| r1-length-pinned-en-revised-01 | pinned | 3714 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 3 sentences (0 list items) | same | 2 | 35.699 |
| r1-length-pinned-en-revised-02 | pinned | 5507 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 53.274 |
| r1-length-pinned-en-notyet-01 | pinned | 4830 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 1 | 46.478 |
| r1-length-pinned-en-notyet-02 | pinned | 4443 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 1 | 42.348 |
| r1-length-pinned-en-false-01 | pinned | 3457 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | not followed | 3 sentences (0 list items) | same | 3 | 32.647 |
| r1-length-pinned-en-false-02 | pinned | 3136 (llama_server_tokenize, estimate) | 59 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 4 | 29.577 |
| r1-length-pinned-es-event-01 | pinned | 3971 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 37.353 |
| r1-length-pinned-es-event-02 | pinned | 5712 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 54.442 |
| r1-length-pinned-es-event-03 | pinned | 3685 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 35.215 |
| r1-length-pinned-es-event-04 | pinned | 4981 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 47.728 |
| r1-length-pinned-es-event-05 | pinned | 3404 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 32.459 |
| r1-length-pinned-es-value-01 | pinned | 4807 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 45.928 |
| r1-length-pinned-es-value-02 | pinned | 3412 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 3 | 32.329 |
| r1-length-pinned-es-value-03 | pinned | 4557 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 43.259 |
| r1-length-pinned-es-value-04 | pinned | 4357 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 41.416 |
| r1-length-pinned-es-revised-01 | pinned | 4690 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 44.611 |
| r1-length-pinned-es-revised-02 | pinned | 5599 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 53.37 |
| r1-length-pinned-es-notyet-01 | pinned | 3694 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 35.037 |
| r1-length-pinned-es-notyet-02 | pinned | 4420 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 41.81 |
| r1-length-pinned-es-false-01 | pinned | 3150 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 29.855 |
| r1-length-pinned-es-false-02 | pinned | 5994 (llama_server_tokenize, estimate) | 60 (llama_server_tokenize, with minus without the pinned block, estimate) | followed | 2 sentences (0 list items) | same | 2 | 57.134 |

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
