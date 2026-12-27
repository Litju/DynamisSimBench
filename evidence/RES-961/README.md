# RES-961 · Workspace tools on Dynamis V2

## History and reproduction

The [original failing run](https://github.com/Litju/DynamisSimBench/actions/runs/51233854948)
used `dd92807abc65acd3e8129caef7c92092e9010df8`. On Windows, a separate archive
of that frontend with its frozen pnpm dependencies and the local Python sidecar
reproduced the failure in `modules-menu.spec.ts`. At 760 × 900, the vertical
distance between the centers of Modules and the theme button was 34.625 CSS px.
The assertion requires less than 8. The wrapping header allocated room for the
runtime detail before reserving space for its badge and the theme switch.

[PR #39](https://github.com/Litju/DynamisSimBench/pull/39) contains the original
layout repair `c772982` and regression `5eb9199`. Its [head](https://github.com/Litju/DynamisSimBench/actions/runs/51240480480)
and [main merge c7040b067ea13c9426279c69919652caf6775f75](https://github.com/Litju/DynamisSimBench/actions/runs/51242052260)
each passed 9 checks, including both Windows and Linux. The owner-approved
[V2 integration](../RES-547/README.md) at `8fc114d` puts Workbench links in
their own bottom row. The header keeps the command launcher, identity, runtime
and appearance controls together. Existing position and overflow assertions remain.

## Integrated findings and corrections

| Task | Observation and check |
| --- | --- |
| Resize a scene | In Side layout, the scene started at 52% but advertised the sidebar maximum of 34%. Right and double-click both gave 34%. Commit `9462efb` separates scene bounds from orientation. On the native host, Right now moves 52 → 54, double-click restores 52, and a pointer drag reached 57. In Bottom layout Home gave 20, Down gave 22 and Reset restored 52. Both orientations allow 20–80%. Sidebar bounds remain 15–34%. |
| Inspect two sources | On `8fc114d`, ArrowDown announced a hidden selection with no filter. Commit `68d4946` checks actual filtered membership independently of focus. The [native tabs](source-tabs.png) retained both definitions. Closing the active tab selected the adjacent invalid definition and withdrew the previous content. |
| Lose and replace the session | On `8fc114d` the fixture API child was terminated after opening both sources. The [native failed session](ended.png) had no content or source tabs. After relaunch, Tab, End and Enter selected the valid definition and its original digest. Home and Space selected the invalid definition with no digest. The browser suite also replaces the session in place and checks the new workspace, old credentials and empty tabs. |
| Narrow navigation | Modules opens by Enter, Tab lands on Open workspace, Escape returns focus, and Ctrl+K opens search. Tests exercise 600, 760, 820 and 1280 CSS px in both themes. In the [native scale measurements](scale.json) the greatest header offset was 0 px and no horizontal document overflow was observed. [200% example](menu-200-dark.png). |
| Initialize and compile | 37 Python tests passed across CLI primitives, workspace initialization and sweeps. They cover repeat initialization preserving existing files, refusal of a file as a project, and three stiffness levels × two replicates with three fingerprints. The compiler refuses duplicate, invalid, nonfinite, unsupported and oversized grids. These are planning checks only. |
| Inspect and export | The secured sidecar journey exercises playback and the synchronized plots. With WebGL2 it checks PNG signatures and distinct images from perspective and orthographic projection. CSV timestamps and signed primary-minus-companion values agree with the interval and the JSON report. The nonzero-start case checks exact row membership, endpoint times, counts, means, RMS, recording IDs, trajectory digests and dataset manifest. These are packaged diagnostics. |

## Qualification boundary

The native checks used the non-elevated Windows development executable with
SHA-256 `4B9E96A328B011332965904472D5154CA6CADBDBB18BABED4CB6AF33AD73E785`,
the Tauri-supervised sidecar and test-owned synthetic roots. Playwright attached
to WebView2 for the development session. The scale matrix uses emulated device
metrics at 1, 1.5 and 2, with the actual device pixel ratio verified on each row.
Physical monitor changes, NVDA speech, participant comprehension and installer
qualification remain outside this result. See the [separate native UI Automation receipt](../RES-547/native/workspace.json).

Independent engineering review identified the divider defect and the incorrect
filter announcement. Re-review passed through `1efad61`. The subsequent test
recomputes both sliced means and RMS from the CSV. The production build and all
569 Vitest cases passed. The focused Chromium suite against the secured sidecar
passed 13 journeys, with two optional screenshot tests skipped. The strengthened
interval test passed again. The browser suite uses a test IPC bootstrap.

Record the exact hosted candidate, merge and post-merge results on
[RES-961](https://linear.app/alignerr-cmj/issue/RES-961) before closure.
