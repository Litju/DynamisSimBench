"""Independent pure-Python optimal-control oracles for RES-1010.

Pure Python; no engine import. This module is the independent reference for the OpenSim
Moco worker and its verification:

* hand-derived planar two-link swing-leg rigid-body dynamics (mass matrix, Coriolis and
  gravity terms, generalized torques from normalized controls);
* the declared smooth tracking reference and its analytic derivatives;
* a multiple-shooting Pontryagin oracle with RK4 integration and clipped normalized
  controls, used for both prediction and tracking tasks, with its own shooting-residual
  and step-halving convergence checks;
* independent RK4 re-integration of returned controls, per-sample dynamics defect and
  composite Simpson objective quadrature;
* forward kinematics body and joint positions for the synchronized 3D view.

These are numerical verification references on the declared synthetic fixture, not
empirical validation and not a model of human movement.
"""

from __future__ import annotations

import cmath
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

from dynamisbench.adapters.opensim.optimal_control import fixture

__all__ = [
    "ObjectiveIntegral",
    "OracleError",
    "OracleSolution",
    "body_positions",
    "bound_violation",
    "control_comparison_masks",
    "control_gate_result",
    "evaluate_oracle",
    "forward_dynamics",
    "hermite_simpson_midpoint_defect",
    "local_dynamics_defect",
    "mass_matrix",
    "oracle_integrand",
    "quadrature_objective",
    "reintegrate_controls",
    "rhs",
    "solve_oracle",
    "state_derivative",
]

_MAX_TEXT: Final = 200
_COMPLEX_H: Final = 1e-30
_SWITCH_HELP_STEPS: Final = 20

_M1: Final = fixture.BODY_SPECS[0].mass_kg
_M2: Final = fixture.BODY_SPECS[1].mass_kg
_L1: Final = abs(fixture.KNEE_OFFSET_M[1])
_C1: Final = abs(fixture.BODY_SPECS[0].com_m[1])
_C2: Final = abs(fixture.BODY_SPECS[1].com_m[1])
_I1: Final = fixture.BODY_SPECS[0].inertia_kg_m2[2]
_I2: Final = fixture.BODY_SPECS[1].inertia_kg_m2[2]
_G: Final = fixture.GRAVITY_M_S2
_TORQUE_OPTIMAL: Final = tuple(spec.optimal_force_nm for spec in fixture.ACTUATOR_SPECS)
_T: Final = fixture.DURATION_S


class OracleError(ValueError):
    """The independent optimal-control oracle did not converge or was refused."""

    def __init__(self, message: str) -> None:
        super().__init__(message[:_MAX_TEXT])


@dataclass(frozen=True, slots=True)
class ObjectiveIntegral:
    """Independent objective quadrature terms."""

    effort: float
    tracking: float
    total: float


@dataclass(frozen=True, slots=True)
class OracleSolution:
    """One converged independent multiple-shooting solution."""

    task: int
    control_bound: float
    tracking_weight: float
    segments: int
    steps_per_segment: int
    coarse_steps_per_segment: int
    nodes: tuple[tuple[float, ...], ...]
    objective: float
    coarse_objective: float
    discretization_error: float
    step_halving_relative_change: float
    shooting_residual_max: float
    iterations: int

    @property
    def task_name(self) -> str:
        return fixture.TASK_NAMES[self.task]

    def evaluate(
        self, times: Sequence[float]
    ) -> tuple[tuple[tuple[float, float, float, float], ...], tuple[tuple[float, float], ...]]:
        """Evaluate oracle states and controls at arbitrary times in [0, T]."""
        h = _T / self.segments
        states: list[tuple[float, float, float, float]] = []
        controls: list[tuple[float, float]] = []
        for raw_time in times:
            time_s = float(raw_time)
            if not math.isfinite(time_s) or time_s < -1e-12 or time_s > _T + 1e-12:
                raise OracleError("an oracle evaluation time is outside [0, T]")
            time_s = min(_T, max(0.0, time_s))
            segment = min(self.segments - 1, int(math.floor(time_s / h)))
            if segment >= self.segments - 1 and time_s >= _T - 1e-12:
                segment = self.segments - 1
            start = segment * h
            elapsed = time_s - start
            if elapsed <= 0.0:
                y = list(self.nodes[segment]) + [0.0]
            else:
                steps = max(1, int(math.ceil(elapsed / (h / _SWITCH_HELP_STEPS))))
                y = _integrate_on(
                    list(self.nodes[segment]),
                    time_s - elapsed,
                    elapsed,
                    steps,
                    self.control_bound,
                    self.tracking_weight,
                )
            states.append((y[0], y[1], y[2], y[3]))
            controls.append(_control_from_costates(y[1], y[6], y[7], self.control_bound))
        return tuple(states), tuple(controls)


def _clip(value: float, bound: float) -> float:
    if value > bound:
        return bound
    if value < -bound:
        return -bound
    return value


def _inverse_mass(q2: float) -> tuple[float, float, float]:
    cosine = math.cos(q2)
    a = _I1 + _I2 + _M1 * _C1 * _C1 + _M2 * (_L1 * _L1 + _C2 * _C2 + 2.0 * _L1 * _C2 * cosine)
    b = _I2 + _M2 * (_C2 * _C2 + _L1 * _C2 * cosine)
    d = _I2 + _M2 * _C2 * _C2
    determinant = a * d - b * b
    return (d / determinant, -b / determinant, a / determinant)


def mass_matrix(q: Sequence[float]) -> tuple[tuple[float, float], tuple[float, float]]:
    """The 2 x 2 planar swing-leg generalized mass matrix at angles q."""
    q2 = float(q[1])
    cosine = math.cos(q2)
    a = _I1 + _I2 + _M1 * _C1 * _C1 + _M2 * (_L1 * _L1 + _C2 * _C2 + 2.0 * _L1 * _C2 * cosine)
    b = _I2 + _M2 * (_C2 * _C2 + _L1 * _C2 * cosine)
    d = _I2 + _M2 * _C2 * _C2
    return ((a, b), (b, d))


def _acceleration_complex(
    q1: Any, q2: Any, w1: Any, w2: Any, tau1: Any, tau2: Any
) -> tuple[Any, Any]:
    cosine = cmath.cos(q2)
    sine = cmath.sin(q2)
    a = _I1 + _I2 + _M1 * _C1 * _C1 + _M2 * (_L1 * _L1 + _C2 * _C2 + 2.0 * _L1 * _C2 * cosine)
    b = _I2 + _M2 * (_C2 * _C2 + _L1 * _C2 * cosine)
    d = _I2 + _M2 * _C2 * _C2
    h = _M2 * _L1 * _C2 * sine
    s1 = cmath.sin(q1)
    s12 = cmath.sin(q1 + q2)
    r1 = (
        tau1 + h * (2.0 * w1 * w2 + w2 * w2) - _G * ((_M1 * _C1 + _M2 * _L1) * s1 + _M2 * _C2 * s12)
    )
    r2 = tau2 - h * w1 * w1 - _G * _M2 * _C2 * s12
    determinant = a * d - b * b
    return (d * r1 - b * r2) / determinant, (a * r2 - b * r1) / determinant


def forward_dynamics(
    q: Sequence[float],
    qd: Sequence[float],
    controls: Sequence[float],
) -> tuple[float, float]:
    """Independent generalized accelerations under normalized controls."""
    if len(q) != 2 or len(qd) != 2 or len(controls) != 2:
        raise OracleError("forward dynamics requires two angles, two speeds and two controls")
    values = [
        float(q[0]),
        float(q[1]),
        float(qd[0]),
        float(qd[1]),
        float(controls[0]),
        float(controls[1]),
    ]
    if any(not math.isfinite(value) for value in values):
        raise OracleError("forward dynamics received a non-finite value")
    tau1 = _TORQUE_OPTIMAL[0] * values[4]
    tau2 = _TORQUE_OPTIMAL[1] * values[5]
    a1, a2 = _acceleration_complex(values[0], values[1], values[2], values[3], tau1, tau2)
    return (float(a1.real), float(a2.real))


def state_derivative(
    state: Sequence[float], controls: Sequence[float]
) -> tuple[float, float, float, float]:
    """The first-order state derivative d/dt [hip, knee, hip_speed, knee_speed]."""
    if len(state) != 4 or len(controls) != 2:
        raise OracleError("state derivative requires a four-state and two controls")
    a1, a2 = forward_dynamics((state[0], state[1]), (state[2], state[3]), controls)
    return (float(state[2]), float(state[3]), a1, a2)


def _control_from_costates(
    q2: float, lam_speed1: float, lam_speed2: float, bound: float
) -> tuple[float, float]:
    i11, i12, i22 = _inverse_mass(q2)
    u1 = -0.5 * _TORQUE_OPTIMAL[0] * (lam_speed1 * i11 + lam_speed2 * i12)
    u2 = -0.5 * _TORQUE_OPTIMAL[1] * (lam_speed1 * i12 + lam_speed2 * i22)
    return (_clip(u1, bound), _clip(u2, bound))


def rhs(
    time_s: float,
    y: Sequence[float],
    control_bound: float,
    tracking_weight: float,
) -> list[float]:
    """Pontryagin Hamiltonian first-order equations for [q, qd, costates, J]."""
    if len(y) not in (8, 9):
        raise OracleError("oracle state must contain eight state/costate values and J")
    q1, q2, w1, w2, l1, l2, l3, l4 = (float(value) for value in y[:8])
    u1, u2 = _control_from_costates(q2, l3, l4, control_bound)
    tau1 = _TORQUE_OPTIMAL[0] * u1
    tau2 = _TORQUE_OPTIMAL[1] * u2
    a1, a2 = _acceleration_complex(q1, q2, w1, w2, tau1, tau2)

    def hamiltonian_partial(index: int) -> float:
        perturbed: list[Any] = [q1, q2, w1, w2]
        perturbed[index] += 1j * _COMPLEX_H
        acceleration = _acceleration_complex(
            perturbed[0], perturbed[1], perturbed[2], perturbed[3], tau1, tau2
        )
        value = l3 * acceleration[0] + l4 * acceleration[1]
        return float(value.imag) / _COMPLEX_H

    if tracking_weight:
        hip_ref, knee_ref = fixture.reference_angles(time_s)
    else:
        hip_ref, knee_ref = 0.0, 0.0
    e1 = q1 - hip_ref
    e2 = q2 - knee_ref
    return [
        w1,
        w2,
        float(a1.real),
        float(a2.real),
        -hamiltonian_partial(0) - 2.0 * tracking_weight * e1,
        -hamiltonian_partial(1) - 2.0 * tracking_weight * e2,
        -l1 - hamiltonian_partial(2),
        -l2 - hamiltonian_partial(3),
        u1 * u1 + u2 * u2 + tracking_weight * (e1 * e1 + e2 * e2),
    ]


def _integrate_on(
    y0: list[float],
    t0: float,
    duration: float,
    steps: int,
    control_bound: float,
    tracking_weight: float,
) -> list[float]:
    y = [float(value) for value in y0]
    if len(y) == 8:
        y.append(0.0)
    if steps < 1:
        return y
    dt = duration / steps
    for index in range(steps):
        t = t0 + index * dt
        k1 = rhs(t, y, control_bound, tracking_weight)
        k2 = rhs(
            t + 0.5 * dt,
            [a + 0.5 * dt * b for a, b in zip(y, k1, strict=True)],
            control_bound,
            tracking_weight,
        )
        k3 = rhs(
            t + 0.5 * dt,
            [a + 0.5 * dt * b for a, b in zip(y, k2, strict=True)],
            control_bound,
            tracking_weight,
        )
        k4 = rhs(
            t + dt,
            [a + dt * b for a, b in zip(y, k3, strict=True)],
            control_bound,
            tracking_weight,
        )
        y = [
            a + dt / 6.0 * (p + 2.0 * q + 2.0 * r + s)
            for a, p, q, r, s in zip(y, k1, k2, k3, k4, strict=True)
        ]
    return y


def _gaussian_solve(matrix: list[list[float]], rhs_values: list[float]) -> list[float]:
    size = len(rhs_values)
    augmented = [list(row) + [float(rhs_values[index])] for index, row in enumerate(matrix)]
    for column in range(size):
        pivot_row = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot_row][column]) < 1e-300:
            raise OracleError("the multiple-shooting Jacobian is singular")
        augmented[column], augmented[pivot_row] = augmented[pivot_row], augmented[column]
        pivot = augmented[column][column]
        for row in range(size):
            if row == column:
                continue
            factor = augmented[row][column] / pivot
            if factor:
                for entry in range(column, size + 1):
                    augmented[row][entry] -= factor * augmented[column][entry]
    return [augmented[index][size] / augmented[index][index] for index in range(size)]


def _initial_nodes(task: int, segments: int, step: float) -> list[list[float]]:
    nodes: list[list[float]] = []
    for index in range(segments):
        time_s = index * step
        if task == 1:
            q1, q2 = fixture.reference_angles(time_s)
        else:
            s = min(1.0, max(0.0, time_s / _T))
            q1 = -0.35 + 0.85 * (10.0 * s**3 - 15.0 * s**4 + 6.0 * s**5)
            q2 = -0.3
        eps = 1e-6
        low = max(0.0, time_s - eps)
        high = min(_T, time_s + eps)
        if task == 1:
            low_angles = fixture.reference_angles(low)
            high_angles = fixture.reference_angles(high)
        else:
            s_low = low / _T
            s_high = high / _T
            low_angles = (
                -0.35 + 0.85 * (10.0 * s_low**3 - 15.0 * s_low**4 + 6.0 * s_low**5),
                -0.3,
            )
            high_angles = (
                -0.35 + 0.85 * (10.0 * s_high**3 - 15.0 * s_high**4 + 6.0 * s_high**5),
                -0.3,
            )
        span = high - low
        v1 = (high_angles[0] - low_angles[0]) / span
        v2 = (high_angles[1] - low_angles[1]) / span
        nodes.append([q1, q2, v1, v2, 0.0, 0.0, 0.0, 0.0])
    return nodes


def _segment_endpoints(
    nodes: list[list[float]],
    segments: int,
    step: float,
    steps_per_segment: int,
    control_bound: float,
    tracking_weight: float,
) -> tuple[list[float], list[list[float]]]:
    endpoints = [
        _integrate_on(
            nodes[index],
            index * step,
            step,
            steps_per_segment,
            control_bound,
            tracking_weight,
        )
        for index in range(segments)
    ]
    residual = [nodes[0][index] - fixture.INITIAL_STATE[index] for index in range(4)]
    for index in range(segments - 1):
        residual.extend(endpoints[index][j] - nodes[index + 1][j] for j in range(8))
    residual.extend(endpoints[-1][j] - fixture.TERMINAL_STATE[j] for j in range(4))
    return residual, endpoints


@dataclass(frozen=True, slots=True)
class _ShootingSolution:
    nodes: tuple[tuple[float, ...], ...]
    objective: float
    residual: float
    iterations: int


def _solve_shooting(
    task: int,
    control_bound: float,
    *,
    segments: int,
    steps_per_segment: int,
    initial_nodes: Sequence[Sequence[float]] | None = None,
    max_iterations: int = 40,
    tolerance: float = 1e-10,
    step_cap: float = 20.0,
) -> _ShootingSolution:
    if task not in (0, 1):
        raise OracleError("the oracle task code is not 0 or 1")
    if not (math.isfinite(control_bound) and control_bound > 0.0):
        raise OracleError("the oracle control bound is not positive and finite")
    tracking_weight = fixture.TRACKING_WEIGHT if task == 1 else 0.0
    step = _T / segments
    nodes = (
        [list(node) for node in initial_nodes]
        if initial_nodes is not None
        else _initial_nodes(task, segments, step)
    )
    if len(nodes) != segments or any(len(node) != 8 for node in nodes):
        raise OracleError("the oracle initial multiple-shooting nodes are malformed")
    if any(not math.isfinite(value) for node in nodes for value in node):
        raise OracleError("the oracle initial multiple-shooting nodes are not finite")
    iterations = 0
    residual_max = math.inf
    for _ in range(max_iterations):
        iterations += 1
        residual, endpoints = _segment_endpoints(
            nodes, segments, step, steps_per_segment, control_bound, tracking_weight
        )
        residual_max = max(abs(value) for value in residual)
        if not math.isfinite(residual_max):
            raise OracleError("the oracle shooting residual is not finite")
        if residual_max <= tolerance:
            break
        size = 8 * segments
        jacobian = [[0.0] * size for _ in range(size)]
        for index in range(4):
            jacobian[index][index] = 1.0
        for segment in range(segments):
            for column in range(8):
                epsilon = 1e-6 * max(1.0, abs(nodes[segment][column]))
                perturbed = list(nodes[segment])
                perturbed[column] += epsilon
                end = _integrate_on(
                    perturbed,
                    segment * step,
                    step,
                    steps_per_segment,
                    control_bound,
                    tracking_weight,
                )
                rows = 8 if segment < segments - 1 else 4
                for row in range(rows):
                    jacobian[4 + 8 * segment + row][8 * segment + column] = (
                        end[row] - endpoints[segment][row]
                    ) / epsilon
            if segment < segments - 1:
                for row in range(8):
                    jacobian[4 + 8 * segment + row][8 * (segment + 1) + row] = -1.0
        step_values = _gaussian_solve(jacobian, [-value for value in residual])
        largest = max(abs(value) for value in step_values)
        scale = min(1.0, step_cap / largest) if largest > step_cap else 1.0
        accepted = False
        current = residual_max
        for _ in range(20):
            candidate = [
                [
                    nodes[segment][column] + scale * step_values[8 * segment + column]
                    for column in range(8)
                ]
                for segment in range(segments)
            ]
            try:
                candidate_residual, _ = _segment_endpoints(
                    candidate,
                    segments,
                    step,
                    steps_per_segment,
                    control_bound,
                    tracking_weight,
                )
                candidate_max = max(abs(value) for value in candidate_residual)
            except (OverflowError, ZeroDivisionError, ValueError):
                candidate_max = math.inf
            if math.isfinite(candidate_max) and candidate_max < current:
                nodes = candidate
                accepted = True
                break
            scale *= 0.5
        if not accepted:
            raise OracleError(
                "the multiple-shooting Newton line search did not reduce the residual "
                f"(residual {residual_max:.3e})"
            )
    residual, endpoints = _segment_endpoints(
        nodes, segments, step, steps_per_segment, control_bound, tracking_weight
    )
    residual_max = max(abs(value) for value in residual)
    if not math.isfinite(residual_max) or residual_max > tolerance:
        raise OracleError(
            "the multiple-shooting oracle did not converge "
            f"(residual {residual_max:.3e} after {iterations} iterations)"
        )
    objective = sum(endpoint[8] for endpoint in endpoints)
    if not math.isfinite(objective):
        raise OracleError("the multiple-shooting oracle objective is not finite")
    return _ShootingSolution(
        nodes=tuple(tuple(node) for node in nodes),
        objective=float(objective),
        residual=float(residual_max),
        iterations=int(iterations),
    )


def solve_oracle(
    task: int,
    control_bound: float,
    *,
    segments: int | None = None,
) -> OracleSolution:
    """Solve the independent Pontryagin BVP and prove its own convergence.

    Multiple shooting with ``segments`` segments integrates the Hamiltonian system with
    RK4 steps per segment from the declared ladder. The shooting residual must be at most
    1e-9 and the objective change under RK4 step-halving (step doubling) must be at most
    the declared step-halving threshold; otherwise :class:`OracleError` is raised and the
    caller must refuse the run as ``gate_failed``.
    """
    use_segments = fixture.SEGMENTS if segments is None else int(segments)
    ladder = tuple(fixture.GATES["oracle_steps_per_segment_ladder"])
    residual_limit = float(fixture.GATES["oracle_shooting_residual_max"])
    halving_limit = float(fixture.GATES["oracle_step_halving_relative_max"])
    previous = _solve_shooting(
        task,
        control_bound,
        segments=use_segments,
        steps_per_segment=ladder[0],
        tolerance=min(1e-10, residual_limit),
    )
    if previous.residual > residual_limit:
        raise OracleError(
            "the multiple-shooting oracle shooting residual exceeds its declared bound"
        )
    previous_steps = ladder[0]
    finest = previous
    finest_steps = ladder[0]
    coarse = previous
    coarse_steps = ladder[0]
    halving_change = math.inf
    converged = False
    for steps in ladder[1:]:
        current = _solve_shooting(
            task,
            control_bound,
            segments=use_segments,
            steps_per_segment=steps,
            initial_nodes=finest.nodes,
            tolerance=min(1e-10, residual_limit),
        )
        if current.residual > residual_limit:
            raise OracleError(
                "the multiple-shooting oracle shooting residual exceeds its declared bound "
                "after RK4 step-halving"
            )
        halving_change = abs(current.objective - previous.objective) / max(
            abs(current.objective), 1e-12
        )
        coarse = finest
        coarse_steps = previous_steps
        finest = current
        finest_steps = steps
        previous = current
        previous_steps = steps
        if halving_change <= halving_limit:
            converged = True
            break
    if not converged:
        raise OracleError(
            "the multiple-shooting oracle did not satisfy step-halving convergence "
            f"(relative change {halving_change:.3e})"
        )
    return OracleSolution(
        task=task,
        control_bound=float(control_bound),
        tracking_weight=fixture.TRACKING_WEIGHT if task == 1 else 0.0,
        segments=use_segments,
        steps_per_segment=finest_steps,
        coarse_steps_per_segment=coarse_steps,
        nodes=finest.nodes,
        objective=finest.objective,
        coarse_objective=coarse.objective,
        discretization_error=abs(finest.objective - coarse.objective),
        step_halving_relative_change=float(halving_change),
        shooting_residual_max=float(finest.residual),
        iterations=finest.iterations,
    )


def evaluate_oracle(
    solution: OracleSolution, times: Sequence[float]
) -> tuple[tuple[tuple[float, float, float, float], ...], tuple[tuple[float, float], ...]]:
    """Evaluate a converged oracle solution at the requested times."""
    return solution.evaluate(times)


def control_comparison_masks(
    controls: Sequence[Sequence[float]],
    control_bound: float,
    saturation_tolerance: float | None = None,
) -> tuple[tuple[bool, ...], tuple[bool, ...]]:
    """Per-actuator sample masks for the predeclared control comparison.

    Per actuator, classify each oracle sample as saturated when
    ``abs(abs(u) - control_bound) <= saturation_tolerance`` and interior otherwise. A
    sample is excluded only when its classification differs from an adjacent output-grid
    sample (a real bound switch; end samples use their single adjacent sample). All other
    samples, saturated arcs included, are compared.
    """
    tolerance = (
        float(fixture.GATES["control_saturation_tolerance"])
        if saturation_tolerance is None
        else float(saturation_tolerance)
    )
    bound = float(control_bound)
    count = len(controls)
    masks: list[tuple[bool, ...]] = []
    for axis in range(2):
        saturated = [abs(abs(float(control[axis])) - bound) <= tolerance for control in controls]
        mask: list[bool] = []
        for index in range(count):
            compare = True
            if index > 0 and saturated[index] != saturated[index - 1]:
                compare = False
            if index + 1 < count and saturated[index] != saturated[index + 1]:
                compare = False
            mask.append(compare)
        masks.append(tuple(mask))
    return (masks[0], masks[1])


def control_gate_result(
    moco_controls: Sequence[Sequence[float]],
    oracle_controls: Sequence[Sequence[float]],
    control_bound: float,
    *,
    max_error: float | None = None,
    min_compared_fraction: float | None = None,
) -> dict[str, Any]:
    """Evaluate the predeclared per-actuator control comparison gate."""
    if len(moco_controls) != len(oracle_controls):
        raise OracleError("the Moco and oracle control sequences disagree in size")
    error_limit = (
        float(fixture.GATES["control_error_max"]) if max_error is None else float(max_error)
    )
    fraction_limit = (
        float(fixture.GATES["control_min_compared_fraction"])
        if min_compared_fraction is None
        else float(min_compared_fraction)
    )
    masks = control_comparison_masks(oracle_controls, control_bound)
    actuators: list[dict[str, Any]] = []
    overall_max = 0.0
    fractions_ok = True
    for axis, actuator in enumerate(fixture.ACTUATOR_NAMES):
        mask = masks[axis]
        compared = sum(1 for item in mask if item)
        total = len(mask)
        excluded = total - compared
        fraction = compared / total if total else 0.0
        axis_error = 0.0
        for index, item in enumerate(mask):
            if item:
                axis_error = max(
                    axis_error,
                    abs(float(moco_controls[index][axis]) - float(oracle_controls[index][axis])),
                )
        overall_max = max(overall_max, axis_error)
        if fraction < fraction_limit:
            fractions_ok = False
        actuators.append(
            {
                "actuator": actuator,
                "compared": compared,
                "excluded": excluded,
                "total": total,
                "compared_fraction": float(fraction),
                "max_abs_error": float(axis_error),
            }
        )
    passed = overall_max <= error_limit and fractions_ok
    return {
        "passed": passed,
        "max_abs_error": float(overall_max),
        "threshold": error_limit,
        "min_compared_fraction": fraction_limit,
        "fractions_ok": fractions_ok,
        "actuators": actuators,
    }


def bound_violation(
    times: Sequence[float],
    states: Sequence[Sequence[float]],
    controls: Sequence[Sequence[float]],
    control_bound: float,
) -> float:
    """Largest endpoint, state-bound or normalized-control-bound violation."""
    if len(times) != len(states) or len(times) != len(controls) or not times:
        raise OracleError("bound violation inputs disagree in size")
    worst = 0.0
    bounds = (
        fixture.STATE_BOUNDS["hip_angle_value"],
        fixture.STATE_BOUNDS["knee_angle_value"],
        fixture.STATE_BOUNDS["hip_angle_speed"],
        fixture.STATE_BOUNDS["knee_angle_speed"],
    )
    for index in (0, len(states) - 1):
        target = fixture.INITIAL_STATE if index == 0 else fixture.TERMINAL_STATE
        for axis in range(4):
            worst = max(worst, abs(float(states[index][axis]) - float(target[axis])))
    for state in states:
        for axis in range(4):
            low, high = bounds[axis]
            value = float(state[axis])
            worst = max(worst, max(0.0, low - value), max(0.0, value - high))
    for control in controls:
        for value in control:
            number = float(value)
            worst = max(worst, max(0.0, -control_bound - number), max(0.0, number - control_bound))
    return worst


def _integrate_state_interval(
    state: Sequence[float],
    control_start: Sequence[float],
    control_end: Sequence[float],
    duration: float,
    substeps: int,
) -> tuple[float, float, float, float]:
    y = [float(value) for value in state]
    u0 = [float(control_start[0]), float(control_start[1])]
    u1 = [float(control_end[0]), float(control_end[1])]

    def derivative(t_fraction: float, current: list[float]) -> list[float]:
        u = [
            u0[0] + (u1[0] - u0[0]) * t_fraction,
            u0[1] + (u1[1] - u0[1]) * t_fraction,
        ]
        d = state_derivative(current, u)
        return [d[0], d[1], d[2], d[3]]

    dt_total = duration / substeps
    for index in range(substeps):
        fraction = index / substeps
        derivative_t0 = fraction
        dt = dt_total
        k1 = derivative(derivative_t0, y)
        k2 = derivative(
            derivative_t0 + dt / (2.0 * duration) if duration else 0.0,
            [a + 0.5 * dt * b for a, b in zip(y, k1, strict=True)],
        )
        k3 = derivative(
            derivative_t0 + dt / (2.0 * duration) if duration else 0.0,
            [a + 0.5 * dt * b for a, b in zip(y, k2, strict=True)],
        )
        k4 = derivative(
            derivative_t0 + dt / duration if duration else 1.0,
            [a + dt * b for a, b in zip(y, k3, strict=True)],
        )
        y = [
            a + dt / 6.0 * (p + 2.0 * q + 2.0 * r + s)
            for a, p, q, r, s in zip(y, k1, k2, k3, k4, strict=True)
        ]
    return (y[0], y[1], y[2], y[3])


def reintegrate_controls(
    times: Sequence[float],
    controls: Sequence[Sequence[float]],
    *,
    substeps: int | None = None,
) -> tuple[float, float, float, float]:
    """Independent RK4 re-integration of returned controls from the initial state."""
    if len(times) != len(controls) or len(times) < 2:
        raise OracleError("re-integration requires matching times and controls")
    use_substeps = (
        int(fixture.GATES["rk4_substeps_per_interval"]) if substeps is None else int(substeps)
    )
    if use_substeps < 1:
        raise OracleError("re-integration requires at least one substep per interval")
    state = list(fixture.INITIAL_STATE)
    for index in range(len(times) - 1):
        duration = float(times[index + 1]) - float(times[index])
        if duration <= 0.0:
            raise OracleError("re-integration times must be strictly increasing")
        state = list(
            _integrate_state_interval(
                state, controls[index], controls[index + 1], duration, use_substeps
            )
        )
    return (state[0], state[1], state[2], state[3])


def local_dynamics_defect(
    times: Sequence[float],
    states: Sequence[Sequence[float]],
    controls: Sequence[Sequence[float]],
) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Per-sample one-interval RK4 dynamics defect evaluated with independent dynamics."""
    count = len(times)
    if count != len(states) or count != len(controls) or count < 2:
        raise OracleError("dynamics defect requires matching times, states and controls")
    substeps = int(fixture.GATES["rk4_substeps_per_interval"])
    value_defects: list[float] = []
    speed_defects: list[float] = []
    for index in range(count - 1):
        duration = float(times[index + 1]) - float(times[index])
        if duration <= 0.0:
            raise OracleError("dynamics defect times must be strictly increasing")
        predicted = _integrate_state_interval(
            states[index], controls[index], controls[index + 1], duration, substeps
        )
        observed = states[index + 1]
        errors = [abs(predicted[axis] - float(observed[axis])) for axis in range(4)]
        value_defects.append(max(errors[0], errors[1]))
        speed_defects.append(max(errors[2], errors[3]))
    value_defects.append(0.0)
    speed_defects.append(0.0)
    return tuple(value_defects), tuple(speed_defects)


def hermite_simpson_midpoint_defect(
    times: Sequence[float],
    states: Sequence[Sequence[float]],
    controls: Sequence[Sequence[float]],
    midpoint_states: Sequence[Sequence[float]],
) -> tuple[float, float]:
    """Largest cubic Hermite-Simpson midpoint defect over adjacent mesh nodes.

    For each adjacent node pair with interval H, the endpoint state derivatives are
    evaluated with the hand-derived dynamics and the cubic Hermite midpoint is
    ``(y_k + y_{k+1}) / 2 + (H / 8) * (f_k - f_{k+1})``. The returned maxima are the
    absolute angle-value (rad) and speed (rad/s) differences between that Hermite
    midpoint and the supplied true midpoint states. For smooth trajectories the local
    cubic Hermite defect scales as O(H^4).
    """
    count = len(times)
    if count != len(states) or count != len(controls) or count < 2:
        raise OracleError("Hermite defect requires matching nodes, states and controls")
    if len(midpoint_states) != count - 1:
        raise OracleError("Hermite defect requires one midpoint state per interval")
    value_defect = 0.0
    speed_defect = 0.0
    for index in range(count - 1):
        interval = float(times[index + 1]) - float(times[index])
        if not math.isfinite(interval) or interval <= 0.0:
            raise OracleError("Hermite defect times must be finite and strictly increasing")
        y0 = [float(value) for value in states[index]]
        y1 = [float(value) for value in states[index + 1]]
        if len(y0) != 4 or len(y1) != 4:
            raise OracleError("Hermite defect states must have four components")
        d0 = state_derivative(y0, controls[index])
        d1 = state_derivative(y1, controls[index + 1])
        midpoint = [float(value) for value in midpoint_states[index]]
        if len(midpoint) != 4:
            raise OracleError("Hermite defect midpoint states must have four components")
        predicted = [
            0.5 * (y0[axis] + y1[axis]) + interval / 8.0 * (d0[axis] - d1[axis])
            for axis in range(4)
        ]
        if any(not math.isfinite(value) for value in predicted + midpoint):
            raise OracleError("Hermite defect received a non-finite value")
        value_defect = max(
            value_defect,
            abs(predicted[0] - midpoint[0]),
            abs(predicted[1] - midpoint[1]),
        )
        speed_defect = max(
            speed_defect,
            abs(predicted[2] - midpoint[2]),
            abs(predicted[3] - midpoint[3]),
        )
    return value_defect, speed_defect


def oracle_integrand(
    times: Sequence[float],
    states: Sequence[Sequence[float]],
    controls: Sequence[Sequence[float]],
    task: int,
) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Per-sample effort and tracking integrands under the declared objective."""
    if task not in (0, 1):
        raise OracleError("the objective task code is not 0 or 1")
    if len(times) != len(states) or len(times) != len(controls):
        raise OracleError("integrand inputs disagree in size")
    weight = fixture.TRACKING_WEIGHT if task == 1 else 0.0
    effort: list[float] = []
    tracking: list[float] = []
    for time_s, state, control in zip(times, states, controls, strict=True):
        u0, u1 = float(control[0]), float(control[1])
        effort.append(u0 * u0 + u1 * u1)
        if weight:
            hip_ref, knee_ref = fixture.reference_angles(float(time_s))
            e1 = float(state[0]) - hip_ref
            e2 = float(state[1]) - knee_ref
            tracking.append(weight * (e1 * e1 + e2 * e2))
        else:
            tracking.append(0.0)
    return tuple(effort), tuple(tracking)


def _integrate_samples(times: Sequence[float], values: Sequence[float]) -> float:
    count = len(times)
    if count != len(values) or count < 2:
        raise OracleError("quadrature requires matching time and value sequences")
    intervals = count - 1
    uniform = True
    if intervals >= 2:
        delta = (float(times[-1]) - float(times[0])) / intervals
        uniform = all(
            abs((float(times[index + 1]) - float(times[index])) - delta) <= 1e-9
            for index in range(intervals)
        )
    if intervals % 2 == 0 and uniform:
        step = (float(times[-1]) - float(times[0])) / intervals
        total = float(values[0]) + float(values[-1])
        for index in range(1, intervals):
            total += (4.0 if index % 2 else 2.0) * float(values[index])
        return total * step / 3.0
    total = 0.0
    for index in range(intervals):
        total += (
            0.5
            * (float(values[index]) + float(values[index + 1]))
            * (float(times[index + 1]) - float(times[index]))
        )
    return total


def quadrature_objective(
    times: Sequence[float],
    states: Sequence[Sequence[float]],
    controls: Sequence[Sequence[float]],
    task: int,
) -> ObjectiveIntegral:
    """Independent quadrature of the declared objective terms on a returned trajectory."""
    effort_rates, tracking_rates = oracle_integrand(times, states, controls, task)
    effort = _integrate_samples(times, effort_rates)
    tracking = _integrate_samples(times, tracking_rates)
    return ObjectiveIntegral(effort=effort, tracking=tracking, total=effort + tracking)


def body_positions(hip_angle: float, knee_angle: float) -> dict[str, tuple[float, float]]:
    """Independent forward kinematics positions in the OpenSim ground plane."""
    q1 = float(hip_angle)
    q2 = float(knee_angle)
    hip_x = fixture.HIP_OFFSET_M[0]
    hip_y = fixture.HIP_OFFSET_M[1]
    knee_x = hip_x + _L1 * math.sin(q1)
    knee_y = hip_y - _L1 * math.cos(q1)
    thigh_com = (hip_x + _C1 * math.sin(q1), hip_y - _C1 * math.cos(q1))
    shank_com = (
        knee_x + _C2 * math.sin(q1 + q2),
        knee_y - _C2 * math.cos(q1 + q2),
    )
    return {
        "body.thigh.origin": (hip_x, hip_y),
        "body.thigh.com": thigh_com,
        "body.shank.origin": (knee_x, knee_y),
        "body.shank.com": shank_com,
        "joint.hip.position": (hip_x, hip_y),
        "joint.knee.position": (knee_x, knee_y),
    }
