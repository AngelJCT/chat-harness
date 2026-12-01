# T59a provisioning memory diagnosis — 2026-11-28

The failed attempt establishes a host-memory stop during trusted setup, but
does not identify an individual package, guest process or host app as its
cause. Provisioning likely contributed: headroom fell while its VM was alive
and recovered after it exited. That is a correlation, not a complete attribution.
No new guest was launched for this investigation, and no process was stopped.

Follow-up: [external diagnosis review and synthetic bug reproductions](t59a-peer-review-2026-11-28.md)
confirm cleanup failures, a shared serial-channel risk, and the additional
2 GiB requirement in experiment preparation/validation. The proposed next scope
there supersedes this report's provisioning-only emphasis.

## What the records establish

The [original samples](../measurements/2026-11-28-t59a-live-provision.json)
show the following sequence on November 28, Puerto Rico time:

| Point | Reported headroom | Observation |
| --- | ---: | --- |
| 1:28:36 p.m. | 20% | Immediate launch admission; configured guest RAM 2 GiB, two vCPUs |
| First two minutes | Mostly 18–19% | Linux boot observed; no provisioning-stage messages retained |
| 1:31:23 p.m. | 17% | Last plateau before the sharper decline |
| 1:31:58 p.m. | 9% | Below-10% guard stopped the attempt after 201.69 seconds |
| 1:32:36 p.m. | 23% | VM owner had exited; Inkling remained running |
| 1:40:40 p.m. | 23% | Current read-only inspection; Inkling PID 40735 still running |

The native log contains configuration and start events. The console contains
the Debian login prompt, without an install-stage marker or completion sentinel.
We cannot prove which provisioning command had started, whether package
decompression was active, whether a guest service competed with it, or whether
a host application grew during the sharp decline. There are no historical
guest process, host process, swap-delta or page-cache samples. The incomplete
disk was already removed under the disposable-workspace cleanup policy; its
cloud-init/apt logs cannot now be recovered from that workspace.

The 20% check is a point-in-time admission policy, not a reservation of resources
for the whole installation. Apple's `memorySize` describes guest-visible RAM;
host pages are allocated as the guest uses them, rather than all at VM creation.
Thus a delayed increase is plausible even with a fixed 2 GiB guest configuration.
It does not identify this run's precise cause. [Apple memorySize documentation](https://developer.apple.com/documentation/virtualization/vzvirtualmachineconfiguration/memorysize).

The rough comparison is useful: a ten-percentage-point band on a 24 GiB machine
is about 2.4 GiB, close to the configured guest size. Do not convert the observed
11-percentage-point decline into measured guest GiB. The `memory_pressure -Q`
percentage is the existing admission signal, not guest RSS or a reserved pool.
See the follow-up's Apple-source check and its limits.

## Current host context

The [new read-only snapshot](../measurements/2026-11-28-t59a-memory-diagnosis.json)
records about **16.01 GiB wired**, **1.56 GiB in the compressor**, and
**7.38 GiB swap used**. These account for different, overlapping aspects of
memory and must not be added together. Cumulative swap counters do not establish
that the failed provisioning run caused fresh swapping.

Chrome is the largest named app group in `top`: 47 processes with approximately
8.97 GiB summed `MEM`, including approximately 7.43 GiB reported compressed;
summed RSS is approximately 1.39 GiB. Those are different accounting views,
not 8.97 GiB of immediately reclaimable RAM. Closing unused Chrome windows is
an optional way to create more margin, but no particular gain is established.
Inkling's process remains present; this investigation neither queried its
personal conversations nor dispatched a model request. No apps were closed.

## Changes worth testing, in order

These are proposed diagnostic changes, not implemented fixes or measured savings.
Keep the 20% launch and below-10% stop policies, browser sandbox, isolation,
finite lifetime/output limits and Inkling configuration unchanged throughout.

1. **Make the next attempt explain itself.** Send bounded, timestamped setup
   milestones and failures to the captured serial channel: cloud-init reached,
   apt update, download, unpack/configure, manifest and shutdown. Sample guest
   `MemAvailable`, anonymous/cache/dirty/shmem memory, mount types, pressure and
   largest process names. Pair these with host VM/process memory, wired/compressor
   counters and swap deltas. Avoid arguments, environments and personal data.
   Keep the existing independent supervisor responsive; telemetry must stay
   bounded and never postpone the stop check. This improves attribution, not
   memory consumption by itself.

2. **Try uncached host access to the disposable VM disk.** The current
   [launcher](../tools/preview_cpu/vm.swift) uses the short disk-attachment
   initializer and neither chooses nor records caching/synchronization modes.
   Apple provides an explicit `uncached` mode. A provisioning-only comparison
   could avoid additional host disk-data caching, while retaining full disk
   synchronization and the same isolation. Record the actual modes. We have
   not established whether caching was enabled in the failed run, nor any
   savings or installation-time tradeoff. [Apple uncached mode](https://developer.apple.com/documentation/virtualization/vzdiskimagecachingmode/uncached).

3. **Keep installer temporary files on the guest disk.** Debian 13 defaults
   `/tmp` to memory-backed tmpfs. First inspect the actual image's mounts; then
   use a private, disk-backed directory such as `/var/tmp/t59-provision` for
   `TMPDIR`, and verify that tools honor it. `dpkg-deb` documents support for
   this variable. Bound disk/log use and remove temporary data before freezing.
   This addresses temporary-file pressure if present; it does not remove
   decompressor memory or Linux's file cache. The failed guest's mount layout
   and temporary-file volume were not captured. [Debian 13 release notes](https://www.debian.org/releases/trixie/release-notes/issues.en.html#the-temporary-files-directory-tmp-is-now-stored-in-a-tmpfs),
   [dpkg-deb environment](https://manpages.debian.org/trixie/dpkg/dpkg-deb.1.en.html#ENVIRONMENT).

4. **Avoid redundant setup work.** The existing script already uses
   `--no-install-recommends`. It disables apt timers only after installation;
   prevent new automatic apt jobs earlier in this disposable builder and
   inspect/wait with a deadline for any existing package transaction rather
   than killing it. Disable unused translation downloads with
   `Acquire::Languages=none` only if not already configured. Keep authenticated
   package acquisition and required dependencies. No evidence establishes that
   an automatic apt job or translation download ran here. Splitting download
   and install gives clearer stages; it is not by itself a proven RAM saving.
   [APT translation setting](https://manpages.debian.org/trixie/apt/apt.conf.5.en.html#Languages).

5. **Consider a smaller provisioning-only VM after instrumentation.** A
   separate opt-in candidate, for example 1,536 MiB instead of 2,048 MiB, would
   lower the guest-visible memory ceiling. This is a proposed test setting,
   not a claim that Chromium installation fits. It may hit guest OOM or take
   longer; any such failure remains a failure. Do not change the default spec,
   raise the memory cap, add host swap workarounds or infer later rendering
   feasibility from an installer pass. A successful setup still needs the
   frozen no-NIC rendering and containment checks.

Do not blindly add `XZ_DEFAULTS` or `DPKG_DEB_THREADS_MAX` and claim the issue is
fixed. The latter's documented contract concerns compressors; actual package
extraction may use a library path with different controls. The installed dpkg
build, active decompressor and relevant controls need verification before a
single-threading candidate can be credited with reducing this workload.
[dpkg-deb thread option](https://manpages.debian.org/trixie/dpkg/dpkg-deb.1.en.html#OPTIONS).

## Recommended next scope and limits

Implement bounded provisioning telemetry plus the disk/temp-file candidates
as explicit diagnostic options, with VM-free regressions for stage failures,
log bounds, unchanged guards and no false completion. Then run one explicitly
authorized provisioning attempt with recorded settings and fresh admission;
do not automatically retry after a resource stop. A lower peak is only an
observation under that host load, not a guarantee or proof of causality.

This investigation changed documentation and recorded a host snapshot only.
**0 tests run**; the prior **116 passing synthetic tests** remain historical.
No default, launcher/provisioner implementation, dependency, safety gate or
STATUS row changed. Broader evaluations remain paused; T59b is untouched.
Provisioning completion, actual savings, browser/driver/backend, containment,
runaway Stop, rendering performance and active-model compatibility remain
unverified. There are no model-quality evaluation row IDs.
