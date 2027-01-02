"""Mechanical-consistency comparison of a sealed OpenSim Moco run with equivalent MuJoCo.

This is deliberately **not** a RES-571 comparison: the pinned protocol does not admit the
optimal-control adapter, the trajectory-optimization operation, generalized acceleration,
or the objective/control/solver-residual quantities. It records that refusal and performs
a separate mechanical-consistency check in the isolated worker-mujoco environment:

* an equivalent authored planar two-link model (same masses, COM, inertia, gravity, joint
  offsets and ideal torque actuation; no contacts, damping or armature);
* at every sealed Moco sample, compare MuJoCo generalized acceleration with the
  hand-derived OpenSim model dynamics at the same sealed state and torque, and compare
  MuJoCo joint/segment positions with the sealed native positions;
* forward replay of the sealed controls through the MuJoCo model (labelled as a forward
  replay consistency check, never an optimization).

Run from ``python/`` with the isolated MuJoCo interpreter (which owns MuJoCo and the
editable dynamisbench package) for ``--output``::

    worker-mujoco/.venv/Scripts/python.exe tools/opensim_moco_mujoco_comparison.py \\
        --workspace <workspace-root> --run-id <run-id> --output <json>

The workspace root contains ``source/`` and ``evidence/``. Structural validation of an
existing report needs only the main interpreter::

    uv run python tools/opensim_moco_mujoco_comparison.py --check <comparison.json>
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from dynamisbench.adapters.opensim.optimal_control import analytic, fixture
from dynamisbench.comparison import (
    ComparisonProposal,
    check_proposal,
    comparison_protocol,
    protocol_digest,
)
from dynamisbench.comparison.fixtures import load_reference_proposal
from dynamisbench.identity import canonical_semantic_bytes

__all__ = [
    "ACCELERATION_ABSOLUTE_LIMIT_RAD_S2",
    "CLASSIFICATION",
    "COMPARISON_SCHEMA",
    "POSITION_ABSOLUTE_LIMIT_M",
    "REPLAY_ANGLE_LIMIT_RAD",
    "REPLAY_SPEED_LIMIT_RAD_S",
    "REPLAY_STEP_S",
    "compare_view",
    "equivalent_model_xml_bytes",
    "main",
    "non_comparable_refusals",
    "protocol_admission",
    "validate_report",
]

COMPARISON_SCHEMA: Final = "dynamisbench.res1010.mujoco-mechanical-comparison/1"
CLASSIFICATION: Final = (
    "separate mechanical-consistency check; not a RES-571 comparison and not an optimization"
)

# Predeclared limits. Instantaneous comparisons are algebraic in double precision with
# identical declarations, so the bounds are only above floating evaluation-order noise.
ACCELERATION_ABSOLUTE_LIMIT_RAD_S2: Final = 1e-9
POSITION_ABSOLUTE_LIMIT_M: Final = 1e-9
# Replay uses explicit classical RK4 with step 0.0005 s (15 steps per finest 7.5 ms output
# interval; 30 per 15 ms coarse interval; truncation error O(dt^4) is negligible). The
# predeclared replay bounds equal the declared Moco RK4 endpoint feasibility thresholds
# (5e-3 rad / 5e-2 rad/s): they cover the Hermite-Simpson collocation-versus-replay
# difference at both qualified meshes (including coarse N=20, H = 0.03 s) without claiming
# exact trajectory identity between a collocation solution and a forward replay.
REPLAY_STEP_S: Final = 0.0005
REPLAY_ANGLE_LIMIT_RAD: Final = 5e-3
REPLAY_SPEED_LIMIT_RAD_S: Final = 5e-2
_REPLAY_INTEGRATOR: Final = "classical explicit RK4 on MuJoCo forward dynamics"

_NON_COMPARABLE_QUANTITIES: Final = (
    (
        "objective_values",
        "Moco minimizes a declared cost functional through direct collocation; a MuJoCo "
        "forward replay has no objective value, and trajectory optimization is marked "
        "NOT_COMPARABLE by the pinned RES-571 capability matrix.",
    ),
    (
        "optimal_controls",
        "Moco controls are decision variables of an optimization problem; the MuJoCo "
        "replay consumes the sealed controls as prescribed torque inputs and produces no "
        "optimal-control output.",
    ),
    (
        "solver_residuals",
        "IPOPT primal/dual residuals, complementarity and Moco collocation constraints "
        "belong to an optimization solver that MuJoCo does not run; forward replay "
        "residuals are integration residuals and are not equivalent.",
    ),
)
_POSITION_NAMES: Final = (
    "body.thigh.origin",
    "body.thigh.com",
    "body.shank.origin",
    "body.shank.com",
    "joint.hip.position",
    "joint.knee.position",
)


def _number(value: float) -> str:
    return f"{float(value):.12g}"


def _vector(values: Sequence[float]) -> str:
    return " ".join(_number(value) for value in values)


def equivalent_model_xml_bytes() -> bytes:
    """Render the deterministic equivalent two-link MuJoCo MJCF from the fixture declarations."""
    thigh, shank = fixture.BODY_SPECS

    def inertial(spec: Any) -> str:
        return (
            f'<inertial pos="{_vector(spec.com_m)}" mass="{_number(spec.mass_kg)}" '
            f'diaginertia="{_vector(spec.inertia_kg_m2[:3])}"/>'
        )

    lines = [
        '<mujoco model="res1010-swing-leg-equivalent">',
        '  <compiler angle="radian"/>',
        (
            f'  <option gravity="{_vector((0.0, -fixture.GRAVITY_M_S2, 0.0))}" '
            f'timestep="{_number(REPLAY_STEP_S)}"/>'
        ),
        "  <default>",
        '    <joint damping="0" armature="0" frictionloss="0"/>',
        "  </default>",
        "  <worldbody>",
        f'    <body name="thigh" pos="{_vector(fixture.HIP_OFFSET_M)}">',
        f"      {inertial(thigh)}",
        '      <joint name="hip_angle" type="hinge" axis="0 0 1" pos="0 0 0" '
        'damping="0" armature="0"/>',
        f'      <body name="shank" pos="{_vector(fixture.KNEE_OFFSET_M)}">',
        f"        {inertial(shank)}",
        '        <joint name="knee_angle" type="hinge" axis="0 0 1" pos="0 0 0" '
        'damping="0" armature="0"/>',
        "      </body>",
        "    </body>",
        "  </worldbody>",
        "  <actuator>",
    ]
    for spec in fixture.ACTUATOR_SPECS:
        lines.append(
            f'    <motor name="{spec.name}" joint="{spec.coordinate}" '
            f'gear="{_number(spec.optimal_force_nm)}" ctrllimited="true" '
            f'ctrlrange="{-spec.optimal_force_nm:.12g} {spec.optimal_force_nm:.12g}"/>'
        )
    lines.extend(["  </actuator>", "</mujoco>"])
    return ("\n".join(lines) + "\n").encode("utf-8")


def non_comparable_refusals() -> list[dict[str, Any]]:
    """Explicit refusals of non-comparable optimization quantities with a reason each."""
    return [
        {"quantity": quantity, "status": "refused_non_comparable", "reason": reason}
        for quantity, reason in _NON_COMPARABLE_QUANTITIES
    ]


def _probe_proposal(
    *,
    left_adapter: str,
    right_adapter: str,
    operation: str,
    quantity_id: str,
) -> ComparisonProposal:
    base = load_reference_proposal()
    left = base.left.model_copy(
        update={"adapter_id": left_adapter, "adapter_version": "0.1.0", "operation": operation}
    )
    right = base.right.model_copy(
        update={"adapter_id": right_adapter, "adapter_version": "0.1.0", "operation": operation}
    )
    return base.model_copy(update={"left": left, "right": right, "quantity_id": quantity_id})


def protocol_admission() -> dict[str, Any]:
    """Record the pinned RES-571 protocol refusal without changing the protocol."""
    protocol = comparison_protocol()
    probes = {
        "instantaneous_acceleration_same_operation": _probe_proposal(
            left_adapter="dynamisbench.mujoco.swing-leg-mechanical-check",
            right_adapter="dynamisbench.opensim.optimal-control",
            operation="forward_dynamics",
            quantity_id="q.comparison.joint-generalized-acceleration",
        ),
        "optimal_control_operation": _probe_proposal(
            left_adapter="dynamisbench.mujoco.swing-leg-mechanical-check",
            right_adapter="dynamisbench.opensim.optimal-control",
            operation="trajectory_optimization",
            quantity_id="q.comparison.joint-angle",
        ),
    }
    probe_results: dict[str, Any] = {}
    all_refused = True
    for name, proposal in probes.items():
        decision = check_proposal(proposal, protocol)
        if decision.admissible:
            all_refused = False
        probe_results[name] = {
            "admissible": bool(decision.admissible),
            "refusal_codes": [item.code.value for item in decision.refusals],
            "refusals": [
                {"code": item.code.value, "field": item.field, "message": item.message}
                for item in decision.refusals
            ],
        }
    return {
        "protocol_id": protocol.protocol_id,
        "protocol_version": protocol.protocol_version,
        "protocol_digest": {"algorithm": "sha256", "hex": protocol_digest(protocol)},
        "admitted": not all_refused,
        "pinned_protocol_changed": False,
        "classification": CLASSIFICATION,
        "probes": probe_results,
        "non_comparable_quantities": non_comparable_refusals(),
        "conclusion": (
            "The pinned RES-571 protocol refuses the optimal-control adapter and does not "
            "declare generalized acceleration, trajectory optimization pairings, objective "
            "values, optimal controls or solver residuals. No protocol change was made; "
            "this tool performs a separate mechanical-consistency check."
        ),
    }


def _series_map(view: Mapping[str, Any]) -> dict[str, tuple[float, ...]]:
    series = view.get("series")
    if not isinstance(series, (list, tuple)):
        raise ValueError("the optimal-control view has no native series list")
    mapping: dict[str, tuple[float, ...]] = {}
    for entry in series:
        if not isinstance(entry, Mapping):
            raise ValueError("a native series entry is not an object")
        name = entry.get("name")
        values = entry.get("values")
        if not isinstance(name, str) or not isinstance(values, (list, tuple)):
            raise ValueError("a native series entry lacks a name or values")
        numbers = tuple(float(value) for value in values)
        if any(not math.isfinite(value) for value in numbers):
            raise ValueError(f"the native series {name!r} is not finite")
        mapping[name] = numbers
    return mapping


def _mujoco_backend() -> dict[str, Any]:
    """Compile the equivalent model and expose forward dynamics through MuJoCo only."""
    module: Any = importlib.import_module("mujoco")
    model_xml = equivalent_model_xml_bytes()
    model = module.MjModel.from_xml_string(model_xml.decode("utf-8"))
    data = module.MjData(model)
    if int(model.nv) != 2 or int(model.nu) != 2 or int(model.ngeom) != 0:
        raise ValueError(
            "the MuJoCo equivalent model does not have two hinges, two motors and no geoms"
        )
    gravity = [float(value) for value in model.opt.gravity]
    if (
        max(
            abs(a - b)
            for a, b in zip(gravity, (0.0, -fixture.GRAVITY_M_S2, 0.0), strict=True)
            # declared gravity acts in -y
        )
        > 1e-12
    ):
        raise ValueError("the MuJoCo equivalent model gravity is not the declared gravity")
    damping = [float(value) for value in model.dof_damping]
    armature = [float(value) for value in model.dof_armature]
    if any(abs(value) > 0.0 for value in damping + armature):
        raise ValueError("the MuJoCo equivalent model has damping or armature")
    body_ids = {
        "thigh": int(module.mj_name2id(model, module.mjtObj.mjOBJ_BODY, "thigh")),
        "shank": int(module.mj_name2id(model, module.mjtObj.mjOBJ_BODY, "shank")),
    }
    if any(body_id < 0 for body_id in body_ids.values()):
        raise ValueError("the MuJoCo equivalent model is missing a declared body")
    return {
        "module": module,
        "model": model,
        "data": data,
        "body_ids": body_ids,
        "model_xml_sha256": hashlib.sha256(model_xml).hexdigest(),
        "gravity": gravity,
        "damping": damping,
        "armature": armature,
        "body_mass": [float(model.body_mass[body_ids[name]]) for name in ("thigh", "shank")],
        "body_inertia": [
            [float(value) for value in model.body_inertia[body_ids[name]]]
            for name in ("thigh", "shank")
        ],
    }


def _set_dynamics_state(
    backend: Mapping[str, Any],
    q: Sequence[float],
    qd: Sequence[float],
    controls: Sequence[float],
) -> None:
    module = backend["module"]
    model = backend["model"]
    data = backend["data"]
    data.qpos[:] = 0.0
    data.qvel[:] = 0.0
    data.qacc[:] = 0.0
    data.qfrc_applied[:] = 0.0
    data.ctrl[:] = 0.0
    data.qpos[0] = float(q[0])
    data.qpos[1] = float(q[1])
    data.qvel[0] = float(qd[0])
    data.qvel[1] = float(qd[1])
    data.qfrc_applied[0] = fixture.ACTUATOR_SPECS[0].optimal_force_nm * float(controls[0])
    data.qfrc_applied[1] = fixture.ACTUATOR_SPECS[1].optimal_force_nm * float(controls[1])
    module.mj_forward(model, data)


def _position_tuple(values: Any) -> tuple[float, float, float]:
    return (float(values[0]), float(values[1]), float(values[2]))


def _kinematics(
    backend: Mapping[str, Any], q: Sequence[float]
) -> dict[str, tuple[float, float, float]]:
    module = backend["module"]
    model = backend["model"]
    data = backend["data"]
    data.qpos[:] = 0.0
    data.qvel[:] = 0.0
    data.qpos[0] = float(q[0])
    data.qpos[1] = float(q[1])
    module.mj_kinematics(model, data)
    body_ids = backend["body_ids"]
    thigh = body_ids["thigh"]
    shank = body_ids["shank"]
    return {
        "body.thigh.origin": _position_tuple(data.xpos[thigh]),
        "body.thigh.com": _position_tuple(data.xipos[thigh]),
        "body.shank.origin": _position_tuple(data.xpos[shank]),
        "body.shank.com": _position_tuple(data.xipos[shank]),
        "joint.hip.position": _position_tuple(data.xpos[thigh]),
        "joint.knee.position": _position_tuple(data.xpos[shank]),
    }


def _interpolate_controls(
    times: Sequence[float], controls: Sequence[tuple[float, float]], time_s: float
) -> tuple[float, float]:
    if time_s <= times[0]:
        return controls[0]
    if time_s >= times[-1]:
        return controls[-1]
    step = times[1] - times[0]
    position = (time_s - times[0]) / step
    index = min(len(times) - 2, max(0, int(math.floor(position))))
    fraction = min(1.0, max(0.0, (time_s - times[index]) / (times[index + 1] - times[index])))
    left = controls[index]
    right = controls[index + 1]
    return (
        left[0] + (right[0] - left[0]) * fraction,
        left[1] + (right[1] - left[1]) * fraction,
    )


def _replay(
    backend: Mapping[str, Any],
    times: Sequence[float],
    controls: Sequence[tuple[float, float]],
) -> tuple[list[tuple[float, float, float, float]], int, float]:
    data = backend["data"]

    def derivative(
        state: tuple[float, float, float, float], time_s: float
    ) -> tuple[float, float, float, float]:
        control = _interpolate_controls(times, controls, time_s)
        _set_dynamics_state(backend, (state[0], state[1]), (state[2], state[3]), control)
        return (state[2], state[3], float(data.qacc[0]), float(data.qacc[1]))

    def shift(
        state: tuple[float, float, float, float],
        change: tuple[float, float, float, float],
        factor: float,
    ) -> tuple[float, float, float, float]:
        return (
            state[0] + factor * change[0],
            state[1] + factor * change[1],
            state[2] + factor * change[2],
            state[3] + factor * change[3],
        )

    duration = float(times[-1] - times[0])
    steps = int(round(duration / REPLAY_STEP_S))
    if steps < 1 or abs(steps * REPLAY_STEP_S - duration) > 1e-12:
        raise ValueError("the predeclared replay step does not divide the sealed horizon")
    initial = fixture.INITIAL_STATE
    state: tuple[float, float, float, float] = (
        float(initial[0]),
        float(initial[1]),
        float(initial[2]),
        float(initial[3]),
    )
    replayed: list[tuple[float, float, float, float]] = [state]
    dt = duration / steps
    for step in range(steps):
        time_s = float(times[0]) + step * dt
        k1 = derivative(state, time_s)
        k2 = derivative(shift(state, k1, 0.5 * dt), time_s + 0.5 * dt)
        k3 = derivative(shift(state, k2, 0.5 * dt), time_s + 0.5 * dt)
        k4 = derivative(shift(state, k3, dt), time_s + dt)
        state = (
            state[0] + dt / 6.0 * (k1[0] + 2.0 * k2[0] + 2.0 * k3[0] + k4[0]),
            state[1] + dt / 6.0 * (k1[1] + 2.0 * k2[1] + 2.0 * k3[1] + k4[1]),
            state[2] + dt / 6.0 * (k1[2] + 2.0 * k2[2] + 2.0 * k3[2] + k4[2]),
            state[3] + dt / 6.0 * (k1[3] + 2.0 * k2[3] + 2.0 * k3[3] + k4[3]),
        )
        replayed.append(state)
    # Compare on the sealed output grid; the step size divides the sample period in both
    # qualified meshes, so sample indices land exactly on output grid nodes.
    stride = int(round((times[1] - times[0]) / dt))
    if stride * (len(times) - 1) + 1 != len(replayed):
        raise ValueError("the replay grid does not coincide with the sealed sample grid")
    sampled = [replayed[index * stride] for index in range(len(times))]
    return sampled, steps, dt


def _build_report_from_samples(
    times: Sequence[float],
    states: Sequence[tuple[float, float, float, float]],
    controls: Sequence[tuple[float, float]],
    positions: Mapping[str, Sequence[tuple[float, float, float]]],
    view: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    backend = _mujoco_backend()
    data = backend["data"]
    max_accel = 0.0
    per_joint = [0.0, 0.0]
    max_position = 0.0
    per_point = {name: 0.0 for name in _POSITION_NAMES}
    for index, (state, control) in enumerate(zip(states, controls, strict=True)):
        q = (state[0], state[1])
        qd = (state[2], state[3])
        _set_dynamics_state(backend, q, qd, control)
        if int(data.ncon) != 0:
            raise ValueError("the MuJoCo equivalent model reported a contact")
        mujoco_accel = (float(data.qacc[0]), float(data.qacc[1]))
        analytic_accel = analytic.forward_dynamics(q, qd, control)
        for axis in range(2):
            difference = abs(mujoco_accel[axis] - analytic_accel[axis])
            per_joint[axis] = max(per_joint[axis], difference)
            max_accel = max(max_accel, difference)
        points = _kinematics(backend, q)
        for name, point in points.items():
            expected = positions[name][index]
            error = max(abs(point[axis] - expected[axis]) for axis in range(3))
            per_point[name] = max(per_point[name], error)
            max_position = max(max_position, error)
    acceleration = {
        "samples": len(times),
        "measured_quantity": "generalized acceleration at the same sealed state and torque",
        "max_abs_error_rad_s2": max_accel,
        "per_joint_max_abs_error_rad_s2": {
            "hip_angle": per_joint[0],
            "knee_angle": per_joint[1],
        },
        "limit_rad_s2": ACCELERATION_ABSOLUTE_LIMIT_RAD_S2,
        "unit": "rad/s^2",
        "status": "pass" if max_accel <= ACCELERATION_ABSOLUTE_LIMIT_RAD_S2 else "fail",
        "comparison": (
            "MuJoCo mj_forward qacc with qfrc_applied = optimal_force * sealed normalized "
            "control versus the hand-derived OpenSim model dynamics at the same sealed state "
            "and torque"
        ),
    }
    position = {
        "samples": len(times),
        "max_abs_error_m": max_position,
        "per_point_max_abs_error_m": per_point,
        "limit_m": POSITION_ABSOLUTE_LIMIT_M,
        "unit": "m",
        "status": "pass" if max_position <= POSITION_ABSOLUTE_LIMIT_M else "fail",
        "comparison": (
            "MuJoCo joint/segment positions from mj_kinematics versus sealed native body and "
            "joint position columns"
        ),
    }
    replayed, replay_steps, replay_dt = _replay(backend, times, controls)
    replay_angles = 0.0
    replay_speeds = 0.0
    for expected, observed in zip(states, replayed, strict=True):
        replay_angles = max(
            replay_angles,
            abs(observed[0] - expected[0]),
            abs(observed[1] - expected[1]),
        )
        replay_speeds = max(
            replay_speeds,
            abs(observed[2] - expected[2]),
            abs(observed[3] - expected[3]),
        )
    replay = {
        "label": (
            "forward replay of the sealed controls "
            "(forward-dynamics consistency check, not an optimization)"
        ),
        "not_an_optimization": True,
        "integrator": _REPLAY_INTEGRATOR,
        "step_s": replay_dt,
        "steps": replay_steps,
        "samples": len(times),
        "max_abs_angle_error_rad": replay_angles,
        "max_abs_speed_error_rad_s": replay_speeds,
        "limits": {
            "angle_rad": REPLAY_ANGLE_LIMIT_RAD,
            "speed_rad_s": REPLAY_SPEED_LIMIT_RAD_S,
        },
        "status": (
            "pass"
            if replay_angles <= REPLAY_ANGLE_LIMIT_RAD and replay_speeds <= REPLAY_SPEED_LIMIT_RAD_S
            else "fail"
        ),
        "note": (
            "MuJoCo integrates the sealed normalized controls with torque = optimal_force * u "
            "from the declared initial state; no objective, optimality condition, dual "
            "variable or solver residual is computed or compared."
        ),
    }
    protocol = protocol_admission()
    overall = (
        "pass"
        if acceleration["status"] == "pass"
        and position["status"] == "pass"
        and replay["status"] == "pass"
        and not protocol["admitted"]
        else "fail"
    )
    report: dict[str, Any] = {
        "schema": COMPARISON_SCHEMA,
        "classification": CLASSIFICATION,
        "protocol_admission": protocol,
        "model_equivalence": {
            "model_xml_sha256": backend["model_xml_sha256"],
            "engine": "MuJoCo",
            "bodies": [
                {
                    "name": spec.name,
                    "mass_kg": spec.mass_kg,
                    "com_m": list(spec.com_m),
                    "inertia_kg_m2": list(spec.inertia_kg_m2[:3]),
                }
                for spec in fixture.BODY_SPECS
            ],
            "joints": [
                {
                    "name": "hip_angle",
                    "type": "hinge",
                    "axis": [0.0, 0.0, 1.0],
                    "offset_m": list(fixture.HIP_OFFSET_M),
                },
                {
                    "name": "knee_angle",
                    "type": "hinge",
                    "axis": [0.0, 0.0, 1.0],
                    "offset_m": list(fixture.KNEE_OFFSET_M),
                },
            ],
            "actuators": [
                {
                    "name": spec.name,
                    "coordinate": spec.coordinate,
                    "optimal_force_nm": spec.optimal_force_nm,
                    "normalized_control_bounds": [spec.min_control, spec.max_control],
                }
                for spec in fixture.ACTUATOR_SPECS
            ],
            "gravity_m_s2": backend["gravity"],
            "dof_damping": backend["damping"],
            "dof_armature": backend["armature"],
            "body_mass": backend["body_mass"],
            "body_inertia_diagonal": backend["body_inertia"],
            "geom_count": 0,
            "contact_count": 0,
            "differences_disclosed": (
                "MuJoCo is used only for instantaneous dynamics/kinematics and forward replay; "
                "it does not optimize. OpenSim Moco uses Hermite-Simpson direct collocation "
                "with IPOPT; the equivalent MuJoCo model uses hinge z joints, point inertias "
                "and ideal torque motors with the same declared masses, COM, inertia, gravity "
                "and joint offsets, and no contacts, damping or armature."
            ),
        },
        "predeclared_limits": {
            "instantaneous_acceleration_rad_s2": {
                "limit": ACCELERATION_ABSOLUTE_LIMIT_RAD_S2,
                "reason": (
                    "double-precision algebraic dynamics with identical declarations; margin "
                    "only above floating evaluation order"
                ),
            },
            "instantaneous_position_m": {
                "limit": POSITION_ABSOLUTE_LIMIT_M,
                "reason": (
                    "double-precision kinematic transform with identical declared geometry; "
                    "margin only above floating evaluation order"
                ),
            },
            "forward_replay": {
                "integrator": _REPLAY_INTEGRATOR,
                "step_s": REPLAY_STEP_S,
                "angle_limit_rad": REPLAY_ANGLE_LIMIT_RAD,
                "speed_limit_rad_s": REPLAY_SPEED_LIMIT_RAD_S,
                "reason": (
                    "explicit classical RK4 order 4 at 0.0005 s has negligible truncation error; "
                    "bounds match the declared Moco RK4 endpoint feasibility thresholds "
                    "(5e-3 rad / 5e-2 rad/s) and cover Hermite-Simpson collocation versus forward "
                    "replay at both qualified meshes including coarse N=20 (H=0.03 s)"
                ),
            },
        },
        "instantaneous_acceleration": acceleration,
        "instantaneous_positions": position,
        "forward_replay": replay,
        "explicit_refusals": non_comparable_refusals(),
        "overall_status": overall,
        "claim_ceiling": (
            "Separate mechanical-consistency check on one authored synthetic planar swing-leg "
            "fixture: equivalent instantaneous dynamics/kinematics and forward replay of sealed "
            "Moco controls. Not a RES-571 comparison, not engine equivalence, not optimization "
            "in MuJoCo, not human motion and not empirical validation."
        ),
    }
    if view is not None:
        report["source_run"] = {
            "run_id": view.get("run_id"),
            "task": view.get("task"),
            "execution_evidence_digest": view.get("execution_evidence_digest"),
            "derived_evidence_digest": view.get("derived_evidence_digest"),
            "trajectory_sha256": view.get("trajectory_sha256"),
            "rows": view.get("rows"),
            "sample_period_s": view.get("sample_period_s"),
            "duration_s": view.get("duration_s"),
            "finest_mesh_intervals": view.get("finest_mesh_intervals"),
            "configuration": view.get("configuration"),
            "problem_schema": (view.get("problem") or {}).get("schema")
            if isinstance(view.get("problem"), Mapping)
            else None,
        }
    return report


def compare_view(view: Mapping[str, Any]) -> dict[str, Any]:
    """Compare one verified /optimal-control service view using the equivalent MuJoCo model."""
    series = _series_map(view)
    rows = int(view["rows"])
    duration = float(view["duration_s"])
    times = tuple(index * duration / (rows - 1) for index in range(rows))
    states = tuple(
        (
            series["state.hip_angle"][index],
            series["state.knee_angle"][index],
            series["state.hip_speed"][index],
            series["state.knee_speed"][index],
        )
        for index in range(rows)
    )
    controls = tuple(
        (series["control.tau_hip"][index], series["control.tau_knee"][index])
        for index in range(rows)
    )
    positions = {
        name: tuple(
            (
                series[f"{name}.x"][index],
                series[f"{name}.y"][index],
                series[f"{name}.z"][index],
            )
            for index in range(rows)
        )
        for name in _POSITION_NAMES
    }
    return _build_report_from_samples(times, states, controls, positions, view)


def validate_report(report: Mapping[str, Any]) -> list[str]:
    """Check an existing report against schema, constants and verdict consistency."""
    problems: list[str] = []
    if report.get("schema") != COMPARISON_SCHEMA:
        problems.append("schema")
    if report.get("classification") != CLASSIFICATION:
        problems.append("classification")
    if report.get("overall_status") != "pass":
        problems.append("overall_status")
    protocol = report.get("protocol_admission")
    if not isinstance(protocol, Mapping):
        problems.append("protocol_admission")
    else:
        if protocol.get("admitted") is not False:
            problems.append("protocol_admission.admitted")
        if protocol.get("pinned_protocol_changed") is not False:
            problems.append("protocol_admission.pinned_protocol_changed")
        digest = protocol.get("protocol_digest")
        expected = protocol_digest(comparison_protocol())
        if not isinstance(digest, Mapping) or digest.get("hex") != expected:
            problems.append("protocol_admission.protocol_digest")
        probes = protocol.get("probes")
        expected_codes = {
            "instantaneous_acceleration_same_operation": "unknown_quantity",
            "optimal_control_operation": "operation_not_comparable",
        }
        if not isinstance(probes, Mapping):
            problems.append("protocol_admission.probes")
        else:
            for probe_name, required_code in expected_codes.items():
                probe = probes.get(probe_name)
                if not isinstance(probe, Mapping):
                    problems.append(f"protocol_admission.probes.{probe_name}")
                    continue
                if probe.get("admissible") is not False:
                    problems.append(f"protocol_admission.probes.{probe_name}.admissible")
                codes = probe.get("refusal_codes")
                if not isinstance(codes, list) or required_code not in codes:
                    problems.append(f"protocol_admission.probes.{probe_name}.refusal_codes")
                if "adapter_identity_mismatch" not in (codes or []):
                    problems.append(f"protocol_admission.probes.{probe_name}.adapter_refusal")
    limits = report.get("predeclared_limits")
    if not isinstance(limits, Mapping):
        problems.append("predeclared_limits")
    else:
        acceleration_limit = limits.get("instantaneous_acceleration_rad_s2")
        if (
            not isinstance(acceleration_limit, Mapping)
            or acceleration_limit.get("limit") != ACCELERATION_ABSOLUTE_LIMIT_RAD_S2
        ):
            problems.append("predeclared_limits.instantaneous_acceleration_rad_s2")
        position_limit = limits.get("instantaneous_position_m")
        if (
            not isinstance(position_limit, Mapping)
            or position_limit.get("limit") != POSITION_ABSOLUTE_LIMIT_M
        ):
            problems.append("predeclared_limits.instantaneous_position_m")
        replay_limit = limits.get("forward_replay")
        if not isinstance(replay_limit, Mapping) or (
            replay_limit.get("step_s") != REPLAY_STEP_S
            or replay_limit.get("angle_limit_rad") != REPLAY_ANGLE_LIMIT_RAD
            or replay_limit.get("speed_limit_rad_s") != REPLAY_SPEED_LIMIT_RAD_S
        ):
            problems.append("predeclared_limits.forward_replay")
    acceleration = report.get("instantaneous_acceleration")
    if not isinstance(acceleration, Mapping):
        problems.append("instantaneous_acceleration")
    else:
        value = acceleration.get("max_abs_error_rad_s2")
        if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            problems.append("instantaneous_acceleration.value")
        elif (
            float(value) > ACCELERATION_ABSOLUTE_LIMIT_RAD_S2
            or acceleration.get("status") != "pass"
        ):
            problems.append("instantaneous_acceleration.status")
    position = report.get("instantaneous_positions")
    if not isinstance(position, Mapping):
        problems.append("instantaneous_positions")
    else:
        value = position.get("max_abs_error_m")
        if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            problems.append("instantaneous_positions.value")
        elif float(value) > POSITION_ABSOLUTE_LIMIT_M or position.get("status") != "pass":
            problems.append("instantaneous_positions.status")
    replay = report.get("forward_replay")
    if not isinstance(replay, Mapping):
        problems.append("forward_replay")
    else:
        if replay.get("not_an_optimization") is not True or replay.get("status") != "pass":
            problems.append("forward_replay.status")
        if replay.get("integrator") != _REPLAY_INTEGRATOR or replay.get("step_s") != REPLAY_STEP_S:
            problems.append("forward_replay.integrator")
        angles = replay.get("max_abs_angle_error_rad")
        speeds = replay.get("max_abs_speed_error_rad_s")
        if not isinstance(angles, (int, float)) or not isinstance(speeds, (int, float)):
            problems.append("forward_replay.value")
        elif float(angles) > REPLAY_ANGLE_LIMIT_RAD or float(speeds) > REPLAY_SPEED_LIMIT_RAD_S:
            problems.append("forward_replay.limit")
    model = report.get("model_equivalence")
    if not isinstance(model, Mapping):
        problems.append("model_equivalence")
    else:
        if (
            model.get("model_xml_sha256")
            != hashlib.sha256(equivalent_model_xml_bytes()).hexdigest()
        ):
            problems.append("model_equivalence.model_xml_sha256")
        if model.get("geom_count") != 0 or model.get("contact_count") != 0:
            problems.append("model_equivalence.contacts")
        if any(abs(float(value)) > 0.0 for value in (model.get("dof_damping") or [])):
            problems.append("model_equivalence.dof_damping")
        if any(abs(float(value)) > 0.0 for value in (model.get("dof_armature") or [])):
            problems.append("model_equivalence.dof_armature")
    refusals = report.get("explicit_refusals")
    if not isinstance(refusals, list):
        problems.append("explicit_refusals")
    else:
        quantities = {item.get("quantity") for item in refusals if isinstance(item, Mapping)}
        expected_quantities = {"objective_values", "optimal_controls", "solver_residuals"}
        if not expected_quantities <= quantities:
            problems.append("explicit_refusals.quantities")
        for item in refusals:
            if not isinstance(item, Mapping) or item.get("status") != "refused_non_comparable":
                problems.append("explicit_refusals.status")
                break
            if not isinstance(item.get("reason"), str) or not item["reason"].strip():
                problems.append("explicit_refusals.reason")
                break
    return problems


def _view_from_workspace(workspace_root: Path, run_id: str) -> dict[str, Any]:
    from dynamisbench.pipeline.service import LocalRunService
    from dynamisbench.workspace import open_workspace

    workspace = open_workspace(workspace_root / "source", workspace_root / "evidence")
    service = LocalRunService()
    try:
        return service.optimal_control_view(workspace, run_id)
    finally:
        service.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workspace",
        type=Path,
        help="workspace root containing source/ and evidence/ (required for --output)",
    )
    parser.add_argument("--run-id", help="sealed run id (required for --output)")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--output", type=Path, help="compute and write the comparison JSON")
    group.add_argument("--check", type=Path, help="validate an existing comparison JSON")
    arguments = parser.parse_args(argv)
    if arguments.check is not None:
        try:
            report = json.loads(arguments.check.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            sys.stderr.write(f"opensim_moco_mujoco_comparison: {error}\n")
            return 1
        if not isinstance(report, Mapping):
            sys.stderr.write("opensim_moco_mujoco_comparison: the report is not a JSON object\n")
            return 1
        problems = validate_report(report)
        print(json.dumps({"report": str(arguments.check), "problems": problems}, indent=2))
        return 1 if problems else 0
    if arguments.workspace is None or arguments.run_id is None:
        sys.stderr.write(
            "opensim_moco_mujoco_comparison: --output requires --workspace and --run-id\n"
        )
        return 2
    try:
        view = _view_from_workspace(arguments.workspace, arguments.run_id)
        report = compare_view(view)
    except Exception as error:  # noqa: BLE001 - a failed comparison is reported cleanly
        sys.stderr.write(
            "opensim_moco_mujoco_comparison: the comparison failed: "
            f"{type(error).__name__}: {error}\n"
        )
        return 1
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_bytes(canonical_semantic_bytes(report) + b"\n")
    print(
        json.dumps(
            {
                "output": str(arguments.output),
                "overall_status": report["overall_status"],
                "problem_count": len(validate_report(report)),
            },
            sort_keys=True,
        )
    )
    return 0 if report["overall_status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
