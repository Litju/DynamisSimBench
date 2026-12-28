"""Independent pure-Python planar-leg multibody inverse-dynamics oracle for RES-1007.

Pure Python; no engine import. This is the independent reference for the OpenSim worker:
it differentiates the synchronized coordinate recording with the declared uniform-grid
fourth-order method, assembles the planar three-link mass matrix, Coriolis/centrifugal and
gravity generalized forces analytically, and applies the ground-frame external force,
centre-of-pressure and free-moment wrench to the foot segment. It is a numerical
verification oracle for net generalized joint moments, not empirical validation.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from dynamisbench.adapters.opensim.inverse_dynamics import fixture

__all__ = [
    "DIFFERENTIATION_METHOD",
    "DIFFERENTIATION_METHOD_VERSION",
    "AnalyzedSeries",
    "ExternalLoadFrame",
    "OracleError",
    "PlanarDynamicsResult",
    "differentiate_coordinates",
    "differentiate_uniform",
    "evaluate_series",
    "kinetic_energy",
    "planar_moments",
]

DIFFERENTIATION_METHOD: Final = fixture.DIFFERENTIATION_METHOD
DIFFERENTIATION_METHOD_VERSION: Final = fixture.DIFFERENTIATION_METHOD_VERSION
_MAX_TEXT: Final = 200

MASS: Final = tuple(float(spec.mass_kg) for spec in fixture.BODY_SPECS)
INERTIA_Z: Final = tuple(float(spec.inertia_kg_m2[2]) for spec in fixture.BODY_SPECS)
COM: Final = tuple((float(spec.com_m[0]), float(spec.com_m[1])) for spec in fixture.BODY_SPECS)
OFFSET: Final = tuple(
    (float(spec.parent_offset_m[0]), float(spec.parent_offset_m[1])) for spec in fixture.BODY_SPECS
)
GRAVITY: Final = fixture.GRAVITY_M_S2


class OracleError(ValueError):
    """The kinematics or loads do not meet the declared analytical oracle assumptions."""

    def __init__(self, message: str) -> None:
        super().__init__(message[:_MAX_TEXT])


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


@dataclass(frozen=True, slots=True)
class PlanarDynamicsResult:
    """One frame's net generalized moments (OpenSim coordinate signs) and kinetic energy."""

    moments: tuple[float, float, float]
    kinetic_energy_j: float


@dataclass(frozen=True, slots=True)
class AnalyzedSeries:
    """Native-order analytical derivatives, moments and kinetic energy for one trial."""

    speeds: tuple[tuple[float, ...], ...]
    accelerations: tuple[tuple[float, ...], ...]
    moments: tuple[tuple[float, float, float], ...]
    kinetic_energy: tuple[float, ...]


def _uniform_step(times: Sequence[float]) -> float:
    count = len(times)
    if count < 6:
        raise OracleError("at least six uniformly spaced samples are required")
    values = tuple(float(value) for value in times)
    if any(not math.isfinite(value) for value in values):
        raise OracleError("a sample time is not finite")
    step = values[1] - values[0]
    if not (math.isfinite(step) and step > 0.0):
        raise OracleError("the sample step is not positive and finite")
    tolerance = 1e-9 * max(1.0, abs(step))
    for index in range(1, count):
        delta = values[index] - values[index - 1]
        if abs(delta - step) > tolerance:
            raise OracleError("the sample times are not uniformly spaced")
    return step


def _first_derivative(values: Sequence[float], step: float) -> tuple[float, ...]:
    count = len(values)
    out = [0.0] * count
    for index in range(2, count - 2):
        out[index] = (
            -values[index + 2]
            + 8.0 * values[index + 1]
            - 8.0 * values[index - 1]
            + values[index - 2]
        ) / (12.0 * step)
    out[0] = (
        -25.0 * values[0] + 48.0 * values[1] - 36.0 * values[2] + 16.0 * values[3] - 3.0 * values[4]
    ) / (12.0 * step)
    out[1] = (
        -3.0 * values[0] - 10.0 * values[1] + 18.0 * values[2] - 6.0 * values[3] + values[4]
    ) / (12.0 * step)
    out[count - 1] = (
        25.0 * values[count - 1]
        - 48.0 * values[count - 2]
        + 36.0 * values[count - 3]
        - 16.0 * values[count - 4]
        + 3.0 * values[count - 5]
    ) / (12.0 * step)
    out[count - 2] = (
        3.0 * values[count - 1]
        + 10.0 * values[count - 2]
        - 18.0 * values[count - 3]
        + 6.0 * values[count - 4]
        - values[count - 5]
    ) / (12.0 * step)
    return tuple(out)


def _second_derivative(values: Sequence[float], step: float) -> tuple[float, ...]:
    count = len(values)
    if count < 6:
        raise OracleError("at least six uniformly spaced samples are required")
    out = [0.0] * count
    step_squared = step * step
    for index in range(2, count - 2):
        out[index] = (
            -values[index + 2]
            + 16.0 * values[index + 1]
            - 30.0 * values[index]
            + 16.0 * values[index - 1]
            - values[index - 2]
        ) / (12.0 * step_squared)
    out[0] = (
        45.0 * values[0]
        - 154.0 * values[1]
        + 214.0 * values[2]
        - 156.0 * values[3]
        + 61.0 * values[4]
        - 10.0 * values[5]
    ) / (12.0 * step_squared)
    out[1] = (
        10.0 * values[0]
        - 15.0 * values[1]
        - 4.0 * values[2]
        + 14.0 * values[3]
        - 6.0 * values[4]
        + values[5]
    ) / (12.0 * step_squared)
    out[count - 1] = (
        45.0 * values[count - 1]
        - 154.0 * values[count - 2]
        + 214.0 * values[count - 3]
        - 156.0 * values[count - 4]
        + 61.0 * values[count - 5]
        - 10.0 * values[count - 6]
    ) / (12.0 * step_squared)
    out[count - 2] = (
        10.0 * values[count - 1]
        - 15.0 * values[count - 2]
        - 4.0 * values[count - 3]
        + 14.0 * values[count - 4]
        - 6.0 * values[count - 5]
        + values[count - 6]
    ) / (12.0 * step_squared)
    return tuple(out)


def differentiate_uniform(
    times: Sequence[float], values: Sequence[float]
) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Return first and second derivatives using the declared fourth-order grid method."""
    count = len(times)
    if len(values) != count:
        raise OracleError("the values and sample times have different lengths")
    sample = tuple(float(value) for value in values)
    if any(not math.isfinite(value) for value in sample):
        raise OracleError("a value is not finite")
    step = _uniform_step(times)
    return _first_derivative(sample, step), _second_derivative(sample, step)


def differentiate_coordinates(
    times: Sequence[float], coordinates: Mapping[str, Sequence[float]]
) -> tuple[dict[str, tuple[float, ...]], dict[str, tuple[float, ...]]]:
    """Differentiate every declared coordinate on the synchronized uniform grid."""
    if set(coordinates) != set(fixture.COORDINATE_NAMES):
        raise OracleError("the coordinate set is not the declared coordinate set")
    speeds: dict[str, tuple[float, ...]] = {}
    accelerations: dict[str, tuple[float, ...]] = {}
    for name in fixture.COORDINATE_NAMES:
        velocity, acceleration = differentiate_uniform(times, coordinates[name])
        speeds[name] = velocity
        accelerations[name] = acceleration
    return speeds, accelerations


def _rotate(phi: float, vector: tuple[float, float]) -> tuple[float, float]:
    cosine = math.cos(phi)
    sine = math.sin(phi)
    return (cosine * vector[0] - sine * vector[1], sine * vector[0] + cosine * vector[1])


def _rotate_derivative(phi: float, vector: tuple[float, float]) -> tuple[float, float]:
    x, y = _rotate(phi, vector)
    return (-y, x)


@dataclass(frozen=True, slots=True)
class _Kinematics:
    phi: tuple[float, float, float]
    origins: tuple[tuple[float, float], ...]
    origin_jacs: tuple[tuple[tuple[float, float], ...], ...]
    com_jacs: tuple[tuple[tuple[float, float], ...], ...]
    jac_terms: tuple[tuple[tuple[tuple[int, tuple[float, float]], ...], ...], ...]


def _kinematics(q: tuple[float, float, float]) -> _Kinematics:
    phi = (q[0], q[0] + q[1], q[0] + q[1] + q[2])
    origins: list[tuple[float, float]] = []
    origin_jacs: list[tuple[tuple[float, float], ...]] = []
    com_jacs_list: list[tuple[tuple[float, float], ...]] = []
    jac_terms_list: list[tuple[tuple[tuple[int, tuple[float, float]], ...], ...]] = []
    for body_index in range(3):
        if body_index == 0:
            origin = OFFSET[0]
        else:
            step = _rotate(phi[body_index - 1], OFFSET[body_index])
            parent = origins[body_index - 1]
            origin = (parent[0] + step[0], parent[1] + step[1])
        origins.append(origin)
        origin_jac: list[tuple[float, float]] = []
        for k in range(3):
            if k > body_index:
                origin_jac.append((0.0, 0.0))
                continue
            x = 0.0
            y = 0.0
            for m in range(1, body_index + 1):
                if k <= m - 1:
                    step = _rotate_derivative(phi[m - 1], OFFSET[m])
                    x += step[0]
                    y += step[1]
            origin_jac.append((x, y))
        origin_jacs.append(tuple(origin_jac))
        com_jac: list[tuple[float, float]] = []
        jac_terms: list[tuple[tuple[int, tuple[float, float]], ...]] = []
        for k in range(3):
            if k > body_index:
                com_jac.append((0.0, 0.0))
                jac_terms.append(())
                continue
            terms: list[tuple[int, tuple[float, float]]] = []
            for m in range(1, body_index + 1):
                if k <= m - 1:
                    terms.append((m - 1, OFFSET[m]))
            terms.append((body_index, COM[body_index]))
            terms_tuple = tuple(terms)
            x = 0.0
            y = 0.0
            for angle_index, vector in terms_tuple:
                step = _rotate_derivative(phi[angle_index], vector)
                x += step[0]
                y += step[1]
            com_jac.append((x, y))
            jac_terms.append(terms_tuple)
        com_jacs_list.append(tuple(com_jac))
        jac_terms_list.append(tuple(jac_terms))
    return _Kinematics(
        phi=phi,
        origins=tuple(origins),
        origin_jacs=tuple(origin_jacs),
        com_jacs=tuple(com_jacs_list),
        jac_terms=tuple(jac_terms_list),
    )


def _mass_matrix(
    com_jacs: tuple[tuple[tuple[float, float], ...], ...],
) -> tuple[tuple[float, ...], ...]:
    matrix = [[0.0, 0.0, 0.0] for _ in range(3)]
    for body_index in range(3):
        for j in range(3):
            for k in range(3):
                if j <= body_index and k <= body_index:
                    matrix[j][k] += (
                        MASS[body_index]
                        * (
                            com_jacs[body_index][j][0] * com_jacs[body_index][k][0]
                            + com_jacs[body_index][j][1] * com_jacs[body_index][k][1]
                        )
                        + INERTIA_Z[body_index]
                    )
    return tuple(tuple(row) for row in matrix)


def _term_derivative(
    phi: tuple[float, float, float],
    terms: tuple[tuple[int, tuple[float, float]], ...],
    coordinate_index: int,
) -> tuple[float, float]:
    x = 0.0
    y = 0.0
    for angle_index, vector in terms:
        if coordinate_index <= angle_index:
            step = _rotate(phi[angle_index], vector)
            x -= step[0]
            y -= step[1]
    return (x, y)


def _mass_matrix_derivative(
    phi: tuple[float, float, float],
    com_jacs: tuple[tuple[tuple[float, float], ...], ...],
    jac_terms: tuple[tuple[tuple[tuple[int, tuple[float, float]], ...], ...], ...],
    coordinate_index: int,
) -> tuple[tuple[float, ...], ...]:
    result = [[0.0, 0.0, 0.0] for _ in range(3)]
    for body_index in range(3):
        for j in range(3):
            if j > body_index:
                continue
            dv_j = _term_derivative(phi, jac_terms[body_index][j], coordinate_index)
            v_j = com_jacs[body_index][j]
            for k in range(3):
                if k > body_index:
                    continue
                dv_k = _term_derivative(phi, jac_terms[body_index][k], coordinate_index)
                v_k = com_jacs[body_index][k]
                result[j][k] += MASS[body_index] * (
                    dv_j[0] * v_k[0] + dv_j[1] * v_k[1] + v_j[0] * dv_k[0] + v_j[1] * dv_k[1]
                )
    return tuple(tuple(row) for row in result)


def _planar_result(
    q: tuple[float, float, float],
    qd: tuple[float, float, float],
    qdd: tuple[float, float, float],
    load: ExternalLoadFrame,
) -> PlanarDynamicsResult:
    kinematics = _kinematics(q)
    mass = _mass_matrix(kinematics.com_jacs)
    derivatives = [
        _mass_matrix_derivative(
            kinematics.phi, kinematics.com_jacs, kinematics.jac_terms, coordinate_index
        )
        for coordinate_index in range(3)
    ]
    coriolis = [0.0, 0.0, 0.0]
    for j in range(3):
        total = 0.0
        for k in range(3):
            for ell in range(3):
                coefficient = 0.5 * (
                    derivatives[k][j][ell] + derivatives[ell][j][k] - derivatives[j][k][ell]
                )
                total += coefficient * qd[k] * qd[ell]
        coriolis[j] = total
    gravity = [
        sum(
            MASS[body_index] * GRAVITY * kinematics.com_jacs[body_index][j][1]
            for body_index in range(3)
            if j <= body_index
        )
        for j in range(3)
    ]
    x_foot, y_foot = kinematics.origins[2]
    moment_about_foot = (
        load.torque_z + (load.cop_x - x_foot) * load.force_y - (load.cop_y - y_foot) * load.force_x
    )
    external = [
        load.force_x * kinematics.origin_jacs[2][j][0]
        + load.force_y * kinematics.origin_jacs[2][j][1]
        + moment_about_foot
        for j in range(3)
    ]
    moments = (
        sum(mass[0][k] * qdd[k] for k in range(3)) + coriolis[0] + gravity[0] - external[0],
        sum(mass[1][k] * qdd[k] for k in range(3)) + coriolis[1] + gravity[1] - external[1],
        sum(mass[2][k] * qdd[k] for k in range(3)) + coriolis[2] + gravity[2] - external[2],
    )
    energy = 0.5 * sum(mass[j][k] * qd[j] * qd[k] for j in range(3) for k in range(3))
    return PlanarDynamicsResult(moments=moments, kinetic_energy_j=energy)


def planar_moments(
    q: Sequence[float],
    qd: Sequence[float],
    qdd: Sequence[float],
    load: ExternalLoadFrame,
) -> tuple[float, float, float]:
    """Return the independent net generalized moments at one frame (N*m)."""
    if len(q) != 3 or len(qd) != 3 or len(qdd) != 3:
        raise OracleError("the planar model has exactly three coordinates")
    values = tuple(float(value) for value in (*q, *qd, *qdd))
    if any(not math.isfinite(value) for value in values):
        raise OracleError("a kinematic value is not finite")
    return _planar_result(
        (q[0], q[1], q[2]), (qd[0], qd[1], qd[2]), (qdd[0], qdd[1], qdd[2]), load
    ).moments


def kinetic_energy(q: Sequence[float], qd: Sequence[float]) -> float:
    """Return the planar model's total kinetic energy at one frame (J)."""
    if len(q) != 3 or len(qd) != 3:
        raise OracleError("the planar model has exactly three coordinates")
    kin = _kinematics((q[0], q[1], q[2]))
    mass = _mass_matrix(kin.com_jacs)
    return 0.5 * sum(mass[j][k] * float(qd[j]) * float(qd[k]) for j in range(3) for k in range(3))


def evaluate_series(
    times: Sequence[float],
    coordinates: Mapping[str, Sequence[float]],
    loads: Sequence[ExternalLoadFrame],
) -> AnalyzedSeries:
    """Evaluate speeds, accelerations, native moments and kinetic energy for one series."""
    count = len(times)
    if len(loads) != count:
        raise OracleError("the external loads and kinematics have different lengths")
    speeds, accelerations = differentiate_coordinates(times, coordinates)
    moment_rows: list[tuple[float, float, float]] = []
    energies: list[float] = []
    for index in range(count):
        q = tuple(float(coordinates[name][index]) for name in fixture.COORDINATE_NAMES)
        qd = tuple(speeds[name][index] for name in fixture.COORDINATE_NAMES)
        qdd = tuple(accelerations[name][index] for name in fixture.COORDINATE_NAMES)
        result = _planar_result(
            (q[0], q[1], q[2]), (qd[0], qd[1], qd[2]), (qdd[0], qdd[1], qdd[2]), loads[index]
        )
        moment_rows.append(result.moments)
        energies.append(result.kinetic_energy_j)
    return AnalyzedSeries(
        speeds=tuple(
            tuple(speeds[name][index] for index in range(count))
            for name in fixture.COORDINATE_NAMES
        ),
        accelerations=tuple(
            tuple(accelerations[name][index] for index in range(count))
            for name in fixture.COORDINATE_NAMES
        ),
        moments=tuple(moment_rows),
        kinetic_energy=tuple(energies),
    )
