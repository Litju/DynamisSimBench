"""Engine-free normalization, mapping, metric and catalogue tests for optimal-control runs."""

from __future__ import annotations

import copy
from collections.abc import Iterator, Sequence
from dataclasses import replace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from dynamisbench.adapters.opensim.optimal_control import (
    analytic,
    contract,
    fixture,
    native_descriptors,
    pins,
)
from dynamisbench.normalization.canonical import CanonicalSeries, NormalizationError
from dynamisbench.pipeline import opensim_optimal_control as oc
from tests.execution.opensim_optimal_control.sealed_tamper import (
    CONTROL_ORACLE_CONTROL_DELTA,
    STATE_SPEED_CONTROL_DELTA,
    STATE_VALUE_CONTROL_DELTA,
)


@pytest.fixture(scope="module", autouse=True)
def _cached_oracle() -> Iterator[None]:
    cache: dict[tuple[int, float], analytic.OracleSolution] = {}
    original = analytic.solve_oracle

    def cached(task: int, control_bound: float, **kwargs: Any) -> analytic.OracleSolution:
        if kwargs:
            return original(task, control_bound, **kwargs)
        key = (task, float(control_bound))
        if key not in cache:
            cache[key] = original(task, control_bound)
        return cache[key]

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(analytic, "solve_oracle", cached)
    yield
    monkeypatch.undo()


def _parquet_bytes(columns: dict[str, tuple[float, ...]]) -> bytes:
    names = native_descriptors.OPENSIM_OC_SAMPLE_COLUMNS
    schema = pa.schema([pa.field(name, pa.float64(), nullable=False) for name in names])
    table = pa.Table.from_arrays(
        [pa.array(columns[name], type=pa.float64()) for name in names], schema=schema
    )
    sink = pa.BufferOutputStream()
    pq.write_table(
        table,
        sink,
        compression="zstd",
        compression_level=3,
        use_dictionary=False,
        write_statistics=False,
    )
    return sink.getvalue().to_pybytes()


def _native_columns_and_record() -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    mesh = 40
    rows = 2 * mesh + 1
    spacing = fixture.DURATION_S / (2 * mesh)
    times = tuple(index * spacing for index in range(rows))
    oracle = analytic.solve_oracle(0, 1.0)
    states, controls = oracle.evaluate(times)
    oracle_states, oracle_controls = states, controls
    value_defects, speed_defects = analytic.local_dynamics_defect(times, states, controls)
    columns: dict[str, list[float]] = {
        name: [] for name in native_descriptors.OPENSIM_OC_SAMPLE_COLUMNS
    }
    for index, time_s in enumerate(times):
        state = states[index]
        control = controls[index]
        reference_hip, reference_knee = fixture.reference_angles(time_s)
        positions = analytic.body_positions(state[0], state[1])
        columns["t"].append(float(time_s))
        columns["state.hip_angle"].append(state[0])
        columns["state.knee_angle"].append(state[1])
        columns["state.hip_speed"].append(state[2])
        columns["state.knee_speed"].append(state[3])
        columns["control.tau_hip"].append(control[0])
        columns["control.tau_knee"].append(control[1])
        columns["torque.tau_hip_nm"].append(control[0] * fixture.ACTUATOR_SPECS[0].optimal_force_nm)
        columns["torque.tau_knee_nm"].append(
            control[1] * fixture.ACTUATOR_SPECS[1].optimal_force_nm
        )
        columns["reference.hip_angle"].append(reference_hip)
        columns["reference.knee_angle"].append(reference_knee)
        columns["oracle.hip_angle"].append(oracle_states[index][0])
        columns["oracle.knee_angle"].append(oracle_states[index][1])
        columns["oracle.hip_speed"].append(oracle_states[index][2])
        columns["oracle.knee_speed"].append(oracle_states[index][3])
        columns["oracle.control.tau_hip"].append(oracle_controls[index][0])
        columns["oracle.control.tau_knee"].append(oracle_controls[index][1])
        columns["state_error.hip_angle"].append(0.0)
        columns["state_error.knee_angle"].append(0.0)
        columns["state_error.hip_speed"].append(0.0)
        columns["state_error.knee_speed"].append(0.0)
        columns["control_error.tau_hip"].append(0.0)
        columns["control_error.tau_knee"].append(0.0)
        effort = control[0] ** 2 + control[1] ** 2
        columns["objective.effort_rate"].append(effort)
        columns["objective.tracking_rate"].append(0.0)
        columns["dynamics_defect.value_max"].append(value_defects[index])
        columns["dynamics_defect.speed_max"].append(speed_defects[index])
        for body in ("thigh", "shank"):
            for suffix in ("origin", "com"):
                point = positions[f"body.{body}.{suffix}"]
                columns[f"body.{body}.{suffix}.x"].append(point[0])
                columns[f"body.{body}.{suffix}.y"].append(point[1])
                columns[f"body.{body}.{suffix}.z"].append(0.0)
        for joint in ("hip", "knee"):
            point = positions[f"joint.{joint}.position"]
            columns[f"joint.{joint}.position.x"].append(point[0])
            columns[f"joint.{joint}.position.y"].append(point[1])
            columns[f"joint.{joint}.position.z"].append(0.0)
    tuple_columns = {name: tuple(values) for name, values in columns.items()}
    summary = {field: 0.0 for field in fixture.SUMMARY_FIELDS}
    summary["objective"] = oracle.objective
    summary["objective_effort"] = oracle.objective
    summary["objective_tracking"] = 0.0
    summary["oracle_shooting_residual_max"] = oracle.shooting_residual_max
    summary["oracle_step_halving_relative_change"] = oracle.step_halving_relative_change
    summary["oracle_discretization_error"] = oracle.discretization_error
    summary["peak_control_abs"] = max(abs(value) for control in controls for value in control)
    summary["peak_torque_nm"] = max(abs(control[0]) * 40.0 for control in controls) + max(
        abs(control[1]) * 20.0 for control in controls
    )
    record: dict[str, Any] = {
        "schema": native_descriptors.RECORD_SCHEMA,
        "completed": True,
        "failure": "",
        "configuration": {
            "task": "prediction",
            "task_value": 0,
            "control_bound": 1.0,
            "mesh_intervals": 40,
            "max_iterations": 1000,
        },
        "task": "prediction",
        "task_statement": fixture.TASK_STATEMENTS[0],
        "duration_s": fixture.DURATION_S,
        "rows": rows,
        "finest_mesh_intervals": mesh,
        "sample_spacing_s": spacing,
        "progress_mode": "live-subinterpreter",
        "levels": [
            {"level": 1, "mesh_intervals": 10, "objective": oracle.objective * 1.01},
            {"level": 2, "mesh_intervals": 20, "objective": oracle.objective * 1.0005},
            {"level": 3, "mesh_intervals": 40, "objective": oracle.objective},
        ],
        "summary": summary,
        "methods": {"optimal_control": {"method_id": "opensim.moco.casadisolver.hermite-simpson"}},
        "solver": {"solver_class": "MocoCasADiSolver"},
        "initial_guess": {"policy": "cold start"},
        "claim": contract.EXECUTION_CLAIM,
        "gates": [
            {
                "criterion_id": "opensim.oc.solver-status",
                "group": "solver",
                "label": "All levels solved",
                "unit": "levels",
                "value": 3.0,
                "threshold": 3.0,
                "status": "pass",
                "detail": "",
            }
        ],
    }
    return record, tuple_columns


def _columns_state(columns: dict[str, tuple[float, ...]]) -> tuple[tuple[float, ...], ...]:
    return tuple(
        (
            columns["state.hip_angle"][index],
            columns["state.knee_angle"][index],
            columns["state.hip_speed"][index],
            columns["state.knee_speed"][index],
        )
        for index in range(len(columns["t"]))
    )


def _columns_controls(
    columns: dict[str, tuple[float, ...]],
) -> tuple[tuple[float, float], ...]:
    return tuple(
        (columns["control.tau_hip"][index], columns["control.tau_knee"][index])
        for index in range(len(columns["t"]))
    )


def _control_columns(
    columns: dict[str, tuple[float, ...]],
    controls: tuple[tuple[float, float], ...],
) -> dict[str, tuple[float, ...]]:
    new = dict(columns)
    new["control.tau_hip"] = tuple(control[0] for control in controls)
    new["control.tau_knee"] = tuple(control[1] for control in controls)
    new["torque.tau_hip_nm"] = tuple(control[0] * 40.0 for control in controls)
    new["torque.tau_knee_nm"] = tuple(control[1] * 20.0 for control in controls)
    return new


def _recompute_defect_columns(
    columns: dict[str, tuple[float, ...]],
) -> dict[str, tuple[float, ...]]:
    new = dict(columns)
    value_defects, speed_defects = analytic.local_dynamics_defect(
        new["t"], _columns_state(new), _columns_controls(new)
    )
    new["dynamics_defect.value_max"] = value_defects
    new["dynamics_defect.speed_max"] = speed_defects
    return new


def _forward_states(
    times: tuple[float, ...], controls: tuple[tuple[float, float], ...]
) -> tuple[tuple[float, float, float, float], ...]:
    states: list[tuple[float, float, float, float]] = [fixture.INITIAL_STATE]
    for index in range(len(times) - 1):
        states.append(
            analytic._integrate_state_interval(  # noqa: SLF001 - deterministic test trajectory
                states[-1],
                controls[index],
                controls[index + 1],
                times[index + 1] - times[index],
                2,
            )
        )
    return tuple(states)


def _forward_integrated_columns(
    columns: dict[str, tuple[float, ...]],
    controls: tuple[tuple[float, float], ...],
) -> dict[str, tuple[float, ...]]:
    times = columns["t"]
    states = _forward_states(times, controls)
    new = _control_columns(columns, controls)
    for axis, name in enumerate(
        ("state.hip_angle", "state.knee_angle", "state.hip_speed", "state.knee_speed")
    ):
        new[name] = tuple(state[axis] for state in states)
    new["objective.effort_rate"] = tuple(control[0] ** 2 + control[1] ** 2 for control in controls)
    new["objective.tracking_rate"] = tuple(0.0 for _ in controls)
    for index, state in enumerate(states):
        positions = analytic.body_positions(state[0], state[1])
        for body in ("thigh", "shank"):
            for suffix in ("origin", "com"):
                point = positions[f"body.{body}.{suffix}"]
                for axis, value in enumerate((point[0], point[1], 0.0)):
                    key = f"body.{body}.{suffix}.{'xyz'[axis]}"
                    new[key] = new[key][:index] + (value,) + new[key][index + 1 :]
        for joint in ("hip", "knee"):
            point = positions[f"joint.{joint}.position"]
            for axis, value in enumerate((point[0], point[1], 0.0)):
                key = f"joint.{joint}.position.{'xyz'[axis]}"
                new[key] = new[key][:index] + (value,) + new[key][index + 1 :]
    return _recompute_defect_columns(new)


def _delta_controls(
    columns: dict[str, tuple[float, ...]], delta: Sequence[float]
) -> tuple[tuple[float, float], ...]:
    base = _columns_controls(columns)
    return tuple(
        (
            base[index][0] + delta[2 * index],
            base[index][1] + delta[2 * index + 1],
        )
        for index in range(len(base))
    )


def _failed_checks(record: dict[str, Any], columns: dict[str, tuple[float, ...]]) -> set[str]:
    _series, _canonical, checks = oc.normalize_and_verify(record, _parquet_bytes(columns), None)
    return {check.check_id for check in checks if check.status == "fail"}


def _objective_oracle_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    scale = 1.0006
    controls = tuple(
        (control[0] * scale, control[1] * scale) for control in _columns_controls(columns)
    )
    new_columns = _recompute_defect_columns(_control_columns(columns, controls))
    quadrature = analytic.quadrature_objective(columns["t"], _columns_state(columns), controls, 0)
    new_record = copy.deepcopy(record)
    ratio = quadrature.total / float(new_record["levels"][-1]["objective"])
    for level in new_record["levels"]:
        level["objective"] = float(level["objective"]) * ratio
    return new_record, new_columns


def _objective_quadrature_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    scale = 1.00006
    controls = tuple(
        (control[0] * scale, control[1] * scale) for control in _columns_controls(columns)
    )
    return copy.deepcopy(record), _recompute_defect_columns(_control_columns(columns, controls))


def _state_value_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    controls = _delta_controls(columns, STATE_VALUE_CONTROL_DELTA)
    return copy.deepcopy(record), _forward_integrated_columns(columns, controls)


def _state_speed_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    controls = _delta_controls(columns, STATE_SPEED_CONTROL_DELTA)
    return copy.deepcopy(record), _forward_integrated_columns(columns, controls)


def _control_oracle_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    controls = _delta_controls(columns, CONTROL_ORACLE_CONTROL_DELTA)
    return copy.deepcopy(record), _forward_integrated_columns(columns, controls)


def _oracle_columns_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new = dict(columns)
    values = list(new["oracle.hip_angle"])
    values[40] += 0.001
    new["oracle.hip_angle"] = tuple(values)
    return copy.deepcopy(record), new


def _bounds_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new = dict(columns)
    values = list(new["state.hip_speed"])
    values[-1] = 5e-5
    new["state.hip_speed"] = tuple(values)
    return copy.deepcopy(record), _recompute_defect_columns(new)


def _dynamics_defect_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new = dict(columns)
    values = list(new["dynamics_defect.value_max"])
    values[10] += 0.01
    new["dynamics_defect.value_max"] = tuple(values)
    return copy.deepcopy(record), new


def _dynamics_defect_magnitude_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new = dict(columns)
    values = list(new["state.hip_angle"])
    values[40] += 5e-4
    new["state.hip_angle"] = tuple(values)
    return copy.deepcopy(record), _recompute_defect_columns(new)


def _mesh_convergence_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new_record = copy.deepcopy(record)
    new_record["levels"][1]["objective"] = float(record["summary"]["objective"]) * 1.002
    return new_record, columns


def test_normalize_maps_every_published_quantity_and_verifies_independently() -> None:
    record, columns = _native_columns_and_record()
    samples = _parquet_bytes(columns)
    series = oc.normalize(record, samples)
    assert len(series.columns) == len(oc.PUBLISHED_QUANTITY_IDS)
    assert set(oc.canonical_quantities()) == set(oc.PUBLISHED_QUANTITY_IDS)
    assert set(oc.canonical_mappings()) == set(oc.PUBLISHED_QUANTITY_IDS)
    assert series.values("q.opensim.oc-objective")[0] == pytest.approx(
        record["summary"]["objective"], rel=1e-12
    )
    series, canonical, checks = oc.normalize_and_verify(record, samples, None)
    assert canonical
    by_id = {check.check_id: check for check in checks}
    assert set(by_id) == {
        "time-grid",
        "canonical-roundtrip",
        "canonical-sign-oracle",
        "objective-oracle",
        "state-value-oracle",
        "state-speed-oracle",
        "control-oracle",
        "oracle-columns",
        "bounds",
        "rk4-reintegration",
        "objective-quadrature",
        "dynamics-defect",
        "dynamics-defect-magnitude",
        "mesh-convergence",
        "synchronization-oracle",
    }
    assert all(check.status == "pass" for check in checks), [
        (check.check_id, check.status, check.value, check.detail)
        for check in checks
        if check.status != "pass"
    ]
    assert by_id["state-value-oracle"].unit == "rad"
    assert by_id["state-speed-oracle"].unit == "rad/s"
    assert by_id["bounds"].unit == "mixed (rad, rad/s, 1)"
    assert by_id["oracle-columns"].unit == "mixed (rad, rad/s, 1)"
    assert by_id["dynamics-defect"].unit == "mixed (rad, rad/s)"
    assert by_id["dynamics-defect-magnitude"].unit == "1"
    assert "rad" in by_id["state-value-oracle"].method
    assert "rad/s" in by_id["state-speed-oracle"].method
    for check_id in ("bounds", "oracle-columns"):
        method = by_id[check_id].method
        assert "rad" in method and "rad/s" in method and "1" in method, (check_id, method)
    magnitude = by_id["dynamics-defect-magnitude"]
    assert magnitude.value is not None and magnitude.value <= 1.0
    assert "oracle Hermite" in magnitude.detail
    failed_definitions = {item.check_id: item for item in oc._failed_oracle_checks("detail")}
    assert failed_definitions["state-value-oracle"].unit == "rad"
    assert failed_definitions["state-speed-oracle"].unit == "rad/s"
    assert failed_definitions["bounds"].unit == "mixed (rad, rad/s, 1)"
    assert failed_definitions["oracle-columns"].unit == "mixed (rad, rad/s, 1)"
    assert "rad/s" in failed_definitions["bounds"].method
    assert "rad/s" in failed_definitions["oracle-columns"].method
    assert "dynamics-defect-magnitude" in failed_definitions
    metrics = oc.metric_results(series)
    assert len(metrics) == len(oc.case.benchmark_release().metrics)
    metric_by_id = {metric.metric_id: metric for metric in metrics}
    assert metric_by_id["m.opensim.oc-objective-relative-error.maximum"].status == "pass"
    assert oc.pinned_problem_statement() == fixture.problem_object()
    assert sorted(oc.pinned_problem_statement()) == [
        "assumptions",
        "bounds",
        "budgets",
        "claim_ceiling",
        "dynamics",
        "factors",
        "gates",
        "limitations",
        "mesh",
        "model",
        "presets",
        "schema",
        "solver",
        "task_choice",
        "tasks",
    ]
    catalogue = oc.canonical_catalogue(series, record, samples_sha256="a" * 64)
    assert catalogue["rows"] == 81
    assert catalogue["task"] == "prediction"
    assert catalogue["finest_mesh_intervals"] == 40
    assert len(catalogue["columns"]) == len(oc.PUBLISHED_QUANTITY_IDS)
    assert oc.factor_case_values(record) == {
        "f.opensim.oc-task": 0.0,
        "f.opensim.oc-control-bound": 1.0,
        "f.opensim.oc-mesh-intervals": 40.0,
        "f.opensim.oc-max-iterations": 1000.0,
    }
    checks_view = oc.adapter_checks(record)
    assert checks_view[0]["criterion_id"] == "opensim.oc.solver-status"
    assert checks_view[0]["status"] == "pass"
    assert oc.native_descriptor({"f.opensim.oc-mesh-intervals": 20.0}).parquet_files[0].rows == 41
    assert oc.native_descriptor().parquet_files[0].rows == 81
    assert oc.factor_choices("f.opensim.oc-task") == (0.0, 1.0)
    assert oc.factor_choices("f.opensim.oc-mesh-intervals") == (20.0, 40.0)
    assert {item["factor_id"] for item in oc.catalogue_factors()} == {
        domain.factor_id for domain in pins.FACTOR_DOMAINS
    }


@pytest.mark.parametrize(
    ("target", "mutator"),
    [
        ("objective-oracle", _objective_oracle_tamper),
        ("objective-quadrature", _objective_quadrature_tamper),
        ("state-value-oracle", _state_value_tamper),
        ("state-speed-oracle", _state_speed_tamper),
        ("control-oracle", _control_oracle_tamper),
        ("oracle-columns", _oracle_columns_tamper),
        ("bounds", _bounds_tamper),
        ("dynamics-defect", _dynamics_defect_tamper),
        ("dynamics-defect-magnitude", _dynamics_defect_magnitude_tamper),
        ("mesh-convergence", _mesh_convergence_tamper),
    ],
)
def test_each_independent_check_fails_alone_on_its_sealed_data_tamper(
    target: str, mutator: Any
) -> None:
    record, columns = _native_columns_and_record()
    mutated_record, mutated_columns = mutator(record, columns)
    assert _failed_checks(mutated_record, mutated_columns) == {target}


def test_rk4_reintegration_negative_tamper_is_coupled_to_control_and_magnitude() -> None:
    record, columns = _native_columns_and_record()
    controls = tuple(
        (control[0] * 1.05, control[1] * 1.05) for control in _columns_controls(columns)
    )
    tampered_columns = _recompute_defect_columns(_control_columns(columns, controls))
    failed = _failed_checks(record, tampered_columns)
    assert "rk4-reintegration" in failed
    assert {"control-oracle", "objective-quadrature", "dynamics-defect-magnitude"} <= failed
    # A dynamically consistent trajectory within the oracle-derived magnitude limit and
    # endpoint bounds cannot exceed the looser declared RK4 endpoint limits: the magnitude
    # limit implies at most ~7.4e-4 rad / 2.7e-2 rad_s accumulated endpoint drift.


def test_normalization_integrity_checks_have_negative_tampers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record, columns = _native_columns_and_record()
    samples = _parquet_bytes(columns)
    series = oc.normalize(record, samples)
    perturbed_t = list(series.t)
    perturbed_t[5] += 1e-6
    perturbed = replace(series, t=tuple(perturbed_t))
    assert oc.verify_time_grid(perturbed, record).status == "fail"
    assert oc._synchronization_oracle(perturbed, record).status == "fail"  # noqa: SLF001
    columns_list = list(series.columns)
    bad_values = list(columns_list[0].values)
    bad_values[3] += 1e-3
    columns_list[0] = replace(columns_list[0], values=tuple(bad_values))
    bad_series = CanonicalSeries(t=series.t, columns=tuple(columns_list))
    assert (
        oc._canonical_sign_check(bad_series, record, samples).status == "fail"  # noqa: SLF001
    )

    def refuse_roundtrip(_content: bytes) -> CanonicalSeries:
        raise NormalizationError("synthetic canonical roundtrip failure")

    monkeypatch.setattr(oc, "read_canonical_parquet", refuse_roundtrip)
    _series, _canonical, checks = oc.normalize_and_verify(record, samples, None)
    assert {check.check_id for check in checks if check.status == "fail"} == {"canonical-roundtrip"}


def test_normalization_and_verification_refuse_tampered_data() -> None:
    record, columns = _native_columns_and_record()
    samples = _parquet_bytes(columns)
    with pytest.raises(NormalizationError):
        oc.normalize(copy.deepcopy({**record, "completed": False}), samples)
    with pytest.raises(NormalizationError):
        oc.normalize(copy.deepcopy({**record, "rows": 82}), samples)
    with pytest.raises(NormalizationError):
        oc.normalize(copy.deepcopy({**record, "sample_spacing_s": 0.01}), samples)
    with pytest.raises(NormalizationError):
        oc.normalize(
            {**record, "configuration": {**record["configuration"], "task_value": 0.5}}, samples
        )
    with pytest.raises(NormalizationError):
        oc.factor_case_values(copy.deepcopy({**record, "configuration": {}}))
    bad_columns = dict(columns)
    bad_columns["state.hip_angle"] = tuple(value + 0.01 for value in bad_columns["state.hip_angle"])
    _series, _canonical, checks = oc.normalize_and_verify(record, _parquet_bytes(bad_columns), None)
    failed = {check.check_id for check in checks if check.status == "fail"}
    assert "state-value-oracle" in failed
    assert "bounds" in failed
    oracle_bad = dict(columns)
    oracle_bad["oracle.hip_angle"] = tuple(value + 0.01 for value in oracle_bad["oracle.hip_angle"])
    _series, _canonical, checks = oc.normalize_and_verify(record, _parquet_bytes(oracle_bad), None)
    assert "oracle-columns" in {check.check_id for check in checks if check.status == "fail"}
    defect_bad = dict(columns)
    defect_bad["dynamics_defect.value_max"] = tuple(
        value + 0.01 for value in defect_bad["dynamics_defect.value_max"]
    )
    _series, _canonical, checks = oc.normalize_and_verify(record, _parquet_bytes(defect_bad), None)
    assert "dynamics-defect" in {check.check_id for check in checks if check.status == "fail"}
    tampered_record = copy.deepcopy(record)
    tampered_record["levels"][-1]["objective"] = float(record["summary"]["objective"]) * 1.01
    _series, _canonical, checks = oc.normalize_and_verify(tampered_record, samples, None)
    failed = {check.check_id for check in checks if check.status == "fail"}
    assert "objective-oracle" in failed
    assert "objective-quadrature" in failed
    assert "mesh-convergence" in failed
    with pytest.raises(NormalizationError):
        oc.adapter_checks({"gates": "bad"})
    with pytest.raises(NormalizationError):
        oc.adapter_checks({"gates": [{"criterion_id": "x", "value": "nan"}]})
