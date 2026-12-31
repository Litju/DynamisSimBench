"""Engine-free normalization, mapping, metric and catalogue tests for musculoskeletal runs."""

from __future__ import annotations

from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from dynamisbench.adapters.opensim.musculoskeletal import (
    analytic,
    case,
    fixture,
    native_descriptors,
)
from dynamisbench.normalization.canonical import (
    NormalizationError,
    canonical_parquet_bytes,
    read_canonical_parquet,
)
from dynamisbench.pipeline import opensim_musculoskeletal


def _coordinate_series() -> tuple[
    dict[str, tuple[float, ...]], dict[str, tuple[float, ...]], dict[str, tuple[float, ...]]
]:
    coordinates = {
        name: tuple(fixture.true_coordinates(t)[name] for t in fixture.TIMES_S)
        for name in fixture.COORDINATE_NAMES
    }
    speeds, accelerations = analytic.differentiate_coordinates(fixture.TIMES_S, coordinates)
    return coordinates, speeds, accelerations


def _loads() -> tuple[analytic.ExternalLoadFrame, ...]:
    return tuple(
        analytic.ExternalLoadFrame(
            force_x=fixture.external_load(t)["force_x"],
            force_y=fixture.external_load(t)["force_y"],
            force_z=fixture.external_load(t)["force_z"],
            cop_x=fixture.external_load(t)["cop_x"],
            cop_y=fixture.external_load(t)["cop_y"],
            cop_z=fixture.external_load(t)["cop_z"],
            torque_x=fixture.external_load(t)["torque_x"],
            torque_y=fixture.external_load(t)["torque_y"],
            torque_z=fixture.external_load(t)["torque_z"],
        )
        for t in fixture.TIMES_S
    )


def _native_columns() -> dict[str, np.ndarray]:
    coordinates, speeds, accelerations = _coordinate_series()
    loads = _loads()
    rows = fixture.ROWS
    moment_rows = []
    kinetic_rows = []
    for index in range(rows):
        q = tuple(coordinates[name][index] for name in fixture.COORDINATE_NAMES)
        qd = tuple(speeds[name][index] for name in fixture.COORDINATE_NAMES)
        qdd = tuple(accelerations[name][index] for name in fixture.COORDINATE_NAMES)
        moment_rows.append(analytic.planar_moments(q, qd, qdd, loads[index]))
        kinetic_rows.append(analytic.kinetic_energy(q, qd))
    data: dict[str, Any] = {"t": np.asarray(fixture.TIMES_S, dtype=np.float64)}
    for index, name in enumerate(fixture.COORDINATE_NAMES):
        moments = np.asarray([row[index] for row in moment_rows], dtype=np.float64)
        data[f"coordinate.{name}.angle"] = np.asarray(coordinates[name], dtype=np.float64)
        data[f"coordinate.{name}.speed"] = np.asarray(speeds[name], dtype=np.float64)
        data[f"coordinate.{name}.acceleration"] = np.asarray(accelerations[name], dtype=np.float64)
        data[f"joint.{name}.net_moment"] = moments
        data[f"joint.{name}.analytic_net_moment"] = moments.copy()
        data[f"joint.{name}.moment_balance_residual"] = np.zeros(rows, dtype=np.float64)
    data["kinetic.total"] = np.asarray(kinetic_rows, dtype=np.float64)
    data["external_force.x"] = np.asarray([frame.force_x for frame in loads], dtype=np.float64)
    data["external_force.y"] = np.asarray([frame.force_y for frame in loads], dtype=np.float64)
    data["external_force.z"] = np.asarray([frame.force_z for frame in loads], dtype=np.float64)
    data["external_cop.x"] = np.asarray([frame.cop_x for frame in loads], dtype=np.float64)
    data["external_cop.y"] = np.asarray([frame.cop_y for frame in loads], dtype=np.float64)
    data["external_cop.z"] = np.asarray([frame.cop_z for frame in loads], dtype=np.float64)
    data["external_moment.x"] = np.asarray([frame.torque_x for frame in loads], dtype=np.float64)
    data["external_moment.y"] = np.asarray([frame.torque_y for frame in loads], dtype=np.float64)
    data["external_moment.z"] = np.asarray([frame.torque_z for frame in loads], dtype=np.float64)
    for body in fixture.BODY_NAMES:
        for axis in "xyz":
            data[f"body.{body}.origin.{axis}"] = np.zeros(rows, dtype=np.float64)
    for marker in fixture.MARKER_NAMES:
        for axis in "xyz":
            data[f"marker.{marker}.model.{axis}"] = np.zeros(rows, dtype=np.float64)
    for muscle in fixture.MUSCLE_SPECS:
        activation = np.full(rows, 0.05, dtype=np.float64)
        force = np.full(rows, 12.5, dtype=np.float64)
        for column in (
            "activation",
            "force",
            "force_oracle",
            "force_model_residual",
            "length",
            "length_oracle",
            "fiber_length",
            "normalized_fiber_length",
            "fiber_velocity",
            "pennation_angle",
            "fiber_force",
            "active_fiber_force",
            "passive_fiber_force",
        ):
            data[f"muscle.{muscle.name}.{column}"] = (
                activation.copy()
                if column == "activation"
                else force.copy()
                if column in {"force", "force_oracle"}
                else np.zeros(rows, dtype=np.float64)
            )
        for coordinate in fixture.COORDINATE_NAMES:
            data[f"muscle.{muscle.name}.moment_arm.{coordinate}"] = np.zeros(rows, dtype=np.float64)
        for point in ("p1", "p2"):
            for axis in "xyz":
                data[f"muscle.{muscle.name}.path.{point}.{axis}"] = np.zeros(rows, dtype=np.float64)
    for reserve in fixture.RESERVE_SPECS:
        data[f"reserve.{reserve.name}.control"] = np.zeros(rows, dtype=np.float64)
        data[f"reserve.{reserve.name}.generalized_force"] = np.zeros(rows, dtype=np.float64)
        data[f"reserve.{reserve.name}.fraction"] = np.zeros(rows, dtype=np.float64)
    for joint_name, _ in native_descriptors.JOINT_NAMES:
        for suffix in ("fx", "fy", "fz", "mx", "my", "mz", "px", "py", "pz"):
            data[f"joint.{joint_name}.reaction.{suffix}"] = np.zeros(rows, dtype=np.float64)
        for suffix in ("fx", "fy", "mz"):
            data[f"joint.{joint_name}.reaction_oracle.{suffix}"] = np.zeros(rows, dtype=np.float64)
            data[f"joint.{joint_name}.reaction_residual.{suffix}"] = np.zeros(
                rows, dtype=np.float64
            )
    for column in (
        "moment_balance_residual",
        "kkt_residual",
        "muscle_force_consistency_residual",
        "muscle_geometry_residual",
        "joint_reaction_force_residual",
        "joint_reaction_moment_residual",
        "control_bound_violation",
        "moment_arm_rank",
        "moment_arm_condition_number",
        "reserve_fraction_max",
    ):
        data[f"diagnostics.{column}"] = np.zeros(rows, dtype=np.float64)
    names = list(native_descriptors.OPENSIM_MS_SAMPLE_COLUMNS)
    assert set(names) == set(data)
    return {name: np.asarray(data[name], dtype=np.float64) for name in names}


def _native_bytes(
    overrides: dict[str, np.ndarray] | None = None, *, drop: str | None = None
) -> bytes:
    columns = _native_columns()
    if overrides:
        for name, values in overrides.items():
            columns[name] = np.asarray(values, dtype=np.float64)
    names = [name for name in native_descriptors.OPENSIM_MS_SAMPLE_COLUMNS if name != drop]
    schema = pa.schema([pa.field(name, pa.float64(), nullable=False) for name in names])
    table = pa.Table.from_arrays(
        [pa.array(columns[name], type=pa.float64()) for name in names], schema=schema
    )
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink, compression="zstd")
    return sink.getvalue().to_pybytes()


def _record(**overrides: Any) -> dict[str, Any]:
    metadata = fixture.metadata_object()
    record: dict[str, Any] = {
        "schema": native_descriptors.RECORD_SCHEMA,
        "completed": True,
        "failure": "",
        "sample_period_s": fixture.SAMPLE_PERIOD_S,
        "duration_s": fixture.DURATION_S,
        "configuration": {"activation_exponent": 2.0, "reserve_optimal_force_nm": 20.0},
        "kinematics": {
            "format": "opensim-mot",
            "sample_rate_hz": fixture.SAMPLE_RATE_HZ,
            "rows": fixture.ROWS,
            "native_angle_unit": "rad",
            "stored_angle_unit": "rad",
            "angles_converted_to_radians": False,
            "coordinates": list(fixture.COORDINATE_NAMES),
        },
        "external_loads": {
            "format": "opensim-externalloads-xml-and-mot-storage",
            "xml_file": fixture.EXTERNAL_LOADS_XML_FILE,
            "data_file": fixture.EXTERNAL_LOADS_FILE,
            "name": fixture.ACTIVE_EXTERNAL_FORCE_NAME,
            "applied_to_body": fixture.EXTERNAL_LOAD_APPLIED_BODY,
            "force_expressed_in_body": fixture.EXTERNAL_LOAD_FORCE_EXPRESSED_IN,
            "point_expressed_in_body": fixture.EXTERNAL_LOAD_POINT_EXPRESSED_IN,
            "force_identifier": fixture.EXTERNAL_LOAD_FORCE_IDENTIFIER,
            "point_identifier": fixture.EXTERNAL_LOAD_POINT_IDENTIFIER,
            "torque_identifier": fixture.EXTERNAL_LOAD_TORQUE_IDENTIFIER,
            "columns": list(fixture.EXTERNAL_FORCE_COLUMNS),
            "units": dict(fixture.EXTERNAL_LOAD_UNITS),
        },
        "differentiation": {
            "method": fixture.DIFFERENTIATION_METHOD,
            "method_version": fixture.DIFFERENTIATION_METHOD_VERSION,
            "filter_policy": fixture.FILTER_POLICY,
            "sample_period_s": fixture.SAMPLE_PERIOD_S,
        },
        "calibration": {
            "method": fixture.CALIBRATION_METHOD,
            "method_version": fixture.CALIBRATION_METHOD_VERSION,
            "transform": "identity",
        },
        "methods": {
            **fixture.METHODS,
            "recruitment": metadata["musculoskeletal_model"]["recruitment_assumptions"],
        },
        "recruitment": {
            "activation_exponent": 2.0,
            "reserve_optimal_force_nm": 20.0,
            "moment_arm_rank": 3,
            "nullspace_dimension": 5,
            "identifiability": metadata["musculoskeletal_model"]["recruitment_assumptions"][
                "identifiability"
            ],
        },
        "summary": {
            "moment_balance_residual_max_nm": 0.0,
            "kkt_optimality_residual_max": 0.0,
        },
        "synchronization_time_error_max_s": 0.0,
        "claim": fixture.metadata_object()["limitations"][0],
    }
    record.update(overrides)
    return record


def test_canonical_normalization_maps_every_published_quantity() -> None:
    record = _record()
    series = opensim_musculoskeletal.normalize(record, _native_bytes())
    assert [column.quantity_id for column in series.columns] == list(
        opensim_musculoskeletal.PUBLISHED_QUANTITY_IDS
    )
    assert len(series.columns) == len(opensim_musculoskeletal.PUBLISHED_QUANTITY_IDS)
    assert set(opensim_musculoskeletal.canonical_quantities()) == set(
        opensim_musculoskeletal.PUBLISHED_QUANTITY_IDS
    )
    mappings = opensim_musculoskeletal.canonical_mappings()
    assert set(mappings) == set(opensim_musculoskeletal.PUBLISHED_QUANTITY_IDS)
    # Knee angle and knee net moment are negated from OpenSim's flexion-negative convention.
    assert series.values("q.opensim.ms-knee-flexion")[0] == pytest.approx(
        -fixture.true_coordinates(0.0)["knee_flexion"]
    )
    hip_moment = series.values("q.opensim.ms-hip-net-moment")
    hip_native = _native_columns()["joint.hip_flexion.net_moment"]
    for canonical_value, native_value in zip(hip_moment, hip_native, strict=True):
        assert canonical_value == pytest.approx(native_value)
    # Knee net moment is the negated native joint moment.
    knee_native = _native_columns()["joint.knee_flexion.net_moment"]
    for canonical_value, native_value in zip(
        series.values("q.opensim.ms-knee-net-moment"), knee_native, strict=True
    ):
        assert canonical_value == pytest.approx(-native_value)
    force = series.values("q.opensim.ms-muscle-hip-flexor-force")
    activation = series.values("q.opensim.ms-muscle-hip-flexor-activation")
    assert force[0] == pytest.approx(12.5)
    assert activation[0] == pytest.approx(0.05)
    assert len(series.values("q.opensim.ms-hip-joint-reaction-fx")) == fixture.ROWS
    assert len(series.values("q.opensim.ms-hip-reserve-generalized-force")) == fixture.ROWS


def test_canonical_series_roundtrips_through_parquet() -> None:
    series = opensim_musculoskeletal.normalize(_record(), _native_bytes())
    canonical_bytes = canonical_parquet_bytes(series)
    roundtrip = read_canonical_parquet(canonical_bytes)
    assert roundtrip == series


def test_time_grid_check_passes_and_rejects_off_grid() -> None:
    record = _record()
    series = opensim_musculoskeletal.normalize(record, _native_bytes())
    check = opensim_musculoskeletal.verify_time_grid(series, record)
    assert check.status == "pass"
    shortened = type(series)(
        t=series.t[:-1],
        columns=tuple(
            type(column)(
                name=column.name,
                quantity_id=column.quantity_id,
                quantity_version=column.quantity_version,
                unit=column.unit,
                frame_id=column.frame_id,
                sign_convention=column.sign_convention,
                sampling_kind=column.sampling_kind,
                time_basis=column.time_basis,
                transform=column.transform,
                source=column.source,
                values=column.values[:-1],
            )
            for column in series.columns
        ),
    )
    assert opensim_musculoskeletal.verify_time_grid(shortened, record).status == "fail"


def test_metric_results_cover_every_declared_metric() -> None:
    record = _record()
    series, _, checks = opensim_musculoskeletal.normalize_and_verify(record, _native_bytes(), None)
    # The synthetic zero-geometry/force table fails oracle checks but still normalizes.
    assert len(checks) == 10
    assert {check.check_id for check in checks} == {
        "time-grid",
        "canonical-roundtrip",
        "canonical-sign-oracle",
        "muscle-geometry-oracle",
        "muscle-force-oracle",
        "recruitment-kkt-oracle",
        "multibody-net-moment-oracle",
        "joint-reaction-oracle",
        "synchronization-oracle",
        "recruitment-identifiability",
    }
    metrics = opensim_musculoskeletal.metric_results(series)
    assert {metric.metric_id for metric in metrics} == set(case.METRIC_IDS)
    assert len(metrics) == 10
    by_id = {metric.metric_id: metric for metric in metrics}
    # Zero diagnostics pass the criterion metrics; peaks are reported.
    assert by_id["m.opensim.ms-moment-balance-residual.maximum"].status == "pass"
    assert by_id["m.opensim.ms-kkt-optimality-residual.maximum"].status == "pass"
    assert by_id["m.opensim.ms-hip-joint-reaction-fy.maximum"].status == "reported"


def test_canonical_catalogue_and_factor_values() -> None:
    record = _record()
    samples = _native_bytes()
    series = opensim_musculoskeletal.normalize(record, samples)
    catalogue = opensim_musculoskeletal.canonical_catalogue(series, record, samples_sha256="a" * 64)
    assert catalogue["rows"] == fixture.ROWS
    assert len(catalogue["columns"]) == len(opensim_musculoskeletal.PUBLISHED_QUANTITY_IDS)
    assert catalogue["identifiability"]
    assert "calibration_vs_validation" in catalogue
    assert "applicability" in catalogue
    assert catalogue["methods"]["muscle_force_estimation"]["method_id"]
    assert "estimated" in catalogue["claim"]
    assert "not measured" in catalogue["claim"]
    values = opensim_musculoskeletal.factor_case_values(record)
    assert values == {
        "f.opensim.ms-activation-exponent": 2.0,
        "f.opensim.ms-reserve-optimal-force": 20.0,
    }
    bad = _record(configuration={"activation_exponent": 0.1, "reserve_optimal_force_nm": 20.0})
    with pytest.raises(NormalizationError):
        opensim_musculoskeletal.factor_case_values(bad)
    with pytest.raises(NormalizationError):
        opensim_musculoskeletal.factor_case_values(_record(configuration={}))
    with pytest.raises(NormalizationError):
        opensim_musculoskeletal.factor_case_values(
            _record(configuration={"activation_exponent": True, "reserve_optimal_force_nm": 20.0})
        )


def test_adapter_checks_are_shaped_from_record_checks() -> None:
    record = _record(
        checks=[
            {
                "criterion_id": "opensim.ms.moment-balance-residual",
                "group": "force-balance",
                "label": "x",
                "unit": "N*m",
                "bound": "<= 0.005",
                "rationale": "x",
                "value": 0.0,
                "status": "pass",
            }
        ]
    )
    checks = opensim_musculoskeletal.adapter_checks(record)
    assert checks[0]["criterion_id"] == "opensim.ms.moment-balance-residual"
    assert checks[0]["status"] == "pass"
    with pytest.raises(NormalizationError):
        opensim_musculoskeletal.adapter_checks(_record(checks="bad"))
    with pytest.raises(NormalizationError):
        opensim_musculoskeletal.adapter_checks(_record(checks=[{"criterion_id": ""}]))
    with pytest.raises(NormalizationError):
        opensim_musculoskeletal.adapter_checks(
            _record(checks=[{"criterion_id": "x", "value": float("nan")}])
        )


@pytest.mark.parametrize(
    "record",
    [
        _record(schema="other"),
        _record(completed=False),
        _record(failure="boom"),
        _record(sample_period_s=0.02),
        _record(duration_s=3.0),
    ],
)
def test_normalize_refuses_records_outside_the_declared_contract(record: dict[str, Any]) -> None:
    with pytest.raises(NormalizationError):
        opensim_musculoskeletal.normalize(record, _native_bytes())


def test_normalize_refuses_malformed_or_nonfinite_native_bytes() -> None:
    with pytest.raises(NormalizationError):
        opensim_musculoskeletal.normalize(_record(), b"not parquet")
    with pytest.raises(NormalizationError):
        opensim_musculoskeletal.normalize(
            _record(), _native_bytes({"muscle.hip_flexor.force": np.full(fixture.ROWS, np.nan)})
        )
    with pytest.raises(NormalizationError):
        opensim_musculoskeletal.normalize(_record(), _native_bytes(drop="muscle.hip_flexor.force"))


def test_verify_oracles_refuses_a_record_without_configuration() -> None:
    record = _record(configuration=None)
    series = opensim_musculoskeletal.normalize(_record(), _native_bytes())
    checks = opensim_musculoskeletal.verify_oracles(series, record, _native_bytes())
    assert len(checks) == 6
    assert all(check.status == "fail" for check in checks)
    assert {check.check_id for check in checks} == {
        "muscle-geometry-oracle",
        "muscle-force-oracle",
        "recruitment-kkt-oracle",
        "multibody-net-moment-oracle",
        "joint-reaction-oracle",
        "recruitment-identifiability",
    }
    assert all("configuration" in check.detail for check in checks)
