"""RES-571 executable protocol: admissibility, mismatch refusals and discrepancy reports."""

from __future__ import annotations

import json

import pytest

from dynamisbench.comparison import (
    ComparisonProposal,
    ComparisonSeries,
    CompatibilityRefusalCode,
    DiscrepancyError,
    DiscrepancyRefusalCode,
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


def test_reference_proposal_is_admissible() -> None:
    decision = check_proposal(load_reference_proposal())
    assert decision.admissible is True
    assert decision.refusals == ()


def test_reference_series_reports_signed_residuals_without_tuning() -> None:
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
    assert within.report.tolerance_absolute == proposal.tolerance.absolute
    assert within.report.left_native_evidence_digest == proposal.left.native_evidence_digest
    assert within.report.right_native_evidence_digest == proposal.right.native_evidence_digest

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
    left = ComparisonSeries(quantity_id=proposal.quantity_id, t=(0.0, 0.01), values=(100.0, 200.0))
    right = ComparisonSeries(quantity_id=proposal.quantity_id, t=(0.0, 0.01), values=(99.95, 200.1))
    report = analyze_discrepancy(left=left, right=right, tolerance=tolerance, proposal=proposal)
    assert report.status == "agreement_within_declared_tolerance"
    assert report.mean_signed_residual == pytest.approx(0.025)
    assert report.max_abs_residual == pytest.approx(0.1)
    assert report.time_of_max_abs_residual_s == 0.01
    # The worst excess is at t = 0: 0.05 - 1e-3 * 100 = -0.05; t = 0.01 leaves -0.1001.
    assert report.max_tolerance_excess == pytest.approx(0.05 - 0.001 * 100.0)

    scaled = ComparisonSeries(
        quantity_id=proposal.quantity_id, t=(0.0, 0.01), values=(99.85, 200.1)
    )
    exceeded = analyze_discrepancy(left=left, right=scaled, tolerance=tolerance, proposal=proposal)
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


def test_non_comparable_quantity_refuses_series_analysis() -> None:
    base = json.loads(fixture_bytes(REFERENCE_PROPOSAL_FIXTURE))
    base["quantity_id"] = "q.comparison.muscle-activation"
    proposal = ComparisonProposal.model_validate(base)
    cases = load_reference_series_cases()
    left = ComparisonSeries(
        quantity_id=proposal.quantity_id,
        t=cases[0].left.t,
        values=cases[0].left.values,
    )
    right = ComparisonSeries(
        quantity_id=proposal.quantity_id,
        t=cases[0].right.t,
        values=cases[0].right.values,
    )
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


def test_discrepancy_analysis_refuses_mismatched_grids_and_lengths() -> None:
    proposal = load_reference_proposal()
    cases = load_reference_series_cases()
    good = cases[0]
    shifted = ComparisonSeries(
        quantity_id=good.right.quantity_id,
        t=tuple(t + 0.001 for t in good.right.t),
        values=good.right.values,
    )
    with pytest.raises(DiscrepancyError) as grid_error:
        analyze_discrepancy(
            left=good.left,
            right=shifted,
            tolerance=proposal.tolerance,
            proposal=proposal,
        )
    assert grid_error.value.code is DiscrepancyRefusalCode.GRID_MISMATCH

    shorter = ComparisonSeries(
        quantity_id=good.right.quantity_id,
        t=good.right.t[:-1],
        values=good.right.values[:-1],
    )
    with pytest.raises(DiscrepancyError) as length_error:
        analyze_discrepancy(
            left=good.left,
            right=shorter,
            tolerance=proposal.tolerance,
            proposal=proposal,
        )
    assert length_error.value.code is DiscrepancyRefusalCode.LENGTH_MISMATCH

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


def test_protocol_refuses_a_series_naming_another_quantity() -> None:
    proposal = load_reference_proposal()
    cases = load_reference_series_cases()
    other = ComparisonSeries(
        quantity_id="q.comparison.joint-angular-velocity",
        t=cases[0].left.t,
        values=cases[0].left.values,
    )
    with pytest.raises(DiscrepancyError):
        evaluate_comparison(proposal, other, cases[0].right)


def test_conditional_operation_requires_the_protocol_convergence_controls() -> None:
    protocol = comparison_protocol()
    base = json.loads(fixture_bytes(REFERENCE_PROPOSAL_FIXTURE))
    # inverse_dynamics is conditional and requires a solver-accuracy record; the reference
    # proposal only carries the forward-dynamics controls.
    base["operation"] = "inverse_dynamics"
    without_records = ComparisonProposal.model_validate(base)
    decision = check_proposal(without_records, protocol)
    assert decision.admissible is False
    assert CompatibilityRefusalCode.CONVERGENCE_MISSING in {
        refusal.code for refusal in decision.refusals
    }
