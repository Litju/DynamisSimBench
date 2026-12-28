"""Engine-independent contract, fixture, parser and oracle tests for inverse dynamics."""

from __future__ import annotations

import hashlib
import math

import pytest

from dynamisbench.adapters.opensim import model_subset
from dynamisbench.adapters.opensim.inverse_dynamics import (
    analytic,
    case,
    contract,
    fixture,
    motion,
    native_descriptors,
    pins,
)
from dynamisbench.identity import canonical_semantic_bytes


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


def test_model_subset_validator_accepts_the_pinned_model() -> None:
    summary = model_subset.validate_model_xml(contract.model_bytes())
    assert summary.body_names == ("thigh", "shank", "foot")
    assert summary.joint_names == ("thigh_joint", "shank_joint", "foot_joint")
    assert summary.coordinate_names == fixture.COORDINATE_NAMES


def test_motion_parser_accepts_pinned_kinematics_and_external_loads() -> None:
    kinematics = motion.parse_kinematics_mot(contract.asset_bytes(contract.KINEMATICS_ASSET_PATH))
    assert kinematics.sample_rate_hz == 100.0
    assert kinematics.times == fixture.TIMES_S
    assert kinematics.native_angle_unit == "rad"
    assert kinematics.angles_converted_to_radians is False
    assert set(kinematics.coordinates) == set(fixture.COORDINATE_NAMES)
    for index, time_s in enumerate(fixture.TIMES_S):
        expected = fixture.true_coordinates(time_s)
        for name in fixture.COORDINATE_NAMES:
            assert kinematics.coordinates[name][index] == pytest.approx(expected[name])

    xml = motion.parse_external_loads_xml(
        contract.asset_bytes(contract.EXTERNAL_LOADS_XML_ASSET_PATH)
    )
    assert xml.name == fixture.ACTIVE_EXTERNAL_FORCE_NAME
    assert xml.applied_to_body == fixture.EXTERNAL_LOAD_APPLIED_BODY
    assert xml.force_expressed_in_body == fixture.EXTERNAL_LOAD_FORCE_EXPRESSED_IN
    assert xml.point_expressed_in_body == fixture.EXTERNAL_LOAD_POINT_EXPRESSED_IN
    assert xml.force_identifier == fixture.EXTERNAL_LOAD_FORCE_IDENTIFIER
    assert xml.point_identifier == fixture.EXTERNAL_LOAD_POINT_IDENTIFIER
    assert xml.torque_identifier == fixture.EXTERNAL_LOAD_TORQUE_IDENTIFIER
    assert xml.datafile == fixture.EXTERNAL_LOADS_FILE

    loads = motion.parse_external_loads_mot(
        contract.asset_bytes(contract.EXTERNAL_LOADS_ASSET_PATH),
        expected_datafile=xml.datafile,
    )
    assert loads.times == fixture.TIMES_S
    assert set(loads.columns) == set(fixture.EXTERNAL_FORCE_COLUMNS)
    for index, time_s in enumerate(fixture.TIMES_S):
        expected_load = fixture.external_load(time_s)
        assert loads.columns["ground_force_vx"][index] == pytest.approx(expected_load["force_x"])
        assert loads.columns["ground_force_vy"][index] == pytest.approx(expected_load["force_y"])
        assert loads.columns["ground_force_px"][index] == pytest.approx(expected_load["cop_x"])
        assert loads.columns["ground_torque_z"][index] == pytest.approx(expected_load["torque_z"])

    frames = motion.load_frames(loads, cop_offset_x_m=0.01)
    assert frames[0].cop_x == pytest.approx(fixture.external_load(0.0)["cop_x"] + 0.01)
    assert frames[0].force_y == pytest.approx(fixture.external_load(0.0)["force_y"])


def _kinematics_text() -> str:
    return contract.asset_bytes(contract.KINEMATICS_ASSET_PATH).decode("utf-8")


def test_kinematics_parser_converts_explicit_degrees_and_refuses_bad_units() -> None:
    degrees_text = _kinematics_text().replace("inDegrees=no", "inDegrees=yes")
    degree_lines = degrees_text.splitlines()
    data_start = degree_lines.index("endheader") + 2
    converted_lines = degree_lines[:data_start]
    for line in degree_lines[data_start:]:
        tokens = line.split()
        row = [float(token) for token in tokens]
        values = [f"{row[0]:.6f}"] + [f"{math.degrees(value):.16g}" for value in row[1:]]
        converted_lines.append("\t".join(values))
    parsed_degrees = motion.parse_kinematics_mot("\n".join(converted_lines).encode("utf-8"))
    assert parsed_degrees.native_angle_unit == "deg"
    assert parsed_degrees.angles_converted_to_radians is True
    for index, time_s in enumerate(fixture.TIMES_S):
        truth = fixture.true_coordinates(time_s)
        for name in fixture.COORDINATE_NAMES:
            assert parsed_degrees.coordinates[name][index] == pytest.approx(truth[name])

    text = _kinematics_text()
    with pytest.raises(motion.MotionError):
        motion.parse_kinematics_mot(text.replace("inDegrees=no", "inDegrees=maybe").encode("utf-8"))
    with pytest.raises(motion.MotionError):
        motion.parse_kinematics_mot(text.replace("inDegrees=no\n", "").encode("utf-8"))
    with pytest.raises(motion.MotionError):
        motion.parse_kinematics_mot(text.replace("knee_flexion", "knee_unknown", 1).encode("utf-8"))
    with pytest.raises(motion.MotionError):
        motion.parse_kinematics_mot(text.replace("\n0.010000", "\n0.005000", 1).encode("utf-8"))
    with pytest.raises(motion.MotionError):
        motion.parse_kinematics_mot(text.replace("\n0.010000", "\n0.010100", 1).encode("utf-8"))
    with pytest.raises(motion.MotionError):
        motion.parse_kinematics_mot(text.replace("\n2.000000", "\n1.990000", 1).encode("utf-8"))
    lines = text.splitlines()
    first_data = next(i for i, line in enumerate(lines) if line.startswith("0.000000"))
    tokens = lines[first_data].split()
    tokens[1] = "nan"
    lines[first_data] = "\t".join(tokens)
    with pytest.raises(motion.MotionError):
        motion.parse_kinematics_mot("\n".join(lines).encode("utf-8"))
    tokens = _kinematics_text().splitlines()
    first_data = next(i for i, line in enumerate(tokens) if line.startswith("0.000000"))
    tokens[first_data] = "\t".join(
        tokens[first_data].split()[:1] + ["10.0"] + tokens[first_data].split()[2:]
    )
    with pytest.raises(motion.MotionError):
        motion.parse_kinematics_mot("\n".join(tokens).encode("utf-8"))
    with pytest.raises(motion.MotionError):
        motion.parse_kinematics_mot("\n".join(text.splitlines()[:-1]).encode("utf-8"))


def test_external_loads_parser_refuses_wrong_assignment_and_bad_values() -> None:
    xml = contract.asset_bytes(contract.EXTERNAL_LOADS_XML_ASSET_PATH).decode("utf-8")
    with pytest.raises(motion.MotionError):
        motion.parse_external_loads_xml(
            xml.replace("<applied_to_body>foot<", "<applied_to_body>shank<").encode("utf-8")
        )
    with pytest.raises(motion.MotionError):
        motion.parse_external_loads_xml(
            xml.replace("ground_force_v", "other_force_v").encode("utf-8")
        )
    with pytest.raises(motion.MotionError):
        motion.parse_external_loads_xml(
            xml.replace("id_external_loads.mot", "other.mot").encode("utf-8")
        )
    with pytest.raises(motion.MotionError):
        motion.parse_external_loads_xml(
            xml.replace("<groups />", "<groups><x /></groups>").encode("utf-8")
        )
    with pytest.raises(motion.MotionError):
        motion.parse_external_loads_xml(
            xml.replace("</ExternalForce>", "</ExternalForce><Extra /></objects>").encode("utf-8")
        )
    with pytest.raises(motion.MotionError):
        motion.parse_external_loads_xml(b"<!DOCTYPE x [<!ENTITY y 'z'>]>" + xml.encode("utf-8"))

    loads = contract.asset_bytes(contract.EXTERNAL_LOADS_ASSET_PATH).decode("utf-8")
    with pytest.raises(motion.MotionError):
        motion.parse_external_loads_mot(
            loads.replace("ground_torque_z", "unknown_column", 1).encode("utf-8"),
            expected_datafile=fixture.EXTERNAL_LOADS_FILE,
        )
    lines = loads.splitlines()
    first_data = next(i for i, line in enumerate(lines) if line.startswith("0.000000"))
    tokens = lines[first_data].split()
    tokens[2] = "inf"
    lines[first_data] = "\t".join(tokens)
    with pytest.raises(motion.MotionError):
        motion.parse_external_loads_mot(
            "\n".join(lines).encode("utf-8"), expected_datafile=fixture.EXTERNAL_LOADS_FILE
        )
    with pytest.raises(motion.MotionError):
        motion.parse_external_loads_mot(
            loads.replace("\n0.010000", "\n0.010100", 1).encode("utf-8"),
            expected_datafile=fixture.EXTERNAL_LOADS_FILE,
        )
    parsed = motion.parse_external_loads_mot(
        loads.encode("utf-8"), expected_datafile=fixture.EXTERNAL_LOADS_FILE
    )
    with pytest.raises(motion.MotionError):
        motion.load_frames(parsed, cop_offset_x_m=float("nan"))


def _true_derivatives(
    time_s: float,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    omega = math.pi
    deg = math.pi / 180.0
    speeds = (
        deg * 30.0 * omega * math.cos(omega * time_s),
        deg * (-15.0 * omega) * math.sin(omega * time_s),
        deg * 10.0 * omega * math.cos(omega * time_s + 0.5),
    )
    accelerations = (
        deg * (-30.0 * omega * omega) * math.sin(omega * time_s),
        deg * (-15.0 * omega * omega) * math.cos(omega * time_s),
        deg * (-10.0 * omega * omega) * math.sin(omega * time_s + 0.5),
    )
    return speeds, accelerations


def test_declared_fourth_order_differentiation_matches_smooth_fixture_truth() -> None:
    coordinates = {
        name: tuple(fixture.true_coordinates(t)[name] for t in fixture.TIMES_S)
        for name in fixture.COORDINATE_NAMES
    }
    speeds, accelerations = analytic.differentiate_coordinates(fixture.TIMES_S, coordinates)
    speed_error = 0.0
    acceleration_error = 0.0
    for index, time_s in enumerate(fixture.TIMES_S):
        truth_speed, truth_acceleration = _true_derivatives(time_s)
        for joint_index, name in enumerate(fixture.COORDINATE_NAMES):
            speed_error = max(speed_error, abs(speeds[name][index] - truth_speed[joint_index]))
            acceleration_error = max(
                acceleration_error,
                abs(accelerations[name][index] - truth_acceleration[joint_index]),
            )
    assert speed_error < 1e-5
    assert acceleration_error < 1e-5


def test_differentiation_refuses_nonuniform_grids_and_nonfinite_values() -> None:
    times = list(fixture.TIMES_S)
    times[10] += 1e-3
    values = [fixture.true_coordinates(t)["hip_flexion"] for t in fixture.TIMES_S]
    with pytest.raises(analytic.OracleError):
        analytic.differentiate_uniform(times, values)
    with pytest.raises(analytic.OracleError):
        analytic.differentiate_uniform(fixture.TIMES_S[:4], values[:4])
    bad = list(values)
    bad[0] = float("nan")
    with pytest.raises(analytic.OracleError):
        analytic.differentiate_uniform(fixture.TIMES_S, bad)


def test_analytic_oracle_has_closed_form_static_gravity_and_planar_invariance() -> None:
    zero_load = analytic.ExternalLoadFrame(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    static = analytic.planar_moments([0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], zero_load)
    foot_weight = 1.0 * fixture.GRAVITY_M_S2 * 0.05
    for value in static:
        assert value == pytest.approx(foot_weight, abs=1e-12)
    assert analytic.kinetic_energy([0.0, 0.0, 0.0], [0.0, 0.0, 0.0]) == 0.0
    moving_energy = analytic.kinetic_energy([0.2, -0.4, 0.1], [1.0, -0.5, 0.3])
    assert moving_energy > 0.0

    horizontal_force = analytic.ExternalLoadFrame(10.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    loaded = analytic.planar_moments(
        [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], horizontal_force
    )
    for unloaded_value, loaded_value, expected in zip(
        static, loaded, (-9.0, -5.0, -1.0), strict=True
    ):
        assert loaded_value - unloaded_value == pytest.approx(expected, abs=1e-12)

    out_of_plane = analytic.ExternalLoadFrame(10.0, 0.0, 7.0, 0.0, 0.0, 3.0, 4.0, -5.0, 0.0)
    invariant = analytic.planar_moments(
        [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], out_of_plane
    )
    for expected, observed in zip(loaded, invariant, strict=True):
        assert observed == pytest.approx(expected, abs=1e-12)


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
    assert len(realization.assets) == 5
    assert {asset.sha256 for asset in realization.assets} == set(contract.ASSET_SHA256.values())
    assert realization.capabilities[0].capability.value == "inverse_dynamics"
    assert sut.kind.value == "model"
    assert study.benchmarks[0].identifier == benchmark.benchmark_id
    assert study.realizations[0].identifier == realization.realization_id
    assert len(study.factors) == 1
    assert str(study.factors[0].quantity) == "q.opensim.id-cop-offset-x"
    assert len(case.PUBLISHED_QUANTITY_IDS) == 15


def test_configuration_validation_bounds_and_assignments() -> None:
    nominal = case.configuration_from_values({"f.opensim.id-cop-offset-x": 0.0})
    assert nominal.as_json_object() == {"cop_offset_x_m": 0.0}
    low = case.configuration_from_values({"f.opensim.id-cop-offset-x": -0.01})
    high = case.configuration_from_values({"f.opensim.id-cop-offset-x": 0.01})
    assert low.cop_offset_x_m == -0.01 and high.cop_offset_x_m == 0.01
    invalid_values: tuple[dict[str, float], ...] = (
        {"f.opensim.id-cop-offset-x": 0.02},
        {"f.opensim.id-cop-offset-x": -0.02},
        {"f.opensim.id-cop-offset-x": float("nan")},
        {},
        {"extra": 0.0},
    )
    for invalid in invalid_values:
        with pytest.raises(pins.OpenSimAuthorityError):
            case.configuration_from_values(invalid)
    with pytest.raises(pins.OpenSimAuthorityError):
        case.configuration_from_values({"f.opensim.id-cop-offset-x": True})  # type: ignore[arg-type]
    from dynamisbench.domain.spec.identifiers import FactorId, QuantityId
    from dynamisbench.domain.spec.quantities import CanonicalUnit
    from dynamisbench.domain.spec.studies import FactorTarget, FactorTargetKind
    from dynamisbench.planning.factors import FactorAssignment

    domain = pins.FACTOR_DOMAINS[0]
    assignment = FactorAssignment(
        factor_id=FactorId(domain.factor_id),
        quantity=QuantityId(domain.quantity_id),
        unit=CanonicalUnit(expression=domain.unit),
        target=FactorTarget(
            kind=FactorTargetKind.REALIZATION,
            identifier=pins.REALIZATION_ID,
            parameter=domain.parameter,
        ),
        value=0.005,
    )
    resolved = case.configuration_from_assignments((assignment,))
    assert resolved.cop_offset_x_m == 0.005


def test_fixture_metadata_and_external_waveforms_are_physically_consistent() -> None:
    metadata = fixture.metadata_object()
    assert metadata["external_loads"]["admitted"] is True
    assert metadata["external_loads"]["assignment"]["applied_to_body"] == "foot"
    assert metadata["kinematics"]["missingness"]["nonfinite_value"] == "refused"
    assert metadata["filtering_and_differentiation"]["filter_policy"] == "none"
    assert metadata["anthropometry"]["total_mass_kg"] == 13.0
    assert metadata["coordinate_mapping"][1]["sign_transform_moment"] == "negate"
    assert any("comparator" in item for item in metadata["limitations"])
    assert metadata["modality"].startswith("synthetic")
    for time_s in fixture.TIMES_S:
        coordinates = fixture.true_coordinates(time_s)
        assert set(coordinates) == set(fixture.COORDINATE_NAMES)
        for spec in fixture.COORDINATES:
            low, high = (math.radians(bound) for bound in spec.range_deg)
            assert low < coordinates[spec.name] < high
        load = fixture.external_load(time_s)
        assert set(load) == {
            "force_x",
            "force_y",
            "force_z",
            "cop_x",
            "cop_y",
            "cop_z",
            "torque_x",
            "torque_y",
            "torque_z",
        }
        assert all(math.isfinite(value) for value in load.values())


def test_native_descriptor_and_policy_are_consistent() -> None:
    descriptor = native_descriptors.OPENSIM_ID_DESCRIPTOR
    policy = native_descriptors.OPENSIM_ID_POLICY
    assert descriptor.adapter_id == pins.ADAPTER_ID
    assert descriptor.adapter_version == pins.ADAPTER_VERSION
    assert policy.descriptor_id == descriptor.descriptor_id
    assert len(descriptor.files) <= policy.max_files
    assert len(native_descriptors.OPENSIM_ID_SAMPLE_COLUMNS) == 66
    assert len(set(native_descriptors.OPENSIM_ID_SAMPLE_COLUMNS)) == 66
    assert fixture.ROWS <= policy.max_rows
    assert len(native_descriptors.OPENSIM_ID_SAMPLE_COLUMNS) <= policy.max_columns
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
        "source_asset_sha256",
        "configuration",
        "kinematics",
        "external_loads",
        "differentiation",
        "calibration",
        "solver",
        "moment_residual_max_nm",
        "checks",
        "trajectory_sha256",
        "completed",
        "failure",
    ):
        assert field in native_descriptors.OPENSIM_ID_RECORD_FIELDS
    assert "joint.knee_flexion.moment" in native_descriptors.OPENSIM_ID_SAMPLE_COLUMNS
    assert "external_cop.x" in native_descriptors.OPENSIM_ID_SAMPLE_COLUMNS
    assert "kinetic.total" in native_descriptors.OPENSIM_ID_SAMPLE_COLUMNS
    assert pins.ADAPTER_SOURCE_FILES[-5:] == pins.PACKAGED_ASSET_FILES
