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


_MESH = 40


def _gate_entry(
    criterion_id: str,
    group: str,
    label: str,
    value: float,
    threshold: float,
    unit: str,
    detail: str = "",
) -> dict[str, Any]:
    return {
        "criterion_id": criterion_id,
        "group": group,
        "label": label,
        "unit": unit,
        "value": float(value),
        "threshold": float(threshold),
        "status": "pass",
        "detail": detail,
    }


def _build_native_case(
    states: Sequence[Sequence[float]],
    controls: Sequence[Sequence[float]],
    oracle: analytic.OracleSolution,
    *,
    task: int = 0,
    control_bound: float = 1.0,
    level_objectives: Sequence[float] | None = None,
    mesh: int = _MESH,
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    """Build a fully self-consistent sealed record and sample table from trajectory data."""
    spacing = fixture.DURATION_S / (2 * mesh)
    rows = 2 * mesh + 1
    times = tuple(index * spacing for index in range(rows))
    oracle_states, oracle_controls = oracle.evaluate(times)
    value_defects, speed_defects = analytic.local_dynamics_defect(times, states, controls)
    effort_rates, tracking_rates = analytic.oracle_integrand(times, states, controls, task)
    columns: dict[str, list[float]] = {
        name: [] for name in native_descriptors.OPENSIM_OC_SAMPLE_COLUMNS
    }
    for index, time_s in enumerate(times):
        state = states[index]
        control = controls[index]
        oracle_state = oracle_states[index]
        oracle_control = oracle_controls[index]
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
        columns["oracle.hip_angle"].append(oracle_state[0])
        columns["oracle.knee_angle"].append(oracle_state[1])
        columns["oracle.hip_speed"].append(oracle_state[2])
        columns["oracle.knee_speed"].append(oracle_state[3])
        columns["oracle.control.tau_hip"].append(oracle_control[0])
        columns["oracle.control.tau_knee"].append(oracle_control[1])
        columns["state_error.hip_angle"].append(state[0] - oracle_state[0])
        columns["state_error.knee_angle"].append(state[1] - oracle_state[1])
        columns["state_error.hip_speed"].append(state[2] - oracle_state[2])
        columns["state_error.knee_speed"].append(state[3] - oracle_state[3])
        columns["control_error.tau_hip"].append(control[0] - oracle_control[0])
        columns["control_error.tau_knee"].append(control[1] - oracle_control[1])
        columns["objective.effort_rate"].append(effort_rates[index])
        columns["objective.tracking_rate"].append(tracking_rates[index])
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

    objectives = (
        [oracle.objective * 1.01, oracle.objective * 1.0005, oracle.objective]
        if level_objectives is None
        else [float(value) for value in level_objectives]
    )
    finest_objective = objectives[-1]
    relative_objective_error = abs(finest_objective - oracle.objective) / max(
        abs(oracle.objective), 1e-12
    )
    quadrature = analytic.quadrature_objective(times, states, controls, task)
    quadrature_error = abs(quadrature.total - finest_objective) / max(abs(finest_objective), 1e-12)
    term_values = {"effort": quadrature.effort, "tracking": quadrature.tracking}
    objective_terms = {name: term_values[name] for name in fixture.objective_term_names(task)}
    value_error = max(
        max(abs(state[0] - other[0]), abs(state[1] - other[1]))
        for state, other in zip(states, oracle_states, strict=True)
    )
    speed_error = max(
        max(abs(state[2] - other[2]), abs(state[3] - other[3]))
        for state, other in zip(states, oracle_states, strict=True)
    )
    control_gate = analytic.control_gate_result(controls, oracle_controls, control_bound)
    bound_violation = analytic.bound_violation(times, states, controls, control_bound)
    final_state = analytic.reintegrate_controls(times, controls)
    rk4_value = max(
        abs(final_state[0] - fixture.TERMINAL_STATE[0]),
        abs(final_state[1] - fixture.TERMINAL_STATE[1]),
    )
    rk4_speed = max(
        abs(final_state[2] - fixture.TERMINAL_STATE[2]),
        abs(final_state[3] - fixture.TERMINAL_STATE[3]),
    )
    rk4_normalized = max(
        rk4_value / float(fixture.GATES["rk4_endpoint_value_max_rad"]),
        rk4_speed / float(fixture.GATES["rk4_endpoint_speed_max_rad_s"]),
    )
    d_fine = abs(objectives[-1] - objectives[-2]) / max(abs(objectives[-1]), 1e-12)
    d_coarse = abs(objectives[-2] - objectives[-3]) / max(abs(objectives[-1]), 1e-12)
    value_defect_max = max(value_defects) if value_defects else 0.0
    speed_defect_max = max(speed_defects) if speed_defects else 0.0
    peak_control = max(abs(value) for control in controls for value in control)
    peak_torque = max(
        abs(controls[index][axis]) * fixture.ACTUATOR_SPECS[axis].optimal_force_nm
        for index in range(rows)
        for axis in range(2)
    )
    finest_infeasibility = {
        "inf_pr_last": 0.0,
        "inf_du_last": 0.0,
        "dual_infeasibility": 0.0,
        "constraint_violation": 0.0,
        "variable_bound_violation": 0.0,
        "complementarity": 0.0,
        "overall_nlp_error": 0.0,
    }
    levels = [
        {
            "level": level_number,
            "mesh_intervals": mesh_intervals,
            "status": fixture.GATES["solver_status"],
            "objective": objectives[level_number - 1],
            "objective_terms": dict(objective_terms),
            "iterations": 100 + level_number,
            "wall_time_s": 1.0 + 0.1 * level_number,
            "final_infeasibilities": dict(finest_infeasibility),
        }
        for level_number, mesh_intervals in enumerate((mesh // 4, mesh // 2, mesh), start=1)
    ]
    summary = {
        "objective": finest_objective,
        "objective_effort": quadrature.effort,
        "objective_tracking": quadrature.tracking,
        "relative_objective_error": relative_objective_error,
        "state_value_error_max_rad": value_error,
        "state_speed_error_max_rad_s": speed_error,
        "control_error_max": float(control_gate["max_abs_error"]),
        "bound_violation_max": bound_violation,
        "rk4_endpoint_value_error_rad": rk4_value,
        "rk4_endpoint_speed_error_rad_s": rk4_speed,
        "mesh_relative_change_fine": d_fine,
        "mesh_relative_change_coarse": d_coarse,
        "quadrature_relative_error": quadrature_error,
        "oracle_shooting_residual_max": oracle.shooting_residual_max,
        "oracle_step_halving_relative_change": oracle.step_halving_relative_change,
        "oracle_discretization_error": oracle.discretization_error,
        "dynamics_defect_value_max": value_defect_max,
        "dynamics_defect_speed_max": speed_defect_max,
        "peak_control_abs": peak_control,
        "peak_torque_nm": peak_torque,
        "final_constraint_violation": 0.0,
    }
    gates = [
        _gate_entry(
            "opensim.oc.solver-status",
            "solver",
            "All levels solved",
            3.0,
            3.0,
            "levels",
        ),
        _gate_entry(
            "opensim.oc.oracle-shooting-residual",
            "oracle",
            "Oracle shooting residual",
            oracle.shooting_residual_max,
            fixture.GATES["oracle_shooting_residual_max"],
            "1",
        ),
        _gate_entry(
            "opensim.oc.oracle-step-halving",
            "oracle",
            "Oracle step halving",
            oracle.step_halving_relative_change,
            fixture.GATES["oracle_step_halving_relative_max"],
            "1",
        ),
        _gate_entry(
            "opensim.oc.objective-error-relative",
            "objective",
            "Objective relative error",
            relative_objective_error,
            fixture.GATES["objective_error_relative_max"],
            "1",
        ),
        _gate_entry(
            "opensim.oc.state-value-error",
            "oracle",
            "State value error",
            value_error,
            fixture.GATES["state_value_error_max_rad"],
            "rad",
        ),
        _gate_entry(
            "opensim.oc.state-speed-error",
            "oracle",
            "State speed error",
            speed_error,
            fixture.GATES["state_speed_error_max_rad_s"],
            "rad/s",
        ),
        _gate_entry(
            "opensim.oc.control-error",
            "oracle",
            "Control error",
            float(control_gate["max_abs_error"]),
            fixture.GATES["control_error_max"],
            "1",
        ),
        _gate_entry(
            "opensim.oc.bound-violation",
            "bounds",
            "Bound violation",
            bound_violation,
            fixture.GATES["bound_violation_max"],
            "mixed (rad, rad/s, 1)",
        ),
        _gate_entry(
            "opensim.oc.rk4-endpoint",
            "feasibility",
            "RK4 endpoint",
            rk4_normalized,
            1.0,
            "1",
        ),
        _gate_entry(
            "opensim.oc.mesh-convergence",
            "mesh",
            "Mesh convergence",
            d_fine,
            fixture.GATES["mesh_objective_change_relative_max"],
            "1",
        ),
        _gate_entry(
            "opensim.oc.objective-quadrature",
            "objective",
            "Objective quadrature",
            quadrature_error,
            fixture.GATES["quadrature_objective_relative_max"],
            "1",
        ),
    ]
    task_name = fixture.TASK_NAMES[task]
    record: dict[str, Any] = {
        "schema": native_descriptors.RECORD_SCHEMA,
        "completed": True,
        "failure": "",
        "configuration": {
            "task": task_name,
            "task_value": task,
            "control_bound": control_bound,
            "mesh_intervals": mesh,
            "max_iterations": 1000,
        },
        "task": task_name,
        "task_statement": fixture.TASK_STATEMENTS[task],
        "duration_s": fixture.DURATION_S,
        "rows": rows,
        "finest_mesh_intervals": mesh,
        "sample_spacing_s": spacing,
        "progress_mode": "live-subinterpreter",
        "levels": levels,
        "summary": summary,
        "oracle": {
            "method": fixture.ORACLE_METHOD,
            "segments": oracle.segments,
            "steps_per_segment": oracle.steps_per_segment,
            "coarse_steps_per_segment": oracle.coarse_steps_per_segment,
            "objective": oracle.objective,
            "coarse_objective": oracle.coarse_objective,
            "discretization_error": oracle.discretization_error,
            "step_halving_relative_change": oracle.step_halving_relative_change,
            "shooting_residual_max": oracle.shooting_residual_max,
            "iterations": oracle.iterations,
            "control_bound": control_bound,
            "tracking_weight": oracle.tracking_weight,
        },
        "control_comparison": [dict(item) for item in control_gate["actuators"]],
        "methods": fixture.methods_declaration(
            task=task,
            segments=oracle.segments,
            steps_per_segment=oracle.steps_per_segment,
            coarse_steps_per_segment=oracle.coarse_steps_per_segment,
            tracking_weight=oracle.tracking_weight,
        ),
        "solver": {
            "solver_class": "MocoCasADiSolver",
            "optimizer": f"IPOPT {fixture.IPOPT_VERSION} + MUMPS {fixture.MUMPS_VERSION}",
            "ipopt_version": fixture.IPOPT_VERSION,
            "mumps_version": fixture.MUMPS_VERSION,
            "transcription_scheme": fixture.TRANSCRIPTION_SCHEME,
            "optim_convergence_tolerance": fixture.OPTIM_CONVERGENCE_TOLERANCE,
            "optim_constraint_tolerance": fixture.OPTIM_CONSTRAINT_TOLERANCE,
            "optim_hessian_approximation": fixture.HESSIAN_APPROXIMATION,
            "multibody_dynamics_mode": fixture.DYNAMICS_MODE,
            "parallel": 0,
            "max_iterations": 1000,
        },
        "initial_guess": fixture.initial_guess_declaration(),
        "claim": contract.EXECUTION_CLAIM,
        "gates": gates,
    }
    return record, tuple_columns


def _case_for_mesh(mesh: int) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    oracle = analytic.solve_oracle(0, 1.0)
    spacing = fixture.DURATION_S / (2 * mesh)
    times = tuple(index * spacing for index in range(2 * mesh + 1))
    states, controls = oracle.evaluate(times)
    return _build_native_case(states, controls, oracle, mesh=mesh)


def _native_columns_and_record() -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    return _case_for_mesh(_MESH)


def _base_oracle() -> analytic.OracleSolution:
    return analytic.solve_oracle(0, 1.0)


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


def _rebuild(
    record: dict[str, Any],
    columns: dict[str, tuple[float, ...]],
    *,
    states: Sequence[Sequence[float]] | None = None,
    controls: Sequence[Sequence[float]] | None = None,
    level_objectives: Sequence[float] | None = None,
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    oracle = _base_oracle()
    use_states = _columns_state(columns) if states is None else tuple(tuple(row) for row in states)
    use_controls = (
        _columns_controls(columns) if controls is None else tuple(tuple(row) for row in controls)
    )
    objectives = (
        [float(level["objective"]) for level in record["levels"]]
        if level_objectives is None
        else [float(value) for value in level_objectives]
    )
    mesh = int(record["configuration"]["mesh_intervals"])
    return _build_native_case(
        use_states,
        use_controls,
        oracle,
        task=int(record["configuration"]["task_value"]),
        control_bound=float(record["configuration"]["control_bound"]),
        level_objectives=objectives,
        mesh=mesh,
    )


def _objective_oracle_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    scale = 1.0006
    controls = tuple(
        (control[0] * scale, control[1] * scale) for control in _columns_controls(columns)
    )
    quadrature = analytic.quadrature_objective(
        columns["t"], _columns_state(columns), controls, int(record["configuration"]["task_value"])
    )
    ratio = quadrature.total / float(record["levels"][-1]["objective"])
    objectives = [float(level["objective"]) * ratio for level in record["levels"]]
    return _rebuild(record, columns, controls=controls, level_objectives=objectives)


def _objective_quadrature_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    scale = 1.00006
    controls = tuple(
        (control[0] * scale, control[1] * scale) for control in _columns_controls(columns)
    )
    return _rebuild(record, columns, controls=controls)


def _state_value_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    controls = _delta_controls(columns, STATE_VALUE_CONTROL_DELTA)
    states = _forward_states(columns["t"], controls)
    return _rebuild(record, columns, states=states, controls=controls)


def _state_speed_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    controls = _delta_controls(columns, STATE_SPEED_CONTROL_DELTA)
    states = _forward_states(columns["t"], controls)
    return _rebuild(record, columns, states=states, controls=controls)


def _control_oracle_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    controls = _delta_controls(columns, CONTROL_ORACLE_CONTROL_DELTA)
    states = _forward_states(columns["t"], controls)
    return _rebuild(record, columns, states=states, controls=controls)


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
    states = list(_columns_state(columns))
    last = states[-1]
    states[-1] = (last[0], last[1], 5e-5, last[3])
    return _rebuild(record, columns, states=states)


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
    states = list(_columns_state(columns))
    state = states[40]
    states[40] = (state[0] + 5e-4, state[1], state[2], state[3])
    return _rebuild(record, columns, states=states)


def _mesh_convergence_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    objectives = [float(level["objective"]) for level in record["levels"]]
    objectives[1] = float(record["summary"]["objective"]) * 1.002
    return _rebuild(record, columns, level_objectives=objectives)


def _mutate_summary(field: str, value: float) -> Any:
    def mutate(
        record: dict[str, Any], columns: dict[str, tuple[float, ...]]
    ) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
        new_record = copy.deepcopy(record)
        new_record["summary"][field] = value
        return new_record, columns

    return mutate


def _mutate_column(column: str, delta: float) -> Any:
    def mutate(
        record: dict[str, Any], columns: dict[str, tuple[float, ...]]
    ) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
        new = dict(columns)
        values = list(new[column])
        values[10] += delta
        new[column] = tuple(values)
        return copy.deepcopy(record), new

    return mutate


def _level_statuses_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new_record = copy.deepcopy(record)
    for level in new_record["levels"]:
        level["status"] = "Infeasible_Problem_Detected"
    return new_record, columns


def _solver_tolerance_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new_record = copy.deepcopy(record)
    new_record["solver"]["optim_convergence_tolerance"] = 1.0
    return new_record, columns


def _gate_fail_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new_record = copy.deepcopy(record)
    new_record["gates"][3]["status"] = "fail"
    return new_record, columns


def _oracle_record_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new_record = copy.deepcopy(record)
    new_record["oracle"]["iterations"] += 1
    return new_record, columns


def _control_comparison_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new_record = copy.deepcopy(record)
    new_record["control_comparison"][0]["compared"] += 1
    return new_record, columns


def _worker_reported_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new_record = copy.deepcopy(record)
    new_record["levels"][0]["iterations"] = -1
    return new_record, columns


def _gate_field_tamper(index: int, field: str, value: Any) -> Any:
    def mutate(
        record: dict[str, Any], columns: dict[str, tuple[float, ...]]
    ) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
        new_record = copy.deepcopy(record)
        new_record["gates"][index][field] = value
        return new_record, columns

    return mutate


def _objective_term_tamper(level_index: int, term: str, delta: float) -> Any:
    def mutate(
        record: dict[str, Any], columns: dict[str, tuple[float, ...]]
    ) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
        new_record = copy.deepcopy(record)
        new_record["levels"][level_index]["objective_terms"][term] += delta
        return new_record, columns

    return mutate


def _methods_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new_record = copy.deepcopy(record)
    new_record["methods"]["rk4_reintegration"]["substeps_per_interval"] = 3
    return new_record, columns


def _initial_guess_tamper(
    record: dict[str, Any], columns: dict[str, tuple[float, ...]]
) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
    new_record = copy.deepcopy(record)
    new_record["initial_guess"]["random_seed"] = 7
    return new_record, columns


def _oracle_metadata_tamper(field: str, literal: float | None = None, delta: float = 0.0) -> Any:
    def mutate(
        record: dict[str, Any], columns: dict[str, tuple[float, ...]]
    ) -> tuple[dict[str, Any], dict[str, tuple[float, ...]]]:
        new_record = copy.deepcopy(record)
        if literal is not None:
            new_record["oracle"][field] = literal
        else:
            new_record["oracle"][field] = float(new_record["oracle"][field]) + delta
        return new_record, columns

    return mutate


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
        "summary-fields",
        "derived-native-columns",
        "levels-status",
        "solver-settings",
        "worker-gates",
        "oracle-record",
        "control-comparison",
        "worker-reported-fields",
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
        (
            "summary-fields",
            _mutate_summary("objective", 123.0),
        ),
        (
            "summary-fields",
            _mutate_summary("objective_effort", -7.0),
        ),
        (
            "derived-native-columns",
            _mutate_column("torque.tau_hip_nm", 5.0),
        ),
        (
            "derived-native-columns",
            _mutate_column("reference.hip_angle", 5.0),
        ),
        (
            "derived-native-columns",
            _mutate_column("objective.effort_rate", 5.0),
        ),
        (
            "derived-native-columns",
            _mutate_column("state_error.hip_angle", 5.0),
        ),
        (
            "derived-native-columns",
            _mutate_column("control_error.tau_hip", 5.0),
        ),
        (
            "derived-native-columns",
            _mutate_column("body.shank.com.x", 5.0),
        ),
        (
            "derived-native-columns",
            _mutate_column("joint.knee.position.y", 5.0),
        ),
        ("levels-status", _level_statuses_tamper),
        ("solver-settings", _solver_tolerance_tamper),
        ("worker-gates", _gate_fail_tamper),
        ("oracle-record", _oracle_record_tamper),
        ("control-comparison", _control_comparison_tamper),
        ("worker-reported-fields", _worker_reported_tamper),
    ],
)
def test_each_independent_check_fails_alone_on_its_sealed_data_tamper(
    target: str, mutator: Any
) -> None:
    record, columns = _native_columns_and_record()
    mutated_record, mutated_columns = mutator(record, columns)
    expected = {target}
    if target == "objective-quadrature":
        # The summary recomputation independently checks the objective against the same
        # quadrature, so an inconsistent quadrature also fails the summary check.
        expected.add("summary-fields")
    assert _failed_checks(mutated_record, mutated_columns) == expected


@pytest.mark.parametrize(("mesh", "period", "rows"), [(20, 0.015, 41), (40, 0.0075, 81)])
def test_per_run_catalogue_declares_true_mesh_period_without_fixed_rate(
    mesh: int, period: float, rows: int
) -> None:
    record, columns = _case_for_mesh(mesh)
    checks = _failed_checks(record, columns)
    assert checks == set()
    series, _canonical, verified = oc.normalize_and_verify(record, _parquet_bytes(columns), None)
    assert all(check.status == "pass" for check in verified), [
        (check.check_id, check.detail) for check in verified if check.status != "pass"
    ]
    catalogue = oc.canonical_catalogue(series, record, samples_sha256="a" * 64)
    assert catalogue["finest_mesh_intervals"] == mesh
    assert catalogue["rows"] == rows
    assert catalogue["sample_period_s"] == pytest.approx(period)
    assert catalogue["duration_s"] == pytest.approx(fixture.DURATION_S)
    assert "sample_rate_hz" not in catalogue
    for mapping in catalogue["mappings"]:
        assert "rate" not in mapping
    by_quantity = {mapping["quantity_id"]: mapping for mapping in catalogue["mappings"]}
    assert by_quantity["q.opensim.oc-hip-angle"]["sampling_kind"] == "irregular"
    assert by_quantity["q.opensim.oc-objective"]["sampling_kind"] == "single_sample"
    definitions = {item["quantity_id"]: item for item in catalogue["quantities"]}
    assert (
        "mesh-dependent uniform output grid"
        in definitions["q.opensim.oc-hip-angle"]["sampling"]["notes"][0]
    )
    assert "100" not in definitions["q.opensim.oc-hip-angle"]["sampling"]["notes"][0]


@pytest.mark.parametrize(
    ("mutator", "needle"),
    [
        (_mutate_summary("objective", 123.0), "summary.objective"),
        (_mutate_summary("objective_effort", -7.0), "summary.objective_effort"),
        (_mutate_column("torque.tau_hip_nm", 5.0), "torque.tau_hip_nm"),
        (_mutate_column("reference.hip_angle", 5.0), "reference.hip_angle"),
        (_mutate_column("objective.effort_rate", 5.0), "objective.effort_rate"),
        (_mutate_column("state_error.hip_angle", 5.0), "state_error.hip_angle"),
        (_mutate_column("control_error.tau_hip", 5.0), "control_error.tau_hip"),
        (_mutate_column("body.shank.com.x", 5.0), "body.shank.com.x"),
        (_mutate_column("joint.knee.position.y", 5.0), "joint.knee.position.y"),
        (_level_statuses_tamper, "level 1"),
        (_solver_tolerance_tamper, "solver.optim_convergence_tolerance"),
        (_gate_fail_tamper, "opensim.oc.objective-error-relative"),
        (_oracle_record_tamper, "oracle.iterations"),
        (_control_comparison_tamper, "control_comparison.tau_hip.compared"),
        (_worker_reported_tamper, "levels[1].iterations"),
    ],
)
def test_failed_check_detail_names_the_tampered_field_or_column(mutator: Any, needle: str) -> None:
    record, columns = _native_columns_and_record()
    mutated_record, mutated_columns = mutator(record, columns)
    _series, _canonical, checks = oc.normalize_and_verify(
        mutated_record, _parquet_bytes(mutated_columns), None
    )
    failed = [check for check in checks if check.status == "fail"]
    assert len(failed) == 1
    assert needle in failed[0].detail, (failed[0].check_id, failed[0].detail)


@pytest.mark.parametrize(
    ("mutator", "expected_failed"),
    [
        (
            _gate_field_tamper(3, "value", 999.0),
            {"worker-gates"},
        ),
        (
            _gate_field_tamper(3, "threshold", 0.5),
            {"worker-gates"},
        ),
        (
            _gate_field_tamper(3, "unit", "J"),
            {"worker-gates"},
        ),
        (
            _objective_term_tamper(2, "effort", 1.0),
            {"objective-quadrature"},
        ),
        (
            _objective_term_tamper(0, "effort", 5.0),
            set(),
        ),
        (
            lambda record, columns: (
                {
                    **copy.deepcopy(record),
                    "levels": [
                        {**record["levels"][0], "objective_terms": "bad"},
                        *copy.deepcopy(record["levels"][1:]),
                    ],
                },
                columns,
            ),
            {"worker-reported-fields"},
        ),
        (_methods_tamper, {"solver-settings"}),
        (_initial_guess_tamper, {"solver-settings"}),
        (_oracle_metadata_tamper("shooting_residual_max", delta=2e-9), {"oracle-record"}),
        (
            _oracle_metadata_tamper("step_halving_relative_change", delta=2e-9),
            {"oracle-record"},
        ),
        (_oracle_metadata_tamper("discretization_error", delta=2e-9), {"oracle-record"}),
        (_oracle_metadata_tamper("discretization_error", literal=-1e-12), {"oracle-record"}),
    ],
)
def test_metadata_and_gate_tampers_fail_expected_checks(
    mutator: Any, expected_failed: set[str]
) -> None:
    record, columns = _native_columns_and_record()
    mutated_record, mutated_columns = mutator(record, columns)
    assert _failed_checks(mutated_record, mutated_columns) == expected_failed


def test_worker_gate_value_tamper_keeps_pass_status_but_is_detected() -> None:
    record, columns = _native_columns_and_record()
    mutated_record, mutated_columns = _gate_field_tamper(3, "value", 999.0)(record, columns)
    assert mutated_record["gates"][3]["status"] == "pass"
    _series, _canonical, checks = oc.normalize_and_verify(
        mutated_record, _parquet_bytes(mutated_columns), None
    )
    failed = [check for check in checks if check.status == "fail"]
    assert [check.check_id for check in failed] == ["worker-gates"]
    assert "value=999" in failed[0].detail or "999" in failed[0].detail


def test_finest_objective_terms_are_compared_and_coarse_terms_are_worker_reported() -> None:
    record, columns = _native_columns_and_record()
    _series, _canonical, checks = oc.normalize_and_verify(record, _parquet_bytes(columns), None)
    by_id = {check.check_id: check for check in checks}
    assert all(check.status == "pass" for check in checks)
    assert "levels[1..2].objective_terms" in by_id["worker-reported-fields"].detail
    assert "objective_terms" in by_id["objective-quadrature"].method


def test_rk4_reintegration_negative_tamper_is_coupled_to_control_and_magnitude() -> None:
    record, columns = _native_columns_and_record()
    controls = tuple(
        (control[0] * 1.05, control[1] * 1.05) for control in _columns_controls(columns)
    )
    tampered_record, tampered_columns = _rebuild(record, columns, controls=controls)
    failed = _failed_checks(tampered_record, tampered_columns)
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
