# RES-555 — protected native integration (implementation and qualification record)

Status: **IMPLEMENTED AND QUALIFIED ON BOTH PLATFORMS. WINDOWS EXECUTED ON A NON-ELEVATED
LOCAL PRINCIPAL; LINUX EXECUTED IN THE HOSTED WORKFLOW AT THE EXACT HEAD. NOT MERGED. NOT
DONE.** This record is an implementation receipt, not an owner ADR decision, not a merge
authorization and not a human review. RES-555 remains In Review. ADR-027, D3, D4 and D5
remain outstanding, and PR #35 still lacks the named independent human review and the
first-attempt disposition.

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
| `5cc81dce5bb7a5863cd0f96b8b9e03453eb2b921` | refresh the protected squat-native evidence at the final code head | record and retained artifact only; no code change |
| `3641726da38bbac486622338fbb419cc1345a3ae` | fix the Linux protected squat-native qualification findings | hosted run 46327827183 green on all twelve jobs, including the Linux protected squat-native job; local Windows suite repeated |
| `7737169e39ca45d25e0721fcc75589e9a5452f46` | retain the hosted Linux protected squat-native qualification | hosted run 46725361414 green on all twelve jobs; `python/tests/execution` 609 passed / 39 host-skipped; workflow authority 16 passed; ruff check and format clean |
| `6d09121cddad447511bef58f4d08db442f5ad696` | correct the Linux trajectory claim and bind the record to its head | hosted run 46729552981 green on all twelve jobs; workflow authority plus protected-profile and native-contract suites 48 passed / 1 host-skipped; ruff clean |
| `f322dec3c6abc126667bf63cb5ad17bf5a0792a3` | extend the Linux reproducibility observation to four runners | hosted run 46732485264 green on all twelve jobs; same gate set as `6d09121` |

The accepted reference worker and bootstrap are byte-identical to PR #35 (`protected_worker.py`,
`protected_bootstrap.py`). `protected_profile.py` and `protected_launch.py` did change, and
the accepted production identity pin is unchanged at `86d5e912…`; the two identity tests
(`test_the_owner_accepted_production_identity_is_an_independent_profile_pin` on both
platforms and `test_every_pinned_identity_is_separate_per_platform`) pass. An earlier working-tree revision modified `protected_worker.py` and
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
Linux run records its own trajectory (see §6); bitwise cross-platform equality is not
claimed.

A repeat of the full suite on this host at this tree reproduced the same authority facts:
`completed`, native `verified`, seal `succeeded`, exit 0, reaped, stdin delivered, tree
cleaned, 0 failed checks, and equal `model_sha256`, `profile_sha256`, `bootstrap_sha256` and
`trajectory_sha256`. That repeat published 29,368 bytes with SHA-256 `492daa72…`; the sizes
differ only because run identifiers and per-attempt nonces differ. The retained artifact
above is the one committed; the repeat is not committed.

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
3. Run [46327827183](https://github.com/Litju/DynamisSimBench/actions/runs/46327827183)
   at `3641726` **passed**: all twelve jobs green, including `res555-protected-squat-native`
   (5 passed in 24.13 s), `res555-protected-supervisor`, `python` on both platforms and the
   eight ADR-025 gates.
4. Run [46725361414](https://github.com/Litju/DynamisSimBench/actions/runs/46725361414)
   at `7737169` **passed**: all twelve jobs green again, `res555-protected-squat-native`
   5 passed in 20.23 s under `DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE=1`.
5. Run [46729552981](https://github.com/Litju/DynamisSimBench/actions/runs/46729552981)
   at `6d09121` **passed**: all twelve jobs green.
6. Run [46732485264](https://github.com/Litju/DynamisSimBench/actions/runs/46732485264)
   at `f322dec` **passed**: all twelve jobs green, `res555-protected-squat-native` under
   `DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE=1`. This is the current exact-head hosted
   qualification and the run whose artifact is retained below.

The fixes are in `3641726`; `7737169`, `6d09121` and `f322dec` carry evidence and the record
only. The hosted Linux pass is claimed for these four SHAs and no other.

### Where this record stops tracking its own head

Commits `7737169`, `6d09121` and `f322dec` each changed only this record and the retained
artifact, and each therefore produced a new head whose own hosted result was not yet
recorded in the same commit — the artifact cannot cite the SHA that contains it. This record
stops at `f322dec`: its hosted run 46732485264 is green on all twelve jobs and is the run
whose artifact is committed here.

A reader should treat the executed result as established and the SHA binding as
self-referential by construction: every passing run listed above executed the same protected
code path, and the three evidence-only commits changed no code. Any further commit requires
its own exact-head run; none is claimed.

### Retained Linux result

`evidence/RES-555/gate-b2/protected-squat-native/linux-x86-64.json`, 28,414 bytes, SHA-256
`692651f96e683f035650df7d49999063b7cb3a2199da83130646353e45205a9a`, downloaded from the
`res555-protected-squat-native-linux-x64` artifact of run 46732485264 at `f322dec`.

(The three earlier passing runs' artifacts were 28,414 bytes each, SHA-256 `31336f76…` at
`3641726`, `d40e2a2a…` at `7737169` and `f6ed9901…` at `6d09121`. Each was retained and then
replaced by the next head's artifact so the committed bytes match the committed head; all
four are the same protected result and differ only in per-attempt values.)

| Fact | Observation |
|---|---|
| Mechanism | `linux-landlock`; `external_isolation.mechanism = linux-landlock` |
| Lifecycle | `completed`, 0 refusals, exit 0, reaped, stdin delivered, `tree_cleaned=true` |
| Supervisor checks | 25 checked, 0 failed |
| Native verification | `verified`; `process_tree_empty`, `stdin_delivered`, `producer_completed` all true |
| Derived provenance | admission binding `92f4c2f4…` equals `binding_sha256`; input-view `2f3712ee…` equals both `view_before_digest` and `view_after_digest`; runtime closure `155da992…` equals `runtime_closure_sha256` |
| Producer | `completed=true`, `failure=""`, 5,500 steps, 5.500000000000171 s, model `c91b2fa2…` |
| Seal | `succeeded`; 4-file verified native payload (`model.json`, `record.json`, `samples.parquet`, `state.parquet`) |

This is the first hosted Linux attempt that got far enough to publish a record; the two
earlier attempts failed before publication and are listed above rather than retconned. Its
artifact was then reproduced by the next commit's run, which is the artifact retained here.

### Linux trajectory reproducibility, and a correction to an earlier claim

An earlier revision of this record claimed the Linux trajectory hash was not reproducible,
comparing the failing attempt at `5cc81dc` (`7066e1c4…`) against the passing run at
`3641726` (`d3b4edaf…`). That comparison was wrong, and the claim is withdrawn.

The comparison conflated a pre-fix head with a post-fix head. Run 46326852317 at `5cc81dc`
was the head where the protected runtime gained `__pycache__` entries; the run did not
complete under the accepted profile, so its trajectory was never a value this record was
entitled to compare.

Four independent hosted runs at fixed code now agree exactly:

| Run | Head | Runner pid | Trajectory |
|---|---|---|---|
| 46327827183 | `3641726` | 2389 | `d3b4edafc090b1b1dca76f2af04343febdec9f9a0ff3d02b8e8d54d2aaef678b` |
| 46725361414 | `7737169` | 2406 | `d3b4edafc090b1b1dca76f2af04343febdec9f9a0ff3d02b8e8d54d2aaef678b` |
| 46729552981 | `6d09121` | 2395 | `d3b4edafc090b1b1dca76f2af04343febdec9f9a0ff3d02b8e8d54d2aaef678b` |
| 46732485264 | `f322dec` | 2409 | `d3b4edafc090b1b1dca76f2af04343febdec9f9a0ff3d02b8e8d54d2aaef678b` |

Those are separate `ubuntu-24.04` runner instances with different pids, launch nonces,
admission bindings and sandbox-config digests, and they produced an identical trajectory
hash. Linux trajectory reproducibility is therefore **observed at fixed code across four
hosted runners**. It remains an observation at one model digest and one step count, not a
guarantee; the cross-platform claim is still deliberately not made, because Linux
`d3b4edaf…` and Windows `67244047…` differ and cross-platform bitwise equality was never
accepted.

The four hosted Linux artifacts are not byte-identical: only per-attempt values differ
(nonce, binding, pid, sandbox-config digest). Every authority digest — model, profile,
bootstrap, adapter implementation — and the trajectory are equal.

## 7. Remaining blockers

- **Owner authority:** ADR-027 is still proposed. D3 (A2 write/read containment), D4 (v1
  native channel), D5 (source schema/resource profile), D6 and D10/D11/D12 remain for the
  owner. This implementation is evidence for those decisions, not their adoption.
- **Human review:** PR #35 still needs the named independent security/runtime/scientific
  review of its exact head and the first-attempt CI disposition. This record is not a
  review and does not satisfy that gate.
- **Merge:** no merge to `main`, no branch-ruleset bypass and no RES-555 Done transition is
  authorized. The integration branch is a draft candidate.
- **CI:** resolved for the exact head. Run 46732485264 at `f322dec` is green on all twelve
  jobs, including the hosted Linux protected squat-native qualification; runs 46729552981 at
  `6d09121`, 46725361414 at `7737169` and 46327827183 at `3641726` are the same green result
  on the same code path. Any new commit invalidates these and requires a fresh exact-head run.
- **Windows:** the hosted runner cannot execute the protected principal; the Windows
  qualification retained here is a local non-elevated run. No hosted Windows protected
  execution is claimed.
- **Operational:** the squat profile is built per measured worker environment, so a changed
  engine, CPython patch, dependency closure or bound source file changes the profile and
  requires re-qualification. The profile digest is not a vendor signature.
