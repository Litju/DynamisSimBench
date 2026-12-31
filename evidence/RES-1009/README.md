# RES-1009 — OpenSim 4.6 muscle-force estimation, muscle activation analysis and modeled joint reaction analysis

## What is implemented

Real OpenSim 4.6 muscle-force estimation, muscle activation analysis and modeled joint reaction
analysis inside the existing DynamisSimBench execution, evidence, API and desktop workbench,
using the already-qualified isolated `python/worker-opensim` environment (`uv.lock`:
`opensim==4.6`, Apache-2.0; no dependency was added or changed):

- engine-free pinned definitions and authority in
  `python/src/dynamisbench/adapters/opensim/musculoskeletal/`:
  `benchmark db.opensim.planar-leg-musculoskeletal`,
  `scenario sc.opensim.musculoskeletal`,
  `realization rl.opensim.planar-leg-musculoskeletal`,
  `SUT sut.opensim.planar-leg-musculoskeletal`,
  `study st.opensim.musculoskeletal`, environments
  `env.opensim.musculoskeletal.windows-x86-64` and
  `env.opensim.musculoskeletal.linux-x86-64`, and adapter identity
  `dynamisbench.opensim.musculoskeletal` version `0.1.0` with capability `analysis` only.
  The realization is separate from the RES-1006 scaling/IK and RES-1007 inverse-dynamics
  realizations.
- two qualified factors:
  - `f.opensim.ms-activation-exponent` (`q.opensim.ms-activation-exponent`, unit `1`):
    qualified range `[1.75, 3]`, nominal `2`; exponent of the minimum-effort recruitment
    objective. Values below `1.75` are outside the qualified domain: the bounded least-norm
    KKT oracle requires a differentiable objective (`exponent > 1`), OpenSim
    `StaticOptimization` failed the post-hoc KKT bound at `1.3`–`1.5` on this fixture
    (exponent `1.5` passed on Windows but exceeded the bound on Linux), so values below
    `1.75` are rejected at configuration/engine validation before any solve.
  - `f.opensim.ms-reserve-optimal-force` (`q.opensim.ms-reserve-optimal-force`, unit `N*m`):
    qualified range `[5, 35] N*m`, nominal `20 N*m`; common optimal generalized force of the
    three ideal reserve actuators.
  Study presets: `nominal` (exponent `2`, reserve `20 N*m`), `low-activation-exponent`
    (`1.75`), `high-activation-exponent` (`3.0`), `limited-reserves` (`5 N*m`),
    `amplified-reserves` (`35 N*m`). Each preset has its own exact pinned protected profile.
- five content-addressed fixture assets pinned by SHA-256 in
  `adapters/opensim/musculoskeletal/contract.py` and admitted as workspace source assets:
  - model `assets/planar_leg_muscles.osim`
    (`a86016c74b6d7948e8fb13f084edf469e44a00bbbfbf2aa4aac3300b56c85404`), rendered
    deterministically from the reviewed RES-1006 planar-leg model bytes plus eight declared
    two-point Thelen2003 muscles and three reserve actuators;
  - synchronized kinematics `assets/ms_kinematics.mot`
    (`4520c7367823b1270e4fef7e299fabcfaf468bc7bf375eabbf0c89c21f6717dd`, 201 rows at
    100 Hz, explicit radians);
  - synchronized external-load table `assets/ms_external_loads.mot`
    (`dae6f7713cf14c67b64502bf8679f1296aa8f04291521f3f23f09c8e0fc8b905`, ground-frame force,
    CoP and free moment in SI units);
  - fixed external-load assignment `assets/ms_external_loads.xml`
    (`c4d5c118045d1c88036dfbd6490c2b3928423a0307dd3341e3758f33e6f2ffee`, one `ExternalForce`
    named `ground_force` on `foot`, force and point expressed in `ground`, identifiers
    `ground_force_v`, `ground_force_p`, `ground_torque_`);
  - subject metadata `assets/ms_subject_metadata.json`
    (`4c68a7c18c62f360bd9c4635de11edf1e016b8c406f724076ea33b1ab31a3845`): modality,
    rights, units, frames, conventions, calibration, synchronization, muscle geometry,
    Hill-type force-length/velocity assumptions, method versions, recruitment objective,
    constraints, convergence settings, reserve treatment, identifiability, joint-reaction
    assumptions, fit criteria, uncertainty and limitations.
- strict engine-free input admission before OpenSim: exact five-asset set (missing or extra
  assets refused), pinned model bytes materialized without modification, model XML validated
  by the musculoskeletal planar-leg model-subset validator, kinematics `.mot` exact declared 100 Hz grid,
  coordinate set and finite values, `ExternalLoads` XML strict subset (one force on `foot`,
  ground-expressed force and point, exact identifiers, declared datafile), external-load
  `.mot` exact columns, finite values and exact synchronization with kinematics (no
  resampling/interpolation), declared metadata equality, and factor range bounds.
- real OpenSim execution in the isolated musculoskeletal worker
  (`dynamisbench.adapters.opensim.musculoskeletal.worker`, imported only through the existing
  protected native supervisor):
  - OpenSim `InverseDynamicsSolver` computes net generalized hip/knee/ankle moments, retained
    only as a separate balance reference and compared against the independent planar
    multibody oracle;
  - OpenSim `StaticOptimization` (real OpenSim analysis, `useModelForceSet=True`,
    `useMusclePhysiology=True`, per-frame step over 201 rows, `setActivationExponent` from
    the configured factor, convergence criterion `1e-9`, maximum iterations `300`) produces
    estimated muscle forces and activations and reserve controls/generalized forces;
  - OpenSim `MuscleAnalysis` runs at the estimated static-optimization activations after
    `Model.equilibrateMuscles` computes compliant-tendon fiber equilibrium at each frame;
    the analysis computes and validates the declared storage set (muscle-tendon length,
    fiber length and normalized fiber length, fiber velocity and normalized fiber velocity,
    pennation angle, fiber force, active and passive fiber force, active/passive force along
    tendon, powers, moment arms and muscle generalized moments per coordinate), and the
    native sample table persists the declared subset of those columns;
  - OpenSim `JointReaction` computes modeled joint reactions on the child body expressed in
    the ground frame from gravity, the declared external load and the full-precision
    actuator force storage written from the static-optimization force storage, including
    estimated muscle forces and reserve actuator generalized forces;
  - solver exceptions, out-of-tolerance post-hoc residuals, bounded-control violations,
    inconsistent force output, non-finite values, engine setup errors and muscle fiber
    equilibrium failures are refused and never forced into an accepted result. OpenSim
    4.6 `StaticOptimization` exposes no explicit optimizer convergence-status getter, so
    acceptance after a completed engine call is residual-bounded against the independent
    moment-balance, KKT, force-consistency, geometry and joint-reaction criteria rather
    than trusting an unreported status;
  - native output producer schema
    `dynamisbench.opensim.musculoskeletal.native-output/1`:
    `native/model.json`, `native/record.json`, `native/samples.parquet` (302 columns × 201
    rows), admitted by the generic native contract/policy and harvested through the same
    protected supervisor route (Windows AppContainer / Linux containment boundary), sealed,
    normalized, verified and assessed. `record.json` carries the method descriptors,
    recruitment assumptions, configuration, external-load assignment (including
    `applied_cop_offset_x_m: 0.0`), summary residuals and nine producer checks;
  - native sample columns cover time, coordinates/speeds/accelerations, OpenSim and
    analytical net moments, muscle activations, estimated forces and force-model residuals,
    muscle-tendon/fiber states and force components, moment arms and path endpoints, reserve
    controls/generalized forces/fractions, OpenSim and independent Newton-Euler joint
    reaction components, and per-frame/trial diagnostics.
- independent pure-Python oracles (`adapters/opensim/musculoskeletal/analytic.py`, no engine
  import): exact planar two-point muscle geometry and moment arms; Thelen 2003
  inextensible-tendon active fiber force at activation 1 with the declared inverse
  force-velocity relation; bounded least-norm recruitment KKT stationarity/complementarity
  oracle with the configured exponent; planar multibody net generalized moments; Newton-Euler
  subtree joint reactions (with ideal reserve generalized force in the modeled pin-axis
  reaction moment explicitly declared); moment-arm rank and condition diagnostics. Agreement
  with these oracles is numerical verification on the synthetic fixture, not empirical
  validation.
- canonical derivation (`python/src/dynamisbench/pipeline/opensim_musculoskeletal.py`):
  - 41 published canonical quantities: 3 coordinate angles, 3 OpenSim net generalized
    moments, 8 estimated muscle forces, 8 estimated muscle activations, 9 modeled joint
    reaction components (hip/knee/ankle `fx`, `fy`, `moment-z`), 3 reserve generalized
    forces, and 7 maximum residual/reserve-fraction quantities
    (`q.opensim.ms-moment-balance-residual-max`,
    `q.opensim.ms-kkt-optimality-residual-max`,
    `q.opensim.ms-muscle-force-consistency-residual-max`,
    `q.opensim.ms-muscle-geometry-residual-max`,
    `q.opensim.ms-joint-reaction-force-residual-max`,
    `q.opensim.ms-joint-reaction-moment-residual-max`,
    `q.opensim.ms-reserve-fraction-max`). The two factor quantities are declared in the
    benchmark but excluded from the published canonical series (the configuration is
    recorded separately).
  - 10 verification checks (every check passed on the protected run): exact time grid;
    canonical Parquet round-trip; canonical channels against native columns and declared
    identity/negation transforms; independent muscle geometry oracle; independent Thelen
    muscle-force oracle; independent recruitment KKT/bounds/moment-balance oracle; independent
    multibody net-moment oracle; independent Newton-Euler joint-reaction oracle; recruitment
    matrix rank/null-space identifiability diagnostic; recorded synchronization time error.
  - 10 benchmark metrics: 5 predeclared criteria (moment-balance residual ≤ `0.005 N*m`,
    recruitment KKT residual ≤ `0.005`, muscle-geometry residual ≤ `1e-6 m`, joint-reaction
    force residual ≤ `0.005 N`, joint-reaction moment residual ≤ `0.005 N*m`) and 5 reported
    peaks with no criterion (hip/knee/ankle modeled joint-reaction `fy` and estimated knee
    extensor and ankle plantarflexor forces); plus the 9 bounded producer checks from the
    native record.
  - derivation binds the native record `source_asset_sha256` to the five sealed input-view
    asset digests and refuses a mismatch.
- API: `GET /workspaces/{workspace_id}/runs/{run_id}/musculoskeletal` (typed
  `OpenSimMusculoskeletalRunResponse`) re-verifies seals and provenance on every read and
  returns the declared muscle-actuated model descriptor, methods, recruitment and reserve
  metadata, configuration, summary diagnostics, 41 canonical channels and the 301 native
  series columns (all except `t`). Each OpenSim route refuses a run of another realization.
- workbench: the existing shared Dynamis UX/UI now includes **Folio VIII · Musculoskeletal**
  (`apps/workbench/src/laboratory/folio-musculoskeletal.tsx`, module menu entry
  "Musculoskeletal", verified run selector in Study & Runs and the folio):
  - interactive synchronized 3D preview of the planar leg, eight muscle paths, model
    markers, CoP point, ground-force indicator and modeled joint reactions, with muscle/joint
    selection sharing the Laboratory playback clock;
  - six synchronized plots (estimated muscle forces, estimated activations, modeled joint
    reaction components, net-moment reference, estimated-force moment-balance residual and
    reserve usage);
  - muscle inspector and joint inspector at the current frame (model parameters, estimated
    activation/force, MuscleAnalysis states, moment arms, path endpoints, modeled and
    independent-oracle reactions, reserve generalized force, net-moment reference);
  - methods/recruitment/identifiability/claims/limitations/residuals panels, interval view
    with editable start/end time (refuses inverted interval) and interval statistics, and
    comparison against another verified musculoskeletal run on the same 100 Hz grid (refuses
    grid mismatch and never interpolates);
  - downloadable verified Markdown report and complete synchronized CSV, plus evidence
    tables. No mock solver exists in the workbench.

MuJoCo, the OpenSim scaling/IK adapter, the RES-1007 inverse-dynamics realization and the
protected supervisor are unchanged; the musculoskeletal realization is a separate adapter
identity in the same qualified worker environment.

## Model, assumptions and limitations (claim ceiling)

The fixture is an authored synthetic planar three-segment leg (thigh 8 kg, shank 4 kg, foot
1 kg; PinJoints about z; ground fixed; gravity `-y`; no contacts, no wrapping surfaces, no
via points or moving path points) with a synthetic noise-free smooth coordinate trajectory and
a synthetic ground-reaction force/moment/CoP waveform. It is **not** human motion, **not**
measured force-plate data, **not** measured EMG, muscle force or joint load, and has no
third-party or personal data. It makes no empirical, clinical, subject-specific, anatomical or
physiological validity claim.

- **Muscle geometry**: each of the eight `Thelen2003Muscle` actuators has exactly two fixed
  `PathPoint`s (origin `p1` on its origin body, insertion `p2` on its insertion body);
  muscle-tendon length is the Euclidean distance between the two points in the OpenSim
  ground frame; tension acts along the line from insertion toward origin; moment arm is the
  signed perpendicular distance from the joint centre to that line and equals `-d(length)/dq`.
  Muscles:
  - `hip_flexor` ground `(0.06, 1.02, 0)` → thigh `(0.04, -0.12, 0)`, Fmax 1200 N,
    optimal fiber length 0.11 m, tendon slack 0.1024 m;
  - `hip_extensor` ground `(-0.08, 0.92, 0)` → thigh `(-0.04, -0.12, 0)`, Fmax 1400 N,
    optimal fiber length 0.09 m, tendon slack 0.0734 m;
  - `knee_extensor` thigh `(0.05, -0.15, 0)` → shank `(0.058, 0.055, 0)`, Fmax 1500 N,
    optimal fiber length 0.08 m, tendon slack 0.1867 m;
  - `knee_flexor` thigh `(-0.05, -0.15, 0)` → shank `(-0.032, -0.073, 0)`, Fmax 900 N,
    optimal fiber length 0.08 m, tendon slack 0.1864 m;
  - `ankle_plantarflexor` shank `(-0.035, -0.22, 0)` → foot `(-0.045, -0.02, 0)`,
    Fmax 1800 N, optimal fiber length 0.06 m, tendon slack 0.14 m;
  - `ankle_dorsiflexor` shank `(0.035, -0.20, 0)` → foot `(0.06, -0.02, 0)`, Fmax 600 N,
    optimal fiber length 0.06 m, tendon slack 0.161 m;
  - `rectus_femoris` ground `(0.07, 1.00, 0)` → shank `(0.04, 0.03, 0)`, Fmax 900 N,
    optimal fiber length 0.16 m, tendon slack 0.32 m;
  - `gastrocnemius` thigh `(-0.045, -0.32, 0)` → foot `(-0.045, -0.02, 0)`, Fmax 1200 N,
    optimal fiber length 0.14 m, tendon slack 0.291 m.
- **Hill-type force-length/velocity assumptions**: OpenSim 4.6 Thelen 2003 defaults with
  the declared per-muscle Fmax/optimal fiber length/tendon slack length, pennation angle
  `0` rad at optimal, maximum contraction velocity `10` optimal fiber lengths/s,
  `FmaxTendonStrain 0.04`, `FmaxMuscleStrain 0.6`, `KshapeActive 0.45`, `KshapePassive 5.0`,
  `Af 0.25`, `Flen 1.4`, `fv_linear_extrap_threshold 0.95`; activation time constant
  0.015 s, deactivation time constant 0.05 s, muscle control bounds `[0.01, 1.0]`.
  Static optimization does not integrate activation dynamics; it treats the control as
  steady-state activation and uses the inexensible-tendon active force at activation 1 as
  the linear force scale (passive fiber force is excluded from that linearized constraint).
  `MuscleAnalysis` reports the full equilibrated compliant-tendon fiber state separately at
  the estimated activation.
- **Recruitment objective and constraints**: per frame, minimize
  `sum |control|^activation_exponent` over the 8 muscle steady-state activations and the 3
  normalized reserve controls, subject to the generalized accelerations produced by the
  actuators (with overridden actuation) matching the target motion accelerations for all
  three unconstrained coordinates and box bounds `[0.01, 1.0]` for muscles and `[-1, 1]` for
  reserves. Solved by OpenSim `StaticOptimization` (SimTK InteriorPoint/IPOPT) with
  convergence criterion `1e-9` and max iterations `300`. Estimated forces/activations depend
  on this objective, its exponent and reserve capacity; they are not unique physiological
  forces.
- **Reserve treatment**: three ideal joint-space `CoordinateActuator` reserves at hip, knee
  and ankle standing for unmodeled structures or residual error, with a common optimal
  generalized force set by the declared reserve factor. They are not muscles and not
  measured forces. Their generalized force appears in the modeled pin-axis joint reaction
  moment. Reserve fraction is the absolute normalized control (fraction of the configured
  optimal force).
- **Identifiability**: 8 muscles crossing 3 independent planar joint-moment constraints (plus
  3 reserves) leave a 5-dimensional muscle-force null space; the muscle moment-arm matrix has
  rank 3 with condition number between about 1.93 and 2.19 on the nominal trial. Muscle
  force sharing is underdetermined by joint moments alone and is selected only by the
  declared minimum-effort objective and bounds.
- **Joint-reaction interpretation**: modeled OpenSim `JointReaction` outputs for ideal
  PinJoints on the child body expressed in the OpenSim ground frame at the joint centre,
  computed from gravity, the declared external load and estimated muscle + reserve forces.
  They are not measured joint contact forces and exclude contact mechanics, ligaments and
  joint compressive stiffness; reserve generalized forces contribute to the pin-axis
  reaction moment.
- **Conventions**: OpenSim ground frame right-handed `x` forward, `y` up, `z` right, gravity
  `-y`; canonical world right-handed `x` anterior, `y` left, `z` up, gravity `-z`. Each
  PinJoint rotates about `z` in its parent frame. Positive muscle-tendon tension is along
  the path from insertion to origin; positive canonical flexion/dorsiflexion is anatomical
  flexion/dorsiflexion (knee canonical angle and net moment negate OpenSim's
  flexion-negative coordinate/value); positive modeled joint reaction force acts on the
  child along the positive OpenSim ground axis, positive modeled reaction moment is
  right-handed about `+z`. Input calibration is declared identity (inputs are already
  calibrated SI in the declared ground frame); filtering is none; kinematics are
  differentiated with the declared fourth-order uniform-grid finite-difference method.
- **Estimated versus measured**: all muscle forces and activations are **model estimates**
  from static optimization; all joint reactions are **modeled** OpenSim outputs; none is a
  measured force, measured EMG, net joint moment or measured joint contact load. OpenSim net
  generalized joint moments from inverse dynamics are retained only as a separate balance
  reference and are never treated as muscle forces.
- **Calibration versus validation and measured comparator**: calibration is declared
  identity on synthetic inputs and an authored nominal model; validation is limited to
  numerical agreement with independent analytical geometry, Thelen muscle-force, KKT
  recruitment, planar multibody net-moment and Newton-Euler joint-reaction oracles on this
  fixture. No publicly licensed measured EMG, muscle-force, force-plate or joint-reaction
  comparator compatible with this bounded model subset was available or included, so no
  empirical validation is claimed.
- **Applicability domain**: one synthetic 2.0 s, 100 Hz (201-frame) planar-leg trial with
  one ground-frame external force/moment/CoP waveform assigned to the foot, one 8-muscle
  + 3-reserve Thelen2003 model, activation exponent factor in `[1.75, 3]` and reserve optimal
  force factor in `[5, 35] N*m`. The exponent lower bound `1.75` excludes the
  non-differentiable L1 endpoint and the lower values at which OpenSim static optimization
  failed the post-hoc KKT bound on Windows or Linux (`1.75` and the other four presets pass
  on both platforms); the reserve upper bound `35 N*m` excludes higher settings that triggered
  OpenSim 4.6 Thelen muscle fiber-equilibrium nonconvergence on this synthetic trial (for
  example `39` and `40 N*m` at frame 149). Isolated interior factor combinations can also
  trigger that OpenSim equilibrium refusal (for example activation exponent `1.9` at the
  nominal reserve); every such refusal fails closed and is reported as a failed run rather
  than forced into a solution, and all five declared study presets complete within the
  criteria. Missing, non-finite, off-grid, desynchronized, unknown or out-of-range content is
  refused rather than filled, interpolated or forced.

## Windows protected qualification (actual host execution)

The final tree was qualified on Windows (`windows-x86-64`) through the real protected
supervisor route, not the unprotected shortcut. The recorded artifact is
[`protected/windows-x86-64.json`](protected/windows-x86-64.json):
`schema=dynamisbench.res1009.protected-opensim-ms-qualification/1`.

- protected supervisor state: `completed`, **23/23** checks passed, no refusals;
- probes: exact requested set, packaged OpenSim musculoskeletal assets denied (the five
  fixture assets are supplied only through the verified input view), network and
  runtime-write probes expected; input view and runtime snapshot unchanged before/after;
- sealed execution evidence digest:
  `d3f0d39246fd654f25159eca4b12de6396807547167c560ac5e1558ade726af9`;
- verification outcome: `verified`; producer completed; process tree empty; stdin delivered;
  schema `dynamisbench.opensim.musculoskeletal.native-output/1`;
  admission binding digest `5eb33b9f0285f76ab2638f22ca4aecabf1289bd0845086b9ae3f285343315f7c`;
- runtime closure digest:
  `daf404e70a033bbba0422078e34bfc654ce989fce7859a9dd7d37df31ef38cf4`;
  view before/after digest:
  `2b13459594f8f12328f88dc54765ce61d2dd0a6852c2fd7ccc797b7df1ed8166`
  (identical before and after the run);
- adapter implementation digest:
  `5e5106c189d57c98b35b7be625beef0da290a2a8872cc2ca22fcf1a1f74abfdd`;
- native trajectory digest (`samples.parquet`):
  `9137491dba7f5e283c943e56e5d876475f38aaba50dad5025945c9a6e2e67ad5`;
  rows 201, sample period 0.01 s, duration 2.0 s, 302 columns;
- nine producer checks all `pass` on the nominal configuration (`activation_exponent=2`,
  `reserve_optimal_force_nm=20`):
  - moment balance residual max `5.2782919e-4 N*m` (bound `5e-3`);
  - muscle force consistency residual max `2.1184671e-7 N` (bound `0.05`);
  - recruitment KKT optimality residual max `2.4217363e-6` (bound `5e-3`, with the
    tightened OpenSim convergence criterion `1e-9`);
  - muscle geometry residual max `1.6653345e-16 m` (bound `1e-6`);
  - net moment oracle residual max `3.5527137e-14 N*m` (bound `1e-6`);
  - joint reaction force residual max `8.5730513e-4 N` (bound `5e-3`);
  - joint reaction moment residual max `5.2782919e-4 N*m` (bound `5e-3`);
  - synchronization time error `0 s` (bound `1e-9`);
  - control bound violation `0` (bound `1e-9`);
- other nominal summary diagnostics: moment-arm rank `3`, condition number `1.9299910` to
  `2.1945535`, peak estimated muscle force `703.9698 N`, peak activation `0.6328104`,
  reserve fraction maximum `0.3665699`, peak reserve generalized force / ankle reaction
  moment `7.3313977 N*m`, peak modeled joint reaction forces hip `292.8877 N`, knee
  `414.2797 N`, ankle `943.3446 N`, peak kinetic energy `3.338768 J`;
- after the protected run, the same run was sealed, derived, normalized, verified and
  assessed by the existing pipeline; `read_run` reported `verified` with all 41 canonical
  channels, all 10 verification checks passing, all 5 criterion metrics passing (and the 5
  reported peak metrics reported), and all 9 producer checks passing;
- every declared study preset (`nominal`, `low-activation-exponent`,
  `high-activation-exponent`, `limited-reserves`, `amplified-reserves`) is admitted by its
  exact pinned protected profile; a nominal profile refuses a non-nominal request at
  authority; presets change the implementation-independent configuration and are exercised
  through the real engine in the worker tests (all five execute with the declared criteria);
- negative tests cover absent external loads, missing/extra assets, non-finite kinematics
  and loads, off-grid and desynchronized times, wrong external-load body/XML assignment,
  changed model/mass bytes, non-finite values, out-of-range factors (exponent below 1.75 or
  above 3, including exactly 1.0 and 1.7; reserve below 5 or above 35), and forced
  oracle-residual violations that exercise the refusal branches, and a test-only
  one-iteration OpenSim optimizer cap that produces a real unconverged iterate which the
  post-hoc residual guard refuses (the engine raises rather than returning a forced
  solution). A real OpenSim fiber-equilibrium nonconvergence at interior factor combinations
  is refused by the same exception path.

OpenSim 4.6 is distributed under Apache-2.0; the isolated `worker-opensim` environment pins
the `opensim==4.6` PyPI wheel (20 approved packages including NumPy/PyArrow and the
scientific core) and was qualified unchanged by RES-1006.

## Linux qualification path

The same protected test runs on Linux in the additional non-gate CI job
`res1009-opensim-ms-native` (`.github/workflows/quality.yml`, Ubuntu 24.04, under the
RES-555 cgroup/scratch containment boundary) and publishes its platform record as the
`res1009-opensim-ms-native-linux-x64` artifact (`evidence/res1009-opensim-ms-native`).
The hosted Windows runner is elevated, so Windows protected execution is qualified locally
on a non-elevated principal and hosted Windows covers the unprotected route and worker
tests.

## Reproduce

```powershell
cd python
uv sync --frozen
uv sync --frozen --project worker-opensim
$env:DYNAMISBENCH_OPENSIM_PYTHON = (Resolve-Path worker-opensim\.venv\Scripts\python.exe).Path
uv run --frozen python tools/opensim_ms_fixture.py --check
uv run --frozen python tools/opensim_ms_authority.py --check
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen pyright
uv run --frozen pyright -p pyrightconfig.opensim-worker.json
$env:DYNAMISBENCH_REQUIRE_OPENSIM = "1"
uv run --frozen pytest -q tests/execution/opensim_musculoskeletal
```

Protected Windows qualification (non-elevated principal; refreshes the evidence artifact):

```powershell
cd python
$env:DYNAMISBENCH_PROTECTED_ROUTE = "1"
$env:DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE = "1"
$env:DYNAMISBENCH_REQUIRE_OPENSIM = "1"
$env:DYNAMISBENCH_OPENSIM_PYTHON = (Resolve-Path worker-opensim\.venv\Scripts\python.exe).Path
$env:DYNAMISBENCH_PROTECTED_OPENSIM_MS_EVIDENCE_DIR = "..\evidence\RES-1009\protected"
uv run --frozen pytest -q tests/execution/opensim_musculoskeletal/test_protected_musculoskeletal_native.py
```

Workbench checks:

```powershell
$env:NODE_ENV = "test"
pnpm --filter @dynamisbench/workbench run typecheck
pnpm --filter @dynamisbench/workbench run test
```
