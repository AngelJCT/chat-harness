# T59a external diagnosis review — 2026-11-28

The supplied review identifies three reproducible cleanup bugs, a real shared
console/protocol reliability risk, and a resource-policy limitation omitted
from the previous memory diagnosis. Its proposed direction is useful. Its
claim that the arithmetic proves the memory drop, and its assurance that all
required behavior is implemented, are stronger than the evidence supports.

## Findings checked against the source

| Finding | Assessment | Evidence and correction |
| --- | --- | --- |
| Provisioning errors skip shutdown | Confirmed bug | `provision.sh` uses `set -eu` with no exit trap. An injected `apt-get` failure exits 42 without calling a stubbed poweroff. No explicit host-facing failure/stage marker exists. |
| Experiment bootstrap errors skip shutdown | Confirmed bug | An injected mount failure exits `boot.sh` with 24 without calling poweroff. The driver failure path is covered by `|| true`, but earlier setup failures are not. |
| Clean-exit SIGKILL race | Confirmed bug | `runner.py` sends SIGKILL in `finally` before waiting. A synthetic child sends the expected `done`, closes its pipes, and finishes cleanup before exiting 0 when run independently. The actual runner kills the same child with -9 and changes `channel_completed` to false, with no recorded error. |
| Console and protocol share hvc0 | Confirmed design risk; live occurrence unverified | The VM exposes one serial port; `guest.py` writes protocol bytes to `/dev/hvc0`. The parser ignores separate non-protocol lines, but injected console text inside a JSON line produces `ProtocolError: invalid JSON`. Depending on where noise arrives, a message could instead be dropped and cause a deadline failure. No real guest interleaving was observed. |
| Experiment memory is fixed at 2 GiB too | Confirmed limitation | `prepare.py` fixes provisioning at 2,048 MiB. `bundle.py:132` emits 2,048 MiB for experiment runs and `runner.py:102` requires that exact specification. Lowering only the provisioning setting would leave experiment memory unchanged. |

[Four synthetic diagnostic reproductions](../measurements/2026-11-28-t59a-peer-review-probes.json)
used harmless shell stubs, a tiny Python child and injected protocol bytes.
No VM, real installer, mount, poweroff, browser, store or model was used.
The artificial cleanup delay is a race stimulus, not a measured VM timing.
These are bug reproductions, not passing fixed-code regressions or live results.

Source locations: [provisioning](../tools/preview_cpu/provision.sh),
[bootstrap](../tools/preview_cpu/boot.sh), [runner](../tools/preview_cpu/runner.py),
[bundle](../tools/preview_cpu/bundle.py), [serial driver](../tools/preview_cpu/guest.py),
[native configuration](../tools/preview_cpu/vm.swift).

One correction to the logging explanation: cloud-init's documented default
uses `tee -a /var/log/cloud-init-output.log`, which also forwards stdout.
Whether that reaches the captured serial port depends on the image and service
configuration. It is not inherently file-only. The absence of captured apt
output does not prove that apt ran and its output was redirected there. Explicit
stage/error routing is still needed. [Cloud-init command output](https://docs.cloud-init.io/en/latest/development/logging.html#command-output).

## What the memory arithmetic does and does not establish

The approximate scale is reasonable: 10% of 24 GiB is 2.4 GiB and 2 GiB is
about 8.3% of 24 GiB. Apple's published `memory_pressure` code obtains a kernel
memory-status level; the published kernel computes that level from available
pages relative to total pages, with integer rounding. This supports a rough
capacity comparison. It does not turn the percentage into guest RSS, a reserved
allocation, or a measured total-host footprint for the VM. These published
sources are not a binary-level verification of this installed macOS build.
[memory_pressure source](https://github.com/apple-oss-distributions/system_cmds/blob/main/memory_pressure/memory_pressure.c),
[XNU vm_pressure_response](https://github.com/apple-oss-distributions/xnu/blob/main/osfmk/vm/vm_pageout.c).

The prior diagnosis should retain the rough budget comparison while refusing
causal attribution. Specifically:

- The 16.01 GiB wired snapshot was captured **after** the failed VM had stopped.
  It is not the pre-launch baseline. We did not establish that most wired memory
  belonged to Inkling/Metal, nor that every guest page became wired until exit.
- No guest-process/cache samples or package milestones identify the period as
  downloading versus unpacking, or prove that Linux touched nearly all 2 GiB.
  Demand allocation and cache growth are plausible mechanisms, not observations
  from that run. [Apple's guest memory semantics](https://developer.apple.com/documentation/virtualization/vzvirtualmachineconfiguration/memorysize).
- The short disk-attachment initializer does not record its caching mode.
  Host caching is a candidate contributor; the run did not establish its mode
  or the amount of cache attributable to the guest disk.
- Swap used is disk occupancy, not additional physical RAM used by those apps,
  and does not establish active swap traffic at the time of the failure.
- A 2 GiB rendering VM is a significant coexistence concern, but failure is not
  inevitable from these numbers. A 1 GiB VM is also not a 1 GiB maximum for all
  host overhead, and its ability to install packages or render is unverified.

The external review's 12% reading is a point-in-time claim without an attached
record. This review's [fresh recorded reading](../measurements/2026-11-28-t59a-peer-review-memory.json)
was **14% at 2:44:43 p.m. Puerto Rico time**, below the unchanged 20% launch gate.
No guest launch was attempted. The last completed accounting before this review
was 3,191.078658 seconds (about 53.2 minutes), rather than the older 50.6-minute
checkpoint; this session carries that forward.

## Recommended next implementation scope

1. Fix shell termination and diagnostics first. Install a bounded exit path
   before fallible setup, preserve the failing stage/status, report failure
   explicitly, never emit a success sentinel after failure, and request guest
   shutdown. The independent host deadline/Stop must remain authoritative if
   logging, sync or poweroff stalls. Add synthetic early/mid-stage failure tests.
2. Fix the clean-exit race with a bounded wait after EOF, followed by escalation
   only if the owned child is still running. Retain coverage for closed pipes
   with a stuck child, explicit Stop, floods, deadlines and process ownership.
   A missing failure reason must not leave a misleading successful-looking record.
3. Separate diagnostics and protocol transport for experiment mode. A dedicated
   second serial port is a reasonable candidate, but do not assume its Linux
   device name without qualification. Keep independent byte/rate/lifetime limits
   and validate noise does not reach protocol frames. Suppressing all console
   messages would lose the diagnostics we need.
4. Record opt-in resource candidates consistently in preparation, bundle receipts,
   hashes and runner validation **for both provisioning and experiment runs**.
   Keep the current defaults and 512–2,048 MiB native bounds, plus the unchanged
   start/stop gates. A 1,024 or 1,536 MiB candidate is a test configuration, not
   an accepted capacity. Record setup and rendering results separately.
5. Add bounded phase/memory telemetry and test the existing reduction candidates:
   uncached writable disk with full synchronization, verified disk-backed
   `TMPDIR`, unnecessary translations disabled, and early prevention of competing
   package jobs without killing an active transaction. Preserve authenticated
   acquisition, required packages, sandbox and execution isolation.

Do not add ballooning in the first patch. It requires guest-driver and host
target behavior to be verified, adds another variable, and does not itself prove
that the guest will return enough memory. Measure the simpler candidates first.

The ticket incorporates the earlier review requirements, but implementation
and qualification are incomplete: this runner never dispatches a model, its
active-inference cases remain unverified, and source mapping is for repository
fixtures rather than general user HTML. Passing structural checks cannot establish
the software backend, containment, responsiveness or model coexistence.

Review only: **four diagnostic probes reproduced the reported failure modes;
0 regression-suite tests run**. The earlier 116 passing tests remain historical.
No implementation, default, safety gate, runtime, dependency or STATUS row changed.
Inkling was not stopped or reconfigured; broader evaluations remain paused;
T59b is untouched. Actual memory savings, exact historical cause and all remaining
live qualification remain unverified. No model-quality row IDs.
