# Preview alternatives under limited memory — 2026-11-29

Design research only, requested by Angel after repeated admission refusals.
No runtime, default, safety policy or T59 exit condition changes are made.

## What is actually blocked

The latest recorded host signal is 17%; the existing guest launch rule requires
20%. This is a diagnostic admission policy, not a universal browser requirement
or a measurement of the pond's working set. The only live attempt stopped during
provisioning. Chromium rendering has not run, so neither its minimum working set
nor the failure of a smaller rendering guest has been established.

The implementation now accepts 512–2,048 MiB candidates for both builder and
experiment preparation, retaining 2,048 MiB by default. The optional reductions
have synthetic coverage but no live result. An allowed configuration is not
proof that installation or rendering fits it. Retaining the same 20% launch rule
would still refuse a smaller guest at the last observed host signal.

## Architectural choices

| Candidate | Cost removed or moved | Compatibility and unresolved limits |
| --- | --- | --- |
| Prebuilt minimal rendering image | Moves package installation out of the user's preview path; removes unnecessary builder services from the runtime image | Retains the Linux no-NIC/CPU design. Still needs browser/driver RAM and measured runtime admission; image provenance, reproducible build and offline qualification required. No smaller working set is measured yet. |
| Separate native macOS renderer using WKWebView | Removes the guest OS and Linux provisioning | Can target existing HTML/JS, but WebKit has multiple processes. No-network policy must cover network/content helpers, not only the app. Shared GPU behavior, independent Stop and model coexistence remain separate problems. Not currently authorized by D63. |
| Bounded declarative scene viewer | Removes arbitrary generated JavaScript execution and the second OS/browser stack | Model supplies validated data; trusted code renders known geometry, materials, lights, orbit and water effects. Reject scripts, external URLs, custom shaders and oversized geometry/textures. Could reproduce a pond concept, but cannot run the existing HTML unchanged and does not satisfy T59's current exit condition. Rendering still consumes resources and may share the GPU with inference. |
| QuickJS in WebAssembly with a narrow capability API | Replaces a full guest with a JavaScript engine for computation | Engine memory/interrupt controls are useful, but do not bound host rendering or every bridge allocation. No automatic DOM, layout or WebGL compatibility. A Three.js bridge would be substantial new implementation and security work. |
| Browser iframe | Removes the guest and reuses the existing browser | Script sandbox/origin restrictions do not establish zero egress or isolated shader execution. This requires a different product security contract; not a safe equivalent under T59. |
| Renderer on another computer | Moves execution memory away from this Mac | Requires separate hardware and an authenticated, bounded transport carrying selected assets/frames only. A local-network appliance can avoid internet dependence, but this is not a standalone offline-Mac solution or an authorized external payload. |

Docker Desktop and Apple's container tool still use Linux VMs on macOS. A
container label alone does not remove the OS/browser working set. Disk-backed
swap or lower frame rates can trade performance for some resources, but do not
remove the runtime's minimum working set or establish the current gate.

## Recommendation

Stop using repeated unchanged admission checks as the engineering plan. Separate
the product decision from the runner gate:

1. If unchanged arbitrary HTML and the current isolation contract are required,
   the lowest-change alternative is a verified prebuilt minimal rendering image
   with setup and runtime qualified separately. This removes local installation
   as a normal prerequisite; runtime savings remain a hypothesis to measure.
2. If eliminating the guest OS is the priority while retaining HTML support,
   investigate a native helper in a separately reviewed feasibility scope.
   First establish OS-enforced egress/filesystem restrictions across helpers,
   independent termination and the graphics policy; do not build UI before that
   proof. WKWebView alone is not evidence of equivalence to the current VM.
3. For predictable everyday interactive visuals, a declarative viewer offers
   direct control over permitted work. It is a complementary feature with a
   deliberately smaller language, not a replacement presented as running the
   user's existing pond HTML.

Any new backend needs measured resource bounds and an explicit admission policy.
Changing the current 20% rule merely to obtain a launch would not demonstrate a
memory improvement. No architecture can promise unlimited local computation;
the useful objective is a smaller, bounded working set and graceful refusal.

## Primary references checked

- [WebKit process architecture](https://docs.webkit.org/Deep%20Dive/Architecture/WebKit2.html)
- [Apple App Sandbox](https://developer.apple.com/documentation/security/app-sandbox/)
- [Apple outgoing-network entitlement](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.network.client)
- [WKWebView](https://developer.apple.com/documentation/webkit/wkwebview)
- [QuickJS runtime memory and interrupt controls](https://www.bellard.org/quickjs/quickjs.html)
- [QuickJS WebAssembly wrapper](https://github.com/justjake/quickjs-emscripten)
- [Three.js WebGLRenderer requirements](https://threejs.org/docs/pages/WebGLRenderer)
- [HTML iframe sandbox specification](https://html.spec.whatwg.org/multipage/iframe-embed-object.html)
- [Docker Desktop virtual machine managers](https://docs.docker.com/desktop/features/vmm/)
- [Apple container architecture](https://opensource.apple.com/projects/container/)

These documents establish available mechanisms, not measured resource savings
or containment of a proposed implementation on Angel's Mac. **0 tests run**;
no new memory measurement, process change, guest launch, model call or evaluation
row. Inkling was not touched. Defaults/gates and the evaluation pause are
unchanged; T59b remains untouched. All proposed alternatives are unimplemented.
