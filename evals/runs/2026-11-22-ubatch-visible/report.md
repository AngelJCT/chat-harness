# Physical microbatch comparison on the M4 Pro

The 256-token microbatch did not yield a clear improvement in time to first visible text on either model for either workload.

Observed on 2026-11-22 with llama-server b11669-620d2225c. All times below are elapsed seconds from sending a local chat request to its first non-whitespace answer text. Startup, slot erase and web access are outside that interval.

## Time to first visible text

Medians over six matched synthetic prompt pairs per block. A separate warm-up pair per block is excluded. The two 512 columns are independent server launches.

| Model | Workload | 512 first | 256 | 512 last | 256 faster than both controls, matched pairs |
|---|---|---:|---:|---:|---:|
| TwIL-8B-Q8_0-verbose.gguf | fresh | 8.210 | 8.712 | 8.743 | 0/6 |
| TwIL-8B-Q8_0-verbose.gguf | follow up | 0.200 | 0.211 | 0.216 | 1/6 |
| Qwen3.8-27B-UD-IQ3_XXS.gguf | fresh | 32.804 | 32.311 | 31.674 | 0/6 |
| Qwen3.8-27B-UD-IQ3_XXS.gguf | follow up | 0.932 | 0.873 | 0.893 | 5/6 |

The comparison rule recorded before the run requires the 256 median to beat both controls by more than the distance between the control medians. A single sequence cannot establish a general optimum.

On the 27B cached follow-up, 256 beat both controls on five of six matched prompts. Its median was 20 ms ahead of the faster control, while the two controls differed by 39 ms. On a fresh prompt neither model recorded a single matched case where 256 beat both controls.

## Cache and answer checks

- TwIL-8B-Q8_0-verbose.gguf, fresh. Server-reported reused tokens [0], newly processed tokens [2960]. Correct answers by block 5/6, 5/6, 5/6. Identical input across all three blocks for 6/6 matched cases and identical output for 6/6.
- TwIL-8B-Q8_0-verbose.gguf, follow up. Server-reported reused tokens [2961], newly processed tokens [35]. Correct answers by block 6/6, 6/6, 6/6. Identical input across all three blocks for 6/6 matched cases and identical output for 6/6.
- Qwen3.8-27B-UD-IQ3_XXS.gguf, fresh. Server-reported reused tokens [0], newly processed tokens [3300]. Correct answers by block 6/6, 6/6, 6/6. Identical input across all three blocks for 6/6 matched cases and identical output for 6/6.
- Qwen3.8-27B-UD-IQ3_XXS.gguf, follow up. Server-reported reused tokens [3301], newly processed tokens [39]. Correct answers by block 6/6, 6/6, 6/6. Identical input across all three blocks for 6/6 matched cases and identical output for 6/6.

## Conditions

Each block launched a private loopback server with one 24,576-token slot, F16 K/V, auxiliary cache RAM set to zero and reasoning off. Each request used greedy decoding, a fixed seed and a 48-token output cap. All six matched cases used the same synthetic register generator. Before each fresh request the slot was erased. The follow-up used the same slot and included the preceding answer. Each HTTP request opened a new connection. The script checked power and macOS memory pressure between pairs.

The run includes 72 measured turns and 12 warm-ups. An earlier setup attempt outside these blocks completed one warm-up request and then encountered a closed HTTP connection. Its observations are stored separately.

The Mac stayed on AC power. macOS reported warning-level memory pressure during every block, with 41 warning and 13 normal readings across the block boundaries and between-pair samples. These timings describe this host under that load.

The run files include [the individual timings and server counters](records.jsonl), [the fixture and experiment script](run.py), and [the excluded setup records](setup.jsonl).
