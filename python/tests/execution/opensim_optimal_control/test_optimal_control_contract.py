"""Engine-free contract, authority, model-subset and configuration tests (RES-1010)."""

from __future__ import annotations

from pathlib import Path

import pytest

from dynamisbench.adapters.opensim.optimal_control import (
    case,
    contract,
    fixture,
    model_subset,
    model_xml,
    motion,
    pins,
)
from dynamisbench.domain.spec.identifiers import FactorId, QuantityId
from dynamisbench.domain.spec.quantities import CanonicalUnit
from dynamisbench.domain.spec.studies import FactorTarget, FactorTargetKind
from dynamisbench.identity import canonical_semantic_bytes
from dynamisbench.planning.factors import FactorAssignment


def test_packaged_assets_are_exactly_the_contract_pins() -> None:
    contract.verify_package_assets()
    assert len(contract.ASSET_SHA256) == 3
    assert contract.model_bytes() == model_xml.swing_leg_model_bytes()
    assert contract.reference_bytes() == motion.write_reference_sto_bytes()
    parsed = motion.parse_reference_sto(contract.reference_bytes())
    assert len(parsed.times) == fixture.REFERENCE_ROWS
    assert parsed.times[0] == 0.0 and parsed.times[-1] == fixture.DURATION_S
    summary = model_subset.validate_model_xml(contract.model_bytes())
    assert summary.body_names == fixture.BODY_NAMES
    assert summary.joint_names == ("hip", "knee")
    assert summary.coordinate_names == fixture.COORDINATE_NAMES
    assert summary.actuator_names == fixture.ACTUATOR_NAMES
    problem = fixture.problem_object()
    assert problem["schema"] == fixture.PROBLEM_SCHEMA
    assert contract.problem_bytes() == canonical_semantic_bytes(problem)


def test_pinned_semantic_authority_matches_the_case_definitions() -> None:
    observed = case.authority_digests()
    assert observed == {
        "benchmark": pins.BENCHMARK_SEMANTIC_DIGEST.hex,
        "scenario": pins.SCENARIO_SEMANTIC_DIGEST.hex,
        "realization": pins.REALIZATION_SEMANTIC_DIGEST.hex,
        "system_under_test": pins.SUT_SEMANTIC_DIGEST.hex,
        **{
            f"environment_{tag.replace('-', '_')}": pins.ENVIRONMENT_SEMANTIC_DIGESTS[tag].hex
            for tag in pins.ENVIRONMENT_SEMANTIC_DIGESTS
        },
    }
    assert pins.ADAPTER_ID == "dynamisbench.opensim.optimal-control"
    assert [capability.value for capability in pins.CAPABILITIES] == ["trajectory_optimization"]
    assert pins.platform_tag() in {"windows-x86-64", "linux-x86-64"}
    platform = pins.platform_tag()
    assert pins.environment_id_for(platform) == f"env.opensim.optimal-control.{platform}"
    assert (
        pins.environment_semantic_digest_for(platform)
        == pins.ENVIRONMENT_SEMANTIC_DIGESTS[platform]
    )


def test_definitions_declare_distinct_named_tasks_and_claim_ceiling() -> None:
    benchmark = case.benchmark_release()
    realization = case.realization_definition()
    assert realization.capabilities[0].capability.value == "trajectory_optimization"
    problem = fixture.problem_object()
    assert fixture.TASK_NAMES[0] != fixture.TASK_NAMES[1]
    assert fixture.TASK_STATEMENTS[0] != fixture.TASK_STATEMENTS[1]
    assert len(problem["tasks"]) == 2
    assert problem["tasks"][0]["task_name"] == "prediction"
    assert problem["tasks"][1]["task_name"] == "tracking"
    assert problem["factors"]["tracking_weight"]["fixed"] == 20.0
    assert problem["factors"]["f.opensim.oc-task"]["choices"] == [0, 1]
    assert problem["factors"]["f.opensim.oc-mesh-intervals"]["choices"] == [20, 40]
    assert "not human motion" in contract.EXECUTION_CLAIM
    assert "not clinical" in contract.EXECUTION_CLAIM
    assert "no human motion" in contract.CLAIM_LIMIT
    quantities = {str(item.quantity_id): item for item in benchmark.quantities}
    for factor_quantity in (
        "q.opensim.oc-task",
        "q.opensim.oc-control-bound",
        "q.opensim.oc-mesh-intervals",
        "q.opensim.oc-max-iterations",
    ):
        assert factor_quantity in quantities
        assert factor_quantity not in case.PUBLISHED_QUANTITY_IDS
    assert len(case.PUBLISHED_QUANTITY_IDS) == len(set(case.PUBLISHED_QUANTITY_IDS))
    mappings = {str(mapping.quantity) for mapping in realization.quantity_mappings}
    assert set(case.PUBLISHED_QUANTITY_IDS) == mappings
    assert {asset.asset_id for asset in realization.assets} == {
        "opensim-oc-model",
        "opensim-oc-reference",
        "opensim-oc-problem",
    }


def _assignment(factor_id: str, value: float) -> FactorAssignment:
    domain = next(item for item in pins.FACTOR_DOMAINS if item.factor_id == factor_id)
    return FactorAssignment(
        factor_id=FactorId(factor_id),
        quantity=QuantityId(domain.quantity_id),
        unit=CanonicalUnit(expression=domain.unit),
        target=FactorTarget(
            kind=FactorTargetKind.REALIZATION,
            identifier=pins.REALIZATION_ID,
            parameter=domain.parameter,
        ),
        value=value,
    )


def test_configuration_validation_and_presets() -> None:
    nominal_values = {
        "f.opensim.oc-task": 0.0,
        "f.opensim.oc-control-bound": 1.0,
        "f.opensim.oc-mesh-intervals": 40.0,
        "f.opensim.oc-max-iterations": 1000.0,
    }
    nominal = case.configuration_from_values(nominal_values)
    assert nominal.task == 0 and nominal.task_name == "prediction"
    assert nominal.control_bound == 1.0
    assert nominal.mesh_intervals == 40
    assert nominal.max_iterations == 1000
    assert nominal.rows == 81
    assert nominal.as_json_object() == {
        "task": "prediction",
        "task_value": 0,
        "control_bound": 1.0,
        "mesh_intervals": 40,
        "max_iterations": 1000,
    }
    assignments = tuple(
        _assignment(factor_id, value) for factor_id, value in sorted(nominal_values.items())
    )
    assert case.configuration_from_assignments(assignments) == nominal
    for case_id, overrides in fixture.TASK_PRESETS.items():
        values = {**nominal_values, **overrides}
        configured = case.configuration_from_values(values)
        factor_case = case.factor_case(case_id, overrides)
        assert len(factor_case.values) == 4
        assert configured.rows == 2 * configured.mesh_intervals + 1
    assert (
        case.configuration_from_values({**nominal_values, "f.opensim.oc-task": 1.0}).task_name
        == "tracking"
    )
    assert (
        case.configuration_from_values(
            {**nominal_values, "f.opensim.oc-control-bound": 0.24}
        ).control_bound
        == 0.24
    )
    assert (
        case.configuration_from_values(
            {**nominal_values, "f.opensim.oc-mesh-intervals": 20.0}
        ).mesh_intervals
        == 20
    )
    assert (
        case.configuration_from_values(
            {**nominal_values, "f.opensim.oc-max-iterations": 3.0}
        ).max_iterations
        == 3
    )
    for bad in (
        {"f.opensim.oc-task": 0.5},
        {"f.opensim.oc-task": 2.0},
        {"f.opensim.oc-task": -1.0},
        {"f.opensim.oc-control-bound": 0.04},
        {"f.opensim.oc-control-bound": 1.01},
        {"f.opensim.oc-mesh-intervals": 30.0},
        {"f.opensim.oc-mesh-intervals": 10.0},
        {"f.opensim.oc-mesh-intervals": 41.0},
        {"f.opensim.oc-max-iterations": 2.0},
        {"f.opensim.oc-max-iterations": 1001.0},
        {"f.opensim.oc-max-iterations": 3.5},
        {"f.opensim.oc-control-bound": True},
    ):
        with pytest.raises(pins.OpenSimAuthorityError):
            case.configuration_from_values({**nominal_values, **bad})
    with pytest.raises(pins.OpenSimAuthorityError):
        case.configuration_from_values({"f.opensim.oc-task": 0.0})
    with pytest.raises(pins.OpenSimAuthorityError):
        case.configuration_from_values({**nominal_values, "extra": 1.0})
    with pytest.raises(pins.OpenSimAuthorityError):
        case.factor_case("bad", {"unknown": 1.0})
    with pytest.raises(pins.OpenSimAuthorityError):
        case.configuration_from_assignments((_assignment("f.opensim.oc-task", 0.0),))


def _mutated(needle: bytes, replacement: bytes, *, count: int = 1) -> bytes:
    raw = contract.model_bytes()
    assert needle in raw
    return raw.replace(needle, replacement, count)


@pytest.mark.parametrize(
    "raw",
    [
        _mutated(b"<mass>8</mass>", b"<mass>9</mass>"),
        _mutated(b"<mass>5</mass>", b"<mass>6</mass>"),
        _mutated(b"<mass_center>0 -0.18 0</mass_center>", b"<mass_center>0 -0.2 0</mass_center>"),
        _mutated(
            b"<inertia>0.12 0.12 0.12 0 0 0</inertia>",
            b"<inertia>0.13 0.12 0.12 0 0 0</inertia>",
        ),
        _mutated(b"<translation>0 -0.42 0</translation>", b"<translation>0 -0.4 0</translation>"),
        _mutated(b"<translation>0 1 0</translation>", b"<translation>0 0.9 0</translation>"),
        _mutated(b"<optimal_force>40</optimal_force>", b"<optimal_force>41</optimal_force>"),
        _mutated(b"<min_control>-1</min_control>", b"<min_control>-2</min_control>"),
        _mutated(b"<coordinate>hip_angle</coordinate>", b"<coordinate>other</coordinate>"),
        _mutated(
            b"<gravity>0 -9.80665 0</gravity>",
            b"<gravity>0 -9.81 0</gravity>",
        ),
        _mutated(b'<Model name="swing_leg">', b'<Model name="other">'),
        _mutated(
            b'<CoordinateActuator name="tau_hip">',
            b'<PointActuator name="tau_hip">',
        ),
        contract.model_bytes() + b"\n<!DOCTYPE x>",
        contract.model_bytes() + b"\n<!ENTITY x>",
        contract.model_bytes().replace(
            b"</ForceSet>", b'<CoordinateActuator name="extra" /></ForceSet>', 1
        ),
        contract.model_bytes().replace(b"</BodySet>", b'<Body name="extra" /></BodySet>', 1),
        b"<not-xml",
        b"",
    ],
)
def test_model_subset_refuses_incompatible_models(raw: bytes) -> None:
    with pytest.raises(model_subset.ModelSubsetError):
        model_subset.validate_model_xml(raw)


def test_reference_parser_refuses_tampered_reference() -> None:
    raw = contract.reference_bytes()
    assert b"0.000000\t-0.35\t-0.3\n" in raw
    tampered = raw.replace(b"0.000000\t-0.35\t-0.3\n", b"0.000000\t-0.30\t-0.3\n", 1)
    with pytest.raises(motion.ReferenceError):
        motion.parse_reference_sto(tampered)
    with pytest.raises(motion.ReferenceError):
        motion.parse_reference_sto(raw.replace(b"inDegrees=no", b"inDegrees=yes", 1))
    with pytest.raises(motion.ReferenceError):
        motion.parse_reference_sto(raw.replace(b"nRows=601", b"nRows=600", 1))
    with pytest.raises(motion.ReferenceError):
        motion.parse_reference_sto(b"<not-a-storage-file>")


def test_fixture_files_are_content_addressed_and_deterministic() -> None:
    package = Path(contract.__file__).resolve().parent / "assets"
    assert (package / fixture.MODEL_FILE).read_bytes() == contract.model_bytes()
    assert (package / fixture.REFERENCE_FILE).read_bytes() == contract.reference_bytes()
    assert (package / fixture.PROBLEM_FILE).read_bytes() == contract.problem_bytes()
    assert model_xml.swing_leg_model_bytes() == model_xml.swing_leg_model_bytes()
    assert motion.write_reference_sto_bytes() == motion.write_reference_sto_bytes()
