# RES-625 — Windows worker identity, CAS races and xdist prewarm bounds

Bounded diagnosis and repair of the two reliability failures exposed by the RES-622
pytest-xdist experiments. This is not authorization to enable pytest-xdist in required CI.
The existing serial QA gate remains authoritative. Materialization changes stay within
accepted ADR-026 (create-if-absent, no overwrite, corrupt quarantine) and do not change
sealed evidence or RunSpec identity.

## Root causes and repairs

### 1. Windows worker platform discovery under sanitized environment

`platform.machine()` on Windows asks WMI for the processor architecture and falls back to
`PROCESSOR_ARCHITECTURE` / `PROCESSOR_ARCHITEW6432`. The isolated worker's rebuilt
environment intentionally strips those variables. Under concurrent load a transient WMI
failure therefore made `platform.machine()` return `""`; both adapters then refused with
`machine=''` before reaching the intended semantic-digest authority check. The refusal was
genuine fail-closed behavior, but for an environmental reason instead of the test's
security reason. It was a product platform-discovery fragility, not a reason to relax
admission or invent an identity.

`python/src/dynamisbench/adapters/mujoco/platform_identity.py` now obtains the native
Windows host architecture from `GetNativeSystemInfo`; POSIX keeps `platform.machine()`
(kernel `uname`). The reference and squat adapters use this single helper while preserving
their exact Windows/Linux qualification rules and refusal messages. The shared helper is
listed in both adapters' reviewed `ADAPTER_SOURCE_FILES` manifests, so the installed-worker
source manifest and implementation digest cover the code that decides platform
qualification. The exact worker-generated refusal message is now asserted for each
direct-protocol substitution and for the changed seed, so an unrelated early refusal cannot
satisfy the test. The isolated-interpreter test sanitizes the environment, simulates WMI
failure, and still requires the qualified tag. The implementation identity remains
recomputable from the reported source manifest; the changed adapter source file hashes
change the implementation digest as designed.

### 2. Concurrent Windows materialization lock initialization race

`MaterializationStore._digest_lock` opened a per-digest lock file, checked that it was
empty, and wrote a NUL byte **before** acquiring the byte-range lock. Concurrent openers
could both observe the empty file; one then wrote byte zero while another held the
byte-range lock, producing `PermissionError: [Errno 13]` at `store.py` `os.write(...)`.
A controlled pre-fix stress run (8 threads per round) reproduced the failure on round 31;
the existing create-if-absent publication logic was not the failing step.

The lock now uses a true blocking Windows `LockFileEx` exclusive byte-range lock on byte
zero. Byte-range locking is valid beyond end-of-file, so the lock file needs no
initialization write at all; POSIX continues to use blocking `fcntl.flock`. Publication
still uses non-replacing `os.link` / `os.rename`, verifies the winner, refuses corrupt
content and quarantines under the same digest lock. The deterministic regression test
holds byte zero of a fresh empty lock with an OS lock and requires the publisher to wait
without writing or failing; corrupt/quarantine negative tests are unchanged.

### 3. xdist × opt-in squat prewarm budget

The opt-in `DYNAMISBENCH_QA_SQUAT_PARALLEL` fixture pool capped each pytest process at
`min(4, cpus)`. Under pytest-xdist that cap was multiplied per worker. The fixture now
divides the existing global budget by `PYTEST_XDIST_WORKER_COUNT` (malformed, zero or
negative counts fail closed to the conservative maximum worker divisor, one slot per
process) and keeps the default unset scheduling synchronous on demand. No defaults changed:
prewarming remains explicit opt-in and required CI does not enable xdist. When an explicit
xdist worker count itself exceeds the four-slot global budget, the fixture cannot constrain
xdist's own worker processes; it still holds prewarm to one engine process per worker. That
residual is an xdist scheduling choice, not a multiplication of the prewarm pool.

## Local qualification (Windows only)

Host: Windows 11 Pro 10.0.26300, 8 logical CPUs, CPython 3.12.13, uv 0.10.1, pytest 9.1.1,
MuJoCo 3.17.0 isolated worker. Local WSL2 was not used or claimed as hosted Linux.

Commands and results:

| Check | Result |
| --- | --- |
| `uv run ruff check .` | pass |
| `uv run ruff format --check .` | 269 files already formatted |
| `uv run pyright` | 0 errors |
| `uv run pyright -p pyrightconfig.worker.json` | 0 errors |
| `uv run python tools/mujoco_reference_authority.py --check` | `matches: true` (all six pins) |
| `uv run python tools/mujoco_dependency_closure.py --check` | `matches: true` |
| `DYNAMISBENCH_REQUIRE_MUJOCO=1 uv run pytest tests/execution/mujoco -q` | 103 passed |
| `DYNAMISBENCH_REQUIRE_MUJOCO=1 uv run pytest -q` | **2860 passed, 11 skipped** in 372.93 s |

The full serial suite used the unchanged repository test selection and assertions. Skips
are the expected host-dependent cases (Windows symlink/FIFO privileges, POSIX-only probes,
the opt-in 3-minute figure regeneration and the absent future pipeline module).

### Repeated focused stress receipts

Raw logs, JUnit XML and SHA-256 receipt files are under `raw/`.

| Receipt | Coverage | Raw outcome |
| --- | --- | --- |
| `raw/identity-authority/identity-authority.receipt.json` | platform identity + reference authority, 5 repeats | 5/5 runs; 45 passed, 5 POSIX-skipped on Windows, 0 failed |
| `raw/adversarial-direct/adversarial-direct.receipt.json` | direct-protocol semantic substitutions and changed seed, 5 repeats | 5/5 runs; 30 passed, 0 failed |
| `raw/materialization-store/materialization-store.receipt.json` | full store suite incl. concurrent materialization, empty-lock wait and three-process quarantine, 5 repeats | 5/5 runs; 75 passed, 10 platform-skipped, 0 failed |
| `raw/materialization-stress.receipt.json` | fresh workspace per round, 300 rounds × 8 barrier-synchronized publishers | 2400/2400 materializations, 0 failures, 1 distinct manifest digest, 133.0 s |
| `raw/xdist-focused/xdist-focused.receipt.json` | focused worker/CAS tests under ephemeral `pytest-xdist` `-n 4 --dist loadfile`, 3 repeats | 3/3 runs; 105 passed, 9 platform-skipped, 0 failed |
| `raw/prewarm-bounded/receipt.json` | `tests/execution/mujoco_squat` under `-n 4 --dist loadfile` with `DYNAMISBENCH_QA_SQUAT_PARALLEL=4` | 132 passed in 128.73 s; peak process-tree RSS 618.87 MiB under 2048 MiB cap; peak 18 processes |

`pytest-xdist 3.9.0` was installed only ephemerally in the local qualification virtual
environment for the xdist stress runs; it is not added to any lockfile or required CI
workflow. No retries were used to hide failures: each attempt is retained in the receipts.

## Reproduction scripts

* `analysis/repeat_pytest.py` — repeated focused pytest attempts with raw logs/JUnit and a
  JSON audit receipt.
* `analysis/stress_materialization.py` — controlled threaded materialization stress with
  barrier synchronization and failure tracebacks.
* `analysis/benchmark_prewarm.py` — samples the aggregate process-tree working set and
  enforces a predeclared RSS cap for the bounded xdist/prewarm run.

Hosted Windows/Linux qualification receipts are recorded against the final PR head in
Linear and the pull request, separate from these local Windows observations.
