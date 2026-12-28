# RES-1007 — OpenSim 4.6 measured-motion inverse dynamics and joint-moment analysis

## What is implemented

Real OpenSim 4.6 inverse dynamics inside the existing DynamisSimBench execution, evidence,
API and desktop workbench, using the already-qualified isolated `python/worker-opensim`
environment (`uv.lock`: `opensim==4.6`, Apache-2.0; no dependency was added or changed):

- engine-free pinned definitions and authority in
  `python/src/dynamisbench/adapters/opensim/inverse_dynamics/`:
  `benchmark db.opensim.planar-leg-inverse-dynamics`,
  `scenario sc.opensim.inverse-dynamics`,
  `realization rl.opensim.planar-leg-inverse-dynamics`,
  `SUT sut.opensim.planar-leg-inverse-dynamics`,
  `study st.opensim.inverse-dynamics`, environments
  `env.opensim.inverse-dynamics.windows-x86-64` and
  `env.opensim.inverse-dynamics.linux-x86-64`, and factor
  `f.opensim.id-cop-offset-x` (qualified range `[-0.01, 0.01]` m, nominal `0` m).
  Study presets: `nominal` (`0` m), `anterior-cop-offset` (`+0.005` m),
  `posterior-cop-offset` (`-0.005` m). The offset is an explicit sensitivity parameter added
  to the declared CoP before load application; the pinned external-load artifact bytes remain
  unchanged and the applied offset is recorded in native configuration and provenance.
- five content-addressed fixture assets pinned by SHA-256 in
  `adapters/opensim/inverse_dynamics/contract.py` and admitted as workspace source assets:
  - model `models/opensim/planar_leg.osim` (`e907243048d595e9f230777ef928421913e1042bb9e26f263c4799cec4c0e613`,
    the reviewed planar-leg model with an ID-specific XML provenance comment so the two
    adapters keep distinct pinned model bytes);
  - synchronized kinematics `data/opensim/id_kinematics.mot`
    (`096979ee…9b4416`, 201 rows at 100 Hz, radians with explicit `inDegrees=no`);
  - synchronized external-load table `data/opensim/id_external_loads.mot`
    (`69c7f769…773d85`, ground-frame force, CoP and free moment, SI units);
  - fixed external-load assignment `data/opensim/id_external_loads.xml`
    (`5c19169c…13cf74`, one `ExternalForce` named `ground_force` on `foot`, force and point
    expressed in `ground`, identifiers `ground_force_v`, `ground_force_p`, `ground_torque_`);
  - subject metadata `data/opensim/id_subject_metadata.json`
    (`41bb688b…a3a755`, modality, rights, units, frames, sign conventions, calibration,
    synchronization, external-load assignment, anthropometry, differentiation method,
    missingness refusals, criteria, uncertainty and limitations).
- strict engine-free input admission before OpenSim:
  - kinematics `.mot` exact declared grid, exact coordinate set, finite values, coordinate
    ranges, explicit `inDegrees=yes|no` (degrees converted to stored radians with the
    conversion recorded; missing/unknown unit flag refused);
  - `ExternalLoads` XML strict subset: one force on `foot`, ground-expressed force and point,
    exact identifiers, empty groups, declared datafile; unknown elements, doctype/entity,
    other body/frame/identifier or extra forces refused;
  - external-load `.mot` exact declared columns, SI units declared in metadata, finite values,
    strictly increasing time `0..2 s` at 100 Hz, exact synchronization with kinematics
    (desynchronized time refused; no resampling/interpolation);
  - absent external loads, missing columns, unknown columns, non-finite values and changed
    model mass/gravity/geometry are refused — zero loads are never inferred;
  - body/foot anthropometry and external wrench signs: ground frame `x` forward, `y` up, `z`
    right, gravity `-y`; positive `force_y` is upward force applied to the foot at the
    ground-frame CoP; positive `torque_z` is right-handed about `+z`. The three PinJoint
    generalized moments depend on `force_x`, `force_y`, `torque_z` and CoP `x/y`; out-of-plane
    force/moment/CoP components are preserved and reported but do not contribute to the three
    planar z-hinge moments;
  - calibration is declared identity: inputs must already be calibrated SI in the declared
    ground frame; no scale/rotation/translation calibration is inferred or applied;
  - filtering policy is `none`; declared differentiation method is
    `uniform-fourth-order-finite-difference@1.0.0` on the declared 10 ms grid (fourth-order
    central interior; fourth-order one-sided boundaries: five points for velocity, six for
    acceleration). Measured truncation error on the smooth fixture relative to exact analytic
    derivatives: max speed error `3.20e-7 rad/s`, max acceleration error `1.91e-6 rad/s^2`
    (test bound `1e-5`).
- real OpenSim execution in the isolated inverse-dynamics worker:
  - `dynamisbench.opensim.inverse-dynamics` 0.1.0, capability `inverse_dynamics` only;
  - materialized model validated by the existing planar-leg XML subset validator;
  - kinematics differentiated with the declared method and applied to the OpenSim model state
    frame by frame; one validated `ExternalForce` is attached to the model through a bounded
    `Storage` data source (with the explicit applied CoP offset); real
    `opensim.InverseDynamicsSolver` computes net generalized hip/knee/ankle moments for all
    201 frames;
  - native output producer schema
    `dynamisbench.opensim.inverse-dynamics.native-output/1`:
    `native/model.json`, `native/record.json`, `native/samples.parquet` (66 columns × 201
    rows), admitted by the generic native contract/policy and harvested through the same
    protected supervisor route (Windows AppContainer / Linux containment boundary), sealed,
    normalized, verified and assessed;
  - native samples include coordinate angles/speeds/accelerations, OpenSim net moments,
    independent analytical moments, per-joint residuals, frame residual maximum, joint
    powers, effective external force/CoP/moment, total kinetic energy, body origins and model
    marker positions, all float64.
- independent pure-Python planar multibody oracle
  (`adapters/opensim/inverse_dynamics/analytic.py`, no engine import): assembles the
  three-link planar mass matrix, analytic Coriolis/centrifugal and gravity generalized forces
  and the foot ground-frame force/CoP/free-moment wrench, and computes total kinetic energy.
  The worker's OpenSim moments are compared against this oracle; the sealed run on Windows
  had maximum absolute residual `4.26e-14 N·m` (predeclared bound `1e-3 N·m`). This is
  numerical agreement, not empirical validation.
- canonical derivation (`python/src/dynamisbench/pipeline/opensim_inverse_dynamics.py`):
  - 15 canonical quantities: canonical hip/knee/ankle angles (knee negated from OpenSim's
    flexion-negative coordinate), canonical net generalized hip/knee/ankle moments (knee
    negated; net generalized moments only), canonical hip/knee/ankle generalized powers,
    ground-frame force x/y/z, ground-frame free torque z, total kinetic energy, and maximum
    OpenSim–analytical moment verification residual. Knee power is identity because both
    moment and angular velocity change sign;
  - 9 verification checks: exact time grid, canonical Parquet round-trip, canonical sign
    transforms against native columns, differentiation speed oracle, differentiation
    acceleration oracle, synchronization oracle, multibody moment oracle, native residual
    column oracle, kinetic-energy oracle; every check passed on the protected run;
  - 6 benchmark metrics (moment residual criterion ≤ `1e-3 N·m` passed; five reported peaks
    with no criterion) and 2 predeclared adapter checks (moment residual and synchronization
    time error, both passed);
  - derivation binds the native record `source_asset_sha256` to the five sealed input-view
    asset digests and refuses a mismatch.
- API: `GET /workspaces/{workspace_id}/runs/{run_id}/inverse-dynamics` (typed
  `OpenSimInverseDynamicsRunResponse`) re-verifies both seals and provenance on every read
  and returns the model descriptor, kinematics/external-load/differentiation/calibration/
  solver metadata, summary residuals, 15 canonical channels and the 65 native series columns
  (all except `t`). `GET .../opensim` remains the scaling/IK read; each route refuses a run
  of the other realization.
- workbench: the existing shared Dynamis UX/UI now includes **Folio VII · Inverse Dynamics**
  (`apps/workbench/src/laboratory/folio-inverse-dynamics.tsx`, module menu entry
  "Inverse Dynamics", verified run selector in Study & Runs and the folio):
  - synchronized 3D preview of the planar leg, model markers, CoP point, applied ground-force
    arrow and canonical net-moment labels sharing the Laboratory playback clock;
  - synchronized plots of canonical joint angles, canonical net generalized moments,
    ground-reaction force, kinetic energy and moment verification residual;
  - joint inspector for hip/knee/ankle at the current frame (angle rad/deg, angular speed,
    angular acceleration, net generalized moment, generalized power, residual);
  - interval view with editable start/end time (refuses inverted interval) and trapezoidal
    impulse plus min/max/mean/peak-to-peak for the three canonical net moments;
  - comparison view against another verified inverse-dynamics run on the common sample grid
    (refuses grid/duration mismatch and never interpolates), showing a dashed overlay plot and
    per-joint maximum absolute differences plus applied CoP offsets;
  - exports: downloadable verified Markdown report and complete synchronized CSV of the
    verified view, plus evidence folio link;
  - Study & Runs configuration/preflight/start/progress/cancel/retry/verified readback work
    for the inverse-dynamics study; runs register now lists non-catalogue OpenSim and
    inverse-dynamics runs and routes them to their own folios. Fresh-session readback is the
    API's re-verification of sealed evidence, not cached state. No mock solver exists in the
    workbench.

MuJoCo, the OpenSim scaling/IK adapter, the RES-571 comparison protocol and the protected
supervisor are unchanged; the inverse-dynamics realization is a separate adapter identity
(`dynamisbench.opensim.inverse-dynamics`) in the same qualified worker environment.

## Claim ceiling, physical assumptions and limitations

The fixture is an authored synthetic planar three-segment leg (thigh 8 kg, shank 4 kg, foot
1 kg; PinJoints about z; fixed ground; no contacts, muscles or actuators) with a synthetic
noise-free coordinate trajectory and synthetic ground-reaction force/moment/CoP waveform. It
is **not** human motion and **not** measured force-plate data, has no third-party or personal
data, and makes no empirical, clinical or subject-specific validity claim.

- Returned quantities are **net generalized joint moments** conjugate to the three PinJoint
  coordinates only. They are not muscle forces, not joint contact/reaction loads and not
  individual biological estimates; no such decomposition is admitted or claimed.
- OpenSim solver agreement with the independent analytical oracle and the declared
  residual/timing bounds are **numerical correctness** checks on this fixture, distinct from
  empirical validity.
- No publicly licensed measured motion/force comparator compatible with this bounded planar
  model subset was obtained or included. This limitation is recorded in the subject metadata
  and here; empirical validation beyond numerical fixture agreement is not claimed.
- Applicability domain: one declared 2 s, 100 Hz (201-frame) synthetic planar trial; one
  ground-frame external force/moment/CoP recording assigned to the foot; CoP x-offset factor
  in `[-0.01, 0.01]` m. Filtering is none; input kinematics are expected already calibrated
  and band-limited; missing, non-finite, off-grid, desynchronized or unknown content is
  refused rather than filled, interpolated or inferred.

## Windows protected qualification (actual host execution)

The final tree was qualified on Windows (`windows-x86-64`) through the real protected
supervisor route, not the unprotected shortcut. The recorded artifact is
[`protected/windows-x86-64.json`](protected/windows-x86-64.json):
`schema=dynamisbench.res1007.protected-opensim-id-qualification/1`.

- protected supervisor state: `completed`, **23/23** checks passed, no refusals;
- probes: exact requested set, packaged OpenSim model asset denied (the five fixture assets
  are removed from the measured runtime snapshot and supplied only through the verified
  five-asset input view), network and runtime-write probes denied/allowed as expected;
- native OpenSim stdout is redirected to the bounded stderr channel without opening a device
  path; the columnar import guard admits `adapters/opensim/inverse_dynamics/worker.py` as an
  isolated-worker-only module and the OpenSim isolation gate admits exactly the two reviewed
  engine modules (`adapters/opensim/engine.py` and
  `adapters/opensim/inverse_dynamics/engine.py`);
- sealed execution evidence digest:
  `1ab132bbe24aeb16107da2f099f923aa09d62f12057520ca016ba7627a5c0f80`;
- verification outcome: `verified`; producer completed; process tree empty; stdin delivered;
- runtime closure digest:
  `97a88c3bb3f47116ca289cfaa4296d303ef97b7a2ae71fb763db17a9fe3fe67c`;
  view before/after digest:
  `5790708fa91f22bc927064f8b21811430de9a167394697282f4d79361501fb34`;
- adapter implementation digest:
  `0f1d2078b2556cc7360c69a479651cabeaaadd26ecfd6636ffb6e58e4967e3a9`;
- native trajectory digest (`samples.parquet`):
  `e47c606f39008810a23800ed2c7893234db5a51f9b8492730873408653b73e09`;
  rows 201, sample period 0.01 s, duration 2.0 s, 66 columns;
- numerical outputs on the protected run: peak OpenSim–analytical moment residual
  `4.26e-14 N·m`, synchronization time error `0 s`, peak total kinetic energy `3.3388 J`;
- after the protected run, the same run was sealed, derived, normalized, verified and
  assessed by the existing pipeline; `read_run` reported `verified` with all 9 verification
  checks passing, the moment-residual metric passing, the five reported peak metrics
  reported, and both adapter checks passing;
- the run was also read back through `LocalRunService.inverse_dynamics_view` and the typed
  `OpenSimInverseDynamicsRunResponse` in the test suite, and the verified canonical moments
  agree with the independent fixture oracle within `1e-6 N·m` (guard `1e-6` in the protected
  test; actual solver residual is `4.26e-14 N·m`);
- every declared study preset (`nominal`, `anterior-cop-offset`, `posterior-cop-offset`) is
  admitted by its exact pinned protected profile; a nominal profile refuses a non-nominal
  request at authority;
- negative tests cover absent external loads, missing/unknown columns, non-finite kinematics
  and loads, off-grid and desynchronized times, wrong external-load body/XML assignment,
  model mass mismatch, and changed fixture assets refused at preflight; degree kinematics
  convert explicitly and reproduce the radian result.

OpenSim 4.6 is distributed under Apache-2.0; the isolated `worker-opensim` environment pins
the `opensim==4.6` PyPI wheel (20 approved packages including NumPy/PyArrow and the
scientific core) and was qualified unchanged by RES-1006.

## Reproduce

```powershell
cd python
uv sync --frozen
uv sync --frozen --project worker-opensim
$env:DYNAMISBENCH_OPENSIM_PYTHON = (Resolve-Path worker-opensim\.venv\Scripts\python.exe).Path
uv run --frozen python tools/opensim_id_fixture.py --check
uv run --frozen python tools/opensim_id_authority.py --check
uv run --frozen pyright
uv run --frozen pyright -p pyrightconfig.opensim-worker.json
$env:DYNAMISBENCH_REQUIRE_OPENSIM = "1"
uv run --frozen pytest -q tests/execution/opensim_inverse_dynamics
```

Protected Windows qualification (non-elevated principal; refreshes the evidence artifact):

```powershell
cd python
$env:DYNAMISBENCH_PROTECTED_ROUTE = "1"
$env:DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE = "1"
$env:DYNAMISBENCH_REQUIRE_OPENSIM = "1"
$env:DYNAMISBENCH_PROTECTED_OPENSIM_ID_EVIDENCE_DIR = "..\evidence\RES-1007\protected"
uv run --frozen pytest -q tests/execution/opensim_inverse_dynamics/test_protected_inverse_dynamics_native.py
```

On Linux, the same protected test runs in the additional non-gate CI job
`res1007-opensim-id-native` under the RES-555 cgroup/scratch containment boundary and
publishes its platform record as the `res1007-opensim-id-native-linux-x64` artifact. The
hosted Windows runner is elevated, so Windows protected execution is qualified locally on a
non-elevated principal and hosted Windows covers the unprotected route and worker tests.

Workbench checks:

```powershell
$env:NODE_ENV = "test"
pnpm --filter @dynamisbench/workbench run typecheck
pnpm --filter @dynamisbench/workbench run test
```
