"""Engine-free independent dynamics, multiple-shooting oracle and gate-helper tests."""

from __future__ import annotations

import ast
import math
from pathlib import Path

import pytest

from dynamisbench.adapters.opensim.optimal_control import analytic, fixture


def test_analytic_module_imports_no_engine() -> None:
    source = Path(analytic.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    assert not roots & {"opensim", "mujoco", "simtk", "numpy", "pyarrow"}


def test_hand_derived_dynamics_and_forward_kinematics() -> None:
    q = (-0.25, 0.3)
    qd = (1.2, -2.5)
    controls = (0.2, -0.4)
    acceleration = analytic.forward_dynamics(q, qd, controls)
    assert all(math.isfinite(value) for value in acceleration)
    matrix = analytic.mass_matrix(q)
    assert matrix[0][1] == pytest.approx(matrix[1][0])
    determinant = matrix[0][0] * matrix[1][1] - matrix[0][1] * matrix[1][0]
    assert determinant > 0.0
    derivative = analytic.state_derivative((q[0], q[1], qd[0], qd[1]), controls)
    assert derivative == (qd[0], qd[1], acceleration[0], acceleration[1])
    with pytest.raises(analytic.OracleError):
        analytic.forward_dynamics((0.0,), qd, controls)
    with pytest.raises(analytic.OracleError):
        analytic.forward_dynamics(q, qd, (float("nan"), 0.0))
    positions = analytic.body_positions(0.0, 0.0)
    assert positions["joint.hip.position"] == pytest.approx((0.0, 1.0))
    assert positions["joint.knee.position"] == pytest.approx((0.0, 1.0 - 0.42))
    assert positions["body.thigh.com"] == pytest.approx((0.0, 1.0 - 0.18))
    assert positions["body.shank.com"] == pytest.approx((0.0, 1.0 - 0.42 - 0.20))
    rotated = analytic.body_positions(math.pi / 2.0, 0.0)
    assert rotated["joint.knee.position"][0] == pytest.approx(0.42, abs=1e-12)
    assert rotated["joint.knee.position"][1] == pytest.approx(1.0, abs=1e-12)


def test_reference_definition_and_quadrature() -> None:
    assert fixture.reference_angles(0.0) == pytest.approx((-0.35, -0.3))
    assert fixture.reference_angles(0.6) == pytest.approx((0.5, -0.3))
    hip_mid, knee_mid = fixture.reference_angles(0.3)
    assert hip_mid == pytest.approx(0.075)
    assert knee_mid == pytest.approx(-0.9)
    # Composite Simpson integrates u^2 exactly for a quadratic-like polynomial.
    times = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6)
    states = tuple((0.0, -0.3, 0.0, 0.0) for _ in times)
    controls = tuple((0.5 * t, -0.25 * t) for t in times)
    integral = analytic.quadrature_objective(times, states, controls, 0)
    expected = (0.5**2 + 0.25**2) * (0.6**3 / 3.0)
    assert integral.effort == pytest.approx(expected, rel=1e-12)
    assert integral.tracking == 0.0
    assert integral.total == pytest.approx(expected, rel=1e-12)
    tracking = analytic.quadrature_objective(times, states, controls, 1)
    assert tracking.tracking > 0.0
    rates, tracking_rates = analytic.oracle_integrand(times, states, controls, 0)
    assert max(tracking_rates) == 0.0
    assert len(rates) == len(times)


def test_independent_oracle_converges_for_prediction_tracking_and_active_bound() -> None:
    prediction = analytic.solve_oracle(0, 1.0)
    assert prediction.objective == pytest.approx(0.0265091440, abs=2e-8)
    assert prediction.shooting_residual_max <= fixture.GATES["oracle_shooting_residual_max"]
    assert (
        prediction.step_halving_relative_change <= fixture.GATES["oracle_step_halving_relative_max"]
    )
    assert prediction.steps_per_segment == 20
    assert prediction.coarse_steps_per_segment == 10
    tracking = analytic.solve_oracle(1, 1.0)
    assert tracking.objective == pytest.approx(0.1152856, abs=2e-6)
    assert tracking.shooting_residual_max <= fixture.GATES["oracle_shooting_residual_max"]
    assert (
        tracking.step_halving_relative_change <= fixture.GATES["oracle_step_halving_relative_max"]
    )
    bounded = analytic.solve_oracle(0, 0.24)
    assert bounded.objective == pytest.approx(0.026846305, abs=2e-8)
    assert bounded.shooting_residual_max <= fixture.GATES["oracle_shooting_residual_max"]
    assert bounded.step_halving_relative_change <= fixture.GATES["oracle_step_halving_relative_max"]

    times = tuple(round(index * fixture.DURATION_S / 80.0, 12) for index in range(81))
    states, controls = bounded.evaluate(times)
    assert states[0] == pytest.approx(fixture.INITIAL_STATE, abs=1e-8)
    assert states[-1] == pytest.approx(fixture.TERMINAL_STATE, abs=1e-8)
    assert max(abs(value) for control in controls for value in control) == pytest.approx(
        0.24, abs=1e-10
    )
    objective = analytic.quadrature_objective(times, states, controls, 0)
    assert objective.total == pytest.approx(bounded.objective, rel=2e-4)
    final = analytic.reintegrate_controls(times, controls)
    assert final[0] == pytest.approx(fixture.TERMINAL_STATE[0], abs=1e-3)
    assert final[1] == pytest.approx(fixture.TERMINAL_STATE[1], abs=1e-3)
    assert final[2] == pytest.approx(0.0, abs=5e-3)
    assert final[3] == pytest.approx(0.0, abs=5e-3)
    value_defects, speed_defects = analytic.local_dynamics_defect(times, states, controls)
    assert max(value_defects) < 5e-3
    assert max(speed_defects) < 5e-2
    assert analytic.bound_violation(times, states, controls, 0.24) <= 1e-8
    with pytest.raises(analytic.OracleError):
        analytic.evaluate_oracle(bounded, (0.7,))


def test_oracle_refuses_nonconvergent_infeasible_configuration() -> None:
    with pytest.raises(analytic.OracleError):
        analytic.solve_oracle(0, 0.05)


def test_control_gate_compares_saturated_arcs_and_fails_a_wrong_saturated_control() -> None:
    times = tuple(round(index * fixture.DURATION_S / 80.0, 12) for index in range(81))
    oracle = analytic.solve_oracle(0, 0.24)
    _states, controls = oracle.evaluate(times)
    masks = analytic.control_comparison_masks(controls, 0.24)
    saturated_axes = 0
    for axis, mask in enumerate(masks):
        compared = sum(1 for item in mask if item)
        assert compared / len(mask) >= fixture.GATES["control_min_compared_fraction"]
        saturated_compared = [
            index
            for index, item in enumerate(mask)
            if item and abs(abs(controls[index][axis]) - 0.24) <= 1e-9
        ]
        if saturated_compared:
            saturated_axes += 1
    assert saturated_axes >= 1
    passing = analytic.control_gate_result(controls, controls, 0.24)
    assert passing["passed"] is True
    assert passing["max_abs_error"] == 0.0
    assert len(passing["actuators"]) == 2
    # Pick a compared sample on a saturated arc and perturb one actuator by more than 1e-2.
    index = next(
        i
        for i in range(1, len(times) - 1)
        if masks[0][i]
        and abs(abs(controls[i][0]) - 0.24) <= 1e-9
        and abs(abs(controls[i - 1][0]) - 0.24) <= 1e-9
        and abs(abs(controls[i + 1][0]) - 0.24) <= 1e-9
    )
    wrong = [list(control) for control in controls]
    wrong[index][0] = controls[index][0] - 0.05
    failed = analytic.control_gate_result(wrong, controls, 0.24)
    assert failed["passed"] is False
    assert failed["max_abs_error"] == pytest.approx(0.05, abs=1e-9)
    assert failed["actuators"][0]["compared"] == sum(1 for item in masks[0] if item)
