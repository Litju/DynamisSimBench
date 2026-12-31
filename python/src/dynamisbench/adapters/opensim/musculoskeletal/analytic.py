"""Independent pure-Python planar-leg musculoskeletal oracles for RES-1009.

Pure Python; no engine import. This module is the independent reference for the OpenSim
worker and pipeline verification:

* planar rigid-body geometry for the three-segment leg and the eight declared two-point
  muscle paths (path length, moment arms, path-point positions);
* a re-implementation of the Thelen2003 inclined-tendon active force-length-velocity
  relationship at activation 1, with a bisection/Newton inverse for the force-velocity
  multiplier, used to verify the OpenSim muscle-force scale and recruitment coefficients;
* KKT optimality and force/moment balance checks for the per-frame minimum-effort recruitment
  quadratic program with box bounds (muscles and reserve actuators);
* Newton-Euler free-body subtree calculations for the modeled hip, knee and ankle joint
  reaction wrenches.

These are numerical verification oracles on the declared synthetic fixture, not empirical
validation and not measured muscle or joint contact forces.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from dynamisbench.adapters.opensim.inverse_dynamics import analytic as id_analytic
from dynamisbench.adapters.opensim.musculoskeletal import fixture

__all__ = [
    "DIFFERENTIATION_METHOD",
    "DIFFERENTIATION_METHOD_VERSION",
    "ExternalLoadFrame",
    "OracleError",
    "ReactionFrame",
    "analyze_frame",
    "body_point",
    "differentiate_coordinates",
    "inextensible_tendon_active_force",
    "joint_reactions",
    "kinetic_energy",
    "kkt_residual",
    "moment_arm_matrix",
    "moment_balance_residual",
    "muscle_geometry",
    "planar_moments",
    "rank_and_condition",
    "reserve_columns",
]

DIFFERENTIATION_METHOD: Final = fixture.DIFFERENTIATION_METHOD
DIFFERENTIATION_METHOD_VERSION: Final = fixture.DIFFERENTIATION_METHOD_VERSION
OracleError: Final = id_analytic.OracleError


@dataclass(frozen=True, slots=True)
class ExternalLoadFrame:
    """One synchronized ground-reaction force, centre of pressure and free moment."""

    force_x: float
    force_y: float
    force_z: float
    cop_x: float
    cop_y: float
    cop_z: float
    torque_x: float
    torque_y: float
    torque_z: float


MASS: Final = tuple(float(spec.mass_kg) for spec in fixture.BODY_SPECS)
INERTIA_Z: Final = tuple(float(spec.inertia_kg_m2[2]) for spec in fixture.BODY_SPECS)
COM: Final = tuple((float(spec.com_m[0]), float(spec.com_m[1])) for spec in fixture.BODY_SPECS)
OFFSET: Final = tuple(
    (float(spec.parent_offset_m[0]), float(spec.parent_offset_m[1])) for spec in fixture.BODY_SPECS
)
GRAVITY: Final = fixture.GRAVITY_M_S2

_BODY_INDEX: Final = {"ground": 0, "thigh": 1, "shank": 2, "foot": 3}
_AXIS_X: Final = (1.0, 0.0)
_AXIS_Y: Final = (0.0, 1.0)

# Thelen2003Muscle default curve parameters (OpenSim 4.6 source defaults).
_K_ACTIVE: Final = fixture.MUSCLE_KSHAPE_ACTIVE
_F_MAX_STRAIN: Final = fixture.MUSCLE_FMAX_MUSCLE_STRAIN
_K_PASSIVE: Final = fixture.MUSCLE_KSHAPE_PASSIVE
_AF: Final = fixture.MUSCLE_AF
_FLEN: Final = fixture.MUSCLE_FLEN
_FV_THRESH: Final = fixture.MUSCLE_FV_LINEAR_EXTRAP_THRESHOLD
_VMAX: Final = fixture.MUSCLE_MAX_CONTRACTION_VELOCITY

_MAX_ORACLE_TEXT: Final = 200


def _finite(values: Sequence[float], count: int, label: str) -> tuple[float, ...]:
    if len(values) != count:
        raise OracleError(f"{label} must have {count} values")
    result = tuple(float(value) for value in values)
    if any(not math.isfinite(value) for value in result):
        raise OracleError(f"{label} is not finite")
    return result


def _rot(phi: float, vector: tuple[float, float]) -> tuple[float, float]:
    cosine = math.cos(phi)
    sine = math.sin(phi)
    return (cosine * vector[0] - sine * vector[1], sine * vector[0] + cosine * vector[1])


def _rot_j(phi: float, vector: tuple[float, float]) -> tuple[float, float]:
    """R(phi) * J * vector where J is the +90 degree rotation."""
    return _rot(phi, (-vector[1], vector[0]))


def _add(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    return (a[0] + b[0], a[1] + b[1])


def _sub(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    return (a[0] - b[0], a[1] - b[1])


def _scale(vector: tuple[float, float], factor: float) -> tuple[float, float]:
    return (vector[0] * factor, vector[1] * factor)


def _cross(a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[0] * b[1] - a[1] * b[0]


@dataclass(frozen=True, slots=True)
class _Kinematics:
    phi: tuple[float, float, float, float]
    phi_dot: tuple[float, float, float, float]
    phi_ddot: tuple[float, float, float, float]
    origins: tuple[tuple[float, float], ...]
    origin_dot: tuple[tuple[float, float], ...]
    origin_ddot: tuple[tuple[float, float], ...]


def _kinematics(
    q: tuple[float, float, float],
    qd: tuple[float, float, float],
    qdd: tuple[float, float, float],
) -> _Kinematics:
    phi = (0.0, q[0], q[0] + q[1], q[0] + q[1] + q[2])
    phi_dot = (0.0, qd[0], qd[0] + qd[1], qd[0] + qd[1] + qd[2])
    phi_ddot = (0.0, qdd[0], qdd[0] + qdd[1], qdd[0] + qdd[1] + qdd[2])
    origins: list[tuple[float, float]] = [(0.0, 0.0), (0.0, 0.9)]
    origin_dot: list[tuple[float, float]] = [(0.0, 0.0), (0.0, 0.0)]
    origin_ddot: list[tuple[float, float]] = [(0.0, 0.0), (0.0, 0.0)]
    for body in (2, 3):
        parent = body - 1
        offset = (OFFSET[body - 1][0], OFFSET[body - 1][1])
        disp = _rot(phi[parent], offset)
        origins.append(_add(origins[parent], disp))
        velocity = _add(_scale(_rot_j(phi[parent], offset), phi_dot[parent]), origin_dot[parent])
        acceleration = _add(
            _add(
                _scale(_rot_j(phi[parent], offset), phi_ddot[parent]),
                origin_ddot[parent],
            ),
            _scale(disp, -phi_dot[parent] * phi_dot[parent]),
        )
        origin_dot.append(velocity)
        origin_ddot.append(acceleration)
    return _Kinematics(
        phi=phi,
        phi_dot=phi_dot,
        phi_ddot=phi_ddot,
        origins=tuple(origins),
        origin_dot=tuple(origin_dot),
        origin_ddot=tuple(origin_ddot),
    )


def body_point(
    q: Sequence[float],
    qd: Sequence[float],
    qdd: Sequence[float],
    body: str,
    local_m: Sequence[float],
) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
    """World position, velocity and acceleration of one body-fixed local point."""
    qv = _finite(q, 3, "q")
    qdv = _finite(qd, 3, "qd")
    qddv = _finite(qdd, 3, "qdd")
    local = _finite(local_m, 3, "local point")
    kin = _kinematics((qv[0], qv[1], qv[2]), (qdv[0], qdv[1], qdv[2]), (qddv[0], qddv[1], qddv[2]))
    index = _BODY_INDEX[body]
    local2 = (local[0], local[1])
    rotated = _rot(kin.phi[index], local2)
    position = _add(kin.origins[index], rotated)
    velocity = _add(
        kin.origin_dot[index], _scale(_rot_j(kin.phi[index], local2), kin.phi_dot[index])
    )
    acceleration = _add(
        _add(kin.origin_ddot[index], _scale(_rot_j(kin.phi[index], local2), kin.phi_ddot[index])),
        _scale(rotated, -kin.phi_dot[index] * kin.phi_dot[index]),
    )
    return position, velocity, acceleration


@dataclass(frozen=True, slots=True)
class MuscleGeometry:
    """One muscle's planar path geometry at one frame (OpenSim ground frame)."""

    name: str
    length_m: float
    lengthening_speed_m_s: float
    moment_arms_m: tuple[float, float, float]
    origin_m: tuple[float, float]
    insertion_m: tuple[float, float]


def _muscle_lengths(q: tuple[float, float, float]) -> dict[str, float]:
    kin = _kinematics(q, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    lengths: dict[str, float] = {}
    for spec in fixture.MUSCLE_SPECS:
        first = _add(
            kin.origins[_BODY_INDEX[spec.origin_body]],
            _rot(kin.phi[_BODY_INDEX[spec.origin_body]], (spec.origin_m[0], spec.origin_m[1])),
        )
        second = _add(
            kin.origins[_BODY_INDEX[spec.insertion_body]],
            _rot(
                kin.phi[_BODY_INDEX[spec.insertion_body]],
                (spec.insertion_m[0], spec.insertion_m[1]),
            ),
        )
        lengths[spec.name] = math.hypot(second[0] - first[0], second[1] - first[1])
    return lengths


def muscle_geometry(q: Sequence[float], qd: Sequence[float]) -> dict[str, MuscleGeometry]:
    """Return path geometry, lengthening speed and moment arms for every declared muscle.

    The moment arm is -d(length)/dq_k, computed by an exact analytic central derivative of
    the smooth geometry (signed; equal to the OpenSim ``computeMomentArm`` convention).
    """
    qv = _finite(q, 3, "q")
    qdv = _finite(qd, 3, "qd")
    q3 = (qv[0], qv[1], qv[2])
    qd3 = (qdv[0], qdv[1], qdv[2])
    kin = _kinematics(q3, qd3, (0.0, 0.0, 0.0))
    geometry: dict[str, MuscleGeometry] = {}
    for spec in fixture.MUSCLE_SPECS:
        index_a = _BODY_INDEX[spec.origin_body]
        index_b = _BODY_INDEX[spec.insertion_body]
        local_a = (spec.origin_m[0], spec.origin_m[1])
        local_b = (spec.insertion_m[0], spec.insertion_m[1])
        point_a = _add(kin.origins[index_a], _rot(kin.phi[index_a], local_a))
        point_b = _add(kin.origins[index_b], _rot(kin.phi[index_b], local_b))
        delta = _sub(point_b, point_a)
        length = math.hypot(delta[0], delta[1])
        if length <= 0.0:
            raise OracleError("a declared muscle path has zero length")
        unit = (delta[0] / length, delta[1] / length)
        vel_a = _add(
            kin.origin_dot[index_a],
            _scale(_rot_j(kin.phi[index_a], local_a), kin.phi_dot[index_a]),
        )
        vel_b = _add(
            kin.origin_dot[index_b],
            _scale(_rot_j(kin.phi[index_b], local_b), kin.phi_dot[index_b]),
        )
        lengthening_speed = unit[0] * (vel_b[0] - vel_a[0]) + unit[1] * (vel_b[1] - vel_a[1])
        # Exact analytic length Jacobian: dL/dq_k = unit dot (d(point_b)/dq_k - d(point_a)/dq_k).
        moment_arms: list[float] = []
        for coordinate in range(3):
            d_a = _point_q_derivative(kin.phi, index_a, local_a, coordinate)
            d_b = _point_q_derivative(kin.phi, index_b, local_b, coordinate)
            d_length = unit[0] * (d_b[0] - d_a[0]) + unit[1] * (d_b[1] - d_a[1])
            moment_arms.append(-d_length)
        geometry[spec.name] = MuscleGeometry(
            name=spec.name,
            length_m=length,
            lengthening_speed_m_s=lengthening_speed,
            moment_arms_m=(moment_arms[0], moment_arms[1], moment_arms[2]),
            origin_m=point_a,
            insertion_m=point_b,
        )
    return geometry


def _point_q_derivative(
    phi: tuple[float, float, float, float],
    body_index: int,
    local: tuple[float, float],
    coordinate: int,
) -> tuple[float, float]:
    """Exact derivative d(point on body)/dq_coordinate in the OpenSim ground frame."""
    if body_index == 0:
        return (0.0, 0.0)
    # Origin translation chain: sum over links whose rotated offset depends on q_coordinate.
    derivative = (0.0, 0.0)
    for link in range(1, body_index):
        if coordinate <= link - 1:
            offset = (OFFSET[link][0], OFFSET[link][1])
            derivative = _add(derivative, _rot_j(phi[link], offset))
    # Body-fixed local point rotation depends on q_coordinate when coordinate < body_index.
    if coordinate < body_index:
        derivative = _add(derivative, _rot_j(phi[body_index], local))
    return derivative


def _fal(normalized_fiber_length: float) -> float:
    return math.exp(-((normalized_fiber_length - 1.0) ** 2) / _K_ACTIVE)


def _dlce_n(activation: float, fal: float, fm: float) -> float:
    """Thelen 2003 normalized fiber velocity as a function of normalized active force Fm."""
    afl = activation * fal
    fm_asy_c = 0.0
    fm_asy_e = afl * _FLEN
    if fm_asy_c < fm < fm_asy_e * _FV_THRESH:
        if fm <= afl:
            b = afl + fm / _AF
        else:
            b = ((2.0 + 2.0 / _AF) * (afl * _FLEN - fm)) / (_FLEN - 1.0)
        return (0.25 + 0.75 * activation) * (fm - afl) / b
    if fm <= fm_asy_c:
        fm0 = fm_asy_c
        b = afl + fm0 / _AF
        db = 1.0 / _AF
    else:
        fm0 = _FV_THRESH * fm_asy_e
        b = ((2.0 + 2.0 / _AF) * (afl * _FLEN - fm0)) / (_FLEN - 1.0)
        db = ((2.0 + 2.0 / _AF) * (-1.0)) / (_FLEN - 1.0)
    dlce0 = (0.25 + 0.75 * activation) * (fm0 - afl) / b
    slope = (0.25 + 0.75 * activation) / b - (
        (0.25 + 0.75 * activation) * (fm0 - afl) / (b * b)
    ) * db
    return dlce0 + slope * (fm - fm0)


def _fv_inverse(activation: float, fal: float, target_velocity: float) -> float:
    """Invert Thelen's force-velocity relation for fv by bracketed Newton/bisection."""
    afl = activation * fal
    if afl <= 0.0:
        return 0.0
    target = target_velocity

    def residual(fv: float) -> float:
        return _dlce_n(activation, fal, fv * afl) - target

    # Thelen clamps the final multiplier to >= 0. Find the root on [0, upper].
    low = 0.0
    high = 1.0
    for _ in range(60):
        if residual(high) < 0.0:
            high *= 2.0
        else:
            break
    else:
        raise OracleError("the Thelen force-velocity inversion did not bracket a root")
    r_low = residual(low)
    r_high = residual(high)
    if r_low == 0.0:
        return 0.0
    if r_high == 0.0:
        return high
    if r_low > 0.0:
        # Target shortening velocity lies below the invertible active force-velocity
        # range; OpenSim's inverse clamps the multiplier to zero.
        return 0.0
    for _ in range(120):
        mid = 0.5 * (low + high)
        r_mid = residual(mid)
        if abs(r_mid) <= 1e-12 or abs(high - low) <= 1e-13:
            return max(0.0, mid)
        if r_low * r_mid <= 0.0:
            high = mid
            r_high = r_mid
        else:
            low = mid
            r_low = r_mid
    return max(0.0, 0.5 * (low + high))


def inextensible_tendon_active_force(
    spec: fixture.MuscleSpec,
    q: Sequence[float],
    qd: Sequence[float],
    *,
    geometry: MuscleGeometry | None = None,
) -> float:
    """Independent Thelen2003 active fiber force along the tendon at activation 1.

    Reproduces ``Thelen2003Muscle::calcInextensibleTendonActiveFiberForce(state, 1.0)``: the
    fiber length is musculotendon length minus tendon slack length, fiber velocity equals
    musculotendon lengthening speed for zero pennation, and the active force uses the active
    force-length curve and the inverse force-velocity curve at activation 1.
    """
    geom = geometry
    if geom is None:
        geom = muscle_geometry(q, qd)[spec.name]
    fiber_length = geom.length_m - spec.tendon_slack_length_m
    normalized_length = fiber_length / spec.optimal_fiber_length_m
    if normalized_length <= 0.01:
        return 0.0
    fal = _fal(normalized_length)
    normalized_velocity = geom.lengthening_speed_m_s / (spec.optimal_fiber_length_m * _VMAX)
    fv = _fv_inverse(1.0, fal, normalized_velocity)
    return spec.max_isometric_force_n * fal * fv


def moment_arm_matrix(
    q: Sequence[float],
    qd: Sequence[float],
    *,
    reserve_optimal_force_nm: float = fixture.RESERVE_OPTIMAL_FORCE_NM,
) -> tuple[list[list[float]], list[float]]:
    """Return the declared actuator generalized-force matrix C (3 x 11) and muscle fOpts.

    Columns are the eight muscles in declared order followed by the three reserves in
    declared order. Muscle column k is moment_arm_k * inextensible_tendon_active_force(1);
    reserve column is the declared optimal generalized force on its coordinate.
    """
    geometry = muscle_geometry(q, qd)
    columns = [[0.0] * (len(fixture.MUSCLE_SPECS) + len(fixture.RESERVE_SPECS)) for _ in range(3)]
    fopts: list[float] = []
    for muscle_index, spec in enumerate(fixture.MUSCLE_SPECS):
        geom = geometry[spec.name]
        fopt = inextensible_tendon_active_force(spec, q, qd, geometry=geom)
        fopts.append(fopt)
        for coordinate in range(3):
            columns[coordinate][muscle_index] = geom.moment_arms_m[coordinate] * fopt
    for reserve_index, reserve in enumerate(fixture.RESERVE_SPECS):
        coordinate = fixture.COORDINATE_NAMES.index(reserve.coordinate)
        columns[coordinate][len(fixture.MUSCLE_SPECS) + reserve_index] = reserve_optimal_force_nm
    return columns, fopts


def reserve_columns(reserve_optimal_force_nm: float) -> list[list[float]]:
    """Convenience helper returning only the 3 x 3 diagonal reserve generalized-force block."""
    columns = [[0.0] * len(fixture.RESERVE_SPECS) for _ in range(3)]
    for index, reserve in enumerate(fixture.RESERVE_SPECS):
        coordinate = fixture.COORDINATE_NAMES.index(reserve.coordinate)
        columns[coordinate][index] = reserve_optimal_force_nm
    return columns


def _matvec(matrix: Sequence[Sequence[float]], vector: Sequence[float]) -> list[float]:
    return [sum(row[j] * vector[j] for j in range(len(vector))) for row in matrix]


def moment_balance_residual(
    controls: Sequence[float],
    columns: Sequence[Sequence[float]],
    net_moments: Sequence[float],
) -> float:
    """Largest absolute generalized moment residual |C p - tau| over the three coordinates."""
    if len(controls) != len(columns[0]) or len(net_moments) != len(columns):
        raise OracleError("the recruitment matrix, controls and net moments disagree in size")
    product = _matvec(columns, controls)
    return max(abs(product[k] - float(net_moments[k])) for k in range(len(columns)))


def _objective_gradient(value: float, activation_exponent: float) -> float:
    """Gradient of |p|^exponent with respect to p (exponent > 1, smooth at zero)."""
    magnitude = abs(value)
    if magnitude == 0.0:
        return 0.0
    return (
        activation_exponent
        * (1.0 if value > 0.0 else -1.0)
        * (magnitude ** (activation_exponent - 1.0))
    )


def kkt_residual(
    controls: Sequence[float],
    columns: Sequence[Sequence[float]],
    lower: Sequence[float],
    upper: Sequence[float],
    *,
    activation_exponent: float = 2.0,
    active_tolerance: float = 1e-6,
) -> float:
    """Smallest-norm stationarity/complementarity residual of the bounded least-norm QP.

    Minimize sum |p_j|^activation_exponent subject to C p = tau (feasibility checked
    separately) and lower_j <= p_j <= upper_j. The objective gradient is
    exponent * sign(p_j) * |p_j|^(exponent-1). For interior variables the projected
    stationarity residual is |g_j + (C^T lambda)_j|; variables at a lower bound require
    g_j + (C^T lambda)_j >= 0 and at an upper bound <= 0.
    """
    n = len(controls)
    k = len(columns)
    if len(lower) != n or len(upper) != n or len(columns[0]) != n:
        raise OracleError("the recruitment KKT inputs disagree in size")
    if not (math.isfinite(activation_exponent) and activation_exponent > 1.0):
        raise OracleError("the activation exponent is not a finite value above one")
    p = [float(value) for value in controls]
    free = [
        j
        for j in range(n)
        if float(lower[j]) + active_tolerance < p[j] < float(upper[j]) - active_tolerance
    ]
    gradient = [_objective_gradient(p[j], activation_exponent) for j in range(n)]
    if free:
        # Solve C_free C_free^T lambda = -C_free grad_free (normal equations of the
        # stationarity condition grad_free + C_free^T lambda = 0).
        gram = [
            [sum(columns[k_index][j] * columns[k2][j] for j in free) for k2 in range(k)]
            for k_index in range(k)
        ]
        rhs = [-sum(columns[k_index][j] * gradient[j] for j in free) for k_index in range(k)]
        lam = _solve_small_system(gram, rhs)
        if lam is None:
            # Rank deficient free block: fall back to zero multiplier (still detects any
            # positive objective gradient as a stationarity violation).
            lam = [0.0] * k
    else:
        lam = [0.0] * k
    stationarity = [
        gradient[j] + sum(columns[k_index][j] * lam[k_index] for k_index in range(k))
        for j in range(n)
    ]
    worst = 0.0
    for j in range(n):
        if p[j] <= float(lower[j]) + active_tolerance:
            worst = max(worst, max(0.0, -stationarity[j]))
        elif p[j] >= float(upper[j]) - active_tolerance:
            worst = max(worst, max(0.0, stationarity[j]))
        else:
            worst = max(worst, abs(stationarity[j]))
    return worst


def _solve_small_system(
    matrix: Sequence[Sequence[float]], rhs: Sequence[float]
) -> list[float] | None:
    """Gaussian elimination with partial pivoting for a small dense system."""
    size = len(rhs)
    augmented = [list(matrix[i]) + [float(rhs[i])] for i in range(size)]
    for column in range(size):
        pivot_row = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        pivot = augmented[pivot_row][column]
        if abs(pivot) <= 1e-12:
            return None
        augmented[column], augmented[pivot_row] = augmented[pivot_row], augmented[column]
        pivot = augmented[column][column]
        for row in range(column + 1, size):
            factor = augmented[row][column] / pivot
            if factor == 0.0:
                continue
            for entry in range(column, size + 1):
                augmented[row][entry] -= factor * augmented[column][entry]
    solution = [0.0] * size
    for row in range(size - 1, -1, -1):
        total = augmented[row][size] - sum(
            augmented[row][entry] * solution[entry] for entry in range(row + 1, size)
        )
        solution[row] = total / augmented[row][row]
    return solution


@dataclass(frozen=True, slots=True)
class ReactionFrame:
    """One modeled joint reaction wrench on the child body at the joint centre."""

    joint: str
    coordinate: str
    point_m: tuple[float, float]
    force_n: tuple[float, float]
    moment_z_nm: float


def _signed_gravity_load(
    load: ExternalLoadFrame,
) -> tuple[tuple[float, float], tuple[float, float], float]:
    return (load.force_x, load.force_y), (load.cop_x, load.cop_y), load.torque_z


def joint_reactions(
    q: Sequence[float],
    qd: Sequence[float],
    qdd: Sequence[float],
    muscle_forces_n: Mapping[str, float],
    load: ExternalLoadFrame,
) -> dict[str, ReactionFrame]:
    """Independent Newton-Euler subtree reactions for hip, knee and ankle joints.

    ``muscle_forces_n`` are the estimated tendon tensions (N). Each subtree includes the
    child body and all distal bodies; applied non-joint loads are gravity, the ground-frame
    external wrench on the foot, and forces from muscles whose path crosses the subtree
    boundary applied at their inside attachment. Ideal reserve actuator torques are joint
    generalized forces and are accounted for by the dynamics residual (so the pin-axis
    reaction moment equals the reserve generalized force when the estimated muscle forces
    balance the motion dynamics).
    """
    qv = _finite(q, 3, "q")
    qdv = _finite(qd, 3, "qd")
    qddv = _finite(qdd, 3, "qdd")
    q3 = (qv[0], qv[1], qv[2])
    qd3 = (qdv[0], qdv[1], qdv[2])
    qdd3 = (qddv[0], qddv[1], qddv[2])
    if set(muscle_forces_n) != set(fixture.MUSCLE_NAMES):
        raise OracleError("the muscle-force map is not the declared muscle set")
    for value in muscle_forces_n.values():
        if not math.isfinite(float(value)):
            raise OracleError("a muscle force is not finite")
    kin = _kinematics(q3, qd3, qdd3)

    def point(
        body: str, local: tuple[float, float]
    ) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
        index = _BODY_INDEX[body]
        rotated = _rot(kin.phi[index], local)
        position = _add(kin.origins[index], rotated)
        velocity = _add(
            kin.origin_dot[index],
            _scale(_rot_j(kin.phi[index], local), kin.phi_dot[index]),
        )
        acceleration = _add(
            _add(
                kin.origin_ddot[index],
                _scale(_rot_j(kin.phi[index], local), kin.phi_ddot[index]),
            ),
            _scale(rotated, -kin.phi_dot[index] * kin.phi_dot[index]),
        )
        return position, velocity, acceleration

    force_vector, cop, torque_z = _signed_gravity_load(load)
    body_of = {"thigh": 1, "shank": 2, "foot": 3}

    def subtree_reaction(joint_body: str, joint_coordinate: str) -> ReactionFrame:
        depth = body_of[joint_body]
        bodies = tuple(name for name, level in body_of.items() if level >= depth)
        body_indices = tuple(_BODY_INDEX[name] for name in bodies)
        joint_index = _BODY_INDEX[joint_body]
        joint_point = kin.origins[joint_index]
        sum_force = (0.0, 0.0)
        sum_moment = 0.0
        d_h = 0.0
        total_ma = (0.0, 0.0)
        for name, body_index in zip(bodies, body_indices, strict=True):
            local_com = COM[body_index - 1]
            mass = MASS[body_index - 1]
            center, _, acceleration = point(name, local_com)
            gravity_force = (0.0, -mass * GRAVITY)
            sum_force = _add(sum_force, gravity_force)
            sum_moment += _cross(_sub(center, joint_point), gravity_force)
            d_h += INERTIA_Z[body_index - 1] * kin.phi_ddot[body_index]
            d_h += _cross(_sub(center, joint_point), _scale(acceleration, mass))
            total_ma = _add(total_ma, _scale(acceleration, mass))
        if "foot" in bodies:
            sum_force = _add(sum_force, force_vector)
            sum_moment += torque_z + _cross(_sub(cop, joint_point), force_vector)
        for spec in fixture.MUSCLE_SPECS:
            tension = float(muscle_forces_n[spec.name])
            origin_inside = spec.origin_body in bodies
            insertion_inside = spec.insertion_body in bodies
            if origin_inside == insertion_inside:
                continue
            first = point(spec.origin_body, (spec.origin_m[0], spec.origin_m[1]))[0]
            second = point(spec.insertion_body, (spec.insertion_m[0], spec.insertion_m[1]))[0]
            delta = _sub(first, second)
            length = math.hypot(delta[0], delta[1])
            unit = (delta[0] / length, delta[1] / length)
            if origin_inside:
                applied_at = first
                applied_force = _scale(unit, -tension)
            else:
                applied_at = second
                applied_force = _scale(unit, tension)
            sum_force = _add(sum_force, applied_force)
            sum_moment += _cross(_sub(applied_at, joint_point), applied_force)
        reaction_force = (total_ma[0] - sum_force[0], total_ma[1] - sum_force[1])
        reaction_moment = d_h - sum_moment
        return ReactionFrame(
            joint=joint_body,
            coordinate=joint_coordinate,
            point_m=(joint_point[0], joint_point[1]),
            force_n=reaction_force,
            moment_z_nm=reaction_moment,
        )

    return {
        "thigh_joint": subtree_reaction("thigh", "hip_flexion"),
        "shank_joint": subtree_reaction("shank", "knee_flexion"),
        "foot_joint": subtree_reaction("foot", "ankle_dorsiflexion"),
    }


def _symmetric_eigenvalues_3x3(matrix: list[list[float]]) -> list[float]:
    """Jacobi eigensolver for one real symmetric 3 x 3 matrix (pure Python)."""
    a = [list(row) for row in matrix]
    for _ in range(60):
        # Largest off-diagonal magnitude among the three pairs.
        pairs = ((0, 1), (0, 2), (1, 2))
        p, q = max(pairs, key=lambda pair: abs(a[pair[0]][pair[1]]))
        if abs(a[p][q]) <= 1e-15 * max(1.0, max(abs(v) for row in a for v in row)):
            break
        if abs(a[p][p] - a[q][q]) <= 1e-15:
            angle = math.pi / 4.0
        else:
            angle = 0.5 * math.atan2(2.0 * a[p][q], a[q][q] - a[p][p])
        cosine = math.cos(angle)
        sine = math.sin(angle)
        # Apply Jacobi rotation: A' = J^T A J with J rotating p and q.
        for k in range(3):
            if k == p or k == q:
                continue
            akp = a[k][p]
            akq = a[k][q]
            a[k][p] = cosine * akp - sine * akq
            a[p][k] = a[k][p]
            a[k][q] = sine * akp + cosine * akq
            a[q][k] = a[k][q]
        app = a[p][p]
        aqq = a[q][q]
        apq = a[p][q]
        a[p][p] = cosine * cosine * app - 2.0 * sine * cosine * apq + sine * sine * aqq
        a[q][q] = sine * sine * app + 2.0 * sine * cosine * apq + cosine * cosine * aqq
        a[p][q] = 0.0
        a[q][p] = 0.0
    return sorted((a[0][0], a[1][1], a[2][2]), reverse=True)


def rank_and_condition(matrix: Sequence[Sequence[float]]) -> tuple[int, float]:
    """Numerical rank and condition number of a small 3 x n matrix (pure Python)."""
    rows = len(matrix)
    if rows == 0 or not matrix[0]:
        return 0, 0.0
    columns = len(matrix[0])
    if any(len(row) != columns for row in matrix):
        raise OracleError("the identifiability matrix rows disagree in width")
    gram = [
        [
            sum(float(matrix[i][k]) * float(matrix[j][k]) for k in range(columns))
            for j in range(rows)
        ]
        for i in range(rows)
    ]
    if rows == 3:
        eigenvalues = _symmetric_eigenvalues_3x3(gram)
    else:
        # Small dense symmetric eigenvalues via repeated Jacobi on n x n (rows <= 3 in use).
        raise OracleError("the identifiability matrix must have three rows")
    singular = [math.sqrt(max(0.0, value)) for value in eigenvalues]
    largest = singular[0]
    if largest <= 0.0:
        return 0, 0.0
    threshold = largest * 1e-9
    nonzero = [value for value in singular if value > threshold]
    condition = largest / min(nonzero) if nonzero else 0.0
    return len(nonzero), condition


def _id_load(load: ExternalLoadFrame) -> Any:
    return id_analytic.ExternalLoadFrame(
        force_x=load.force_x,
        force_y=load.force_y,
        force_z=load.force_z,
        cop_x=load.cop_x,
        cop_y=load.cop_y,
        cop_z=load.cop_z,
        torque_x=load.torque_x,
        torque_y=load.torque_y,
        torque_z=load.torque_z,
    )


def planar_moments(
    q: Sequence[float],
    qd: Sequence[float],
    qdd: Sequence[float],
    load: ExternalLoadFrame,
) -> tuple[float, float, float]:
    """Independent net generalized joint moments from the RES-1007 multibody oracle."""
    return id_analytic.planar_moments(q, qd, qdd, _id_load(load))


def kinetic_energy(q: Sequence[float], qd: Sequence[float]) -> float:
    """Independent total planar kinetic energy from the RES-1007 multibody oracle."""
    return id_analytic.kinetic_energy(q, qd)


def differentiate_coordinates(
    times: Sequence[float], coordinates: Mapping[str, Sequence[float]]
) -> tuple[dict[str, tuple[float, ...]], dict[str, tuple[float, ...]]]:
    """Declared fourth-order uniform-grid differentiation (reused from RES-1007 oracle)."""
    return id_analytic.differentiate_coordinates(times, coordinates)


@dataclass(frozen=True, slots=True)
class FrameAnalysis:
    """Independent per-frame analysis of the declared musculoskeletal fixture."""

    net_moments_nm: tuple[float, float, float]
    geometry: Mapping[str, MuscleGeometry]
    fopts_n: tuple[float, ...]
    columns: tuple[tuple[float, ...], ...]
    kinetic_energy_j: float


def analyze_frame(
    q: Sequence[float],
    qd: Sequence[float],
    qdd: Sequence[float],
    load: ExternalLoadFrame,
    *,
    reserve_optimal_force_nm: float = fixture.RESERVE_OPTIMAL_FORCE_NM,
) -> FrameAnalysis:
    """Evaluate independent geometry, muscle scales, recruitment matrix and net moments."""
    qv = _finite(q, 3, "q")
    qdv = _finite(qd, 3, "qd")
    qddv = _finite(qdd, 3, "qdd")
    geometry = muscle_geometry(qv, qdv)
    columns, fopts = moment_arm_matrix(qv, qdv, reserve_optimal_force_nm=reserve_optimal_force_nm)
    moments = id_analytic.planar_moments(qv, qdv, qddv, _id_load(load))
    energy = id_analytic.kinetic_energy(qv, qdv)
    return FrameAnalysis(
        net_moments_nm=(moments[0], moments[1], moments[2]),
        geometry=geometry,
        fopts_n=tuple(fopts),
        columns=tuple(tuple(row) for row in columns),
        kinetic_energy_j=energy,
    )
