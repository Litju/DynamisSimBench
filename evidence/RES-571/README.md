# RES-571 · MuJoCo versus OpenSim/Moco comparison protocol

**Status:** Protocol implemented, fixture-qualified and independently reviewed on Windows x86-64 (local qualification; hosted exact-head CI and protected-main postmerge results are recorded with the pull request and Linear RES-571). This is a comparison **protocol** and its executable fixture qualification, not a runtime OpenSim adapter, not sealed scientific evidence and not an empirical or engine-equivalence claim.

## Pinned protocol

| Item | Value |
| --- | --- |
| Protocol | `cc.mujoco-opensim-moco` @ `1.0.0` |
| Protocol schema | `dynamisbench.comparison-protocol/1` |
| Protocol semantic digest (SHA-256) | `66854290eee5e362e5cdd50cf2a49603e319bf78344efe18a3e27b0b4986dedc` |
| MuJoCo engine pin | `mujoco` 3.17.0; adapter `dynamisbench.mujoco.squat` 0.1.0; admitted operation `forward_dynamics` |
| OpenSim/Moco engine pin | `opensim` 4.6 including Moco 4.6; adapter `dynamisbench.opensim.scaling-ik` 0.1.0; admitted operations `model_scaling`, `inverse_kinematics` |
| Reference proposal fixture SHA-256 | `7406ecf9619e6ba1a41e6d9799db4a810ce3cbad14e3448c4ccd71e4b2635a0e` |
| Reference series fixture SHA-256 | `f555e112798c97fd3f7afdf1bab45cbfa701f396dca4b8ec5ac4dda08daa0a05` |
| Mismatch cases fixture SHA-256 | `1a25f1c8a343d87a57a2e0645f8495231bc86808cea24b7faa48ec5e89fba741` |

The protocol lives in `python/src/dynamisbench/comparison/`; engine-independent, no simulator import, no engine-native state. Pins live in `comparison/pins.py`; `python/tools/res571_comparison_authority.py --check` and `--write-pins` regenerate and verify them. Fixtures are raw-byte pinned LF JSON (`.gitattributes` rule plus a byte-hygiene test).

## Claim ceiling

The protocol supports bounded numerical comparison of declared canonical quantities between two named realizations and their declared operations on a declared configuration and grid. It does not establish model validity, subject-specific accuracy, empirical validity, solver correctness, engine equivalence or interchangeability; a cross-operation comparison difference combines model, task and solver effects. **MuJoCo and OpenSim/Moco are not interchangeable engines**: a shared identifier, file format or nominal label never establishes model, state or parameter equivalence.

## Adapter admissions and operation selection

Engine capability (what the engine can do in principle) is kept distinct from the DynamisBench adapter admission (what the qualified worker actually advertises). Every proposal side names a version-pinned adapter identity and an operation in that adapter's admitted set:

| Adapter | Engine | Admitted operations |
| --- | --- | --- |
| `dynamisbench.mujoco.squat` @ 0.1.0 | MuJoCo 3.17.0 | `forward_dynamics` |
| `dynamisbench.opensim.scaling-ik` @ 0.1.0 | OpenSim/Moco 4.6 | `model_scaling`, `inverse_kinematics` |

Same-operation comparisons use a capability row; cross-operation comparisons use a declared operation pair rule. The first declared pair is `pair.forward-dynamics-vs-inverse-kinematics` (conditional): a MuJoCo forward-dynamics canonical joint trajectory against an OpenSim inverse-kinematics joint trajectory inferred from declared marker observations, implementing the same shared benchmark and scenario release (`same_definition_identity=true`). Its claim note states that differences combine model realization, task and solver effects and cannot be attributed to either engine alone. Both sides must publish the same `canonical_source` definition, explicit per-side `sign_transform`, common grid/provenance and each operation's mandatory convergence controls.

## Capability matrix

| Operation | Family | MuJoCo | OpenSim/Moco | Comparison |
| --- | --- | --- | --- | --- |
| `forward_dynamics` | forward_dynamics | supported (fixed squat adapter, implicitfast/Newton, 0.25–1 ms) | supported (engine); not admitted by RES-1006 adapter | conditional: declared model/parameter/integrator/convergence gates; controls `timestep-refinement`, `solver-convergence` |
| `actuation_torque` | forward_dynamics | supported (torque actuators + activation dynamics) | supported; not admitted by RES-1006 | conditional: matched actuator set, mapping and activation dynamics |
| `muscle_models` | forward_dynamics | not supported (no native Hill muscle; squat has torque actuators) | supported (Thelen/Millard etc.); not admitted | **not comparable** |
| `contacts` | forward_dynamics | supported (soft constraint, elliptic cone, 10 plantar points) | supported (Hunt–Crossley/elastic foundation); not admitted | conditional for external resultants (`ground-reaction-force`, `centre-of-pressure`) with matched contact law/geometry |
| `contact_internal_state` | forward_dynamics | supported (normal/tangential, positions, diagnostics) | conditional (contact-model dependent) | **not comparable** |
| `inverse_kinematics` | analysis | not supported (no native IK solver) | supported (InverseKinematicsTool; admitted in RES-1006 for the declared fixture) | **not comparable** as engine capability; usable inside the declared operation pair |
| `model_scaling` | analysis | not supported (fixed compiled model) | supported (ScaleTool measurement scaling; admitted in RES-1006) | **not comparable** |
| `inverse_dynamics` | inverse_dynamics | conditional (`mj_inverse`; not admitted) | supported (InverseDynamicsTool; later RES-1007) | conditional: matched inertia, motion, external loads and residuals; control `solver-accuracy` |
| `trajectory_optimization` | trajectory_optimization | not supported natively | supported (Moco; later RES-1010) | **not comparable** to a forward rollout |
| `native_state_vector` | state_snapshot | supported | supported | **not comparable** |

Each comparable row also declares its `applicable_quantities` and `mandatory_controls` inside the pinned protocol; `required_controls(operation, protocol)` reads them rather than hardcoding names.

## Canonical quantities and mappings

Every comparable row declares canonical unit, frame, sign convention, time basis, sampling, both engine mappings and matching requirements. World/floor quantities require the explicit **world-frame-map** proper rotation: OpenSim ground `(x forward, y up, z right)` → canonical world `(x anterior, y left, z up)`: `x_c = x_g, y_c = -z_g, z_c = y_g` (matrix determinant is computed and required to be +1). Both orientation and position use this declared transform.

| Quantity | Unit | Frame | Comparable | Note |
| --- | --- | --- | --- | --- |
| `q.comparison.joint-angle` | `1` (rad) | joint-hinge | yes | explicit per-side sign transform; same joint/axis/zero pose |
| `q.comparison.joint-angular-velocity` | `s^-1` | joint-hinge | yes | same mapping and derivative rule |
| `q.comparison.segment-origin-position` | `m` | world | yes | requires `world-frame-map` |
| `q.comparison.segment-orientation` | `1` | world | yes | requires `world-frame-map` and quaternion convention |
| `q.comparison.joint-generalized-force` | `N*m` | joint-hinge | yes | only matched generalized-force/actuator model |
| `q.comparison.ground-reaction-force` | `N` | world | yes | conditional: same contact set/law; no per-point forces |
| `q.comparison.centre-of-pressure` | `m` | floor | yes | same floor/contact aggregation; explicit frame map |
| `q.comparison.contact-force` | `N` | contact | **no** | solver- and contact-law-specific components |
| `q.comparison.muscle-activation` | `1` | muscle | **no** | no equivalent state in admitted MuJoCo realization |
| `q.comparison.muscle-force` | `N` | muscle | **no** | MuJoCo has no native muscle model |
| `q.comparison.native-state-vector` | `1` | native | **no** | different layout/semantics; never compared directly |
| `q.comparison.solver-diagnostic` | `1` | solver | **no** | numerical process, not physical state |
| `q.comparison.ik-marker-residual` | `m` | world | **no** | property of a declared IK problem, not an engine-equivalent quantity |

**Physically non-comparable states** also include: constraint reactions and generalized accelerations; Moco objectives/decision variables/mesh/duals versus forward rollouts; models with different geometry, mass properties, joint axes or zero poses; and engine-specific event detections without a declared common definition.

## Event mappings

`event.trial-start` and `event.trial-end` are comparable on a common declared time grid. `event.commanded-phase` (squat controller phases) and `event.measured-bottom` (measured maximum knee flexion) are **not comparable** because the admitted OpenSim scaling/IK realization has no equivalent controller or declared event detector.

## Numerical, tolerance and discrepancy controls

- **Common grid and provenance:** identical sample instants within `1e-9 s`, uniform declared sample period, relative start at zero; no interpolation, re-gridding or clock shifting. Series carry the exact canonical mapping and native evidence digest; the report carries both sides' operations, adapters, implementation/definition digests, canonical source, sign transforms, convergence records and claim ceiling.
- **Integration:** declared integrator, step, solver, tolerance and precision per side; forward comparisons require timestep-refinement and solver-convergence controls before attributing differences to engines; no post-hoc tuning.
- **Solvers/analyses:** declared solver accuracy/tolerance, iterations and IK fit criteria (weights and maximum RMS/max residual); non-converged solutions cannot enter a comparison. A convergence record's `passed` flag must agree with `observed <= threshold`; an incoherent record is rejected at validation.
- **Parameter/case matching:** canonical parameter name/value/unit triples must be identical; engine-specific names need a reviewed mapping; definition semantic digests are checked and a shared identifier with a different version or digest is refused.
- **Tolerance:** absolute + relative bound in the canonical unit with written justification and `declared_before_observation=true`; allowance is `absolute + relative * max(|left|, |right|)`; a tolerance changed after observing the difference is refused. The direct analyzer refuses an inadmissible proposal, a not-predeclared tolerance, a non-comparable quantity, or a tolerance different from the proposal's predeclared tolerance.
- **Discrepancy analysis:** canonical sides are ordered left = MuJoCo, right = OpenSim/Moco; signed residual is `right - left` on identical stamps; report sample count, max absolute residual, its time, mean signed residual, RMS residual and maximum tolerance excess; non-finite/empty/mismatched/non-uniform or off-rate (not 100 Hz) grids and provenance mismatches refuse with closed codes; any positive excess yields `discrepancy_observed` with full statistics and provenance, never tuned away.
- **Evidence constraints:** both engines retain sealed native evidence unchanged with separate descriptors; canonical series carry full unit/frame/sign/time/transform provenance; comparison records protocol digest, both definition/implementation/native evidence digests, tolerance, convergence records, decision and discrepancy report. Missing/unverified/failed/non-converged native evidence refuses the comparison.

## Reference and negative mismatch fixtures

`comparison/fixtures/` holds frozen package fixtures:

- **Reference proposal** (`reference_proposal.json`): admissible conditional comparison on `pair.forward-dynamics-vs-inverse-kinematics` of `q.comparison.joint-angle`, left MuJoCo `forward_dynamics` (sign transform `identity`) vs right OpenSim `inverse_kinematics` (sign transform `negate`), shared benchmark/scenario identities and semantic digests, matching canonical parameters, declared event mappings, predeclared 1 mrad tolerance and three passing convergence controls (left timestep-refinement + solver-convergence; right solver-accuracy).
- **Reference series** (`reference_series.json`): 21 synthetic samples at 100 Hz with full mapping/native-evidence provenance. `within_tolerance` (peak 1.21e-4 rad) yields `agreement_within_declared_tolerance`; `exceeds_tolerance` (peak 1.83e-3 rad) yields `discrepancy_observed` with `max_tolerance_excess = +8.33e-4`, retaining the unchanged predeclared tolerance.
- **Mismatch cases** (`mismatch_cases.json`): **31 negative fixtures** mutating the reference proposal to exercise **every** closed `CompatibilityRefusalCode` (protocol, side order, same engine, engine/adapter identity, operation admission/comparability/pair, unknown/non-applicable/non-comparable quantity, unit, frame, missing/unknown frame transform, transform, sign, definition source, benchmark/scenario/realization digest, time basis, sampling, event mapping, parameter case, tolerance predeclaration, sealed/unverified native evidence, failed/missing convergence control).

The executable checker/analyzer lives in `comparison/compatibility.py`. No `interchangeable engines` claim is made; the protocol's only occurrences of the phrase are explicit prohibitions, checked by a negative-language test.

## Qualification

```
cd python
uv run --frozen python tools/res571_comparison_authority.py --check
uv run --frozen pytest tests/comparison -q
uv run --frozen python tools/res571_qualification_report.py --output ../evidence/RES-571/qualification.json
```

- `tests/comparison`: **59 passed** on Windows x86-64 (local; hosted exact-head CI is recorded on the pull request).
- `tools/res571_comparison_authority.py --check`: pins match (`stale: []`).
- `tools/res571_qualification_report.py`: receipt `evidence/RES-571/qualification.json` records the pinned protocol, reference series verdicts and all 31 mismatch results matched.
- No positive interchangeability language: the protocol qualification check records `prohibited_positive_interchange_claims: []`.

See [protocol-summary.json](protocol-summary.json) and [qualification.json](qualification.json) for the machine-readable records. Independent review is recorded in [independent-review.md](independent-review.md).
