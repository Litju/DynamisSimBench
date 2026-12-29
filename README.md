# DynamisSimBench

DynamisSimBench is a local-first scientific workbench for verification, validation,
uncertainty quantification (VVUQ), benchmarking, and reproducible comparison of
computational human-movement models, simulator realizations, controllers, and
complete systems.

## Open the Windows workbench

With Git, uv, Node.js, pnpm, Rust, Microsoft C++ build tools and WebView2 installed,
double-click **Start-DynamisSimBench.cmd** in this checkout. The launcher synchronizes
the locked Python and JavaScript dependencies and starts Tauri in development mode.
Leave the console open while working. The first build downloads dependencies and
compiles the desktop shell. Port 5173 must be available.

To create an empty project from the repository root, run
`uv run --project python --frozen dbench workspace init "C:\Projects\MyStudy"`.
Use its `source` and `evidence` subdirectories as the two roots. Existing
files are preserved. Recent successful workspaces appear in Overview while
their discovery data remains in the session cache.

Wait for **Ready**. Choose **Open the laboratory** to replay packaged diagnostics,
or enter the existing source and evidence directories under **Open workspace**.
Use the Explorer to filter by identifier or path, narrow the list to invalid
artifacts, and inspect a source. Filtering leaves the current inspection in place.
The desktop shell supervises the API. Opening the Vite URL in a browser alone
does not establish a session.

This is a source-checkout launcher. Standalone distribution still requires a
packaged API sidecar and release qualification.

## Compare revisions and run a study

Open each local workspace, then choose **Experiments**. Select a workspace
and study in each card. Preview A before editing the source if both versions
share a directory. Preview B to inspect the definition changes, versions,
semantic identities and any comparison restrictions. External model assets
require their declared SHA-256 digests and matching bytes.

Enter one factor per line in canonical units, for example
`f.squat.integration-timestep=0.001,0.0005`. Preview shows the ordered
instances, replicas, seeds, fingerprints and exclusions. A single card
suffices for a sweep. Only admitted local instances can be queued. Cancel
or retry individual cases from the register. Export the register before
closing the session to retain the operational history, including cancellations
before launch. Completed sealed runs remain in the evidence workspace.

Choose two verified runs in **Compare sealed runs**. The scenes and plots
share the timeline. Residuals are B minus A on identical canonical samples.
Use **Save comparison manifest** and **Save comparison report** for paired
findings. The top-level **Manifest** and **Report** export the study plan
and attempt register separately.

See [reproduction instructions and scientific scope](evidence/RES-963/README.md)
for clean-session verification.

## Trace a numerical finding to a CSV cell

Open **Modules → External results** and select one recording. Expand a
numerical finding that lists a first affected data row, then choose
**Inspect row**. The table opens the relevant page and focuses the affected
cell. The plot cursor moves to that same row, revealing the signal if hidden.
Zoom resets only when the row falls outside the current time range.

Row numbers start at 1 after the header. For checks on adjacent times the
link selects the later row. For repeated timestamps it selects the first
repeat in file order, even if the original timestamp is several rows earlier.
The diagnostic counts still cover the entire admitted recording.

## Inspect and compare recordings

- Press **Ctrl+K** to search available commands. Use the arrow keys and Enter to navigate.
- Select sources in Explorer to keep multiple inspections open. Use the tab close buttons to remove them. Drag a pane divider or focus it and use the arrow keys. Double-click a divider to restore its size.
- In **Analysis → Signal review**, select a channel and click the plot to position the clock. Set the start and end at two different samples. Min and Max move the clock to the first occurrence of each extreme.
- Pick another packaged recording to compare samples. The comparison requires matching timestamp arrays. A positive residual means the primary value exceeds the comparison value. The two curves use the full time axis. The statistics and CSV use the selected interval.
- Export the CSV for numeric work and the JSON report for recording identities, methods, descriptive statistics and full-recording checks. Both are derived diagnostics. Neither export is a sealed evidence bundle.

## Inspect differences between external recordings

In **Modules → External results**, select A as the baseline and B as the
comparison. Confirm the time origin, quantity, scale and frame only if you
know they agree. For each selected channel, **Largest differences in view**
shows the signed B − A at the greatest absolute difference. For example,
A = 5 m and B = 2 m gives −3 m. **Inspect sample** moves the shared cursor
to that time and shows both original row numbers. Ties use the earliest time.

Zoom to restrict the search. The denominator counts distinct visible timestamps
across both files. Each excluded timestamp counts once, in order of precedence:
unmatched time, missing value, nonfinite value or subtraction overflow.
There is no interpolation. An interval with no usable pairs has no maximum.
These are observed differences between recordings. Establishing their cause
or assessing a model requires additional evidence.

## Compile a parameter sweep

From the Python project directory, run this PowerShell example against the checked-in study.

```powershell
$d = "tests/fixtures/m1_qualification"
uv run --frozen dbench plan compile --study "$d/study.json" `
  --benchmark "$d/benchmark.json" --realization "$d/realization.json" `
  --sut "$d/sut.json" --environment "$d/environment.json" `
  --sweep "f.m1.stiffness=0.9,1,1.1"
```

Three stiffness levels and two study replicates produce six planned runs. Supply one
`--sweep` per varied factor in canonical units. The compiler crosses the axes,
sorts their levels, and checks the resulting cases against the study. It rejects
duplicates, nonfinite levels, mixing explicit case files with a grid, and grids above
4,096 cases before replication. Planning does not launch a worker.

## Desktop session security

The shell restricts WebView navigation to the workbench origin for the current
launch mode. The bundled page policy permits local scripts and blocks inline
JavaScript, evaluation, frames, plugins and form submissions. Inline styles
support React layout and plots. Local fonts and in-memory images support the
laboratory. Development adds the Vite origin, its refresh socket and a hash of
the installed React refresh preamble. Run development only with a trusted
checkout and trusted local server.

Before readiness the static connection policy admits IPv4 loopback ports
because the OS allocates the API port at launch. Before publishing a ready
client the page adds a second policy restricted to the announced endpoint and
Tauri IPC, plus development origins in Vite. When the port changes, the workbench
clears its session cache and reloads the current route. The new document asks
the shell for a fresh session and pins the replacement port. API requests refuse
redirects. The lifecycle event carries no token.
The credential remains in memory and is never needed in a URL or a report.

These controls limit injected markup and accidental network requests. Code
already executing as a trusted application script could still use the session.
Treat workspace content as data. Keep the event-only capability grants narrow.
The browser tests exercise policy enforcement and the real secured API through
a test bridge. Native WebView2 policy delivery, navigation, lifecycle and
packaged startup require separate Windows qualification before release.

## Authority

This repository is **not** the architectural authority. The living authority is the
Linear project **P-RES-35 — DynamisSimBench**:

* Architecture & System Design
* Architecture Decision Register (ADR-001 … ADR-025)
* Locked Tech Stack & Product Runtime
* Engine, SUT & Execution Contracts
* Evidence & Provenance Model
* VVUQ Workflow & Scientific Lifecycle
* Roadmap, Issue Decomposition & Delivery Governance
* Methodological References & Research Basis

Implementation follows that authority. Never treat README text, code comments, or
generated documents as a substitute for it. When implementation contradicts an
accepted decision, stop and amend the decision explicitly — see
[CONTRIBUTING.md](CONTRIBUTING.md).

Repository identity: `Litju/DynamisSimBench`. The internal package, API and storage identifiers retain their existing names.

## Platform

Windows x86-64 is the authoritative development, desktop-product, and primary local
execution platform (ADR-023, ADR-012). Linux is a required portability and CI
qualification target.

Windows and Linux environments are never shared: `.venv`, `node_modules`, Cargo
build artifacts, and simulator environments must not be reused across the two.

## Repository layout

```text
python/          Python distribution `dynamisbench`, CLI `dbench`, quality config
  src/dynamisbench/
    domain/spec  planning  execution  adapters
    normalization  evaluation  evidence  query  api
  tests/
apps/workbench/  React 19 + TypeScript + Vite 8 workbench shell (session, typed /api/v1 client, routing)
apps/desktop/    Tauri 2 thin desktop shell (Rust)
.github/         CI quality gates on Windows and Linux
```

Python module boundaries mirror the bounded modules of the architecture authority.
They are created empty in DB-1.1 (RES-227); each carries a docstring stating what it
will own. Scientific implementation begins in DB-1.2 (RES-228).

## Bootstrap on Windows (PowerShell)

```powershell
# Python 3.12 toolchain and locked virtual environment
uv python install 3.12
Push-Location python
uv sync --frozen
Pop-Location

# Python quality gates
Push-Location python
uv sync --frozen
# The MuJoCo adapter runs in a separate locked scientific environment (ADR-018).
uv sync --frozen --project worker-mujoco
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pyright -p pyrightconfig.worker.json
$env:DYNAMISBENCH_MUJOCO_PYTHON = (Resolve-Path .\worker-mujoco\.venv\Scripts\python.exe)
$env:DYNAMISBENCH_REQUIRE_MUJOCO = "1"
uv run pytest
Pop-Location

# Frontend toolchain and quality gates
corepack enable
pnpm install --frozen-lockfile
pnpm run typecheck
pnpm run test
pnpm run build

# Browser-grade end-to-end gate (production routes, real secured sidecar)
pnpm --filter @dynamisbench/workbench exec playwright install chromium
pnpm --filter @dynamisbench/workbench run test:e2e

# Tauri desktop shell with supervised local API
cargo build --locked --manifest-path apps/desktop/src-tauri/Cargo.toml
```

`pnpm --filter @dynamisbench/desktop run dev` starts the desktop shell against the
Vite dev server. Bundling and packaging are deferred to the packaging gate that the
locked tech stack schedules before v0.1.

## CI

`.github/workflows/quality.yml` is the only qualification workflow (ADR-025). Every
gate runs on both explicit GitHub-hosted images, `windows-2025` and `ubuntu-24.04`:

| Job | Gate |
| --- | --- |
| `platform-identity` | runner image, OS/architecture, commit, and resolved Python/uv/Node/pnpm/Rust/Cargo versions, published as a run artifact |
| `python` | locked `uv sync`, isolated MuJoCo worker environment, Ruff lint + format, both Pyright configurations, pytest with the `ci` Hypothesis profile and the real MuJoCo adapter regressions |
| `frontend` | locked `pnpm install`, `tsc --noEmit`, Vitest, Vite build, pinned Chromium Playwright against a real secured sidecar |
| `desktop` | Rust toolchain, Tauri Linux system deps, workbench build, `cargo build --locked` |

Those four jobs on both images are the eight required ADR-025 qualification gates. The
`python` job additionally publishes the Windows and Linux MuJoCo numerical qualification
receipts, and the separate `mujoco-receipt-comparison` job compares them. That comparison is
deliberately not one of the eight gates and cannot weaken them.

Hosted runs are authoritative for portable software claims: repository code and
deterministic behaviour, canonical identity, CLI/API/frontend behaviour, and desktop
compilation. A claim that genuinely needs hardware, an accelerator, a proprietary or
simulator installation, or an exact declared host requires a purpose-built runner and
says so in its own issue; an unavailable one blocks only that claim.

## Scope of the current baseline

The scientific core — canonical identity, validated domain specs, deterministic
`StudyPlan`/`RunSpec` compilation, workspace, and sealed evidence — plus the
engine-independent execution boundary (versioned worker protocol, fail-closed capability
preflight, isolated subprocess supervision with bounded IPC/logging, timeout, cancellation
and reaping) and the local application boundary (`/api/v1` plus the session-secured
loopback sidecar) exist and are qualified, as does the workbench foundation that consumes
them (volatile desktop session boundary, typed `/api/v1` client, TanStack Query server
state, code-based routes).

The desktop opens source definitions through the session-secured local API.
Explorer counts reflect the last successful reads. Select a definition and use
**Re-read** after editing it externally. A schema-valid definition has passed
the application's structural and domain checks. Scientific validation requires
separate evidence. Use the arrow keys, Home or End to move through Explorer,
then Enter or Space to inspect the focused definition.

RES-550 adds the first real simulator execution: a fixed, self-contained MuJoCo planar
pendulum reference adapter in `python/src/dynamisbench/adapters/mujoco`, run only in the
separate locked environment defined by `python/worker-mujoco`. It advertises only
`forward_dynamics`, is admitted through the accepted `RunSpec → preflight → supervisor`
boundary, and emits a bounded native diagnostic that is not sealed native evidence.
Execution-time engine-version admission supports exact, not-equal and ordered Semantic
Versioning clauses; the `compatible` comparator has no accepted authority definition and is
refused rather than guessed.

The worker is bound to the **exact semantics** of the reference experiment, not only its
identifiers and versions. The reviewed benchmark, scenario, realization, system-under-test
and platform-environment semantic digests are pinned in
`python/src/dynamisbench/adapters/mujoco/reference.py`; their canonical source is
`reference_case.py`, and `tools/mujoco_reference_authority.py --check` reproduces them. The
worker compares every request against those constants before it loads or advances physics, so
a definition that keeps its ID and version but changes duration, initial conditions, solver
configuration, asset digest, SUT or environment content is refused. The accepted seed, factor
target and value, outcomes and capabilities are checked explicitly too.

The adapter implementation identity also binds the **installed dependency closure**. The
reviewed `worker-mujoco/uv.lock` hash and exact package versions are pinned in
`dependencies.py`; the worker verifies the installed distribution versions at runtime and
folds the closure into the existing `implementation_digest` (no new protocol field). The
lockfile hash is attested by the repository/CI, not proven by the runtime check, and wheel
file bytes are not authenticated — see that module for the exact limitation.

`tools/mujoco_qualification_receipt.py` emits one bounded CI qualification receipt per
platform. A receipt is a numerical solution-verification artifact, **not** `native/`,
`canonical/`, `assessment.json` or sealed scientific evidence. `tools/mujoco_receipt_compare.py`
independently checks identity consistency, numerical tolerance compliance and unexpected
platform divergence; it does not require bitwise cross-platform equality.

### Simulation and evidence in DynamisSimBench

The launcher synchronizes the locked API and the separate, locked MuJoCo worker.
To create a new squat workspace, run the following from the repository root with
a fresh directory.

```powershell
uv run --project python --frozen python/tools/mujoco_squat_authority.py --workspace C:\Projects\SquatStudy
```

Open its source and evidence directories. Choose **Study & Runs**, select the
admitted configuration and run **Preflight**. Check the identities and limits,
then choose **Execute run**. Changing a factor requires a fresh preflight.
**Cancel** requests a stop. Preparing a protected runtime can take several
minutes, including after a cancellation request. Wait for the terminal state.

Open **Evidence** to inspect the seals, provenance, independent checks, reported
metric and canonical left knee flexion samples. **Play** reopens a verified
trajectory in the interactive laboratory. Sealed failures and rejected results
are not playable. The packaged recordings are separately pinned diagnostics
and can also be opened without a workspace.

This release of the source workbench does not establish empirical validation,
generic model execution, OpenSim support or a public installer. See the
[interface and qualification notes](evidence/RES-547/README.md).
