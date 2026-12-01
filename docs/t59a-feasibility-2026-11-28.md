# T59a checkpoint — 2026-11-28

**Gate: Linux booted, but a memory stop interrupted provisioning. T59a's live exit condition is not complete. T59b has not started.**

**Latest admission check — 2026-11-29, 2:47:21 a.m. Puerto Rico time:**
reported headroom was **17%**, below the unchanged **20%** launch gate. Inkling
PID 40735 remained running. No provisioning/guest/model run or new tests started;
the requested opt-in reductions were not exercised. Defaults and safety gates
remain unchanged, broader evaluations remain paused and T59b is untouched.
[Record](../measurements/2026-11-29-t59a-live-recheck-3.json).

## VM-free hardening follow-up

Implemented the five authorized diagnostic changes with **154 focused synthetic
tests passing** (38 more than the previous 116). Native compilation and generated
shell syntax checks also pass. No VM, real browser, package installation or model
dispatch occurred in this session. Inkling remained running as PID 40735; the
post-check headroom read was 18% at 2:57:16 p.m. Puerto Rico time.

- Generated provisioning and bootstrap scripts start with bounded exit traps.
  Failures retain their stage/status, attempt sync/poweroff and cannot qualify
  a completed image. The supervisor requires one complete-line success sentinel
  and rejects any failure, duplicate sentinel or nonzero owner exit.
- The experiment runner waits boundedly for a normal exit after EOF, continuing
  memory/Stop/deadline checks. It kills a stuck child and records exit failures.
- The native experiment configuration separates hvc0 diagnostics from hvc1
  protocol. The host stores bounded text diagnostics separately from protocol
  output; injected diagnostic noise cannot forge protocol messages. The actual
  Debian mapping is still `UNVERIFIED`, with no fallback to hvc0.
- Both preparation paths record explicit `--memory-mib` and `--disk-cache`
  choices in specifications/receipts. Defaults remain 2,048 MiB and runtime disk
  behavior; `uncached-full` is opt-in. Native diagnostics record actual disk
  caching/synchronization modes. No balloon device was added.
- Opt-in `--lean-provisioning` prevents new automatic apt jobs, waits boundedly
  for existing jobs without killing them, verifies disk-backed temporary files,
  skips translations, separates download/install and cleans temporary/cache
  files. Required packages and authentication remain intact. Bounded stage
  output, failure tails and guest memory/process-name samples make future
  failures observable alongside the existing host headroom samples.

The first new-test run found mistakes in the synthetic fixture's deployed-name
and console-path mapping; those were corrected before the passing runs. Test
stub outputs, artificial delays and memory signals are not live measurements.
The final strict command was `uv run --offline pytest -q -p no:cacheprovider -W error
tests/test_preview_cpu.py tests/test_preview_runner.py tests/test_preview_setup.py`,
using a disposable UV cache.

The 20% admission/below-10% stop gates, lifetime/output limits, eight-hour cap,
app defaults, Tavily and broader-evaluation pause remain unchanged. T59b is
untouched. A future live attempt needs fresh verified inputs and a newly
provisioned image with this launcher/bootstrap identity. Actual savings, guest
port mapping, full provisioning, software backend/sandbox, independent
containment, runaway Stop, performance and active-model coexistence remain
unverified. No model-quality row IDs.

Records: [final tests](../measurements/2026-11-28-t59a-hardening-tests.xml),
[post-check host observation](../measurements/2026-11-28-t59a-hardening-host.json),
[continued session/source accounting](../measurements/2026-11-28-t59a-hardening-session.json).
Commands and limits: [runner README](../tools/preview_cpu/README.md).

Follow-up: [provisioning memory diagnosis and reduction candidates](t59a-provisioning-memory-2026-11-28.md).
The current host snapshot is 23%; exact attribution of the earlier drop remains
unknown because guest stages and process memory were not captured. This review
did not launch a guest or change the implementation, defaults or safety gates.

## Latest live attempt: boot observed; resource guard stopped provisioning

The [initial recheck](../measurements/2026-11-28-t59a-live-memory-2.json) and
fresh pre-launch check both reported **20%**. Recreated the approved disposable
setup, verified the Debian archive against the original pinned SHA-512 and
the Three.js r180 assets against their recorded hashes, and compiled/signed
the same native launcher. The actual configuration validated: **2 GiB RAM,
two vCPUs, no graphics/shared directories/host sockets, one NAT device for
trusted provisioning**. The serial console reached Debian 13's login prompt
with the configured `t59-builder` hostname. This establishes boot, not no-NIC
execution or browser containment.

After **201.69 seconds of the provisioning run**, the host's reported
availability reached **9%**, below the unchanged **10% running stop threshold**.
The supervisor sent termination to its owned process group and waited for the
VM owner to exit; exit status was **0**, while the result correctly remained
failed/incomplete because the resource guard fired. The duration is aborted
setup wall time, not guest startup time, frame latency or a performance benchmark.

The original supervisor closed its pipes after waiting and did not retain the
native shutdown events. This limits the live evidence to owner-process exit;
the native Stop callback itself was not preserved. Fixed the logging gap by
draining both streams within the existing output/deadline bounds while stopping.
Two new synthetic regressions verify retained shutdown messages and refusal of
a shutdown flood. The final strict run passed **116 focused tests**. That fix
has not been rerun in the real guest and does not qualify runaway Stop.

After the stop, memory read **23%** and Inkling PID **40735** remained running.
No process held the disposable disk open before cleanup. The attempt was not
automatically retried after the resource stop. No rendering fixture, model
request, personal-store read, default change, broader evaluation or T59b work
occurred. Guest package installation did not complete; the installed subset
was not inspected and no image was frozen or qualified. The setup files were
removed after preserving records.

Records: [setup](../measurements/2026-11-28-t59a-live-preparation.json),
[resource samples and stop result](../measurements/2026-11-28-t59a-live-provision.json),
[native events](../measurements/2026-11-28-t59a-live-native.jsonl),
[serial console](../measurements/2026-11-28-t59a-live-console.log),
[post-stop check](../measurements/2026-11-28-t59a-live-after-stop.json),
[disk-handle check](../measurements/2026-11-28-t59a-live-disk-handles.json),
[final synthetic tests](../measurements/2026-11-28-t59a-live-tests-final.xml), and
[session accounting](../measurements/2026-11-28-t59a-live-session.json).

More sustained headroom is needed to finish trusted provisioning. This result
does **not** establish whether the eventual software renderer can meet its
targets: no browser backend, rendering, containment, performance acceptance or
active-model coexistence case ran. The 20% start and below-10% stop policies,
Inkling configuration and eight-hour cumulative cap remain unchanged.

## Earlier checkpoints

**Earlier live recheck, 1:23:38 p.m. Puerto Rico time:** reported memory availability
was **18%**, below the unchanged **20%** launch gate. Inkling remained running as
PID 40735. No provisioning, VM/browser/model run or new test run started.
[Raw check](../measurements/2026-11-28-t59a-live-memory.json) and
[continued accounting](../measurements/2026-11-28-t59a-live-recheck-session.json).
The 114-test result below remains the prior VM-free result; all live checks
remain unverified. Defaults and the broader-evaluation pause are unchanged.

## VM-free runner and synthetic tests checkpoint

Angel explicitly authorized continuing implementation without a VM while retaining
the 20% guest-launch gate. Added the offline frozen-image/dependency bundle,
explicit launch command, bounded serial protocol, Linux-only guest driver and
nine repository-owned synthetic fixtures. The driver uses a guest-local
DevTools pipe and fixed commands; no general host RPC, model action or arbitrary
asset resolver exists. Browser input reset, resize, snapshots, diagnostic samples
and independent host Stop are wired into the diagnostic path.

Host checks cover fresh admission after input hashing, refusal on missing or
invalid readings, the unchanged below-10% running stop threshold, cumulative
timebox, output/reply deadlines, process-group ownership and cleanup. Frozen
image, launcher, policy and dependency changes refuse reuse. PNG size/dimensions,
CRC and decompression are bounded; replayed, forged, expired, mismatched and
oversized messages refuse. A completed exchange leaves every qualification
case **unverified**. Roundtrip timings are labelled protocol acknowledgements,
not visual input latency; page samples remain untrusted text.

**114 focused tests passed** under `uv run pytest -q -p no:cacheprovider -W error`
(offline mode and a disposable UV cache were used for the sandbox). Native
launcher compilation, nine JavaScript module syntax checks without execution,
and shell syntax checks passed. The tests use synthetic files and Python child
stand-ins only. No VM, real Chromium, model request, personal store, package
installation or broader evaluation ran. No app/frontend/schema/default changed.
Inkling was not stopped or reconfigured. The first regression run exposed an
already-exited-process cleanup edge case on macOS; it was fixed before the final
strict pass. No full app suite was needed for these standalone tools.

The candidate policy is ANGLE/GL with Mesa llvmpipe, browser/GPU sandbox checks,
2 GiB/two-vCPU guest limits and no hardware/unsafe fallback. The selected browser
build, actual driver behavior and expected diagnostic field names have **not**
been verified in Debian and remain marked `UNVERIFIED` in code. The driver fails
closed on missing evidence; this is not a software-WebGL success claim.

[Runner instructions](../tools/preview_cpu/README.md) and
[session/test/source-hash record](../measurements/2026-11-28-t59a-host-only-session.json).

## Earlier resource-admission checkpoints

Angel authorized the Linux CPU-only synthetic experiment and separately approved
the isolated guest dependencies. Work stopped at the predeclared resource
admission gate: the host reported **19%** free memory against the **20%** start
threshold. A subsequent read reported **17%**. No VM, browser or local model was
launched, and no existing app/model was stopped or reconfigured. This is a
current-host resource refusal, not evidence that Linux software WebGL cannot work.

**Requested recheck, 12:24 p.m. Puerto Rico time:** the host still reported **17%**
against the same **20%** admission threshold. The condition for resuming did not
hold, so no additional implementation or VM/browser/model run was started.
[Raw check](../measurements/2026-11-28-t59a-resume-memory.json) and
[continued time accounting](../measurements/2026-11-28-t59a-resume-session.json).
The runner and unrun checks listed below remain pending; T59b remains untouched.

**Latest conditional resume, 12:57–1:00 p.m. Puerto Rico time:** the first read
was 17%, then the [recorded follow-up](../measurements/2026-11-28-t59a-memory-recheck-2.json)
reached **20%**. Setup resumed: downloaded the same Debian image, verified it
against the original pinned digest and official checksum, rebuilt/signed the
existing launcher and prepared the disposable disk/ISO. The supervisor's
immediate pre-launch check then reported **18%** and refused before starting
any VM. A transient admission pass does not override that fresh observation.
[Launch-time refusal](../measurements/2026-11-28-t59a-resume-2-admission.json).

The approved Three.js dependency candidate is now **r180 / 0.180.0**, with
module/core/OrbitControls bytes downloaded directly from upstream and their
[SHA-256 manifest recorded](../measurements/2026-11-28-t59a-three-r180-manifest.json).
Those bytes have not been executed or qualified. No guest package installation,
browser launch, model dispatch or additional runner implementation occurred.
The disposable setup was removed, and Inkling remained running as PID 40735.
This resumed setup added **129.669615 tracked seconds**, bringing the inherited
tracked total to **1,327.656168 seconds**; the eight-hour cap is unchanged.
[Setup receipt](../measurements/2026-11-28-t59a-resume-2-preparation.json) and
[session/cleanup record](../measurements/2026-11-28-t59a-resume-2-session.json).
Native compilation passed; **0 tests ran** in this conditional-resume session.
The prior 23-test result below is historical, not a new run.

## Original checkpoint before the live boot

- `tools/preview_cpu/preflight.py` and a signed Swift inspector read actual
  Virtualization.framework capability. The identical binary reported unavailable
  inside the workspace sandbox and available in the authorized host context.
  macOS reported ARM64, version 15.7.7 (24G720), 14 logical CPUs and
  25,769,803,776 physical-memory bytes (24 GiB). Physical memory is not free RAM.
- The native VM launcher compiled with the installed Apple SDK. It separates
  trusted NAT provisioning from no-NIC execution, sets no graphics/shared-folder
  or host-socket devices, caps CPU/memory/lifetime, and handles host Stop. None of
  its VM configuration, boot or Stop operations ran: admission refused first.
- Downloaded Debian 13 generic ARM64 build `20261123-2671`: **301,879,660 bytes**
  compressed. Its SHA-512 matched the checksum fetched from the official HTTPS
  source. No independent checksum-signature verification was performed. Prepared
  a private sparse disk with **8 GiB logical capacity**, not 8 GiB installed use,
  and trusted cloud-init setup on a read-only ISO. No guest packages were installed.
- Authored new DOM-marker, rotating-object and procedural-pond/OrbitControls HTML
  fixtures. Their three module scripts passed JavaScript syntax checks without
  being executed. No personal pond code, conversation or store was read.
- **23 focused regressions passed** under the strict pytest command. These cover
  child environment/output/time bounds, record preservation, malformed inspector
  output, checksum/path/link refusal, provisioning-mode refusal and insufficient
  headroom preventing any VM launch. They do not establish VM/browser containment.

The supervisor's policies were declared before the attempted launch: a 2 GiB,
two-vCPU guest, start at reported free percentage >=20, stop below 10, at most
8 MiB combined output, and a bounded lifetime. Those policies were not lowered
after the refusal. The eight-hour timebox was not exhausted; the earlier resource
stop condition ended this checkpoint.

## Unrun and unverified

| Required evidence | Result |
|---|---|
| Linux guest boot and installed package/driver identities | Boot observed; provisioning interrupted; installed package/driver identities unknown |
| Chromium sandbox and actual CPU WebGL2 renderer | Not run |
| DOM/Three.js animation, orbit and resize | Not run |
| Host/guest protocol and frame/input handling | Implemented; synthetic stand-in regressions pass; actual guest transport and visual latency unverified |
| Independent egress/filesystem containment observations | Not run |
| Forced Stop during loops/shader load | Not run |
| Idle/resident/active model coexistence | Not run; zero model dispatches |
| FPS, startup cost, RAM use and frozen-target acceptance rerun | Not measured |
| Personal pond compatibility | Not inspected or qualified |

The guest bootstrap's expected virtio device names, cloud-init discovery, root
filesystem growth and service startup remain marked `UNVERIFIED` in code. The
guest driver and offline dependency lock are now implemented. Their actual guest
behavior and independent containment/rendering observations must be established
after resource admission and provisioning succeed. Prepared source code and
passing fixture tests are not substitutes for those observations.

## Records and continuation

- [Sandbox capability](../measurements/2026-11-28-t59a-preflight-sandbox.json)
  and [authorized-host capability](../measurements/2026-11-28-t59a-preflight-host.json)
  preserve the matching binary hash and separate execution contexts.
- [Image metadata](../measurements/2026-11-28-t59a-image-metadata.json),
  [setup receipt](../measurements/2026-11-28-t59a-preparation.json) and
  [resource refusal](../measurements/2026-11-28-t59a-admission.json) are unchanged
  tool/source records. Temporary paths in them identify that run, not retained
  executables or disks.
- [Session record](../measurements/2026-11-28-t59a-session.json) records the tracked
  work window and cleanup. Disposable image/disk/ISO/compiler-cache files were
  removed after preserving the records. No VM child remained to stop.

Resume only when host headroom meets the same admission policy, without changing
the user's current model to make preview fit. Recreate the disposable setup,
complete the software-backend and containment checkpoints, and then run the
separate bounded synthetic model case if resources allow. Qualification remains
per recorded image/browser/driver/model/runtime. Report that gate before T59b;
product integration is not authorized by this checkpoint.

Defaults, static preview, Tavily, app dependencies and schemas are unchanged.
Broader model/judge evaluations remain paused. No model-quality row or Phase 0
benchmark was produced. Documentation whitespace and Python/shell syntax checks
passed; no full app suite was needed for these standalone tools.
