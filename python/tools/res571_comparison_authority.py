"""Check, regenerate or summarize the RES-571 comparison protocol authority.

    uv run python tools/res571_comparison_authority.py --check
    uv run python tools/res571_comparison_authority.py --write-pins
    uv run python tools/res571_comparison_authority.py --summary pathway/to/summary.json

``--check`` recomputes the protocol semantic digest and fixture SHA-256 values and fails
when they differ from :mod:`dynamisbench.comparison.pins`. ``--write-pins`` rewrites the
pinned values in ``pins.py`` (a reviewed change). ``--summary`` writes a canonical JSON
record of the protocol, fixtures and their qualification outcome.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Final

from dynamisbench.comparison import (
    ComparisonProposal,
    comparison_protocol,
    evaluate_comparison,
    protocol_digest,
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

PINS_PATH: Final = (
    Path(__file__).resolve().parents[1] / "src" / "dynamisbench" / "comparison" / "pins.py"
)


def observed() -> dict[str, str]:
    return {
        "protocol": protocol_digest(comparison_protocol()),
        "reference_proposal": fixture_sha256(REFERENCE_PROPOSAL_FIXTURE),
        "reference_series": fixture_sha256(REFERENCE_SERIES_FIXTURE),
        "mismatch_cases": fixture_sha256(MISMATCH_CASES_FIXTURE),
    }


def pinned() -> dict[str, str]:
    return {
        "protocol": PROTOCOL_SEMANTIC_DIGEST.hex,
        "reference_proposal": REFERENCE_PROPOSAL_SHA256,
        "reference_series": REFERENCE_SERIES_SHA256,
        "mismatch_cases": MISMATCH_CASES_SHA256,
    }


def check() -> int:
    seen = observed()
    expected = pinned()
    stale = sorted(name for name in seen if seen[name] != expected.get(name))
    print(json.dumps({"observed": seen, "pinned": expected, "stale": stale}, indent=2))
    return 1 if stale else 0


def write_pins() -> int:
    seen = observed()
    text = PINS_PATH.read_text(encoding="utf-8")
    text = re.sub(
        r'(PROTOCOL_SEMANTIC_DIGEST: Final = SemanticDigest\(\s*hex=")[0-9a-f]{64}(")',
        rf"\g<1>{seen['protocol']}\g<2>",
        text,
    )
    for constant, key in (
        ("REFERENCE_PROPOSAL_SHA256", "reference_proposal"),
        ("REFERENCE_SERIES_SHA256", "reference_series"),
        ("MISMATCH_CASES_SHA256", "mismatch_cases"),
    ):
        text = re.sub(
            rf'({constant}: Final = \(?\s*")[0-9a-f]{{64}}(")',
            rf"\g<1>{seen[key]}\g<2>",
            text,
        )
    PINS_PATH.write_text(text, encoding="utf-8", newline="\n")
    print(json.dumps(seen, indent=2))
    return 0


def summary() -> dict[str, Any]:
    protocol = comparison_protocol()
    proposal = load_reference_proposal()
    series_cases = load_reference_series_cases()
    mismatch_cases = load_mismatch_cases()
    base = json.loads(fixture_bytes(REFERENCE_PROPOSAL_FIXTURE))
    series_reports = []
    for case in series_cases:
        outcome = evaluate_comparison(proposal, case.left, case.right, protocol)
        if outcome.report is None:
            raise RuntimeError(f"reference series {case.case_id!r} was refused")
        report = outcome.report.model_dump(mode="json")
        report["case_id"] = case.case_id
        report["expected_status"] = case.expected_status
        series_reports.append(report)
    mismatches = []
    for case in mismatch_cases:
        mutated = ComparisonProposal.model_validate(apply_mismatch(base, case))
        from dynamisbench.comparison import check_proposal

        decision = check_proposal(mutated, protocol)
        codes = [refusal.code.value for refusal in decision.refusals]
        mismatches.append(
            {
                "case_id": case.case_id,
                "expected_code": case.expected_code.value,
                "admissible": decision.admissible,
                "observed_codes": codes,
                "matched": (not decision.admissible and case.expected_code.value in codes),
            }
        )
    if not all(item["matched"] for item in mismatches):
        raise RuntimeError("a mismatch fixture did not trigger its expected refusal code")
    if not all(report["status"] == report["expected_status"] for report in series_reports):
        raise RuntimeError("a reference series fixture did not produce its expected status")
    return {
        "schema": "dynamisbench.res571.protocol-summary/1",
        "protocol_id": protocol.protocol_id,
        "protocol_version": protocol.protocol_version,
        "protocol_digest": {"algorithm": "sha256", "hex": protocol_digest(protocol)},
        "fixture_sha256": {
            "reference_proposal": fixture_sha256(REFERENCE_PROPOSAL_FIXTURE),
            "reference_series": fixture_sha256(REFERENCE_SERIES_FIXTURE),
            "mismatch_cases": fixture_sha256(MISMATCH_CASES_FIXTURE),
        },
        "engines": [pin.model_dump(mode="json") for pin in protocol.engines],
        "adapters": [row.model_dump(mode="json") for row in protocol.adapters],
        "capability_matrix": [
            {
                "operation": row.operation,
                "capability_family": row.capability_family,
                "mujoco": row.mujoco.value,
                "opensim_moco": row.opensim_moco.value,
                "comparison": row.comparison.value,
                "applicable_quantities": list(row.applicable_quantities),
                "mandatory_controls": list(row.mandatory_controls),
                "same_definition_identity": row.same_definition_identity,
            }
            for row in protocol.capability_matrix
        ],
        "operation_pairs": [row.model_dump(mode="json") for row in protocol.operation_pairs],
        "canonical_quantities": [
            {
                "quantity_id": row.quantity_id,
                "unit": row.unit.expression,
                "frame_id": row.frame_id,
                "comparable": row.comparable,
                "non_comparability_reason": row.non_comparability_reason,
            }
            for row in protocol.canonical_quantities
        ],
        "non_comparable_states": list(protocol.non_comparable_states),
        "reference_series_reports": series_reports,
        "mismatch_results": mismatches,
        "claim_ceiling": protocol.acceptance_criteria.claim_ceiling,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--write-pins", action="store_true")
    group.add_argument("--summary", type=Path)
    arguments = parser.parse_args(argv)
    if arguments.check:
        return check()
    if arguments.write_pins:
        return write_pins()
    payload = summary()
    arguments.summary.parent.mkdir(parents=True, exist_ok=True)
    arguments.summary.write_bytes(canonical_semantic_bytes(payload) + b"\n")
    print(json.dumps(payload["protocol_digest"], sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
