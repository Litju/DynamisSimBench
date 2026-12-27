# RES-569 — First native-to-canonical quantity and assessment/provenance slice

**Status:** Accepted by the repository owner (Litju) on 2026-12-27 as the first canonical
research slice and its stated limitations; named independent scientific review approved;
merge of PR #48 authorized at the qualified head or after this docs-only acceptance record
(Linear RES-569 comments `e1d0ee33-1076-4a3e-bc63-7d234c81f70f`, `04c8ffbc-9d19-452b-8c14-b4da2cc9a6ca`).
No empirical, human-biomechanics or DB-LCMJ20 validation claim is made.

## Delivered slice

- **One admitted quantity:** `q.squat.knee-flexion-left` mapped from the squat realization's
  `joint.knee_flexion_l.angle` by its versioned `identity@1.0.0` transform. The canonical
  catalogue publishes unit `1`, frame `joint-hinge`, the anatomical sign convention, uniform
  100 Hz sampling and `relative_to_start` time basis. Every canonical Parquet column carries
  that unit/frame/sign/time/transform/source provenance in its field metadata.
- **Derived evidence:** for a successful sealed execution `<run>`, the `<run>-derived` bundle
  seals `canonical/series.parquet`, `canonical/catalogue.json`, `verification.json`,
  `assessment.json`, `run.json` and `provenance.json` beside the untouched native execution
  bundle. Input files are copied only from the verified sealed input view; native bytes are
  never rewritten.
- **Independent checks and separate metric:** exact 10 ms time-grid check, canonical Parquet
  round-trip check, and an independent raw-state oracle comparing the mapped channel with
  `state.parquet qpos.27` (free pelvis pose 7 + joint index 20) at the same sample instants.
  Structural seal validity never depends on the benchmark metric; the single benchmark metric
  (`m.squat.knee-flexion.maximum`) is `reported`, not a pass verdict.
- **Read-only API and Evidence folio:** an injected-service API adapter publishes
  `GET /api/v1/workspaces/{id}/runs` and `GET /api/v1/workspaces/{id}/runs/{run_id}/evidence`.
  Every request re-verifies both seals and their provenance link; rejected, failed and
  incomplete runs return reasons and no canonical trace. The existing Evidence folio renders
  the verified verdict, provenance chain, verification checks, benchmark metric, adapter
  checks and an accessible canonical trace table with explicit provenance and limitations.
- **Boundary:** the API package imports no acting layer; the composition root injects
  `LocalRunService`. The closed API module/route sets were updated for the two read-only
  routes.

Qualified source commits: `0b3d5e6` (service/pipeline), `d7252dc` (Evidence folio and
browser-grade qualification), `d2c50c5` (API adapter boundary); PR #48.

## Claim and limitations

The claim is internal numerical consistency for one synthetic, population-scaled
athlete-barbell squat run. Only `q.squat.knee-flexion-left` is normalized in this slice; all
other native channels remain preserved native bytes without canonical mappings. The raw-qpos
oracle uses the same run's raw state, not an external numerical reference or measured human
motion. The source is not a human measurement or DB-LCMJ20 realization.

## Qualification

- Hosted `quality` run `52103892018` at exact head
  `d2c50c5a9c329bf44cbe58716a8a788c75655081` completed **success** with all 12 checks passing:
  the eight required ADR-025 gates (`platform-identity`, `python`, `frontend`, `desktop` on
  Windows and Linux) plus `res555-protected-supervisor`, `res555-protected-squat-native`,
  `res555-gate-b2-comparison` and `mujoco-receipt-comparison`.
- `res555-protected-squat-native` passed on Linux with the RES-569 derivation assertions: a
  real protected squat execution is normalized, sealed as derived evidence, read back
  `verified`, and its raw-qpos oracle passes.
- Local Windows real protected squat qualification
  `test_the_protected_squat_run_produces_verified_native_evidence` passed in 193.40 s
  including RES-569 derivation and oracle pass.
- Local Python: `tests/pipeline` 15 passed; `tests/api tests/pipeline tests/test_cli.py
  tests/transport/test_columnar.py` 550 passed with one expected skip (the full run-service
  cold-start gate awaits RES-962); Ruff check/format and both Pyright modes clean.
- Local frontend: 50 unit test files / 562 tests passed; typecheck clean; canonical Playwright
  E2E `e2e/canonical-slice.spec.ts` passed including tamper rejection; full Playwright suite
  46 passed, 2 skipped (screenshot opt-ins).
- The acceptance-record head on PR #48 is separately recorded in Linear RES-569.

## Reproduce and verify

From `python/`:

```text
uv run pytest tests/pipeline -q
uv run pytest tests/api tests/pipeline -q
```

From the repository root:

```text
pnpm --filter @dynamisbench/workbench run test
pnpm --filter @dynamisbench/workbench run typecheck
pnpm --filter @dynamisbench/workbench exec playwright test e2e/canonical-slice.spec.ts
```
