"""Engine-free normalization, oracle, metric and catalogue tests for inverse dynamics."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from dynamisbench.adapters.opensim.inverse_dynamics import (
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
from dynamisbench.pipeline import opensim_inverse_dynamics


def _native_columns() -> dict[str, np.ndarray]:
    times = fixture.TIMES_S
    coordinates = {
        name: tuple(fixture.true_coordinates(t)[name] for t in times)
        for name in fixture.COORDINATE_NAMES
    }
    loads = tuple(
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
        for t in times
    )
    analyzed = analytic.evaluate_series(times, coordinates, loads)
    rows = fixture.ROWS
    data: dict[str, Any] = {"t": np.asarray(times, dtype=np.float64)}
    for index, name in enumerate(fixture.COORDINATE_NAMES):
        moments = np.asarray([row[index] for row in analyzed.moments], dtype=np.float64)
        speeds = np.asarray(analyzed.speeds[index], dtype=np.float64)
        data[f"coordinate.{name}.angle"] = np.asarray(coordinates[name], dtype=np.float64)
        data[f"coordinate.{name}.speed"] = speeds
        data[f"coordinate.{name}.acceleration"] = np.asarray(
            analyzed.accelerations[index], dtype=np.float64
        )
        data[f"joint.{name}.moment"] = moments
        data[f"joint.{name}.analytic_moment"] = moments.copy()
        data[f"joint.{name}.moment_residual"] = np.zeros(rows, dtype=np.float64)
        data[f"joint.{name}.power"] = moments * speeds
    data["joint.moment_residual.max"] = np.zeros(rows, dtype=np.float64)
    data["external_force.x"] = np.asarray([frame.force_x for frame in loads], dtype=np.float64)
    data["external_force.y"] = np.asarray([frame.force_y for frame in loads], dtype=np.float64)
    data["external_force.z"] = np.asarray([frame.force_z for frame in loads], dtype=np.float64)
    data["external_cop.x"] = np.asarray([frame.cop_x for frame in loads], dtype=np.float64)
    data["external_cop.y"] = np.asarray([frame.cop_y for frame in loads], dtype=np.float64)
    data["external_cop.z"] = np.asarray([frame.cop_z for frame in loads], dtype=np.float64)
    data["external_moment.x"] = np.asarray([frame.torque_x for frame in loads], dtype=np.float64)
    data["external_moment.y"] = np.asarray([frame.torque_y for frame in loads], dtype=np.float64)
    data["external_moment.z"] = np.asarray([frame.torque_z for frame in loads], dtype=np.float64)
    data["kinetic.total"] = np.asarray(analyzed.kinetic_energy, dtype=np.float64)
    for body in fixture.BODY_NAMES:
        for axis in "xyz":
            data[f"body.{body}.origin.{axis}"] = np.zeros(rows, dtype=np.float64)
    for marker in fixture.MARKER_NAMES:
        for axis in "xyz":
            data[f"marker.{marker}.model.{axis}"] = np.zeros(rows, dtype=np.float64)
    names = list(native_descriptors.OPENSIM_ID_SAMPLE_COLUMNS)
    assert set(names) == set(data)
    return {name: np.asarray(data[name], dtype=np.float64) for name in names}


def _native_bytes(
    overrides: dict[str, np.ndarray] | None = None, *, drop: str | None = None
) -> bytes:
    columns = _native_columns()
    if overrides:
        for name, values in overrides.items():
            columns[name] = np.asarray(values, dtype=np.float64)
    names = [name for name in native_descriptors.OPENSIM_ID_SAMPLE_COLUMNS if name != drop]
    schema = pa.schema([pa.field(name, pa.float64(), nullable=False) for name in names])
    table = pa.Table.from_arrays(
        [pa.array(columns[name], type=pa.float64()) for name in names], schema=schema
    )
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink, compression="zstd")
    return sink.getvalue().to_pybytes()


def _record(**overrides: Any) -> dict[str, Any]:
    columns = _native_columns()
    record: dict[str, Any] = {
        "schema": native_descriptors.RECORD_SCHEMA,
        "completed": True,
        "failure": "",
        "sample_period_s": fixture.SAMPLE_PERIOD_S,
        "duration_s": fixture.DURATION_S,
        "configuration": {"cop_offset_x_m": 0.0},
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
            "applied_cop_offset_x_m": 0.0,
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
        "solver": {
            "solver": "OpenSim InverseDynamicsSolver",
            "precision": "float64",
            "applied_loads": "model-gravity-and-one-ExternalForce",
            "returned_quantity": "net-generalized-joint-moments-N*m",
        },
        "moment_residual_max_nm": 0.0,
        "synchronization_time_error_max_s": 0.0,
        "kinetic_energy_max_j": float(np.max(columns["kinetic.total"])),
    }
    record.update(overrides)
    return record


def _checks(record: dict[str, Any], samples: bytes) -> dict[str, str]:
    series, canonical_bytes, checks = opensim_inverse_dynamics.normalize_and_verify(
        record, samples, None
    )
    assert read_canonical_parquet(canonical_bytes) == series
    return {check.check_id: check.status for check in checks}


def test_canonical_mappings_are_versioned_and_match_metadata() -> None:
    mappings = opensim_inverse_dynamics.canonical_mappings()
    assert set(mappings) == set(opensim_inverse_dynamics.PUBLISHED_QUANTITY_IDS)
    assert mappings["q.opensim.knee-flexion"].transform_name == "negate"
    assert mappings["q.opensim.id-knee-flexion-moment"].transform_name == "negate"
    assert mappings["q.opensim.id-hip-flexion-moment"].transform_name == "identity"
    assert mappings["q.opensim.id-knee-flexion-power"].transform_name == "identity"
    assert mappings["q.opensim.id-ground-reaction-force-y"].transform_name == "identity"
    assert all(mapping.transform_version == "1.0.0" for mapping in mappings.values())
    assert len(opensim_inverse_dynamics.canonical_quantities()) == 15


def test_normalize_produces_fifteen_canonical_channels_with_declared_signs() -> None:
    samples = _native_bytes()
    record = _record()
    series = opensim_inverse_dynamics.normalize(record, samples)
    assert len(series.columns) == 15
    assert len(series.t) == fixture.ROWS
    assert [column.quantity_id for column in series.columns] == list(
        opensim_inverse_dynamics.PUBLISHED_QUANTITY_IDS
    )
    native = _native_columns()
    for index, time_s in enumerate(fixture.TIMES_S):
        truth = fixture.true_coordinates(time_s)
        assert series.values("q.opensim.hip-flexion")[index] == pytest.approx(truth["hip_flexion"])
        assert series.values("q.opensim.knee-flexion")[index] == pytest.approx(
            -truth["knee_flexion"]
        )
        assert series.values("q.opensim.id-knee-flexion-moment")[index] == pytest.approx(
            -native["joint.knee_flexion.moment"][index]
        )
        assert series.values("q.opensim.id-hip-flexion-moment")[index] == pytest.approx(
            native["joint.hip_flexion.moment"][index]
        )
        assert series.values("q.opensim.id-ground-reaction-force-y")[index] == pytest.approx(
            native["external_force.y"][index]
        )
    assert all(
        value == pytest.approx(0.0)
        for value in series.values("q.opensim.id-moment-verification-residual-max")
    )
    catalogue = opensim_inverse_dynamics.canonical_catalogue(
        series, record, samples_sha256="a" * 64
    )
    assert catalogue["rows"] == fixture.ROWS
    assert len(catalogue["columns"]) == 15
    assert len(catalogue["quantities"]) == 15
    assert catalogue["sample_period_s"] == fixture.SAMPLE_PERIOD_S
    assert catalogue["duration_s"] == fixture.DURATION_S


def test_normalize_and_verify_pass_for_consistent_native_bytes() -> None:
    samples = _native_bytes()
    series, canonical_bytes, checks = opensim_inverse_dynamics.normalize_and_verify(
        _record(), samples, None
    )
    assert canonical_parquet_bytes(series) == canonical_bytes
    assert {check.check_id: check.status for check in checks} == {
        "time-grid": "pass",
        "canonical-roundtrip": "pass",
        "canonical-sign-oracle": "pass",
        "differentiation-speed-oracle": "pass",
        "differentiation-acceleration-oracle": "pass",
        "synchronization-oracle": "pass",
        "multibody-moment-oracle": "pass",
        "residual-column-oracle": "pass",
        "kinetic-energy-oracle": "pass",
    }
    metrics = {
        metric.metric_id: metric for metric in opensim_inverse_dynamics.metric_results(series)
    }
    assert metrics["m.opensim.id-moment-residual.maximum"].status == "pass"
    assert metrics["m.opensim.id-hip-flexion-moment.maximum"].status == "reported"
    assert metrics["m.opensim.id-knee-flexion-moment.maximum"].status == "reported"
    assert metrics["m.opensim.id-ankle-dorsiflexion-moment.maximum"].status == "reported"
    assert metrics["m.opensim.id-total-kinetic-energy.maximum"].status == "reported"
    assert metrics["m.opensim.id-ground-reaction-force-y.maximum"].status == "reported"


def test_oracles_fail_when_native_or_record_relations_are_inconsistent() -> None:
    samples = _native_bytes()
    columns = _native_columns()
    corrupted_moment = columns["joint.hip_flexion.moment"].copy()
    corrupted_moment[0] += 1.0
    assert (
        _checks(
            _record(),
            _native_bytes({"joint.hip_flexion.moment": corrupted_moment}),
        )["multibody-moment-oracle"]
        == "fail"
    )
    corrupted_analytic = columns["joint.knee_flexion.analytic_moment"].copy()
    corrupted_analytic[0] += 0.5
    checks = _checks(
        _record(),
        _native_bytes({"joint.knee_flexion.analytic_moment": corrupted_analytic}),
    )
    assert checks["multibody-moment-oracle"] == "pass"
    assert checks["residual-column-oracle"] == "fail"
    corrupted_speed = columns["coordinate.hip_flexion.speed"].copy()
    corrupted_speed[0] += 0.1
    assert (
        _checks(_record(), _native_bytes({"coordinate.hip_flexion.speed": corrupted_speed}))[
            "differentiation-speed-oracle"
        ]
        == "fail"
    )
    corrupted_acceleration = columns["coordinate.hip_flexion.acceleration"].copy()
    corrupted_acceleration[0] += 0.1
    assert (
        _checks(
            _record(),
            _native_bytes({"coordinate.hip_flexion.acceleration": corrupted_acceleration}),
        )["differentiation-acceleration-oracle"]
        == "fail"
    )
    corrupted_energy = columns["kinetic.total"].copy()
    corrupted_energy[0] += 1.0
    assert (
        _checks(_record(), _native_bytes({"kinetic.total": corrupted_energy}))[
            "kinetic-energy-oracle"
        ]
        == "fail"
    )
    corrupted_force = columns["external_force.y"].copy()
    corrupted_force[0] += 10.0
    assert (
        _checks(_record(), _native_bytes({"external_force.y": corrupted_force}))[
            "multibody-moment-oracle"
        ]
        == "fail"
    )
    assert _checks(_record(moment_residual_max_nm=1.0), samples)["residual-column-oracle"] == "fail"
    assert (
        _checks(_record(synchronization_time_error_max_s=1.0), samples)["synchronization-oracle"]
        == "fail"
    )
    assert _checks(_record(kinetic_energy_max_j=999.0), samples)["kinetic-energy-oracle"] == "fail"


def test_normalize_refuses_bad_schema_incomplete_record_and_missing_columns() -> None:
    samples = _native_bytes()
    with pytest.raises(NormalizationError):
        opensim_inverse_dynamics.normalize(_record(schema="other"), samples)
    with pytest.raises(NormalizationError):
        opensim_inverse_dynamics.normalize(_record(completed=False), samples)
    with pytest.raises(NormalizationError):
        opensim_inverse_dynamics.normalize(_record(failure="boom"), samples)
    with pytest.raises(NormalizationError):
        opensim_inverse_dynamics.normalize(_record(sample_period_s=0.02), samples)
    with pytest.raises(NormalizationError):
        opensim_inverse_dynamics.normalize(_record(duration_s=3.0), samples)
    with pytest.raises(NormalizationError):
        opensim_inverse_dynamics.normalize(_record(), b"not parquet")
    with pytest.raises(NormalizationError):
        opensim_inverse_dynamics.normalize(
            _record(), _native_bytes(drop="joint.knee_flexion.moment")
        )


def test_factor_case_values_validate_the_native_configuration() -> None:
    values = opensim_inverse_dynamics.factor_case_values(_record())
    assert values == {"f.opensim.id-cop-offset-x": 0.0}
    with pytest.raises(NormalizationError):
        opensim_inverse_dynamics.factor_case_values(_record(configuration={}))
    with pytest.raises(NormalizationError):
        opensim_inverse_dynamics.factor_case_values(_record(configuration={"cop_offset_x_m": 0.5}))


def test_metric_results_keep_benchmark_declaration_order() -> None:
    series = opensim_inverse_dynamics.normalize(_record(), _native_bytes())
    metrics = opensim_inverse_dynamics.metric_results(series)
    assert [metric.metric_id for metric in metrics] == [
        str(metric.metric_id) for metric in case.benchmark_release().metrics
    ]
    assert {metric.metric_id for metric in metrics} == {
        "m.opensim.id-moment-residual.maximum",
        "m.opensim.id-hip-flexion-moment.maximum",
        "m.opensim.id-knee-flexion-moment.maximum",
        "m.opensim.id-ankle-dorsiflexion-moment.maximum",
        "m.opensim.id-total-kinetic-energy.maximum",
        "m.opensim.id-ground-reaction-force-y.maximum",
    }
    assert all(math.isfinite(metric.value) for metric in metrics if metric.value is not None)
