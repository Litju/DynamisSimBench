# RES-571 · Independent review record

**Reviewer:** Independent general-purpose review agent commissioned by the repository owner
(no repository edits; read-only inspection plus test/tool execution). Three review passes
were performed on the branch `res-571-comparison-protocol`. All findings were resolved
before merge; the final pass approved the code subject only to committing this record.

## Pass 1 — protocol and fixtures (commit `7c5c3c1`)

**Verdict:** APPROVE WITH CONDITIONS.

Reviewer ran `uv run --frozen pytest tests/comparison -q` (43 passed),
`uv run --frozen python tools/res571_comparison_authority.py --check` (`stale: []`), and
reviewed the protocol model, checker/analyzer, fixtures, pins, tools and tests against
Linear RES-571 acceptance.

Blocking findings:

- **B1** — the reference proposal paired `forward_dynamics` with the OpenSim
  `dynamisbench.opensim.scaling-ik` adapter whose admitted capability is analysis-only;
  adapter capability admission was not modelled or enforced.
- **B2** — the checker assumed left = MuJoCo / right = OpenSim but only checked the
  unordered engine set; swapped sides remained admissible with reversed residual sign.
- **B3** — benchmark/scenario/realization semantic identity was not enforced, and the
  canonical joint definition and per-side sign transform were not representable.
- **B4** — convergence records trusted the `passed` flag without checking
  `observed <= threshold`.

Non-blocking findings covered fixture CRLF/final-newline and stale README hashes,
operation↔quantity applicability, an undeclared orientation transform, missing series and
report provenance, missing direct-analyzer guards, a trusted frame determinant, refusal-code
hygiene, active-protocol version checking, mandatory control names hardcoded outside the
protocol, and mismatch fixture cross-triggering.

## Pass 2 — review-fix re-check (commit `614d359`)

**Verdict:** APPROVE WITH CONDITIONS.

Reviewer confirmed B1, B2 and B4 **FIXED**; B3 **PARTIAL**; N1 **PARTIAL**, N6 **PARTIAL**,
N11 **PARTIAL**; N2, N3, N4, N5, N7, N8, N9 and N10 **FIXED**. Checks: 58 tests passed,
pins matched, pyright clean, and regenerated summary/qualification evidence byte-identical.

New issues / remaining conditions:

1. Restore shared benchmark/scenario identity in the reference fixture (or justify).
2. Have the direct analyzer verify proposal admissibility and predeclared tolerance.
3. Enforce the protocol's declared 100 Hz sampling rate.
4. Commit this record and README; fix broken links and dangling wording.
5. Minor cleanup: correct series description, export new protocol classes, include
   execution fingerprints in the report, reduce fixture cross-triggering.

## Pass 3 — final verification (commit `f7b25c6`)

**Verdict:** APPROVE WITH CONDITIONS (only the administrative commit of this record).

Reviewer confirmed all five conditions **FIXED**:

- Reference proposal and pair now share benchmark/scenario identity with
  `same_definition_identity=true`; benchmark/scenario mismatch fixtures each fire one code.
- `analyze_discrepancy` calls `check_proposal`, refuses inadmissible proposals with closed
  codes, and rejects a tolerance differing from the proposal's predeclared tolerance.
- Uniform canonical sampling is checked against the quantity's declared 100 Hz rate.
- README is committed with matching pins, 59-test and 31-case figures; this record closes
  its link.
- Description corrected to 1.83e-3 rad; `AdapterAdmission` and `OperationPairRule` exported;
  report carries execution fingerprints; mismatch cross-triggering reduced to two inherent
  combinations (`same_engine_sides` also violates side order; `operation_not_comparable`
  also violates adapter admission).

Checks at `f7b25c6`: `uv run --frozen pytest tests/comparison -q` — 59 passed;
`tools/res571_comparison_authority.py --check` — `stale: []`;
`uv run --frozen pyright` — 0 errors; regenerated summary/qualification byte-identical;
31/31 mismatch cases matched; 2/2 reference series matched; no positive interchangeability
language.

Optional non-blocking notes addressed in the final commit: direct-analyzer unit-mismatch
message now only maps the proposal `tolerance.unit` refusal, and the numerical-controls
parameter wording includes "version or semantic digest".

## Claim ceiling

This review covers the comparison protocol, its executable checker/analyzer and frozen
fixtures only. It does not qualify an OpenSim runtime (RES-1006), a specific cross-engine
numerical result, empirical validation or engine interchangeability.
