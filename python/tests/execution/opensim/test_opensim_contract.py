"""Engine-independent contract, fixture and refusal tests for the OpenSim adapter."""

from __future__ import annotations

import hashlib
import math

import pytest

from dynamisbench.adapters.opensim import (
    case,
    contract,
    dependencies,
    fixture,
    model_subset,
    native_descriptors,
    pins,
    trc,
)
from dynamisbench.identity import canonical_semantic_bytes
from tests.execution.opensim import support


def test_assets_are_lf_pinned_bytes() -> None:
    contract.verify_package_assets()
    for package_path, expected in contract.ASSET_SHA256.items():
        content = contract.asset_bytes(package_path)
        assert hashlib.sha256(content).hexdigest() == expected
        assert b"\r" not in content
        assert content.endswith(b"\n") or package_path == contract.METADATA_ASSET_PATH


def test_metadata_asset_is_the_declared_canonical_fixture_metadata() -> None:
    assert contract.asset_bytes(contract.METADATA_ASSET_PATH) == canonical_semantic_bytes(
        fixture.metadata_object()
    )


def test_model_subset_validator_accepts_the_pinned_model_and_describes_it() -> None:
    summary = model_subset.validate_model_xml(contract.model_bytes())
    assert summary.body_names == ("thigh", "shank", "foot")
    assert summary.joint_names == ("thigh_joint", "shank_joint", "foot_joint")
    assert summary.coordinate_names == fixture.COORDINATE_NAMES
    assert summary.marker_names == fixture.MARKER_NAMES


def _model_mutation(old: bytes, new: bytes) -> bytes:
    content = contract.model_bytes()
    assert old in content
    return content.replace(old, new, 1)


@pytest.mark.parametrize(
    ("old", "new", "fragment"),
    [
        (
            b'<Model name="planar_leg">',
            b'<Model name="planar_leg"><Thelen2003Muscle name="extra"/>',
            "unsupported",
        ),
        (
            b"<gravity>0 -9.8066499999999994 0</gravity>",
            b"<gravity>0 -9.81 0</gravity>",
            "gravity",
        ),
        (
            b"<mass>8</mass>",
            b"<mass>9</mass>",
            "mass",
        ),
        (
            b'<PinJoint name="shank_joint">',
            b'<PinJoint name="shank_joint">'
            b"<socket_parent_frame>/bodyset/thigh</socket_parent_frame>",
            "elements",
        ),
        (
            b'<Marker name="toe">',
            b'<Marker name="toe_extra">',
            "marker",
        ),
        (
            b"<translation>0 0.90000000000000002 0</translation>",
            b"<translation>0 0.80000000000000004 0</translation>",
            "translation",
        ),
    ],
)
def test_model_subset_validator_refuses_unsupported_or_altered_elements(
    old: bytes, new: bytes, fragment: str
) -> None:
    with pytest.raises(model_subset.ModelSubsetError) as caught:
        model_subset.validate_model_xml(_model_mutation(old, new))
    assert fragment in str(caught.value).lower()


def test_model_subset_validator_refuses_doctype_and_oversized_models() -> None:
    original = contract.model_bytes()
    with pytest.raises(model_subset.ModelSubsetError):
        model_subset.validate_model_xml(b"<!DOCTYPE x [<!ENTITY y 'z'>]>" + original)
    with pytest.raises(model_subset.ModelSubsetError):
        model_subset.validate_model_xml(b" " * (1024 * 1024 + 1))


def test_trc_parser_accepts_the_pinned_recordings_on_the_declared_grid() -> None:
    static = trc.parse_trc(
        contract.asset_bytes(contract.STATIC_TRC_ASSET_PATH),
        expected_markers=fixture.MARKER_NAMES,
    )
    trial = trc.parse_trc(
        contract.asset_bytes(contract.IK_TRC_ASSET_PATH),
        expected_markers=fixture.MARKER_NAMES,
    )
    assert static.sample_rate_hz == 100.0
    assert static.times == fixture.STATIC_TIMES_S
    assert trial.sample_rate_hz == 100.0
    assert trial.times == fixture.TIMES_S
    assert len(trial.frames) == fixture.ROWS
    assert set(trial.frames[0]) == set(fixture.MARKER_NAMES)
    assert all(
        math.isfinite(value)
        for frame in trial.frames
        for point in frame.values()
        for value in point
    )


def _trial_mutation(old: str, new: str) -> bytes:
    text = contract.asset_bytes(contract.IK_TRC_ASSET_PATH).decode("utf-8")
    assert old in text
    return text.replace(old, new, 1).encode("utf-8")


def test_trc_parser_refuses_wrong_units_missing_markers_and_nonfinite_values() -> None:
    raw = _trial_mutation("\tm\t100.000000\t1\t201", "\tmm\t100.000000\t1\t201")
    with pytest.raises(trc.TrcError):
        trc.parse_trc(raw, expected_markers=fixture.MARKER_NAMES)
    raw = _trial_mutation("\thip\t", "\thip_unknown\t")
    with pytest.raises(trc.TrcError):
        trc.parse_trc(raw, expected_markers=fixture.MARKER_NAMES)
    lines = contract.asset_bytes(contract.IK_TRC_ASSET_PATH).decode("utf-8").splitlines()
    data_row = next(index for index, line in enumerate(lines) if line.startswith("1\t"))
    tokens = lines[data_row].split("\t")
    tokens[2] = "nan"
    lines[data_row] = "\t".join(tokens)
    with pytest.raises(trc.TrcError):
        trc.parse_trc("\n".join(lines).encode("utf-8"), expected_markers=fixture.MARKER_NAMES)


def test_trc_parser_refuses_nonmonotonic_time_and_truncated_rows() -> None:
    lines = contract.asset_bytes(contract.IK_TRC_ASSET_PATH).decode("utf-8").splitlines()
    data_start = next(index for index, line in enumerate(lines) if line.startswith("1\t"))
    third = lines[data_start + 2].split("\t")
    third[1] = "0.0"
    lines[data_start + 2] = "\t".join(third)
    with pytest.raises(trc.TrcError):
        trc.parse_trc("\n".join(lines).encode("utf-8"), expected_markers=fixture.MARKER_NAMES)
    truncated = contract.asset_bytes(contract.IK_TRC_ASSET_PATH).decode("utf-8").splitlines()
    truncated[data_start] = "\t".join(truncated[data_start].split("\t")[:-3])
    with pytest.raises(trc.TrcError):
        trc.parse_trc("\n".join(truncated).encode("utf-8"), expected_markers=fixture.MARKER_NAMES)


def test_authority_digests_match_the_pinned_values() -> None:
    observed = case.authority_digests()
    assert observed["benchmark"] == pins.BENCHMARK_SEMANTIC_DIGEST.hex
    assert observed["scenario"] == pins.SCENARIO_SEMANTIC_DIGEST.hex
    assert observed["realization"] == pins.REALIZATION_SEMANTIC_DIGEST.hex
    assert observed["system_under_test"] == pins.SUT_SEMANTIC_DIGEST.hex
    for tag, digest in pins.ENVIRONMENT_SEMANTIC_DIGESTS.items():
        assert observed[f"environment_{tag.replace('-', '_')}"] == digest.hex


def test_definition_documents_are_valid_and_consistent() -> None:
    benchmark = case.benchmark_release()
    realization = case.realization_definition()
    sut = case.system_under_test()
    study = case.study_definition()
    assert realization.benchmark.identifier == benchmark.benchmark_id
    assert realization.benchmark.version == benchmark.version
    assert len(realization.assets) == 4
    assert {asset.sha256 for asset in realization.assets} == set(contract.ASSET_SHA256.values())
    assert sut.kind.value == "model"
    assert study.benchmarks[0].identifier == benchmark.benchmark_id
    assert study.realizations[0].identifier == realization.realization_id
    assert len(study.factors) == 2
    assert {str(item.quantity) for item in study.factors} == {
        "q.opensim.ik-accuracy",
        "q.opensim.hip-marker-weight",
    }


def test_configuration_validation_bounds_and_assignments() -> None:
    nominal = case.configuration_from_values(
        {"f.opensim.ik-accuracy": 1e-5, "f.opensim.hip-marker-weight": 1.0}
    )
    assert nominal.as_json_object() == {"ik_accuracy": 1e-5, "hip_marker_weight": 1.0}
    low = case.configuration_from_values(
        {"f.opensim.ik-accuracy": 1e-6, "f.opensim.hip-marker-weight": 0.25}
    )
    high = case.configuration_from_values(
        {"f.opensim.ik-accuracy": 1e-3, "f.opensim.hip-marker-weight": 4.0}
    )
    assert low.ik_accuracy == 1e-6 and high.hip_marker_weight == 4.0
    for invalid in (
        {"f.opensim.ik-accuracy": 0.0, "f.opensim.hip-marker-weight": 1.0},
        {"f.opensim.ik-accuracy": 1e-5, "f.opensim.hip-marker-weight": 4.1},
        {"f.opensim.ik-accuracy": float("nan"), "f.opensim.hip-marker-weight": 1.0},
        {"f.opensim.ik-accuracy": True, "f.opensim.hip-marker-weight": 1.0},
        {"f.opensim.ik-accuracy": 1e-5},
        {"f.opensim.ik-accuracy": 1e-5, "f.opensim.hip-marker-weight": 1.0, "extra": 1.0},
    ):
        with pytest.raises(pins.OpenSimAuthorityError):
            case.configuration_from_values(invalid)
    assignments = case.nominal_factor_case().values
    from dynamisbench.domain.spec.identifiers import QuantityId
    from dynamisbench.domain.spec.quantities import CanonicalUnit
    from dynamisbench.domain.spec.studies import FactorTarget, FactorTargetKind
    from dynamisbench.planning.factors import FactorAssignment

    resolved = []
    for value in assignments:
        domain = next(d for d in pins.FACTOR_DOMAINS if d.factor_id == str(value.factor_id))
        resolved.append(
            FactorAssignment(
                factor_id=value.factor_id,
                quantity=QuantityId(domain.quantity_id),
                unit=CanonicalUnit(expression=domain.unit),
                target=FactorTarget(
                    kind=FactorTargetKind.REALIZATION,
                    identifier=pins.REALIZATION_ID,
                    parameter=domain.parameter,
                ),
                value=value.value,
            )
        )
    assert case.configuration_from_assignments(tuple(resolved)) == nominal


def test_fixture_truth_and_metadata_are_physically_consistent() -> None:
    for time_s in fixture.TIMES_S:
        values = fixture.true_coordinates(time_s)
        assert set(values) == set(fixture.COORDINATE_NAMES)
        for spec in fixture.COORDINATES:
            low, high = (math.radians(bound) for bound in spec.range_deg)
            assert low < values[spec.name] < high
    assert all(fixture.true_coordinates(t)["knee_flexion"] < 0.0 for t in fixture.TIMES_S)
    metadata = fixture.metadata_object()
    assert metadata["external_loads"]["admitted"] is False
    assert metadata["missingness"]["nonfinite_value"] == "refused"
    assert metadata["limitations"]
    assert metadata["anthropometry"]["total_mass_kg"] == 13.0
    assert metadata["synchronization"]["sample_rate_hz"] == 100.0
    assert metadata["coordinate_mapping"][1]["sign_transform"] == "negate"


def test_dependency_closure_matches_the_locked_worker_environment() -> None:
    import tomllib

    lock = support.WORKER_PROJECT / "uv.lock"
    raw = lock.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == dependencies.LOCKFILE_SHA256
    parsed = tomllib.loads(raw.decode("utf-8"))
    packages = sorted(
        (entry["name"], entry["version"])
        for entry in parsed["package"]
        if entry["name"] != "dynamisbench-opensim-environment"
    )
    assert tuple(packages) == dependencies.APPROVED_DEPENDENCIES
    assert ("opensim", "4.6") in dependencies.APPROVED_DEPENDENCIES
    assert support.PINNED_OPEN_SIM_DISTRIBUTION in {
        version for name, version in dependencies.APPROVED_DEPENDENCIES if name == "opensim"
    }


def test_dependency_closure_refuses_an_unapproved_or_mismatched_environment() -> None:
    approved = dict(dependencies.APPROVED_DEPENDENCIES)
    with pytest.raises(dependencies.DependencyClosureError):
        dependencies.verify_installed_closure({**approved, "opensim": "4.5"})
    with pytest.raises(dependencies.DependencyClosureError):
        dependencies.verify_installed_closure({**approved, "extra": "1.0.0"})
    with pytest.raises(dependencies.DependencyClosureError):
        missing = dict(approved)
        del missing["numpy"]
        dependencies.verify_installed_closure(missing)


def test_native_descriptor_and_policy_are_consistent() -> None:
    descriptor = native_descriptors.OPENSIM_DESCRIPTOR
    policy = native_descriptors.OPENSIM_POLICY
    assert descriptor.adapter_id == pins.ADAPTER_ID
    assert descriptor.adapter_version == pins.ADAPTER_VERSION
    assert policy.descriptor_id == descriptor.descriptor_id
    assert len(descriptor.files) <= policy.max_files
    assert len(native_descriptors.OPENSIM_SAMPLE_COLUMNS) == 71
    assert len(set(native_descriptors.OPENSIM_SAMPLE_COLUMNS)) == 71
    assert fixture.ROWS <= policy.max_rows
    assert len(native_descriptors.OPENSIM_SAMPLE_COLUMNS) <= policy.max_columns
    from dynamisbench.execution.native_contract import NativeJsonDescriptor

    record = next(file for file in descriptor.files if file.name == "record.json")
    assert isinstance(record, NativeJsonDescriptor)
    assert record.schema_id == native_descriptors.RECORD_SCHEMA
    for field in (
        "schema",
        "run_id",
        "execution_fingerprint",
        "implementation_digest",
        "model_sha256",
        "configuration",
        "scale_factors",
        "scaling",
        "ik",
        "checks",
        "trajectory_sha256",
        "completed",
        "failure",
    ):
        assert field in native_descriptors.OPENSIM_RECORD_FIELDS
    assert "body.thigh.origin.x" in native_descriptors.OPENSIM_SAMPLE_COLUMNS
    assert "marker.hip.model.x" in native_descriptors.OPENSIM_SAMPLE_COLUMNS
    assert "marker.hip.measured.x" in native_descriptors.OPENSIM_SAMPLE_COLUMNS
