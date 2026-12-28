"""Engine-free normalization, oracle and catalogue tests for the OpenSim slice."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from dynamisbench.adapters.opensim import fixture
from dynamisbench.normalization.canonical import (
    NormalizationError,
    canonical_parquet_bytes,
    read_canonical_parquet,
)
from dynamisbench.pipeline import opensim


def _native_bytes() -> bytes:
    rows = fixture.ROWS
    times = np.asarray(fixture.TIMES_S, dtype=np.float64)
    data: dict[str, np.ndarray] = {"t": times}
    for name in fixture.COORDINATE_NAMES:
        data[f"coordinate.{name}.angle"] = np.asarray(
            [fixture.true_coordinates(t)[name] for t in fixture.TIMES_S], dtype=np.float64
        )
    for marker in fixture.MARKER_NAMES:
        data[f"marker.{marker}.error"] = np.full(rows, 0.001, dtype=np.float64)
    data["marker.error.rms"] = np.full(rows, 0.001, dtype=np.float64)
    data["marker.error.max"] = np.full(rows, 0.001, dtype=np.float64)
    for body in fixture.BODY_NAMES:
        for axis in "xyz":
            data[f"body.{body}.origin.{axis}"] = np.zeros(rows, dtype=np.float64)
    for marker in fixture.MARKER_NAMES:
        for axis in "xyz":
            data[f"marker.{marker}.model.{axis}"] = np.zeros(rows, dtype=np.float64)
            data[f"marker.{marker}.measured.{axis}"] = np.zeros(rows, dtype=np.float64)
    names = ["t", *[name for name in data if name != "t"]]
    schema = pa.schema([pa.field(name, pa.float64(), nullable=False) for name in names])
    table = pa.Table.from_arrays(
        [pa.array(data[name], type=pa.float64()) for name in names], schema=schema
    )
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink, compression="zstd")
    return sink.getvalue().to_pybytes()


def _record(**overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "schema": "dynamisbench.opensim.scaling-ik.native-record/1",
        "completed": True,
        "failure": "",
        "sample_period_s": fixture.SAMPLE_PERIOD_S,
        "duration_s": fixture.DURATION_S,
        "configuration": {"ik_accuracy": 1e-5, "hip_marker_weight": 1.0},
        "scale_factors": {
            body: list(factors) for body, factors in fixture.SUBJECT_SCALE_FACTORS.items()
        },
        "ik": {
            "accuracy": 1e-5,
            "max_rms_marker_error_m": 0.001,
            "max_max_marker_error_m": 0.001,
        },
    }
    record.update(overrides)
    return record


def _checks(record: dict[str, Any], samples: bytes) -> dict[str, str]:
    series, canonical_bytes, checks = opensim.normalize_and_verify(record, samples, None)
    assert read_canonical_parquet(canonical_bytes) == series
    return {check.check_id: check.status for check in checks}


def test_canonical_mappings_are_versioned_and_sign_matches_metadata() -> None:
    mappings = opensim.canonical_mappings()
    assert set(mappings) == set(opensim.PUBLISHED_QUANTITY_IDS)
    assert mappings["q.opensim.knee-flexion"].transform_name == "negate"
    assert mappings["q.opensim.hip-flexion"].transform_name == "identity"
    assert mappings["q.opensim.ankle-dorsiflexion"].transform_name == "identity"
    assert all(mapping.transform_version == "1.0.0" for mapping in mappings.values())
    assert len(opensim.canonical_quantities()) == 5


def test_normalize_produces_five_canonical_channels_with_correct_signs() -> None:
    samples = _native_bytes()
    record = _record()
    series = opensim.normalize(record, samples)
    assert len(series.columns) == 5
    assert len(series.t) == fixture.ROWS
    assert [column.quantity_id for column in series.columns] == list(opensim.PUBLISHED_QUANTITY_IDS)
    for index, time_s in enumerate(fixture.TIMES_S):
        truth = fixture.true_coordinates(time_s)
        assert series.values("q.opensim.hip-flexion")[index] == pytest.approx(truth["hip_flexion"])
        assert series.values("q.opensim.knee-flexion")[index] == pytest.approx(
            -truth["knee_flexion"]
        )
        assert series.values("q.opensim.ankle-dorsiflexion")[index] == pytest.approx(
            truth["ankle_dorsiflexion"]
        )
    assert all(
        value == pytest.approx(0.001) for value in series.values("q.opensim.ik-marker-error-rms")
    )
    catalogue = opensim.canonical_catalogue(series, record, samples_sha256="a" * 64)
    assert catalogue["rows"] == fixture.ROWS
    assert len(catalogue["columns"]) == 5
    assert len(catalogue["quantities"]) == 5
    assert catalogue["sample_period_s"] == fixture.SAMPLE_PERIOD_S
    assert catalogue["duration_s"] == fixture.DURATION_S


def test_normalize_and_verify_pass_for_consistent_native_bytes() -> None:
    samples = _native_bytes()
    series, canonical_bytes, checks = opensim.normalize_and_verify(_record(), samples, None)
    assert canonical_parquet_bytes(series) == canonical_bytes
    assert {check.check_id: check.status for check in checks} == {
        "time-grid": "pass",
        "canonical-roundtrip": "pass",
        "angle-sign-oracle": "pass",
        "marker-residual-oracle": "pass",
        "scaling-oracle": "pass",
        "fit-summary-oracle": "pass",
    }
    metrics = {metric.metric_id: metric for metric in opensim.metric_results(series)}
    assert metrics["m.opensim.ik-marker-rms.maximum"].status == "pass"
    assert metrics["m.opensim.ik-marker-max.maximum"].status == "pass"
    assert metrics["m.opensim.knee-flexion.maximum"].status == "reported"
    assert metrics["m.opensim.hip-flexion.maximum"].status == "reported"


def test_oracles_fail_when_record_or_native_relations_are_inconsistent() -> None:
    samples = _native_bytes()
    wrong_scale = _record(
        scale_factors={
            "thigh": [1.0, 1.0, 1.0],
            "shank": [1.06, 1.06, 1.06],
            "foot": [0.95, 0.95, 0.95],
        }
    )
    assert _checks(wrong_scale, samples)["scaling-oracle"] == "fail"
    wrong_summary = _record(
        ik={"accuracy": 1e-5, "max_rms_marker_error_m": 0.002, "max_max_marker_error_m": 0.001}
    )
    assert _checks(wrong_summary, samples)["fit-summary-oracle"] == "fail"
    series, _, checks = opensim.normalize_and_verify(_record(), samples, None)
    assert series.values("q.opensim.knee-flexion")[0] == pytest.approx(
        -fixture.true_coordinates(0.0)["knee_flexion"]
    )

    # Corrupt the native RMS column so it no longer equals the per-marker residual definition.
    table = pq.read_table(pa.BufferReader(samples))
    names = table.schema.names
    rms = np.array(table["marker.error.rms"].to_numpy(), dtype=np.float64, copy=True)
    rms[0] = 0.5
    columns = [
        pa.array(rms if name == "marker.error.rms" else table[name].to_numpy(), type=pa.float64())
        for name in names
    ]
    schema = pa.schema([pa.field(name, pa.float64(), nullable=False) for name in names])
    corrupt_table = pa.Table.from_arrays(columns, schema=schema)
    sink = pa.BufferOutputStream()
    pq.write_table(corrupt_table, sink, compression="zstd")
    corrupt = sink.getvalue().to_pybytes()
    assert _checks(_record(), corrupt)["marker-residual-oracle"] == "fail"


def test_normalize_refuses_bad_schema_incomplete_record_and_missing_columns() -> None:
    samples = _native_bytes()
    with pytest.raises(NormalizationError):
        opensim.normalize(_record(schema="other"), samples)
    with pytest.raises(NormalizationError):
        opensim.normalize(_record(completed=False), samples)
    with pytest.raises(NormalizationError):
        opensim.normalize(_record(failure="boom"), samples)
    with pytest.raises(NormalizationError):
        opensim.normalize(_record(sample_period_s=0.02), samples)
    with pytest.raises(NormalizationError):
        opensim.normalize(_record(duration_s=3.0), samples)
    with pytest.raises(NormalizationError):
        opensim.normalize(_record(), b"not parquet")


def test_factor_case_values_validate_the_native_configuration() -> None:
    values = opensim.factor_case_values(_record())
    assert values == {
        "f.opensim.ik-accuracy": 1e-5,
        "f.opensim.hip-marker-weight": 1.0,
    }
    with pytest.raises(NormalizationError):
        opensim.factor_case_values(_record(configuration={"ik_accuracy": 1e-5}))
    with pytest.raises(NormalizationError):
        opensim.factor_case_values(
            _record(configuration={"ik_accuracy": 1.0, "hip_marker_weight": 1.0})
        )


def test_metric_results_keep_benchmark_declaration_order() -> None:
    from dynamisbench.adapters.opensim import case

    series = opensim.normalize(_record(), _native_bytes())
    metrics = opensim.metric_results(series)
    assert [metric.metric_id for metric in metrics] == [
        str(metric.metric_id) for metric in case.benchmark_release().metrics
    ]
    assert {metric.metric_id for metric in metrics} == {
        "m.opensim.ik-marker-rms.maximum",
        "m.opensim.ik-marker-max.maximum",
        "m.opensim.knee-flexion.maximum",
        "m.opensim.hip-flexion.maximum",
    }
    assert all(math.isfinite(metric.value) for metric in metrics if metric.value is not None)
