# RES-962 — DB-APP-03: run one admitted study through verified replay

Status: implemented and qualified; owner acceptance, named independent review approval and
merge authorization recorded on Linear RES-962 (2026-12-27, Litju, repository owner). The
owner accepted RES-962 with its stated native-replay scope/limitations and authorized merge of
PR #49 at qualified head `551030f` or after this docs-only acceptance-record commit.

## Delivered in two commits

- **Service** (`ed1b5d4`): `RES-962: add the local study run service and verified replay API`
- **UI** (`551030f`): `RES-962: enable Study & Runs against the local run service`

## What is wired

- **Catalogue and preflight binding.** `pipeline/authority.py` loads the workspace authority
  documents; `pipeline/environments.py` probes the real isolated MuJoCo worker; the service
  builds the study catalogue and plural preflight from the exact study revision, worker identity
  and factor values. Changed factor values or study revision change the bound response; invalid
  configuration/study requests are refused with explicit reasons. The UI keeps execution
  disabled until the current draft is preflighted and invalidates readiness when the draft
  changes.
- **Local run service.** `RunCoordinator` allows one active run per session, reports bounded
  lifecycle/progress (`planning -> preflight -> starting -> running -> sealing -> deriving ->
  completed`, or `refused` / `canceled` / `timed_out` / `failed` / `error`), supports explicit
  cancellation, executes the squat worker through the accepted RES-555 protected native route,
  seals the execution bundle, derives the RES-569 canonical slice, and verifies both bundles
  before reporting completion. `service.close()` cancels active runs, waits for worker
  termination/sealing and closes the protected route.
- **Fail-closed reads.** Verified runs are reopened from disk in a fresh session. Incomplete,
  failed, canceled and tampered runs never appear verified; replay reads (`recording`, `model`,
  Arrow `frames`) re-verify the sealed execution and derived bundles on every request. A failed
  execution is reported as `failed` from its sealed diagnostics rather than `incomplete`.
- **Verified replay.** For a verified run, the service serves the native model descriptor, the
  recording summary/checks/phase spans, and Arrow frame groups built from the sealed native
  samples. This is explicitly a **native replay** of the sealed worker output (not a fabricated
  or packaged recording); only `q.squat.knee-flexion-left` is canonical in the RES-569 slice and
  canonical provenance/limitations remain available in the Evidence folio.
- **Study & Runs UI.** `LIVE_WORKSPACE_RUN_API_AVAILABLE` is enabled against the local run
  service. The existing Study & Runs folio reads the catalogue, preflights, starts, polls
  progress, cancels, reopens verified runs, and plays verified sealed runs; the Evidence folio
  keeps the RES-569 canonical trace/table and provenance.

## Reproducible positive and negative fixtures

- `python/tools/sealed_squat_fixture.py` (`replay=True`) builds a reproducible sealed execution
  with complete native replay columns/model for API, service and sidecar cold-start tests. It is
  clearly a test fixture; production success requires the real protected worker.
- `python/tests/pipeline/test_run_service.py` covers catalogue/preflight binding (including
  changed factors, invalid configuration, unknown study and changed study revision), replay
  routes and Arrow decoding, restart recovery in fresh application instances, incomplete and
  canceled/failed sealed bundles, derived-series tampering, one-active-run queueing, cancellation
  and bounded lifecycle/error reporting.
- `python/tests/api/test_sidecar_cold_start.py` serves the sealed fixture through the real CLI
  sidecar and exercises concurrent cold-start reads of runs, evidence, recording, model and frame
  streams on both hosted platforms.
- Browser qualification (`apps/workbench/e2e/canonical-slice.spec.ts`) reopens a verified sealed
  run through the production React route tree + real secured sidecar, checks canonical
  provenance/units/frame mapping, replays the run, and verifies a tampered derived payload is
  rejected without a trace or replay.

## Local qualification (2026-12-27, Windows x64, non-elevated principal)

- Python: `pytest tests/pipeline/test_run_service.py tests/pipeline/test_runs_api.py
  tests/api/test_laboratory_routes.py tests/api/test_sidecar_cold_start.py` — **21 passed**.
  Ruff check/format and both Pyright configurations clean.
- Frontend: `pnpm typecheck` clean; Vitest **563 passed**; full Playwright **47 passed, 2 skipped**.
- Real local run-service walkthrough (protected MuJoCo worker, non-elevated Windows):
  - Run `run-7ee08c73bd-001` (`st.squat.configuration`, nominal) completed in **201.3 s**:
    `preflight` 0.0 s -> `starting` 147.4 s -> `running` 160.9 s -> `sealing` 200.5 s ->
    `deriving` 200.8 s -> `completed` 201.3 s; `active: false`.
  - Execution evidence digest `9860a9ac344fd734be93b4e9cce4f8e98c641521768cd63a4e941453fb0a9042`;
    derived evidence digest `8ad93e95c1451d79cf8b580df7f64a380c45b2e10c9cc26de36104850f48e03b`;
    derived outcome `succeeded`.
  - Verification: `time-grid` pass (8.88e-16), `canonical-roundtrip` pass (0.0),
    `knee-flexion-oracle` pass (0.0); benchmark metric `m.squat.knee-flexion.maximum` reported.
  - Native checks: 22 pass / 0 fail; replay groups pose 119, kinematics 104, kinetics 79 columns;
    551 frames; model SHA-256 `c91b2fa2ca1e04f920f4685bc23be2a99a64ad697dcd6a40cf5699dc5761a947`.
  - Tampering the derived `canonical/series.parquet` produced `status: rejected`, no canonical
    trace, and a `rejected` replay refusal naming the payload digest mismatch.

## Hosted exact-head qualification and receipts

- Pre-merge PR #49 exact head `551030f0fef2c481071b961e29072730ca1bd53e`: CI run
  `52110303999` passed all 12 checks: platform-identity (windows/linux), python
  (windows/linux), frontend (windows/linux), desktop (windows/linux),
  res555-protected-supervisor, res555-protected-squat-native, mujoco-receipt-comparison and
  res555-gate-b2-comparison.
- This acceptance-record commit is qualified on its exact head; the result is recorded on
  Linear RES-962.
- The post-merge `main` receipt and RES-962 closure are recorded on Linear RES-962.
