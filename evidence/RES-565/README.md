# RES-565 — Pendulum gravity sign-convention metadata correction

**Status:** Exact-head qualified and conditionally owner re-accepted on 2026-12-27; independent scientific review approval and merge authorization recorded in [Linear RES-565](https://linear.app/alignerr-cmj/issue/RES-565/db-sci-01-version-the-pendulum-gravity-sign-convention-metadata) (comments `f87967c4-123b-4ac0-9e53-31daa72f70b0`, `3e124f5f-954f-4d22-93cf-ce3c1fd29a87`). Merge of PR #47 and post-merge main qualification are the remaining transition; no production/API activation, adapter-version change, release or empirical claim is included.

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
- The corrected bound files `reference.py` (`edbd0008a81b4c3ed5f168517a0f3fb4142d2706f65a89640ff06417227a6a01`) and `reference_case.py` (`9a120a3a98bf34503b7ca14c2c439f9ba5d64a055d1bcef60a6d23e21a4eac04`) change the 11-file adapter and 14-file schema-2 identities. The owner conditionally re-accepted the regenerated values for the pinned MuJoCo reference only on 2026-12-27, under the same conditions as the earlier acceptances; the 2026-12-27 RES-555/625 values and earlier digests remain historical.

| Identity | Platform | Re-accepted value (2026-12-27) | Files |
|---|---|---|---:|
| adapter `.../1` | Windows x86-64 | `c024663ffae375028a51ad6159c3f89a5f1ebb06f0e63694a9420b9f68d7abac` | 11 |
| adapter `.../1` | Linux x86-64 | `fecf8f2a218e4061ef938a7afb37569f4d2b6d0c6f0e33b2e6a5b45144d86c49` | 11 |
| schema-2 `.../2` | Windows x86-64 | `d6531cbfd42e703d4296cac286283df1594b06df555597c33317887e0b3ebfb4` | 14 |
| schema-2 `.../2` | Linux x86-64 | `df3f60aeba5fde21c61f8f5a985ed740085427771313427970c8e13ce82976b3` | 14 |

- Old 1.0.0 definition requests are refused by the real MuJoCo worker; a gravity-metadata change under an unchanged version changes the benchmark semantic identity.

## Qualification

- Hosted `quality` run `52070525760` at PR #47 exact head `7bf32533290c5446e136bd81687ac61f78e8a7fb` completed **success on attempt 1** with all 12 checks passing: the eight required ADR-025 gates (Windows and Linux `platform-identity`, `python`, `frontend`, `desktop`) plus `res555-protected-supervisor`, `res555-protected-squat-native`, `res555-gate-b2-comparison` and `mujoco-receipt-comparison`.
- Local Windows focused checks passed: Ruff check/format, both Pyright modes, `tools/mujoco_reference_authority.py --check`, `tools/res565_gravity_golden.py --check`, `test_reference_authority.py` / `test_model_and_identity.py` / `test_protected_adapter_manifest.py` / `test_protected_profile.py` (27 passed), and `test_adversarial_authority.py` (18 passed, including the real-worker refusal of superseded 1.0.0 definitions).
- Local Windows protected-reference qualification **attempt 1 failed** in fixture setup with exit `0xC0000005` (access violation in runtime-closure hashing after a 150 s faulthandler diagnostic) and is not claimed as a result. Clean **retry attempt 2 passed 10 tests with 1 Linux-only skip in 286.56 s**, exercising the non-elevated Windows AppContainer protected reference route with the new schema-2 pins.
- Named independent scientific review approval (Litju, repository owner) and merge authorization at the qualified acceptance-record head are recorded in Linear RES-565 comment `3e124f5f-954f-4d22-93cf-ce3c1fd29a87`.

## Reproduce and verify

From `python/`:

```text
uv run python tools/res565_gravity_golden.py --check ../evidence/RES-565/gravity-metadata-golden.json
uv run python tools/mujoco_reference_authority.py --check
uv run pytest tests/execution/mujoco/test_reference_authority.py tests/execution/mujoco/test_adversarial_authority.py -q
```

The committed golden vector records the canonical gravity JSON, its SHA-256, the pinned/historical semantic digests, version pins and unchanged physical constants. It is reproduced by `tools/res565_gravity_golden.py` and checked in the test suite.
