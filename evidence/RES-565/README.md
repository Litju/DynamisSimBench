# RES-565 — Pendulum gravity sign-convention metadata correction

**Status:** Implementation and exact-head qualification in progress. Owner scientific-authority approval of the correction and versioning was recorded on 2026-12-27 in [Linear RES-565](https://linear.app/alignerr-cmj/issue/RES-565/db-sci-01-version-the-pendulum-gravity-sign-convention-metadata). The regenerated bound adapter identities require renewed owner acceptance before merge.

## Scientific correction

The shared `_quantity()` helper in `python/src/dynamisbench/adapters/mujoco/reference_case.py` previously assigned the hinge rotation convention to every quantity, including `q.pendulum.gravity`. The corrected gravity quantity retains its ID, dimension `L T^-2`, canonical unit `m*s^-2`, world frame and `9.80665` value, and now declares:

- **Sign convention:** positive scalar magnitude of gravitational acceleration along world −z (downward).
- **Notes:** the world-frame vector is `(0, 0, -g)`; the canonical quantity value is the positive scalar magnitude in `m/s^2`.
- **Description:** distinguishes the world-frame vector from the positive scalar magnitude.
- **Hinge quantities:** unchanged; their positive-rotation right-hand convention about +y remains appropriate.

Versioned definitions:

| Definition | Version | Semantic digest |
|---|---|---|
| `q.pendulum.gravity` | `1.0.0` → `1.0.1` | canonical JSON SHA-256 `ab29cdd5da598b52919111cde138e1fda152fcbbe0786c848d9c2e0e037cefd6` |
| `db.reference.pendulum` | `1.0.0` → `1.0.1` | `9c84030a58bf07add7ed1bb5835dd8a66b648ea1501fad9a8079f1bdc9db6a5d` |
| `rl.mujoco.reference-pendulum` | `1.0.0` → `1.0.1` | `a62c1010d7a11ca4b1936accbfc0f8247adff2f4daab1759726477d72eeb58ed` |
| `sc.reference.pendulum`, `sut.reference.pendulum`, environment | unchanged `1.0.0` | unchanged |

The model bytes (`eac679a7…`), controller, physics, integrator, initial conditions and numerical predictions are unchanged; the historical reference trajectory remains `f585292dae08650de7980e5ff00256e1ca9a80bd28474f9357df9f6daf3278bf` with the same final angle, angular velocity and energies. No DB-LCMJ20, human-biomechanics or empirical validity claim is made.

## Migration and historical verification

- Historical 1.0.0 semantic digests are retained in `reference.HISTORICAL_BENCHMARK_SEMANTIC_DIGESTS` and `reference.HISTORICAL_REALIZATION_SEMANTIC_DIGESTS`; reconstructing the superseded 1.0.0 definitions from the corrected source reproduces them exactly.
- Existing RES-550/RES-555 sealed and committed evidence is not rewritten; recorded old digests remain historical, and `evidence/RES-555/gate-b2/reference-observation.json` is unchanged.
- The corrected bound files `reference.py` and `reference_case.py` change the 11-file adapter and 14-file schema-2 identities. The new values are pinned provisionally for qualification; renewed owner acceptance is pending.
- Old 1.0.0 definition requests are refused by the real MuJoCo worker; a gravity-metadata change under an unchanged version changes the benchmark semantic identity.

## Reproduce and verify

From `python/`:

```text
uv run python tools/res565_gravity_golden.py --check ../evidence/RES-565/gravity-metadata-golden.json
uv run python tools/mujoco_reference_authority.py --check
uv run pytest tests/execution/mujoco/test_reference_authority.py tests/execution/mujoco/test_adversarial_authority.py -q
```

The committed golden vector records the canonical gravity JSON, its SHA-256, the pinned/historical semantic digests, version pins and unchanged physical constants. It is reproduced by `tools/res565_gravity_golden.py` and checked in the test suite.
