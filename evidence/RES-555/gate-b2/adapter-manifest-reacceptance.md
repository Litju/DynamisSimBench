# RES-555 — conditionally accepted expanded adapter-manifest identity

Status: **CONDITIONALLY OWNER ACCEPTED 2026-11-26; RE-ACCEPTED 2026-12-27 AFTER RES-625 (PR #46). SUPERVISOR ENFORCEMENT IMPLEMENTED; HUMAN REVIEW AND MERGE PENDING. PRODUCTION UI/API ACTIVATION REFUSED.**
The owner accepted the exact 13-file schema-2 digest values for the fixed MuJoCo reference in [Linear RES-555](https://linear.app/alignerr-cmj/issue/RES-555/db-33-content-addressed-modeldefinition-materialization-worker-input) (`a6712040`) on 2026-11-26. RES-625 / PR #46 then added `dynamisbench/adapters/mujoco/platform_identity.py` to `reference.ADAPTER_SOURCE_FILES` and changed `reference.py`; on 2026-12-27 the owner conditionally re-accepted the resulting 11-file adapter identity and 14-file schema-2 identity for the pinned reference only. The protected supervisor reconstructs and enforces those bytes as an **additional** profile-level identity, while the v1 wire adapter identity is the historical adapter digest over the same 11-file source manifest. The named independent human reviewer must approve the dual-binding implementation against D3/D4 before merge.

## 1. Why this is a new decision

The owner accepted the B2 adapter implementation digests on 2026-11-25:

| Platform | Accepted implementation digest (`.../1`) | Source files |
|---|---|---:|
| Windows x86-64 | `4a907d4262ceca66588188ddcc37894ec488a55f0756886864c89bc5f99827b8` | 10 |
| Linux x86-64 | `7993ac96c91de71a7b5f8770d444c318d6c1283de5b8f0f0d1c615d7c6afe097` | 10 |

That identity covers `reference.ADAPTER_SOURCE_FILES` and `physics.compile_model()`. It does
not cover the inside-sandbox production files added after the B2 probe:

- `dynamisbench/adapters/mujoco/protected_worker.py` - the production worker entry;
- `dynamisbench/adapters/mujoco/protected_contracts.py` - the shared contracts the worker
  imports to reconstruct the identity and validate the view;
- `dynamisbench/execution/protected_bootstrap.py` - the bootstrap that applies the sandbox
  before the worker import.

Those three files are measured by the runtime closure and individually pinned by the
supervisor's owner-accepted schema-2 production identity. The adapter identity continues as a
*distinct protocol-v1 worker* check. Neither identity substitutes for the other; both must
hold for protected execution. Human review of this dual-binding semantics is still
outstanding.

### 2026-12-27 re-acceptance after RES-625 (PR #46)

PR #46 (RES-625; merge commit `05f7fe155c846b2283538417fec49f61f2d686b1`, code commit
`48ccab3bc9a1c60632f4116bcebbd37b4e0fe`) added
`dynamisbench/adapters/mujoco/platform_identity.py` and changed
`dynamisbench/adapters/mujoco/reference.py` to obtain the host architecture through
`platform_identity.host_machine()`. Both are bound adapter source files, so the accepted
2026-11-25 ten-file adapter digests and 2026-11-26 13-file schema-2 digests no longer
reproduce from the reconciled source.

Changed bound bytes:

- `platform_identity.py` is a new member of `reference.ADAPTER_SOURCE_FILES`
  (`ed4cf316303fb04dd106ac637720327d06351cfbb611923545c93a387ef2067a`);
- `reference.py` is now
  `ad3139adfe4ff718464d15d576c8394455f10eecad53dee5c5c08a7f28701d86` (was
  `a2b85244ed6df8981ef25d16626f927dd75bfa180b603ae3dd5ff523c78f20bb`);
- every other bound file is byte-for-byte unchanged.

In the RES-555 owner decision request on 2026-12-27 the owner selected **“Re-accept new
digests”**: conditional acceptance of the new 11-file adapter identity and 14-file schema-2
production identity for the pinned MuJoCo reference only, under the same conditions as the
2026-11-26 acceptance (no PR #35 merge, no production activation or Done transition, named
independent human review still required). The earlier digests remain historical and are not
current authority.

| Identity | Platform | Re-accepted digest (2026-12-27) | Files |
|---|---|---|---:|
| adapter `.../1` | Windows x86-64 | `8c3127a42001b021f57d00e7a52e61078cac5dd1c80b1e809f3aeda677948ef0` | 11 |
| adapter `.../1` | Linux x86-64 | `f87d25530985396fc41fdc84fbb1dc2c3b12876cc85d59fe13f0268f32b77599` | 11 |
| schema-2 `.../2` | Windows x86-64 | `ca0b21d6367200795e0fa29f677fb3a323aa3b5d55aad5cf49f1ab5e11dc94bb` | 14 |
| schema-2 `.../2` | Linux x86-64 | `f8ba8cd9cae69cc2db4dd6e36455de55ed7666fe2fd00fd948e96bab0b579ea3` | 14 |

## 2. Conditionally accepted expanded production identity

The candidate adds a second manifest to the same canonical payload:

```
dynamisbench.mujoco.implementation-identity/2
```

The payload keeps every accepted field and adds
`production_entry_manifest`, a sorted list of repository-root-relative POSIX paths and raw
SHA-256 values. `source_manifest` contains the 11 adapter-relative entries, including
`platform_identity.py` and the verified model digest. The schema version changed because the
identity binds three more files beyond the adapter manifest.

The exact machine-readable request is
[`adapter-manifest-candidate.json`](./adapter-manifest-candidate.json). It contains the
complete canonical payload and both platform digests; it is regenerated by
`python/tools/res555_adapter_manifest.py` and checked for drift by
`python/tests/execution/mujoco/test_protected_adapter_manifest.py`.

### Owner-accepted production digests

| Platform | Re-accepted implementation digest (`.../2`) | Files | Historical 2026-11-26 digest (`.../2`, 13 files) |
|---|---|---:|---|
| Windows x86-64 | `ca0b21d6367200795e0fa29f677fb3a323aa3b5d55aad5cf49f1ab5e11dc94bb` | 14 | `86d5e912fa876208e156bfe13f91be6a5cfde7f0aefcc9e0bbf3aedbc7051f20` |
| Linux x86-64 | `f8ba8cd9cae69cc2db4dd6e36455de55ed7666fe2fd00fd948e96bab0b579ea3` | 14 | `9ea31547f2246e2a8eedcaefcac8ae767086711c96ad79d5da835f72e5bc2ea1` |

Both payloads carry the same reviewed dependency closure
`6a2f7ad6b36c71ac3c17466934843666efe35d743502be64837bb322f8275d5c`, lockfile
`f939e54b030cbd02c11a346867744340c1e1ccd8f9fbf74432640a0b0fcd4c99`, engine `3.17.0`,
Python `3.12.13`, model `eac679a7...` and protocol v1. They differ only in `platform`
(and, in principle, the declared Python patch).

### Production-entry manifest

| Path | SHA-256 |
|---|---|
| `dynamisbench/adapters/mujoco/protected_contracts.py` | `413e31ba87ffbedceb4392e1b4a3c1272caf28e880073f5f5856cebf2a56ca5b` |
| `dynamisbench/adapters/mujoco/protected_worker.py` | `f3367448464e3bd2b0db91712fdea2513416faad32a3a7806fee05a9e8799afe` |
| `dynamisbench/execution/protected_bootstrap.py` | `10a8644077d774f07b7637f1c0b7366c6cb317b38742da7a994ef38a3df62f39` |

The worker and bootstrap values are the exact `worker_entry_sha256` and `bootstrap_sha256`
retained by the qualified Windows and Linux protected-supervisor observations. The
`protected_contracts.py` value is the module the worker imports to reconstruct the digest.
All three files are unchanged from the 2026-11-26 acceptance.

## 3. Actual implemented behavior and its limits

- `protected_profile.py` fixes the two re-accepted 14-file SHA-256 values inside the
  protected execution profile and pins the separately re-accepted 11-file adapter digests.
- `protected_launch.py` reconstructs `dynamisbench.mujoco.implementation-identity/2`
  from the measured runtime snapshot at route construction, again before each launch,
  and after exit. A missing, altered or unexpected bound file is an admission refusal
  or failed terminal correlation; the supervisor record includes the
  `production_entry_identity` check with the independently observed digest.
- `test_protected_adapter_manifest.py` verifies each accepted platform digest against
  the committed candidate and tests mutation of adapter physics, worker, contracts and
  bootstrap bytes and absence of the worker.

**Compatibility qualification:** WorkerRequest/WorkerResponse v1 is unchanged. Its
`adapter.implementation_digest` is the adapter identity over the 11-file source manifest.
The new 14-file hash is separately enforced by the *supervisor*. It is **not** a claim that
the worker-authored protocol-v1 adapter field carries schema-2; the independent human
reviewer must assess whether this precise dual-binding satisfies the conditionally accepted
replacement intent. Rewriting the hashed worker or contracts to change the wire value would
invalidate the owner-accepted source digests and require a new explicit decision.

Nothing here authorizes the PR #35 merge, arbitrary-model execution, product API/CLI/UI
activation, native output, canonicalization, assessment or sealing. ADR-027 remains proposed.

## 4. Owner decision

| Field | Owner entry |
|---|---|
| Accept the schema-2 identity and both re-accepted 14-file digests? | **YES, CONDITIONALLY, 2026-12-27 (re-acceptance after RES-625); pinned-reference profile only. The 2026-11-26 13-file acceptance is historical.** |
| Re-accepted Windows adapter digest (`.../1`, 11 files) | `8c3127a42001b021f57d00e7a52e61078cac5dd1c80b1e809f3aeda677948ef0` |
| Re-accepted Linux adapter digest (`.../1`, 11 files) | `f87d25530985396fc41fdc84fbb1dc2c3b12876cc85d59fe13f0268f32b77599` |
| Re-accepted Windows schema-2 digest (`.../2`, 14 files) | `ca0b21d6367200795e0fa29f677fb3a323aa3b5d55aad5cf49f1ab5e11dc94bb` |
| Re-accepted Linux schema-2 digest (`.../2`, 14 files) | `f8ba8cd9cae69cc2db4dd6e36455de55ed7666fe2fd00fd948e96bab0b579ea3` |
| Owner name / role | **Litju — repository owner; owner selection recorded on the 2026-12-27 RES-555 decision request and Linear RES-555** |
| Date | **2026-12-27 (re-acceptance); 2026-11-26 (original 13-file acceptance)** |
| Conditions (if any) | **Same as 2026-11-26: exact-file identity implementation and Windows/Linux requalification; unchanged pinned MuJoCo reference; no production/UI activation or PR #35 merge until named independent human security/runtime/scientific review and all D3/D4 activation gates; no ADR-027/native output, canonicalization, assessment or seal** |

The owner conditionally accepted the **re-accepted identity values**, and the production
supervisor's separate enforcement is implemented and under qualification. The
machine-readable manifest records conditional acceptance, not a human security/runtime/scientific
sign-off. A named reviewer must review the exact final head, including the dual v1/v2 binding
distinction; CI and this documentation cannot replace that sign-off.
