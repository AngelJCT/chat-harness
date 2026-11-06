# T14 — Context allocation and cache efficiency

Implemented the three authorized optimizations. Request packing and the
answer-generation protocol are unchanged. Tests establish preservation of
the supplied inputs, not a new factual-quality or performance qualification.

## Changes

- The workspace's ignored `config.local.toml` now launches its managed
  server with 24576 context positions instead of 32768. The working limit
  remains 22528, soft limit 18432, output reserve 8192 and margin 512; the
  evidence and memory allowances remain 6656 and 1024. These are configured
  limits, not measured token counts. One slot and FP16 K/V are unchanged.
  The setting takes effect on the next managed load. Manual launches and
  Phase 0's documented baseline remain unchanged.
- Identified llama-server adapters retain at most 256 validated integer
  tokenization lengths, keyed by a SHA-256 digest of runtime identity and
  the complete rendered prompt. The server still renders every candidate;
  dynamic templates and request-specific template options remain effective.
  Nothing sums fragment counts or skips candidate selection checks.
  Preparation, runtime changes, native failures, contradicted counts and
  reset invalidate the cache. Verification starts with a fresh cache.
  An in-flight request cannot refill a cache invalidated while it awaited
  HTTP. Unknown identities stay uncached; exact/estimate labels are applied
  from the current qualification state, not saved in cache entries.
- Web caches now have LRU entry and payload-byte limits. Defaults: pages
  128 entries/32 MiB; searches 128 entries/4 MiB. The optional WebSettings
  fields preserve compatibility with older configs. Zero disables retention.
  Metadata counts toward the byte limit, and oversized current results
  remain whole. Expired search results are removed; retained pages keep
  their revalidation and labeled stale-copy behavior. The limits apply to
  retained payload, not total Python/process memory or concurrent fetches.

## Validation

- Initial new checks: 31 passed. After adding contradiction and runtime
  failure regressions, the full strict suite passed **1288 tests**, including
  **34 new tests**, with `-p no:cacheprovider -W error`. The suite ran with
  loopback access for its temporary fixture servers; no live providers.
- Related existing tests separately passed: 227 context, provider, detection,
  search, evidence, configuration and completion-control checks.
- On the synthetic complete-pack case, the first packing pass made
  **17 tokenizer requests**, and the identical repeat made **0**. Complete
  messages, evidence (including an opposing passage), history, memory and
  typed counts were equal. Rendering still occurs on every pass. These are
  HTTP request counts, not token-count or latency measurements. Unique
  prompts still require tokenization.
- Cache tests cover entry/byte bounds, LRU order, replacement, concurrent
  page fetches, oversized results, Unicode text, validators, stale fallback,
  search expiry/recency bypass, and retries preserving admitted evidence
  after eviction. A near-limit admission test keeps the full output reserve
  and refuses the next byte identically under the smaller capacity.
- Both checked configs load; the actual local config produces the same
  admission policy at capacities 32768 and 24576. Whitespace checks passed.

## Local compatibility

No server was running before the check. An isolated server loaded the
previously used Huihui-Qwythos ~9B Q6_K file on build b11669-620d2225c, using
the configured 24576 context, one slot and FP16 K/V. `/props` confirmed the
model and slot capacity. The two successful native-count tests ran with
`--binding=local` against that server: **2 passed**. The same repeated-pack
check observed **17 cold / 0 warm tokenizer requests** and an identical pack.
The tests call native rendering/counting only; there were **zero text-
generation requests**, no search-provider requests and no Phase 0 benchmark.
The temporary server was stopped afterward.

Private temporary check artifacts:
`/private/tmp/chat-harness-t14-live-e39s97p7/` holds `result.json`,
`pytest.log`, `results.xml`, the temporary config and server log. The runner
is `/private/tmp/chat-harness-t14-live-check.py`; these temporary files may
be removed by the OS. The durable opt-in checks are in
`tests/test_count_cache.py`:

```sh
uv run pytest -q -s -p no:cacheprovider -W error tests/test_count_cache.py \
  -k 'repeated_native_counts or repeated_packing' \
  --binding=local --harness-config=config.local.toml
```

## Limits and disposition

All T14 implementation exits are met. No new dependencies, storage schemas,
model weights, inference policy or stable contracts changed. Earlier
uncommitted SQLite/UI/parsing fixes were preserved. Historical experiment
manifests/results were not rewritten; future experiments still need a fresh
implementation baseline.

Eviction can require a refetch. A site may then return newer content or fail,
and an evicted page cannot supply an in-memory stale fallback. This does not
alter stored turn snapshots or retry inputs. No cache bound silently clips
evidence or lowers the answer's available context.

Unverified/deferred: throughput, time to first token, peak memory, swap,
power/temperature effects, factual-quality comparison and Q4 qualification.
The live run used Q6_K and did not generate answers. No guessed measurements
or new `UNVERIFIED` code assumptions were introduced. Distinct growing
prompts still need full counts; broader packing-algorithm and prompt-prefix
changes, KV/model quantization, and inference-policy changes are out of scope.
