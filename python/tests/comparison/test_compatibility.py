"""RES-571 executable protocol: admissibility, mismatch refusals and discrepancy reports."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from dynamisbench.comparison import (
    ComparisonProposal,
    ComparisonSeries,
    CompatibilityRefusalCode,
    ConvergenceRecord,
    DiscrepancyError,
    DiscrepancyRefusalCode,
    FrameTransform,
    ToleranceSpec,
    analyze_discrepancy,
    check_proposal,
    comparison_protocol,
    evaluate_comparison,
)
from dynamisbench.comparison.fixtures import (
    REFERENCE_PROPOSAL_FIXTURE,
    MismatchCase,
    apply_mismatch,
    fixture_bytes,
    load_mismatch_cases,
    load_reference_proposal,
    load_reference_series_cases,
)


def _series(
    proposal: ComparisonProposal, side: str, t: tuple[float, ...], values: tuple[float, ...]
) -> ComparisonSeries:
    chosen = proposal.left if side == "left" else proposal.right
    return ComparisonSeries(
        quantity_id=proposal.quantity_id,
        t=t,
        values=values,
        sample_period_s=0.01,
        mapping=chosen.mapping,
        source_native_evidence_digest=chosen.native_evidence_digest,
    )


def test_reference_proposal_is_admissible() -> None:
    decision = check_proposal(load_reference_proposal())
    assert decision.admissible is True
    assert decision.refusals == ()


def test_reference_series_reports_signed_residuals_and_provenance_without_tuning() -> None:
    proposal = load_reference_proposal()
    cases = {case.case_id: case for case in load_reference_series_cases()}
    within = evaluate_comparison(
        proposal, cases["within_tolerance"].left, cases["within_tolerance"].right
    )
    assert within.decision.admissible is True
    assert within.report is not None
    assert within.report.status == "agreement_within_declared_tolerance"
    assert within.report.max_tolerance_excess <= 0.0
    assert within.report.max_abs_residual == pytest.approx(0.0001206472, abs=1e-12)
    assert within.report.samples == 21
    assert within.report.sample_period_s == 0.01
    assert within.report.tolerance_absolute == proposal.tolerance.absolute
    assert within.report.left_native_evidence_digest == proposal.left.native_evidence_digest
    assert within.report.right_native_evidence_digest == proposal.right.native_evidence_digest
    assert within.report.left_operation == "forward_dynamics"
    assert within.report.right_operation == "inverse_kinematics"
    assert within.report.left_implementation_digest == proposal.left.implementation_digest
    assert within.report.right_implementation_digest == proposal.right.implementation_digest
    assert within.report.left_scenario_semantic_digest == proposal.left.scenario_semantic_digest
    assert within.report.right_realization_semantic_digest == (
        proposal.right.realization_semantic_digest
    )
    assert within.report.canonical_source == "joint.knee-flexion-left"
    assert within.report.left_sign_transform == "identity"
    assert within.report.right_sign_transform == "negate"
    assert within.report.left_execution_fingerprint == proposal.left.execution_fingerprint
    assert within.report.right_execution_fingerprint == proposal.right.execution_fingerprint
    assert within.report.convergence_records == proposal.convergence_records
    assert within.report.claim_ceiling == comparison_protocol().acceptance_criteria.claim_ceiling

    exceeds = evaluate_comparison(
        proposal, cases["exceeds_tolerance"].left, cases["exceeds_tolerance"].right
    )
    assert exceeds.decision.admissible is True
    assert exceeds.report is not None
    assert exceeds.report.status == "discrepancy_observed"
    assert exceeds.report.max_tolerance_excess > 0.0
    assert exceeds.report.max_abs_residual == pytest.approx(0.0018332457, abs=1e-12)
    # The report keeps the predeclared tolerance and justification unchanged.
    assert exceeds.report.tolerance_absolute == 0.001
    assert exceeds.report.tolerance_absolute == proposal.tolerance.absolute
    assert exceeds.report.tolerance_justification == proposal.tolerance.justification
    assert exceeds.report.mean_signed_residual == pytest.approx(
        sum(
            b - a
            for a, b in zip(
                cases["exceeds_tolerance"].left.values,
                cases["exceeds_tolerance"].right.values,
                strict=True,
            )
        )
        / 21
    )
    assert exceeds.report.rms_residual > 0.0


def test_signed_residual_is_right_minus_left_and_relative_tolerance_uses_maximum() -> None:
    proposal = load_reference_proposal()
    tolerance = ToleranceSpec(
        absolute=0.0,
        relative=1e-3,
        unit="1",
        justification="Relative fixture tolerance for the signed residual check.",
        declared_before_observation=True,
    )
    changed = proposal.model_copy(update={"tolerance": tolerance})
    left = _series(changed, "left", (0.0, 0.01), (100.0, 200.0))
    right = _series(changed, "right", (0.0, 0.01), (99.95, 200.1))
    report = analyze_discrepancy(left=left, right=right, tolerance=tolerance, proposal=changed)
    assert report.status == "agreement_within_declared_tolerance"
    assert report.mean_signed_residual == pytest.approx(0.025)
    assert report.max_abs_residual == pytest.approx(0.1)
    assert report.time_of_max_abs_residual_s == 0.01
    # The worst excess is at t = 0: 0.05 - 1e-3 * 100 = -0.05; t = 0.01 leaves -0.1001.
    assert report.max_tolerance_excess == pytest.approx(0.05 - 0.001 * 100.0)

    scaled = _series(changed, "right", (0.0, 0.01), (99.85, 200.1))
    exceeded = analyze_discrepancy(left=left, right=scaled, tolerance=tolerance, proposal=changed)
    assert exceeded.status == "discrepancy_observed"
    assert exceeded.max_tolerance_excess == pytest.approx(0.15 - 0.001 * 100.0)


@pytest.mark.parametrize(
    "case",
    load_mismatch_cases(),
    ids=lambda case: case.case_id,
)
def test_negative_mismatch_fixtures_are_refused_with_their_closed_code(case: MismatchCase) -> None:
    base = json.loads(fixture_bytes(REFERENCE_PROPOSAL_FIXTURE))
    document = apply_mismatch(base, case)
    proposal = ComparisonProposal.model_validate(document)
    decision = check_proposal(proposal)
    assert decision.admissible is False
    assert decision.refusals
    codes = {refusal.code for refusal in decision.refusals}
    assert case.expected_code in codes
    assert all(refusal.message for refusal in decision.refusals)


def test_reversed_sides_are_refused_with_the_side_order_code() -> None:
    base = json.loads(fixture_bytes(REFERENCE_PROPOSAL_FIXTURE))
    case = next(item for item in load_mismatch_cases() if item.case_id == "side_order_invalid")
    proposal = ComparisonProposal.model_validate(apply_mismatch(base, case))
    decision = check_proposal(proposal)
    assert {refusal.code for refusal in decision.refusals} == {
        CompatibilityRefusalCode.SIDE_ORDER_INVALID
    }


def test_incoherent_convergence_record_is_rejected_by_validation() -> None:
    with pytest.raises(ValidationError, match="disagrees"):
        ConvergenceRecord(
            side="left",
            control="solver-accuracy",
            observed=1.0,
            threshold=0.0001,
            passed=True,
            detail="A passing flag cannot mask an observed value above its threshold.",
        )


def test_reflection_frame_transform_is_rejected_despite_declared_determinant() -> None:
    with pytest.raises(ValidationError, match="determinant"):
        FrameTransform(
            transform_id="reflection",
            version="1.0.0",
            source_frame="source",
            target_frame="target",
            matrix=((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
            determinant=1.0,
            summary="An orientation-reversing reflection must be refused.",
        )


def test_non_comparable_quantity_refuses_series_analysis() -> None:
    base = json.loads(fixture_bytes(REFERENCE_PROPOSAL_FIXTURE))
    base["quantity_id"] = "q.comparison.muscle-activation"
    proposal = ComparisonProposal.model_validate(base)
    cases = load_reference_series_cases()
    left = cases[0].left.model_copy(update={"quantity_id": proposal.quantity_id})
    right = cases[0].right.model_copy(update={"quantity_id": proposal.quantity_id})
    outcome = evaluate_comparison(proposal, left, right)
    assert outcome.decision.admissible is False
    assert outcome.report is None
    assert CompatibilityRefusalCode.QUANTITY_NOT_COMPARABLE in {
        refusal.code for refusal in outcome.decision.refusals
    }


def test_world_frame_quantity_requires_the_declared_transform() -> None:
    base = json.loads(fixture_bytes(REFERENCE_PROPOSAL_FIXTURE))
    base["quantity_id"] = "q.comparison.segment-origin-position"
    base["tolerance"]["unit"] = "m"
    for side in ("left", "right"):
        base[side]["mapping"].update(
            {
                "unit": "m",
                "frame_id": "world",
                "sign_convention": "along the positive canonical world axis",
                "transform": "world-frame-map@1.0.0",
                "canonical_source": "body.thigh.origin",
            }
        )
    without = ComparisonProposal.model_validate(base)
    refused = check_proposal(without)
    assert refused.admissible is False
    assert CompatibilityRefusalCode.FRAME_TRANSFORM_MISSING in {
        refusal.code for refusal in refused.refusals
    }
    base["frame_transform_id"] = "world-frame-map"
    accepted = check_proposal(ComparisonProposal.model_validate(base))
    assert accepted.admissible is True


def test_discrepancy_analysis_refuses_mismatched_grids_lengths_and_provenance() -> None:
    proposal = load_reference_proposal()
    cases = load_reference_series_cases()
    good = cases[0]
    shifted = good.right.model_copy(update={"t": tuple(t + 0.001 for t in good.right.t)})
    with pytest.raises(DiscrepancyError) as grid_error:
        analyze_discrepancy(
            left=good.left,
            right=shifted,
            tolerance=proposal.tolerance,
            proposal=proposal,
        )
    assert grid_error.value.code is DiscrepancyRefusalCode.GRID_MISMATCH

    shorter = good.right.model_copy(
        update={"t": good.right.t[:-1], "values": good.right.values[:-1]}
    )
    with pytest.raises(DiscrepancyError) as length_error:
        analyze_discrepancy(
            left=good.left,
            right=shorter,
            tolerance=proposal.tolerance,
            proposal=proposal,
        )
    assert length_error.value.code is DiscrepancyRefusalCode.LENGTH_MISMATCH

    nonuniform = good.right.model_copy(update={"t": (0.0, 0.02, *good.right.t[2:])})
    with pytest.raises(DiscrepancyError) as uniform_error:
        analyze_discrepancy(
            left=good.left,
            right=nonuniform,
            tolerance=proposal.tolerance,
            proposal=proposal,
        )
    assert uniform_error.value.code is DiscrepancyRefusalCode.GRID_MISMATCH

    wrong_unit = ToleranceSpec(
        absolute=0.001,
        relative=0.0,
        unit="m",
        justification="Wrong-unit tolerance must be refused, not converted.",
        declared_before_observation=True,
    )
    with pytest.raises(DiscrepancyError) as unit_error:
        analyze_discrepancy(
            left=good.left,
            right=good.right,
            tolerance=wrong_unit,
            proposal=proposal,
        )
    assert unit_error.value.code is DiscrepancyRefusalCode.TOLERANCE_UNIT_MISMATCH

    late_tolerance = proposal.tolerance.model_copy(update={"declared_before_observation": False})
    late_proposal = proposal.model_copy(update={"tolerance": late_tolerance})
    with pytest.raises(DiscrepancyError) as late_error:
        analyze_discrepancy(
            left=good.left,
            right=good.right,
            tolerance=late_tolerance,
            proposal=late_proposal,
        )
    assert late_error.value.code is DiscrepancyRefusalCode.TOLERANCE_NOT_PREDECLARED

    different_tolerance = proposal.tolerance.model_copy(update={"absolute": 0.002})
    with pytest.raises(DiscrepancyError) as mismatch_error:
        analyze_discrepancy(
            left=good.left,
            right=good.right,
            tolerance=different_tolerance,
            proposal=proposal,
        )
    assert mismatch_error.value.code is DiscrepancyRefusalCode.TOLERANCE_MISMATCH

    slow = _series(proposal, "right", (0.0, 0.02), (0.4, 0.4))
    with pytest.raises(DiscrepancyError) as rate_error:
        analyze_discrepancy(
            left=good.left,
            right=slow,
            tolerance=proposal.tolerance,
            proposal=proposal,
        )
    assert rate_error.value.code is DiscrepancyRefusalCode.GRID_MISMATCH

    swapped_mapping = good.right.model_copy(update={"mapping": proposal.left.mapping})
    with pytest.raises(DiscrepancyError) as provenance_error:
        analyze_discrepancy(
            left=good.left,
            right=swapped_mapping,
            tolerance=proposal.tolerance,
            proposal=proposal,
        )
    assert provenance_error.value.code is DiscrepancyRefusalCode.PROVENANCE_MISMATCH


def test_direct_analyzer_refuses_an_inadmissible_proposal() -> None:
    base = json.loads(fixture_bytes(REFERENCE_PROPOSAL_FIXTURE))
    case = next(item for item in load_mismatch_cases() if item.case_id == "side_order_invalid")
    reversed_proposal = ComparisonProposal.model_validate(apply_mismatch(base, case))
    cases = load_reference_series_cases()
    with pytest.raises(DiscrepancyError) as reversed_error:
        analyze_discrepancy(
            left=cases[0].left,
            right=cases[0].right,
            tolerance=reversed_proposal.tolerance,
            proposal=reversed_proposal,
        )
    assert reversed_error.value.code is DiscrepancyRefusalCode.PROPOSAL_NOT_ADMISSIBLE

    base["quantity_id"] = "q.comparison.muscle-activation"
    non_comparable = ComparisonProposal.model_validate(base)
    with pytest.raises(DiscrepancyError) as quantity_error:
        analyze_discrepancy(
            left=cases[0].left,
            right=cases[0].right,
            tolerance=non_comparable.tolerance,
            proposal=non_comparable,
        )
    assert quantity_error.value.code is DiscrepancyRefusalCode.QUANTITY_NOT_COMPARABLE


def test_protocol_refuses_a_series_naming_another_quantity() -> None:
    proposal = load_reference_proposal()
    cases = load_reference_series_cases()
    other = cases[0].left.model_copy(update={"quantity_id": "q.comparison.joint-angular-velocity"})
    with pytest.raises(DiscrepancyError) as error:
        evaluate_comparison(proposal, other, cases[0].right)
    assert error.value.code is DiscrepancyRefusalCode.QUANTITY_MISMATCH


def test_empty_and_nonfinite_series_are_refused_with_closed_codes() -> None:
    proposal = load_reference_proposal()
    cases = load_reference_series_cases()
    good = cases[0]
    empty = ComparisonSeries.model_construct(
        quantity_id=good.right.quantity_id,
        t=(),
        values=(),
        sample_period_s=0.01,
        mapping=good.right.mapping,
        source_native_evidence_digest=good.right.source_native_evidence_digest,
    )
    with pytest.raises(DiscrepancyError) as empty_error:
        analyze_discrepancy(
            left=good.left, right=empty, tolerance=proposal.tolerance, proposal=proposal
        )
    assert empty_error.value.code is DiscrepancyRefusalCode.EMPTY_SERIES
    nonfinite = ComparisonSeries.model_construct(
        quantity_id=good.right.quantity_id,
        t=good.right.t,
        values=(float("nan"), *good.right.values[1:]),
        sample_period_s=0.01,
        mapping=good.right.mapping,
        source_native_evidence_digest=good.right.source_native_evidence_digest,
    )
    with pytest.raises(DiscrepancyError) as finite_error:
        analyze_discrepancy(
            left=good.left, right=nonfinite, tolerance=proposal.tolerance, proposal=proposal
        )
    assert finite_error.value.code is DiscrepancyRefusalCode.NONFINITE_VALUE


def test_conditional_operation_pair_requires_each_side_convergence_controls() -> None:
    protocol = comparison_protocol()
    base = json.loads(fixture_bytes(REFERENCE_PROPOSAL_FIXTURE))
    without_right_accuracy = [
        record for record in base["convergence_records"] if record["control"] != "solver-accuracy"
    ]
    base["convergence_records"] = without_right_accuracy
    incomplete = ComparisonProposal.model_validate(base)
    decision = check_proposal(incomplete, protocol)
    assert decision.admissible is False
    assert CompatibilityRefusalCode.CONVERGENCE_MISSING in {
        refusal.code for refusal in decision.refusals
    }
