# RES-1006 — OpenSim 4.6 scaling and inverse kinematics qualification

## What is implemented

Real OpenSim 4.6 execution (normalized adapter engine version `4.6.0`; upstream release `4.6`)
inside the existing DynamisSimBench execution, evidence, API and desktop workbench:

- pinned isolated worker environment: `python/worker-opensim` (`uv.lock`: `opensim==4.6`,
  20 approved packages, separate from the application and MuJoCo environments, ADR-018);
- engine-free pinned definitions and authority: `benchmark db.opensim.planar-leg-scaling-ik`,
  `scenario sc.opensim.marker-tracking`, `realization rl.opensim.planar-leg-scaling-ik`,
  `SUT sut.opensim.planar-leg-model`, `study st.opensim.scaling-ik`, environments for
  `windows-x86-64` and `linux-x86-64`, and factors
  `f.opensim.ik-accuracy` (1e-6..1e-3, nominal 1e-5) and `f.opensim.hip-marker-weight`
  (0.25..4.0, nominal 1.0);
- real OpenSim `ScaleTool` measurement-based scaling (three marker-pair measurements for
  thigh, shank and foot) and real `InverseKinematicsTool` weighted least-squares IK over a
  2 s, 100 Hz (201-frame) synthetic marker trajectory with eight markers and declared
  weights and fit criteria;
- closed refusal for unsupported model elements or missing/invalid assets before OpenSim
  execution: supported subset is a ground-fixed planar model with three `Body` segments,
  three `PinJoint` coordinates and eight `Marker`s; muscles, actuators, contacts,
  constraints, external forces, controllers, custom joints, meshes and unknown XML elements
  are refused; TRC recordings are parsed with strict units (`m`), time monotonicity,
  finite values, marker set, frame count and sample-rate checks;
- preserved, content-addressed inputs: model `.osim`, static scaling recording, IK marker
  recording and subject metadata (modality, rights, units, frames, coordinate mapping,
  synchronization, anthropometry, external-load exclusion, missingness, uncertainty and
  limitations) are pinned by SHA-256 in `python/src/dynamisbench/adapters/opensim/contract.py`
  and admitted as workspace assets;
- second adapter-agnostic native producer set
  (`dynamisbench.opensim.scaling-ik.native-output/1`): `native/model.json`,
  `native/record.json`, `native/samples.parquet` (71 columns, 201 rows), validated by the
  existing native contract/policy and harvested through the same protected supervisor route
  (Windows AppContainer / Linux containment boundary), sealed, normalized, verified and
  assessed;
- canonical derivation: five canonical quantities (`q.opensim.hip-flexion` identity,
  `q.opensim.knee-flexion` negated from OpenSim's flexion-negative convention,
  `q.opensim.ankle-dorsiflexion`, `q.opensim.ik-marker-error-rms`,
  `q.opensim.ik-marker-error-max`) plus six verification checks (time grid,
  canonical round-trip, angle sign transform, marker residual definition, scaling factors
  against declared subject scale, fit summary against the canonical series), four benchmark
  metrics and four adapter checks;
- API: `GET /workspaces/{workspace_id}/runs/{run_id}/opensim` (typed `OpenSimRunResponse`)
  opens a verified run, re-verifying both seals and provenance on every read;
- workbench: existing Study & Runs controls (factor configuration, preflight, start,
  progress, cancel/recover, verified reopen, evidence) work for the OpenSim study; the new
  Laboratory folio **VI OpenSim** (`apps/workbench/src/laboratory/folio-kinematics.tsx`)
  renders an interactive 3D preview of the scaled planar model and tracked markers,
  synchronized canonical joint-angle and marker-residual plots sharing the Laboratory
  clock, scaling/IK diagnostics, verification checks, metrics, adapter checks, limitations
  and a downloadable verified report. No mock solver or duplicate solver route exists in
  the workbench.

MuJoCo capabilities are unchanged: the MuJoCo adapter sources, profiles and protected
route are preserved and the MuJoCo native execution tests still pass.

## Fixture and declared claim ceiling

The admitted fixture is an authored synthetic planar leg (three rigid segments, hinge
coordinates, mass/inertia and markers) with a synthetic noise-free subject scale
(thigh 1.100, shank 1.060, foot 0.950) and marker trajectory generated from declared
coordinates. It is not human motion, has no third-party or personal data, and makes no
empirical, clinical or subject-specific validity claim. Admitted external loads are none
(gravity only). The `analysis` capability covers measurement-based scaling and weighted
marker IK only; OpenSim/Moco forward dynamics, actuation, contacts, muscle models,
inverse dynamics and Moco trajectory optimization are **not** admitted by this adapter and
remain explicit `not_admitted` capabilities in the RES-571 protocol. Numerical
qualification on this fixture is separated from empirical validity.

Declared fit criteria in the fixture metadata:

| Criterion | Bound | Observed (nominal, final tree) | Status |
|---|---|---|---|
| `opensim.scaling.scale-factor-error` | <= 1e-5 (1) | 0.0 | pass |
| `opensim.scaling.marker-pair-error` | <= 0.001 m | 2.78e-17 m | pass |
| `opensim.ik.marker-rms` | <= 0.01 m | 2.72e-5 m | pass |
| `opensim.ik.marker-max` | <= 0.02 m | 6.79e-5 m | pass |

## Windows protected qualification (actual host execution)

The final tree was qualified on Windows (`windows-x86-64`) through the real supervisor
route, not the unprotected shortcut. The recorded artifact is
[`protected/windows-x86-64.json`](protected/windows-x86-64.json):
`schema=dynamisbench.res1006.protected-opensim-qualification/1`.

- protected supervisor state: `completed`, 23/23 checks passed, no refusals;
- probes: exact requested set, all gating probes observed (including packaged model asset
  denied because the four fixture assets are removed from the measured runtime snapshot);
- native OpenSim tool stdout is redirected to the bounded stderr channel instead of opening
  `/dev/null`, so the protected Linux filesystem allowlist needs no device path; this run
  wrote 1950 stderr bytes (profile bound 256 KiB), and the transport columnar guard admits
  `adapters/opensim/worker.py` as an isolated-worker-only module;
- sealed execution evidence digest:
  `1393a89ea8cb6bac25767203f46ab23115255760ebb52a2eaaf013ff0f48f18b`;
- verification outcome: `verified`; producer completed; process tree empty; stdin delivered;
- runtime closure digest:
  `b36a043f68279ad66d26e5c83f2e3f0c7c74243c8819ce0e3b761597ef5f9d78`;
  view before/after digest:
  `a758fa6efe2f0eb12452e723ec667702a46aea31059dd808f9ec8ab7488eeb97`;
- adapter implementation digest:
  `120c017b6a37c05eac2f3ee6a9858ad229afe631859e485fb00764fcf06427e1`;
- native trajectory digest (`samples.parquet`):
  `5ca5e4c34b2ebdfc2e9e438e86b521802f81be70ba912c3714ac3cd0a63c1e0b`;
  rows 201, sample period 0.01 s, duration 2.0 s; OpenSim `.mot` degrees were converted to
  stored radians with the conversion recorded in the native record;
- recovered scale factors: thigh 1.1000, shank 1.0600, foot 0.9500 on all three axes;
- independent truth recovery: the derived canonical joint trajectories agree with the
  declared fixture generator truth within `8.07e-4 rad` (max over all three joints and 201
  frames; accepted bound `1e-3 rad`), recorded in the qualification JSON;
- after the protected run, the same run was sealed, derived, normalized, verified and
  assessed by the existing pipeline, and `read_run` reported `verified` with all six
  verification checks passing and both IK fit metrics passing;
- every declared study preset (`nominal`, `high-ik-accuracy`, `low-hip-weight`,
  `high-hip-weight`) is pinned by its exact configuration in the protected profile;
  non-nominal presets execute end-to-end in the isolated worker and are rejected at
  protected authority if the profile pins different values.

OpenSim 4.6 is distributed under Apache-2.0; the isolated environment pins the
`opensim==4.6` PyPI wheel (which bundles the Moco component) in `worker-opensim/uv.lock`.
The adapter exposes only the `analysis` capability (measurement scaling and inverse
kinematics); Moco trajectory optimization, forward dynamics, contacts and muscle models
are not admitted.

## Reproduce

```powershell
cd python
uv sync --frozen
uv sync --frozen --project worker-opensim
$env:DYNAMISBENCH_OPENSIM_PYTHON = (Resolve-Path worker-opensim\.venv\Scripts\python.exe).Path
uv run --frozen python tools/opensim_fixture.py --check
uv run --frozen python tools/opensim_authority.py --check
uv run --frozen python tools/opensim_dependency_closure.py --check
uv run --frozen pyright -p pyrightconfig.opensim-worker.json
$env:DYNAMISBENCH_REQUIRE_OPENSIM = "1"
uv run --frozen pytest -q tests/execution/opensim
```

Protected Windows qualification (non-elevated principal; writes the evidence artifact):

```powershell
cd python
$env:DYNAMISBENCH_PROTECTED_ROUTE = "1"
$env:DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE = "1"
$env:DYNAMISBENCH_REQUIRE_OPENSIM = "1"
$env:DYNAMISBENCH_PROTECTED_OPENSIM_EVIDENCE_DIR = "..\evidence\RES-1006\protected"
uv run --frozen pytest -q tests/execution/opensim/test_protected_opensim_native.py
```

On Linux, the same protected test runs in the additional non-gate CI job
`res1006-opensim-native` under the RES-555 cgroup/scratch containment boundary and publishes
its platform record as the `res1006-opensim-native-linux-x64` artifact. The hosted Windows
runner is elevated, so Windows protected execution is qualified locally on a non-elevated
principal and hosted Windows covers the unprotected route and worker tests.

Workbench checks:

```powershell
$env:NODE_ENV = "test"
pnpm --dir apps/workbench exec vitest run
pnpm --dir apps/workbench run build
```

## Core files

- Adapter and pinned fixture: `python/src/dynamisbench/adapters/opensim/`
  (`contract.py`, `fixture.py`, `case.py`, `pins.py`, `engine.py`, `worker.py`,
  `protected_worker.py`, `protected_profile.py`, `protected_view.py`, `identity.py`,
  `dependencies.py`, `model_subset.py`, `trc.py`, `native_descriptors.py`, `assets/`)
- Worker environment: `python/worker-opensim/pyproject.toml`, `python/worker-opensim/uv.lock`
- Pipeline/API: `python/src/dynamisbench/pipeline/opensim.py`,
  `pipeline/coordinator.py`, `pipeline/environments.py`, `pipeline/derivation.py`,
  `pipeline/service.py`, `api/runs.py`
- Workbench: `apps/workbench/src/laboratory/folio-kinematics.tsx`,
  `apps/workbench/src/laboratory/kinematics.ts`,
  `apps/workbench/src/api/run-types.ts`, `run-decode.ts`, `client.ts`, `queries.ts`
- Tests: `python/tests/execution/opensim/` (contract/refusal, normalization/oracles,
  real worker/portable derivation/API view, protected native route),
  `apps/workbench/src/laboratory/folio-kinematics.test.tsx`,
  `apps/workbench/src/api/opensim-decode.test.ts`,
  `apps/workbench/src/api/client-opensim.test.ts`
- Tools: `python/tools/opensim_fixture.py`, `python/tools/opensim_authority.py`,
  `python/tools/opensim_dependency_closure.py`

RES-1006 finishes at OpenSim scaling/IK integration and workbench review; no agent
integration or release packaging was begun.
