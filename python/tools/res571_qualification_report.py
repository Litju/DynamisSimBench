"""Emit the bounded RES-571 protocol qualification receipt.

    uv run python tools/res571_qualification_report.py --output <receipt.json>

The receipt records the pinned protocol and fixture identities, the reference series
verdicts, the full negative mismatch matrix and structural protocol checks. It is a
protocol qualification artifact, not sealed scientific evidence and not an empirical claim.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from dynamisbench.comparison import (
    ComparisonProposal,
    check_proposal,
    comparison_protocol,
    evaluate_comparison,
    protocol_digest,
    required_controls,
)
from dynamisbench.comparison.fixtures import (
    MISMATCH_CASES_FIXTURE,
    REFERENCE_PROPOSAL_FIXTURE,
    REFERENCE_SERIES_FIXTURE,
    apply_mismatch,
    fixture_bytes,
    fixture_sha256,
    load_mismatch_cases,
    load_reference_proposal,
    load_reference_series_cases,
)
from dynamisbench.comparison.pins import (
    MISMATCH_CASES_SHA256,
    PROTOCOL_SEMANTIC_DIGEST,
    REFERENCE_PROPOSAL_SHA256,
    REFERENCE_SERIES_SHA256,
)
from dynamisbench.identity import canonical_semantic_bytes

_POSITIVE_INTERCHANGE_CLAIMS = (
    "are interchangeable",
    "engines are equivalent",
    "can be used interchangeably",
    "interchangeable with each other",
)


def build_report() -> dict[str, Any]:
    protocol = comparison_protocol()
    proposal = load_reference_proposal()
    series_cases = load_reference_series_cases()
    mismatch_cases = load_mismatch_cases()
    base = json.loads(fixture_bytes(REFERENCE_PROPOSAL_FIXTURE))
    reference_cases = []
    for case in series_cases:
        outcome = evaluate_comparison(proposal, case.left, case.right, protocol)
        if outcome.report is None:
            raise RuntimeError(f"reference series {case.case_id!r} was refused")
        reference_cases.append(
            {
                "case_id": case.case_id,
                "expected_status": case.expected_status,
                "observed_status": outcome.report.status,
                "matched": outcome.report.status == case.expected_status,
                "samples": outcome.report.samples,
                "max_abs_residual": outcome.report.max_abs_residual,
                "rms_residual": outcome.report.rms_residual,
                "mean_signed_residual": outcome.report.mean_signed_residual,
                "max_tolerance_excess": outcome.report.max_tolerance_excess,
                "tolerance_absolute": outcome.report.tolerance_absolute,
                "tolerance_relative": outcome.report.tolerance_relative,
                "left_native_evidence_digest": outcome.report.left_native_evidence_digest,
                "right_native_evidence_digest": outcome.report.right_native_evidence_digest,
            }
        )
    mismatches = []
    for case in mismatch_cases:
        mutated = ComparisonProposal.model_validate(apply_mismatch(base, case))
        decision = check_proposal(mutated, protocol)
        codes = sorted({refusal.code.value for refusal in decision.refusals})
        mismatches.append(
            {
                "case_id": case.case_id,
                "expected_code": case.expected_code.value,
                "admissible": decision.admissible,
                "observed_codes": codes,
                "matched": (not decision.admissible and case.expected_code.value in codes),
            }
        )
    text = json.dumps(protocol.model_dump(mode="json")).lower()
    positive_claim_hits = [phrase for phrase in _POSITIVE_INTERCHANGE_CLAIMS if phrase in text]
    return {
        "schema": "dynamisbench.res571.qualification/1",
        "protocol_id": protocol.protocol_id,
        "protocol_version": protocol.protocol_version,
        "protocol_digest": {"algorithm": "sha256", "hex": protocol_digest(protocol)},
        "pins": {
            "match": (
                protocol_digest(protocol) == PROTOCOL_SEMANTIC_DIGEST.hex
                and fixture_sha256(REFERENCE_PROPOSAL_FIXTURE) == REFERENCE_PROPOSAL_SHA256
                and fixture_sha256(REFERENCE_SERIES_FIXTURE) == REFERENCE_SERIES_SHA256
                and fixture_sha256(MISMATCH_CASES_FIXTURE) == MISMATCH_CASES_SHA256
            )
        },
        "structure": {
            "engine_pins": [pin.engine for pin in protocol.engines],
            "capability_rows": len(protocol.capability_matrix),
            "canonical_quantities": len(protocol.canonical_quantities),
            "comparable_quantities": sorted(
                row.quantity_id for row in protocol.canonical_quantities if row.comparable
            ),
            "non_comparable_quantities": sorted(
                row.quantity_id for row in protocol.canonical_quantities if not row.comparable
            ),
            "non_comparable_states": len(protocol.non_comparable_states),
            "required_controls": {
                operation: sorted(required_controls(operation, protocol))
                for operation in sorted(
                    {row.operation for row in protocol.capability_matrix} | {"inverse_kinematics"}
                )
            },
            "prohibited_positive_interchange_claims": positive_claim_hits,
        },
        "reference_series": reference_cases,
        "mismatch_matrix": mismatches,
        "all_mismatches_matched": all(item["matched"] for item in mismatches),
        "all_reference_series_matched": all(item["matched"] for item in reference_cases),
        "pinned": bool(
            protocol_digest(protocol) == PROTOCOL_SEMANTIC_DIGEST.hex
            and fixture_sha256(REFERENCE_PROPOSAL_FIXTURE) == REFERENCE_PROPOSAL_SHA256
            and fixture_sha256(REFERENCE_SERIES_FIXTURE) == REFERENCE_SERIES_SHA256
            and fixture_sha256(MISMATCH_CASES_FIXTURE) == MISMATCH_CASES_SHA256
        ),
        "claim_ceiling": protocol.acceptance_criteria.claim_ceiling,
        "reproduce": [
            "uv run --frozen python tools/res571_comparison_authority.py --check",
            "uv run --frozen pytest tests/comparison -q",
            "uv run --frozen python tools/res571_qualification_report.py --output "
            "../evidence/RES-571/qualification.json",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args(argv)
    report = build_report()
    if not (
        report["pins"]
        and report["all_mismatches_matched"]
        and report["all_reference_series_matched"]
        and not report["structure"]["prohibited_positive_interchange_claims"]
    ):
        print(json.dumps(report, indent=2, sort_keys=True))
        return 1
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_bytes(canonical_semantic_bytes(report) + b"\n")
    print(json.dumps({"output": str(arguments.output), "pinned": report["pinned"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
