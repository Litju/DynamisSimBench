"""RES-571 comparison protocol: pins, capability matrix, mappings and claim ceiling."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from dynamisbench.comparison import (
    PROTOCOL_ID,
    PROTOCOL_VERSION,
    CapabilityStatus,
    ComparisonClassification,
    ComparisonProtocol,
    comparison_protocol,
    protocol_digest,
    required_controls,
)
from dynamisbench.comparison.fixtures import (
    MISMATCH_CASES_FIXTURE,
    REFERENCE_PROPOSAL_FIXTURE,
    REFERENCE_SERIES_FIXTURE,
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

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_protocol_pins_match_the_reviewed_meaning_and_fixtures() -> None:
    protocol = comparison_protocol()
    assert protocol.protocol_id == PROTOCOL_ID
    assert protocol.protocol_version == PROTOCOL_VERSION
    assert protocol_digest(protocol) == PROTOCOL_SEMANTIC_DIGEST.hex
    assert fixture_sha256(REFERENCE_PROPOSAL_FIXTURE) == REFERENCE_PROPOSAL_SHA256
    assert fixture_sha256(REFERENCE_SERIES_FIXTURE) == REFERENCE_SERIES_SHA256
    assert fixture_sha256(MISMATCH_CASES_FIXTURE) == MISMATCH_CASES_SHA256


def test_protocol_declares_both_version_pinned_engines() -> None:
    engines = {pin.engine: pin for pin in comparison_protocol().engines}
    assert set(engines) == {"mujoco", "opensim"}
    assert engines["mujoco"].engine_version == "3.17.0"
    assert engines["mujoco"].adapter_id == "dynamisbench.mujoco.squat"
    assert engines["opensim"].engine_version == "4.6"
    assert engines["opensim"].adapter_id == "dynamisbench.opensim.scaling-ik"
    assert "Moco" in engines["opensim"].component
    for pin in engines.values():
        assert pin.license
        assert "implementation digest" in pin.identity_binding


def test_capability_matrix_covers_the_required_operations_and_boundaries() -> None:
    protocol = comparison_protocol()
    rows = {row.operation: row for row in protocol.capability_matrix}
    assert {
        "forward_dynamics",
        "actuation_torque",
        "muscle_models",
        "contacts",
        "model_scaling",
        "inverse_kinematics",
        "inverse_dynamics",
        "trajectory_optimization",
        "native_state_vector",
    } <= set(rows)
    assert rows["forward_dynamics"].comparison is ComparisonClassification.CONDITIONAL
    assert rows["forward_dynamics"].matching_requirements
    assert rows["muscle_models"].comparison is ComparisonClassification.NOT_COMPARABLE
    assert rows["muscle_models"].mujoco is CapabilityStatus.NOT_SUPPORTED
    assert rows["trajectory_optimization"].comparison is ComparisonClassification.NOT_COMPARABLE
    assert rows["native_state_vector"].comparison is ComparisonClassification.NOT_COMPARABLE
    assert rows["model_scaling"].comparison is ComparisonClassification.NOT_COMPARABLE
    assert rows["inverse_kinematics"].opensim_moco is CapabilityStatus.SUPPORTED
    assert rows["inverse_kinematics"].mujoco is CapabilityStatus.NOT_SUPPORTED
    # Admitted adapter capability is distinguished from engine capability.
    assert rows["forward_dynamics"].opensim_moco_notes
    assert "not admitted" in rows["forward_dynamics"].opensim_moco_notes
    assert rows["forward_dynamics"].applicable_quantities
    assert rows["forward_dynamics"].mandatory_controls == (
        "timestep-refinement",
        "solver-convergence",
    )
    assert rows["inverse_kinematics"].mandatory_controls == ("solver-accuracy",)


def test_adapter_admissions_and_operation_pairs_are_version_pinned() -> None:
    protocol = comparison_protocol()
    adapters = {row.adapter_id: row for row in protocol.adapters}
    assert set(adapters) == {
        "dynamisbench.mujoco.squat",
        "dynamisbench.opensim.scaling-ik",
    }
    assert adapters["dynamisbench.mujoco.squat"].admitted_operations == ("forward_dynamics",)
    assert set(adapters["dynamisbench.opensim.scaling-ik"].admitted_operations) == {
        "model_scaling",
        "inverse_kinematics",
    }
    for pin in protocol.engines:
        matched = adapters[pin.adapter_id]
        assert matched.adapter_version == pin.adapter_version
    pair = protocol.operation_pairs[0]
    assert pair.pair_id == "pair.forward-dynamics-vs-inverse-kinematics"
    assert pair.mujoco_operation == "forward_dynamics"
    assert pair.opensim_moco_operation == "inverse_kinematics"
    assert pair.classification is ComparisonClassification.CONDITIONAL
    assert pair.same_definition_identity is True
    assert pair.applicable_quantities
    assert pair.matching_requirements
    assert pair.claim_note


def test_protocol_refuses_unknown_adapter_or_pair_operation() -> None:
    payload = comparison_protocol().model_dump(mode="json")
    payload["adapters"][0]["admitted_operations"] = ("unknown_operation",)
    with pytest.raises(ValidationError, match="unknown operations"):
        ComparisonProtocol.model_validate(payload)
    payload = comparison_protocol().model_dump(mode="json")
    payload["operation_pairs"][0]["mujoco_operation"] = "unknown_operation"
    with pytest.raises(ValidationError, match="unknown MuJoCo operation"):
        ComparisonProtocol.model_validate(payload)


def test_canonical_quantities_declare_units_frames_signs_and_comparability() -> None:
    quantities = {row.quantity_id: row for row in comparison_protocol().canonical_quantities}
    angle = quantities["q.comparison.joint-angle"]
    assert angle.comparable is True
    assert angle.unit.expression == "1"
    assert angle.frame_id == "joint-hinge"
    assert angle.mujoco is not None and angle.opensim_moco is not None
    assert "mujoco" == angle.mujoco.engine
    assert "opensim_moco" == angle.opensim_moco.engine
    position = quantities["q.comparison.segment-origin-position"]
    assert position.unit.expression == "m"
    assert position.mujoco is not None and position.opensim_moco is not None
    assert position.opensim_moco.transform_name == "world-frame-map"
    non_comparable = {
        "q.comparison.muscle-activation",
        "q.comparison.muscle-force",
        "q.comparison.contact-force",
        "q.comparison.native-state-vector",
        "q.comparison.solver-diagnostic",
        "q.comparison.ik-marker-residual",
    }
    for quantity_id in non_comparable:
        row = quantities[quantity_id]
        assert row.comparable is False
        assert row.non_comparability_reason
        assert row.mujoco is None and row.opensim_moco is None
    assert len(quantities) >= 10
    orientation = quantities["q.comparison.segment-orientation"]
    assert orientation.mujoco is not None and orientation.opensim_moco is not None
    assert orientation.mujoco.transform_name == "world-frame-map"
    assert orientation.opensim_moco.transform_name == "world-frame-map"
    assert orientation.mujoco.transform_name in {
        transform.transform_id for transform in comparison_protocol().frame_transforms
    }


def test_protocol_refuses_a_comparable_quantity_without_mappings() -> None:
    protocol = comparison_protocol()
    payload = protocol.model_dump(mode="json")
    row = next(
        item
        for item in payload["canonical_quantities"]
        if item["quantity_id"] == "q.comparison.joint-angle"
    )
    row["opensim_moco"] = None
    with pytest.raises(ValidationError, match="must declare both engine mappings"):
        ComparisonProtocol.model_validate(payload)


def test_frame_transform_is_a_proper_rotation_and_declared() -> None:
    transform = comparison_protocol().frame_transforms[0]
    assert transform.transform_id == "world-frame-map"
    assert transform.determinant == 1.0
    matrix = transform.matrix
    assert matrix == ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))
    # Maps OpenSim ground +y (up) to canonical +z (up), ground +z (right) to canonical -y (left).
    assert (matrix[0][1], matrix[1][1], matrix[2][1]) == (0.0, 0.0, 1.0)
    assert (matrix[0][2], matrix[1][2], matrix[2][2]) == (0.0, -1.0, 0.0)


def test_event_mappings_and_non_comparable_states_are_explicit() -> None:
    protocol = comparison_protocol()
    events = {row.event_id: row for row in protocol.event_mappings}
    assert events["event.trial-start"].comparable is True
    assert events["event.measured-bottom"].comparable is False
    assert events["event.measured-bottom"].requirements
    assert any("state vector" in item.lower() for item in protocol.non_comparable_states)
    assert any("muscle" in item.lower() for item in protocol.non_comparable_states)
    assert any("contact" in item.lower() for item in protocol.non_comparable_states)
    assert any("Moco" in item for item in protocol.non_comparable_states)


def test_numerical_controls_and_acceptance_criteria_are_scientific() -> None:
    protocol = comparison_protocol()
    controls = protocol.numerical_controls
    assert controls.grid_tolerance_s > 0
    assert "never interpolated" in controls.common_time_grid.lower()
    assert any("predeclared" in item.lower() for item in controls.tolerance_declaration)
    assert any("tuned away" in item.lower() for item in controls.discrepancy_analysis)
    assert any("interchangeable" in item.lower() for item in controls.prohibited_practices)
    criteria = protocol.acceptance_criteria
    assert any("sealed" in item.lower() for item in criteria.admissibility)
    assert any("discrepancy_observed" in item for item in criteria.discrepancy_reporting)
    assert "does not establish" in criteria.claim_ceiling.lower()
    assert "interchangeable engines" in criteria.prohibited_claims
    assert set(required_controls("forward_dynamics", protocol)) == {
        "timestep-refinement",
        "solver-convergence",
    }
    assert set(required_controls("inverse_kinematics", protocol)) == {"solver-accuracy"}
    assert required_controls("unknown", protocol) == frozenset()


def test_protocol_never_asserts_engine_interchangeability() -> None:
    """Prohibitions may name the forbidden claim; no positive claim may appear."""
    text = json.dumps(comparison_protocol().model_dump(mode="json")).lower()
    positive_claims = (
        r"(?<!not )\bare interchangeable\b",
        r"(?<!not )\bengines are equivalent\b",
        r"(?<!not )\binterchangeable with each other\b",
        r"\bcan be used interchangeably\b",
        r"\bfunctional equivalence between engines\b",
    )
    for pattern in positive_claims:
        assert re.search(pattern, text) is None, pattern
    assert "interchangeable engines" in comparison_protocol().acceptance_criteria.prohibited_claims


def test_fixtures_cover_every_mismatch_refusal_code_and_reference_statuses() -> None:
    from dynamisbench.comparison.compatibility import CompatibilityRefusalCode

    cases = load_mismatch_cases()
    observed_codes = {case.expected_code for case in cases}
    assert observed_codes == set(CompatibilityRefusalCode)
    assert len({case.case_id for case in cases}) == len(cases)
    series_cases = load_reference_series_cases()
    assert {case.case_id for case in series_cases} == {
        "within_tolerance",
        "exceeds_tolerance",
    }
    assert all(
        case.expected_status
        in {
            "agreement_within_declared_tolerance",
            "discrepancy_observed",
        }
        for case in series_cases
    )
    proposal = load_reference_proposal()
    assert proposal.quantity_id == series_cases[0].left.quantity_id
    assert proposal.tolerance.absolute == 0.001
    assert proposal.tolerance.declared_before_observation is True
    assert (
        proposal.left.benchmark_id,
        proposal.left.benchmark_version,
        proposal.left.benchmark_semantic_digest,
    ) == (
        proposal.right.benchmark_id,
        proposal.right.benchmark_version,
        proposal.right.benchmark_semantic_digest,
    )
    assert (
        proposal.left.scenario_id,
        proposal.left.scenario_version,
        proposal.left.scenario_semantic_digest,
    ) == (
        proposal.right.scenario_id,
        proposal.right.scenario_version,
        proposal.right.scenario_semantic_digest,
    )


def test_protocol_summary_record_matches_the_pinned_authority() -> None:
    summary_path = REPO_ROOT / "evidence" / "RES-571" / "protocol-summary.json"
    assert summary_path.is_file(), "the RES-571 protocol summary evidence is absent"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["protocol_digest"]["hex"] == PROTOCOL_SEMANTIC_DIGEST.hex
    assert summary["fixture_sha256"]["reference_proposal"] == REFERENCE_PROPOSAL_SHA256
    assert summary["fixture_sha256"]["reference_series"] == REFERENCE_SERIES_SHA256
    assert summary["fixture_sha256"]["mismatch_cases"] == MISMATCH_CASES_SHA256
    assert all(item["matched"] for item in summary["mismatch_results"])
    assert all(
        report["status"] == report["expected_status"]
        for report in summary["reference_series_reports"]
    )


def test_fixture_bytes_are_lf_with_a_final_newline() -> None:
    from dynamisbench.comparison.fixtures import fixture_bytes

    for name in (
        REFERENCE_PROPOSAL_FIXTURE,
        REFERENCE_SERIES_FIXTURE,
        MISMATCH_CASES_FIXTURE,
    ):
        raw = fixture_bytes(name)
        assert b"\r" not in raw, name
        assert raw.endswith(b"\n") and not raw.endswith(b"\n\n"), name
    attributes = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "python/src/dynamisbench/comparison/fixtures/*.json text eol=lf" in attributes


def test_qualification_receipt_matches_the_pinned_protocol_and_fixtures() -> None:
    receipt_path = REPO_ROOT / "evidence" / "RES-571" / "qualification.json"
    assert receipt_path.is_file(), "the RES-571 qualification receipt is absent"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["pinned"] is True
    assert receipt["all_mismatches_matched"] is True
    assert receipt["all_reference_series_matched"] is True
    assert receipt["protocol_digest"]["hex"] == PROTOCOL_SEMANTIC_DIGEST.hex
    assert receipt["structure"]["prohibited_positive_interchange_claims"] == []
    assert {item["case_id"] for item in receipt["mismatch_matrix"]} == {
        case.case_id for case in load_mismatch_cases()
    }
    assert {item["case_id"] for item in receipt["reference_series"]} == {
        "within_tolerance",
        "exceeds_tolerance",
    }
