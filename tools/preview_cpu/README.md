> **SHELVED / SUPERSEDED BY D64.** The T59a Linux CPU VM preview experiment is preserved as history. Production interactive preview lives in `src/chat_harness/interactive_preview.py`, with real-Chrome verification in `tools/preview_interactive_step0/`.

# T59a Linux CPU preview experiment

The VM-free diagnostic runner and regression work is built. It includes host
capability inspection, a bounded native launcher, trusted provisioning, frozen
image/asset preparation, a narrow serial channel, guest-side Chromium pipe
driver and nine synthetic fixtures. **Linux has booted once; provisioning was
stopped by the memory guard before completion.** No rendering fixture ran.
Actual rendering, containment and model coexistence remain unqualified; T59a's
live gate stays closed. T59b is not started. App code, dependencies and defaults are
unchanged. See [T59](../../docs/tickets/T59.md) and the
[run report](../../docs/t59a-feasibility-2026-11-28.md).

## Run the host checkpoint

From the repository root, using the existing environment:

```sh
.venv/bin/python tools/preview_cpu/preflight.py --context workspace-sandbox
```

It builds `host_probe.swift` with the installed Apple SDK, ad-hoc signs only
that temporary executable with the virtualization entitlement, then reads
Virtualization.framework capability information. It starts no VM, browser,
model, network listener or download. It does not open config or any store.
Children receive a minimal environment without provider credentials or loader
injection variables. Combined output and wall time are bounded; records are
created exclusively and never overwritten. `--work` must name a new directory.

`--record measurements/<new-name>.json` preserves the exact observation. The
program exits **2** because this checkpoint alone cannot pass the T59a gate.
Hardware capability is not free-memory headroom or a rendering qualification.

If the workspace sandbox reports virtualization unavailable, rerun the same
compiled inspector from an authorized host context:

```sh
.venv/bin/python tools/preview_cpu/preflight.py \
  --binary /absolute/path/from/the/first/run/host-probe \
  --context authorized-host
```

Both records carry the executable hash so the contexts can be compared. A
sandbox-limited result must not be reported as unsupported Mac hardware.
The inspector itself cannot start a guest, regardless of its entitlement.

## Synthetic fixtures

`fixtures/` holds DOM, rotating-object, pond/orbit, attempted-egress, JS-loop,
bounded-allocation, heavy-shader, context-loss and renderer-crash cases. No
personal conversation or code was read. These files have **not been executed**.
They are intended for the no-NIC CPU guest only. `bundle.py` supplies an offline
import map and verifies the pinned Three.js r180 module/core/OrbitControls
hashes; it never downloads or resolves missing assets. Fixture source bytes
remain unchanged, inserted text adds no lines, and columns on the insertion
line are explicitly unmapped. This supports repository-owned fixtures only,
not arbitrary saved HTML/import-map transformations from T59b.

Page counters, DOM markers and denied requests are observations, not proof of
rendering, CPU selection or containment. The egress fixture cannot replace
independent OS/VM observations and controlled positive checks. Heavy cases
start only after the guest driver checks the CPU candidate and browser sandbox.

## Provisioning checkpoint

Angel approved the isolated guest dependencies on 2026-11-28 (D63). The guest
needs Chromium with its sandbox, Mesa/llvmpipe, Xvfb, Python and their distribution
dependencies, plus one pinned Three.js release. Debian 13 generic ARM64 build
`20261123-2671` was downloaded and checked against its official HTTPS SHA-512
file; this is not independent signature verification. Its metadata and
preparation receipt are preserved under `measurements/2026-11-28-t59a-*`.
The first admission was refused, so at that checkpoint no browser/graphics
packages were installed and no Three.js release or browser flags were qualified.
No host packages or app dependencies changed.

A later conditional resume briefly observed 20%, rebuilt the setup and selected
Three.js r180 as the dependency candidate. Its upstream asset hashes are in
`measurements/2026-11-28-t59a-three-r180-manifest.json`; it has not been executed
or qualified. The supervisor's immediate pre-launch check fell to 18%, so it
again started no VM. The disposable inputs were removed. Angel then authorized
finishing the runner and VM-free tests without waiting for headroom; the 20%
gate still applies to every guest launch. See the checkpoint report.

The later live attempt admitted at 20% and booted Debian successfully. After
201.689 seconds of the provisioning run (not a startup benchmark), reported
availability reached 9%; the below-10% guard sent Stop and the VM owner exited
with status 0. Provisioning was incomplete, and the disk had no open holders
before cleanup. Native shutdown messages were not retained by the original
supervisor cleanup path; bounded draining now preserves them on synthetic
tests. The change still needs live confirmation. This is not a runaway-guest
Stop or containment qualification. Memory later read 23%, and Inkling remained
running; the failed live attempt was not automatically retried.

`prepare.py --work DIR` consumes an already downloaded `image.tar.xz`,
`SHA512SUMS` and `image.json`, accepts only the single regular `disk.raw` archive
entry, creates a private sparse builder disk and an ISO seed with trusted
cloud-init instructions. It never installs a host package or executes HTML.
The native launcher is compiled and signed using the installed Apple SDK:

```sh
xcrun swiftc tools/preview_cpu/vm.swift -module-cache-path /absolute/work/module-cache -o /absolute/work/vm
codesign --sign - --entitlements tools/preview_cpu/probe.entitlements /absolute/work/vm
.venv/bin/python tools/preview_cpu/supervise.py \
  --vm /absolute/work/vm --spec /absolute/work/provision-spec.json --out /absolute/work/new-run
```

Host-context authorization is needed to use Virtualization.framework from the
Codex environment. The provisioning supervisor admits the selected bounded guest
(2 GiB and two vCPUs by default)
only at a reported free-memory percentage of at least 20, and stops below 10;
these are predeclared policies, not measured runtime requirements or a free-byte
guarantee. It also bounds VM lifetime and combined output. The native launcher
has separate `provision` (NAT) and `experiment` (no NIC) modes, no graphics device,
directory sharing, host socket proxy, audio or input-device passthrough. Its
provisioning configuration has validated and booted Linux. The no-NIC execution
configuration and runaway Stop remain unexercised; no claim of guest isolation
follows from the provisioning boot.

Trusted guest provisioning may download packages before the execution image is
frozen; it must never execute a fixture while networking is available. The
experiment VM must have no NIC, forwarded port or host-folder mount. A guest
being provisioned is not a passing containment run. Never reuse Docker's
existing VM, disk, network or user volumes as the preview environment.

## Offline preparation and explicit guest execution

`runner.py` exposes three separate actions. None installs dependencies. `freeze`
requires a successful trusted provisioning record and hashes its stopped image.
`prepare` verifies the frozen image and vendor hashes, copies only the selected
fixture and pinned assets to a read-only ISO, and creates a private writable
disk. The original frozen image never becomes the VM's writable disk.

After a **future approved provisioning run succeeds**, the command shape is:

```sh
.venv/bin/python tools/preview_cpu/runner.py freeze \
  --image /absolute/work/builder.raw \
  --provision-record /absolute/work/provision-run/record.json \
  --out /absolute/work/frozen.json
.venv/bin/python tools/preview_cpu/runner.py prepare \
  --image /absolute/work/builder.raw --frozen /absolute/work/frozen.json \
  --vendor /absolute/work/vendor --case pond --work /absolute/new-case
.venv/bin/python tools/preview_cpu/runner.py run \
  --work /absolute/new-case --vm /absolute/work/vm \
  --budget-record /absolute/latest-session-accounting.json \
  --allow-guest-launch
```

Use the latest session accounting record, including any work after the named
record; resuming does not reset the eight-hour cap. Use a fresh case directory
for every attempt. Preserve the exact compiled/signed launcher used for
provisioning. Changed image/launcher/policy/assets require new preparation.
Launch checks hashes first, then takes a fresh memory observation. Below 20%
or unknown headroom refuses. Running below 10%, unknown readings, timebox,
lifetime, reply deadline, output flood or operator Stop terminate only the
owned process group. The native launcher also retains its independent lifetime
and forced-Stop policy. No flag can lower these thresholds.

The guest driver is Linux-only, requires the read-only seed, refuses any NIC
or `/dev/dri`, drops browser privileges, and uses DevTools **pipes**, not a
debugging port. The candidate is explicit ANGLE/GL with Mesa llvmpipe; no
`--no-sandbox`, unsafe SwiftShader flag or backend fallback. Driver, browser
renderer, GPU-process sandbox, renderer seccomp status and WebGL2 must all
supply the expected observations before a fixture can load. Exact Debian
field names and this flag combination are marked `UNVERIFIED`; a missing or
contradictory observation refuses and needs review.

The host channel accepts only fixture selection, bounded input/reset, resize,
sample, snapshot and stop. Session/sequence/deadline checks reject stale,
replayed and cross-session messages. It validates PNG dimensions, checksums
and bounded decompression, and stores fixed output names. Logs remain text;
there is no guest-selected command, file path, URL fetch or host RPC. Combined
output is capped at 8 MiB. Working disk/seed/NVRAM inputs are removed after an
admitted attempt or headroom refusal; records and validated frames remain.
Invalid/unrecognized bundles are left alone for inspection.

The hardened launcher routes experiment diagnostics (`hvc0`, with no input)
to stderr and protocol (`hvc1`) to stdin/stdout. The runner retains them as
`diagnostics.log` and `protocol.log`; diagnostics are never parsed as protocol.
The actual Debian device mapping remains unverified and missing `hvc1` refuses;
there is no fallback. Console and native events may share the diagnostic stream,
so that file is text, not a guaranteed JSONL event stream. Both streams still
count against the 8 MiB cap. Clean exit after EOF gets a bounded grace period
with the existing guards active; a nonzero exit or stuck child fails visibly.

## Explicit resource candidates (no default changes)

Both preparation paths accept `--memory-mib` (integer 512 through 2,048, default
2,048) and `--disk-cache` (default `runtime-default`). The `uncached-full`
candidate disables host disk-data caching on the writable disk and uses full
synchronization. Native diagnostics record the actual caching/sync modes. No
balloon device is added. A smaller number is a proposed resource ceiling,
not a measured viable capacity or a cap on all host-side overhead.

For already verified inputs, preparing these candidates does **not** launch:

```sh
.venv/bin/python tools/preview_cpu/prepare.py --work /absolute/new-builder \
  --memory-mib 1024 --disk-cache uncached-full --lean-provisioning
.venv/bin/python tools/preview_cpu/runner.py prepare \
  --image /absolute/work/builder.raw --frozen /absolute/work/frozen.json \
  --vendor /absolute/work/vendor --case pond --work /absolute/new-case \
  --memory-mib 1024 --disk-cache uncached-full
```

The builder and experiment choices are independent and recorded; lowering only
the builder does not silently lower future experiments. Resource choices are
included in specification hashes and receipts; runner validation rejects
missing, invalid or inconsistent choices. Existing old bundles are not silently
upgraded. The changed launcher and embedded bootstrap require a new provisioned
image and recorded launcher identity before any future live execution.

`--lean-provisioning` is off by default. It prevents new automatic apt jobs
without killing existing transactions, waits at most 30 seconds for their
completion, verifies a private `/var/tmp` directory is on an accepted disk
filesystem, skips translation indexes, separates download/install and cleans
temporary/package-cache data. `--no-install-recommends` and the required package
set are retained in both modes. No package authentication checks are disabled.

Preparation embeds `lifecycle.sh` into both guest shell scripts **before** any
fallible command. The repository shell bodies are not standalone host commands.
Exit traps retain stage/status and attempt bounded sync/poweroff even after
bootstrap failure. `setup_stage.py` forwards bounded stage output and guest
memory/process-name samples to the diagnostic console. Per-stage command output
retains at most 64 KiB plus a 512-byte tail, with truncation reported; each JSON
record is capped at 4 KiB. Stage execution and console writes have deadlines;
the independent host Stop remains authoritative. No command arguments or
environment are collected by the memory sampler. No live savings are claimed.

`channel_completed` means only that the diagnostic exchange ended normally.
It never opens T59b: all `qualification_cases` remain explicitly unverified.
Command roundtrips are **not** visual input latency. Guest samples are untrusted
text, not host-verified FPS. This runner never dispatches to a model or opens a
store. The separately scoped test-owned model/active-inference check and the
independent containment/performance acceptance records remain required.

After headroom and provisioning are available, exercise this code in the real
guest, retain failures, establish the independent observations and prototype
costs, then freeze performance targets before the acceptance rerun. The 20%
admission pass by itself is not rendering qualification. Report the full T59a
gate before any T59b product work.

## Focused tests

The five-change hardening follow-up passed **154 focused tests**, native
compilation and generated shell syntax checks. Added coverage for setup/boot
failures, stalled shutdown, bounded telemetry, clean exit after EOF, continued
memory checks after EOF, console/protocol separation, opt-in resource preparation
and receipt consistency. There was no live guest run; new resource/port behavior
still needs qualification. [Record](../../measurements/2026-11-28-t59a-hardening-session.json).

```sh
uv run pytest -q -p no:cacheprovider -W error \
  tests/test_preview_cpu.py tests/test_preview_runner.py tests/test_preview_setup.py
```

The earlier **116 tests passed** on 2026-11-28 with the strict warning policy. They use
synthetic files, signals and Python child-process stand-ins only. Coverage
includes child environment isolation, process/output/time limits, Stop and
cleanup, malformed/corrupt/replayed inputs, closed pipes, bounded PNG decoding,
dependency integrity, immutable records, changing/unknown headroom, guest
backend refusal, input reset and bounded shutdown-log draining. Native
compilation, nine non-executing module syntax checks and shell syntax checks
passed in the preceding VM-free session; native compilation passed again for
the live attempt. The Python tests exercise no provider, real browser, VM,
real model, personal store or broad model evaluation. The separate live
provisioning attempt above is recorded independently.
