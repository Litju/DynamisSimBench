# RES-963 · Experiments in DynamisSimBench

Windows development qualification on 2026-12-27. The native Tauri application used
WebView2, the supervised API and the shared Dynamis workbench. The final code under
review was `ee365f6`. This record covers local tests. Hosted and protected-main
results belong to the pull request and the Linear issue.

## Reproduce in a clean session

Run from the repository root using new, nonexistent destinations.

```sh
uv sync --project python --frozen
uv run --project python --frozen python python/tools/reproduce_experiment.py evidence/RES-963/models.json rebuilt-models
uv run --project python --frozen python python/tools/reproduce_experiment.py evidence/RES-963/live.json rebuilt-pair --evidence PATH_TO_ORIGINAL_EVIDENCE
```

The [external input export](models.json) is self-contained. For definitions with
external assets, supply `--assets DIRECTORY` containing files named by their declared
SHA-256. Reproduction checks the content after copying into the new workspace.
The admitted squat model uses the pinned asset from this checkout.

The [comparison manifest](live.json) requires the original sealed execution and
derived bundles. Keep their evidence root together with the export. For separate
roots supply `--evidence` twice in A, B order. The output includes reconstructed
sources, comparison.json and comparison.txt. Imported manifests never launch a
worker. Reproduction checks the model and StudyPlan identities and reads the
original seals again. It reconstructs the values from those bundles. Worker
availability and host exclusions can differ between sessions. The [attempt
register](batch.json) records operational observations, including a queued
cancellation that has no run ID. Operational history alone cannot establish a
scientific result. Original Windows bundles remain local because they contain
machine-specific consumption records.

## Two external revisions

[Native comparison](revisions.png) used separate source and evidence roots with
the M1 qualification definitions. A used Euler at 1.0.0 and B used implicitfast at
1.1.0+rev2. The linked study references changed with the model. A and B each
compiled stiffness levels 0.9, 1 and 1.1, two replicates and seed 11 into six
instances with three unique execution fingerprints. The adapter policy permitted
planning only. The real sidecar browser test also changed the benchmark definition
and verified the explicit incompatible-assessment refusal, checked both downloads,
and exercised a 600 px viewport. Input tests cover duplicate, nonfinite, outside-domain
and oversized grids, absent asset identities, changed model bytes and stale previews.

## Protected execution and synchronized replay

The local run service executed the admitted synthetic squat on Windows. Two time
steps across two declared environments gave four instances. Two Linux entries were
excluded on this host. The queue admitted one worker at a time. The 1 ms case was
canceled before launch, then retried. Its original attempt remains in the register.
The queue permits 128 instances per plan, 16 session batches and eight attempts
per instance. A separate changed-source test refused queued work before execution.

| Side | Step | Run | Attempt | Integration steps | Samples |
| --- | --- | --- | --- | --- | --- |
| A | 1 ms | run-7ee08c73bd-001 | 2 | 5,500 | 551 |
| B | 0.5 ms | run-2766770aa1-001 | 1 | 11,001 | 551 |

The protected profile predicts the phase clock before launch. The final return
threshold differs from intermediate phase boundaries. A 0.5 ms run requires
11,001 binary64 steps and still yields exactly 551 samples at 10 ms spacing.
Development trials that disagreed with the pinned clock or runtime snapshot
were excluded. No duration requiring another output descriptor was admitted.

The native workbench reopened both results in a fresh session as historical
sealed attempts. At 2.500 s the two scenes and both plot cursors agreed at
zero-based sample 250. See [dark](verified-pair.png) and [light](verified-pair-other.png)
captures. The canonical left knee flexion quantity (unit `1`, joint hinge)
was 2.0926607300537787 for A and 2.0926234013589666 for B. The residual was
−0.00003732869481209988. Both reports include the per-run numerical checks,
impulse–momentum and work–energy records. The two observations support a
pointwise difference only. Convergence, uncertainty, sensitivity and empirical
validation remain outside this design. No statistical kernel was added.

## Verification

- Recompiled both six-instance plans and reproduced all 551 paired samples from
  an archive of the reviewed Python source with a freshly synchronized locked
  environment. Rechecked the preserved evidence copy. Reconstructed historical
  and current membership independently. Rejected a modified residual, a repeated
  execution seal, a conflicting current attempt ID, a changed trajectory digest,
  case, study and membership. Refusals left no destination.
- Windows development passes included the production frontend build, 573 Vitest
  tests, 133 targeted Python tests, Ruff, both Pyright configurations and
  TypeScript. After the final review fixes the focused suites passed 9 Python
  and 17 frontend tests, along with type checks. The browser run passed 50 tests
  with two optional captures skipped. The expanded revision test passed separately.
- Independent review addressed admission, cancellation, asset authority, replay
  alignment, duplicated seals, current versus historical membership and full
  projected provenance. The final correction review passed. Native qualification
  was performed separately from static review.
