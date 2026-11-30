# RES-555 — protected native integration (implementation and qualification record)

Status: **IMPLEMENTED AND QUALIFIED ON A NON-ELEVATED WINDOWS PRINCIPAL. LINUX CI JOB
ADDED; EXACT-HEAD HOSTED RUN PENDING AT THIS COMMIT. NOT MERGED. NOT DONE.** This record is
an implementation receipt, not an owner ADR decision, not a merge authorization and not a
human review. RES-555 remains In Review. ADR-027, D3, D4 and D5 remain outstanding, and
PR #35 still lacks the named independent human review and the first-attempt disposition.

## 1. Starting points and history

| Source | Exact head | Role |
|---|---|---|
| PR #35 | `543a07b0584030cb9a57f503ddfe4b0e728fc7fd` | protected pinned-reference route, AppContainer/Landlock+cgroup boundary, measured attempt |
| PR #36 | `1181abc7a0a161bb55e6a091f8da6b97965c0b9c` | adapter-agnostic native evidence contract, harvest, generic supervisor caller, real RES-595 worker |

The integration branch `res-555-protected-native` starts at `1181abc` and merges `543a07b`
with a two-parent merge commit. No history was squashed, rebased or rewritten.

## 2. Commits and gates

Each commit was validated before the next one was authored. Local Windows gates are the
commands in §4 below; no hosted result is claimed for a commit that has not run.

| Commit | Subject | Gate result |
|---|---|---|
| `082c51defa9cf3c6b15b82ec3ecc47d65171bfa5` | reconcile protected and native supervisor execution paths | merged supervisor; `test_supervisor`, native contract/harvest, protected launch/profile/runtime/bootstrap/worker and the real generic squat native suite passed |
| `9d9b83c28eb3bc6dc7ebc9ac4b82f1cb2a0c8e87` | bind native evidence to the measured protected attempt | protected profile/runtime/bootstrap, supervisor/native and workflow-authority tests passed; reference 13-file identity unchanged |
| `71ce7cc68469957554fadaa1e6cb5b57ba90183d` | integrate the authenticated RES-595 squat native producer | squat profile, model authority, generic squat native worker and reference adapter-manifest tests passed |
| `bf36cf08cd73e0d96af1a447b58988bde7ac2a7e` | qualify the protected squat-native run and seal | exact-code Windows protected run and the five host-provisioned tests passed; Linux job added |
| `e5e54f4da5e18afb6941bec8d38c40b565c15d65` | bound the squat protected scratch to the qualified 64 MiB profile | profile tests passed; the final Windows run and the negative suite were repeated at this tree |

The accepted reference worker, bootstrap and 13-file schema-2 identity are byte-identical to
PR #35. An earlier working-tree revision modified `protected_worker.py` and
`protected_bootstrap.py` for the squat route; the recognized-identity test failed
(`92827b44…` instead of the accepted `86d5e912…`), both files were restored, and the squat
route moved to a separate `protected_squat_bootstrap.py` and its own probe composition. The
first failed identity result is retained here rather than described as a pass.

## 3. What the execution path now does

1. `execute_preflighted` accepts the approved `ProtectedRun` and the adapter-agnostic
   `NativeHarvestRequest` on the same path. Supplying both is a protected-native attempt;
   neither a missing mechanism nor a native failure falls back to the unprotected launch.
2. The native provenance is derived from the measured attempt after `begin_protected_attempt`:
   the consumed `WorkerInputBinding` digest, the independently verified input-view digest and
   the measured runtime-closure digest. A caller-supplied value that disagrees is refused
   before a process exists.
3. Harvest reads only `attempt/scratch/native` after the post-exit view, runtime, sandbox
   policy, canary, scratch and process-tree checks settle. The producer record is correlated
   with the profile's RunSpec/model/implementation/steps/duration authority before
   publication.
4. `NativeVerification` carries the derived digests plus `process_tree_empty`,
   `stdin_delivered` and `producer_completed`. The protected diagnostic carries the
   verification digest and outcome.
5. Seal re-validates the exact published native set, compares the persisted verification with
   the supervisor's object, and for a protected attempt reconstructs the input-view digest
   from the embedded `inputs/` payload. ADR-026 D9-A is enforced: the exact verified view is
   in the sealed bundle, so the cache can be deleted afterwards.
6. The candidate squat profile is a separate measured authority: squat definitions and six
   nominal factors, the reviewed model digest `c91b2fa2…`, the measured worker implementation
   identity, the native descriptor/policy digest and the separate squat bootstrap. It does
   not reuse the pendulum profile. It is not owner-adopted and is not reachable from the API,
   CLI, desktop shell or workbench.

## 4. Local Windows qualification (non-elevated principal)

Principal: `DESKTOP-5VIDIDV\Educacion`, non-elevated. Worker: the provisioned
`worker-mujoco` environment, MuJoCo 3.17.0 / CPython 3.12.13. Route: AppContainer + Job
Object, measured runtime snapshot, dedicated attempt/scratch, inside-worker probe set.

Final exact-code runs:

```text
uv run --frozen pytest -q tests/execution/mujoco_squat/test_protected_squat_native.py \
  -k produces_verified
# 1 passed in 228.94 s

uv run --frozen pytest -q tests/execution/mujoco_squat/test_protected_squat_native.py \
  -k "not produces_verified"
# 4 passed in 192.53 s

Both were executed after the Linux CI fixes below, on the final code tree.
```

Observed positive result:

| Fact | Observation |
|---|---|
| Lifecycle | `completed`, 0 refusals, exit 0, stdin delivered, reaped, `process_tree_cleaned=true` |
| Supervisor checks | all passed, including `evidence_mode`, `probe_file`, `native_probe_set`, `native_probes`, `input_view_unchanged`, `runtime_unchanged`, `production_entry_identity`, `scratch_within_limit`, `external_isolation`, `network_denied` |
| Native verification | `verified`; admission binding, input-view and runtime-closure digests equal the protected record's `binding_sha256`, `view_before_digest`/`view_after_digest` and `runtime_closure_sha256`; `process_tree_empty`, `stdin_delivered`, `producer_completed` true |
| Producer record | `completed=true`, `failure=""`, 5,500 steps, 5.500000000000171 s, model `c91b2fa2…`, trajectory `6724404701cd6675a5d6b5daf7f7fa0bed000581d0d1d3dfe9f8a07efb3a1273` |
| Seal | `succeeded`; `native/verification.json`, `native/{model,record}.json`, `native/{samples,state}.parquet`, `inputs/binding.json`, `inputs/manifest.json`, `inputs/definitions/*.json` and `inputs/assets/models/squat/barbell_back_squat.xml` are in the sealed manifest |
| Readback | `verify_sealed_bundle` valid |
| Retained record | `evidence/RES-555/gate-b2/protected-squat-native/windows-x86-64.json`, 29,372 bytes, SHA-256 `bd79253fd6ae1f70f51c8278ce330f0ba15a9156ea1e7ed51ab5195967b03524` |

The Windows trajectory hash is the committed RES-622 squat-repetition fixture value. The
Linux run records its own trajectory (see the hosted-attempt note above); bitwise
cross-platform equality is not claimed.

Negative and boundary tests on the same tree:

- tampered `native/verification.json` → seal refused;
- deleted `native/samples.parquet` → seal refused by native-set revalidation;
- tampered `inputs/definitions/benchmark.json` → seal refused by the input-view digest;
- 0.05 s worker deadline → `TIMED_OUT`, no native set, seal only as `failed`;
- pre-set cancellation → `CANCELED`, no native set, seal only as `failed`;
- request with a wrong implementation digest → `REFUSED` before any process, no native set;
- the positive run's `finalize` then succeeds only after the tampered bytes are restored.

## 5. Retained local development attempts

These are not CI results and are not described as passes:

1. First protected squash attempt: worker exit 2. The worker had called the reference
   response writer with the wrong argument shape, and the worker-side A1 verifier opened the
   drive root, which the AppContainer token cannot read. The worker now uses the accepted
   narrow `protected_contracts.verify_view` and the correct response call.
2. Second attempt: worker returned a protocol-valid `failed` status with
   `input_path_refused`; same root cause, fixed as above.
3. First completed-and-sealed attempt: the qualification publisher read
   `protected-consumption.json` from staging after promotion. The test now reads it from the
   sealed bundle. The run and seal themselves had succeeded.

## 6. Linux CI

`.github/workflows/quality.yml` adds `res555-protected-squat-native` on `ubuntu-24.04`:
delegated cgroup v2 subtree, dedicated 64 MiB scratch tmpfs, the provisioned worker, and
`DYNAMISBENCH_PROTECTED_ROUTE=1` plus `DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE=1`. A missing
mechanism fails the job; it cannot skip or fall back. The job is an additional non-gate job,
is covered by the workflow-authority test, and uploads
`res555-protected-squat-native-linux-x64`.

The hosted Windows runner is elevated. The production Windows principal gate therefore
refuses there; the hosted Windows job keeps the launch-contract step and the local
non-elevated Windows observation above is the Windows execution evidence.

### Hosted attempts and fixes (literal record)

1. Run [46326033735](https://github.com/Litju/DynamisSimBench/actions/runs/46326033735)
   at `e5e54f4` failed `res555-protected-squat-native`.
2. Run [46326852317](https://github.com/Litju/DynamisSimBench/actions/runs/46326852317)
   at `5cc81dc` failed the same job in 14.52 s with two independent findings:
   - `forbidden_path: the protected runtime gained __pycache__ entries`. The protected
     launcher uses `-I`, which implies `-E`, so the supervisor's
     `PYTHONDONTWRITEBYTECODE=1` was not read by the interpreter. The squat bootstrap
     loaded the accepted reference bootstrap from the measured source before applying the
     sandbox, and that source load wrote a bytecode cache into the snapshot. Fix: set
     `sys.dont_write_bytecode = True` before any source-module load.
   - The test required the Windows RES-622 trajectory fixture on Linux. The Linux run
     produced `7066e1c49eeb66bd3ae30d09a1e0908fe3a866d3c3a7938d735134a0625c35c8`, while
     the Windows fixture is `6724404701…`. Cross-platform bitwise trajectory equality is
     not an accepted claim (the proposal keeps numerical equivalence outside M2B absent a
     tolerance). Fix: the committed fixture is asserted on Windows only; the Linux record
     and its trajectory are retained in the CI artifact, while the native-integrity gates
     and the 5,500-step/5.5 s producer authority remain asserted on both platforms.

The fixes are in the commit that carries this record. A new exact-head hosted run is
pending; no Linux pass is claimed until it is recorded.

## 7. Remaining blockers

- **Owner authority:** ADR-027 is still proposed. D3 (A2 write/read containment), D4 (v1
  native channel), D5 (source schema/resource profile), D6 and D10/D11/D12 remain for the
  owner. This implementation is evidence for those decisions, not their adoption.
- **Human review:** PR #35 still needs the named independent security/runtime/scientific
  review of its exact head and the first-attempt CI disposition. This record is not a
  review and does not satisfy that gate.
- **Merge:** no merge to `main`, no branch-ruleset bypass and no RES-555 Done transition is
  authorized. The integration branch is a draft candidate.
- **CI:** the Linux protected squat-native run and the full hosted eight-gate matrix are
  pending on the pushed exact head. A local pass is not a hosted qualification.
- **Windows:** the hosted runner cannot execute the protected principal; the Windows
  qualification retained here is a local non-elevated run. No hosted Windows protected
  execution is claimed.
- **Operational:** the squat profile is built per measured worker environment, so a changed
  engine, CPython patch, dependency closure or bound source file changes the profile and
  requires re-qualification. The profile digest is not a vendor signature.
