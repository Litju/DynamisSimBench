"""Declared planar swing-leg optimal-control fixture for RES-1010.

Pure Python; no engine import. The planar two-degree-of-freedom swing-leg model, the
rest-to-rest boundary conditions, both named optimal-control problem statements
(prediction and tracking), the mesh ladder, solver settings, future predeclared gates,
resource budgets, assumptions, limitations and claim ceiling are stated once here. The
deterministic asset renderer, the isolated OpenSim Moco worker, the independent
multiple-shooting Pontryagin oracle and the tests all derive from this declaration.

The fixture is authored synthetic planar mechanics. It is not human motion, not a
validated subject model and not measured data.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Final

__all__ = [
    "ACTUATOR_NAMES",
    "BODY_NAMES",
    "CONTROL_BOUND_RANGE",
    "CONTROL_BOUND_NOMINAL",
    "COORDINATE_NAMES",
    "COORDINATES",
    "DURATION_S",
    "GATES",
    "GATE_CRITERION_IDS",
    "GATE_DECLARATIONS",
    "GRAVITY_M_S2",
    "HIP_OFFSET_M",
    "INITIAL_GUESS_DECLARATION",
    "INITIAL_STATE",
    "KNEE_OFFSET_M",
    "MAX_ITERATIONS_RANGE",
    "MAX_ITERATIONS_NOMINAL",
    "IPOPT_VERSION",
    "MUMPS_VERSION",
    "MESH_CHOICES",
    "MESH_INTERVALS_NOMINAL",
    "MODEL_FILE",
    "MODEL_NAME",
    "ORACLE_METHOD",
    "PROBLEM_FILE",
    "PROBLEM_SCHEMA",
    "REFERENCE_FILE",
    "REFERENCE_ROWS",
    "REFERENCE_SAMPLE_PERIOD_S",
    "REFERENCE_TIMES_S",
    "SEGMENTS",
    "STATE_BOUNDS",
    "SUMMARY_FIELDS",
    "TASK_NAMES",
    "TASK_PRESETS",
    "TASK_STATEMENTS",
    "TERMINAL_STATE",
    "TRACKING_WEIGHT",
    "VERIFICATION_CHECK_IDS",
    "ActuatorSpec",
    "BodySpec",
    "TaskStatement",
    "initial_guess_declaration",
    "methods_declaration",
    "objective_term_names",
    "problem_object",
    "reference_angles",
]

MODEL_NAME: Final = "swing_leg"
MODEL_FILE: Final = "swing_leg.osim"
REFERENCE_FILE: Final = "oc_reference.sto"
PROBLEM_FILE: Final = "oc_problem.json"
PROBLEM_SCHEMA: Final = "dynamisbench.opensim.optimal-control.problem/1"

BODY_NAMES: Final = ("thigh", "shank")
COORDINATE_NAMES: Final = ("hip_angle", "knee_angle")
ACTUATOR_NAMES: Final = ("tau_hip", "tau_knee")

GRAVITY_M_S2: Final = 9.80665
DURATION_S: Final = 0.6
HIP_OFFSET_M: Final = (0.0, 1.0, 0.0)
KNEE_OFFSET_M: Final = (0.0, -0.42, 0.0)

REFERENCE_SAMPLE_PERIOD_S: Final = 0.001
REFERENCE_ROWS: Final = 601
REFERENCE_TIMES_S: Final = tuple(
    round(index * REFERENCE_SAMPLE_PERIOD_S, 9) for index in range(REFERENCE_ROWS)
)

STATE_BOUNDS: Final = {
    "hip_angle_value": (-2.5, 2.5),
    "knee_angle_value": (-2.5, 2.5),
    "hip_angle_speed": (-30.0, 30.0),
    "knee_angle_speed": (-30.0, 30.0),
}
INITIAL_STATE: Final = (-0.35, -0.3, 0.0, 0.0)
TERMINAL_STATE: Final = (0.5, -0.3, 0.0, 0.0)

TRACKING_WEIGHT: Final = 20.0
IPOPT_VERSION: Final = "3.14.16"
MUMPS_VERSION: Final = "5.6.2"
TASK_NAMES: Final = {0: "prediction", 1: "tracking"}
TASK_STATEMENTS: Final = {
    0: "swing-leg prediction: minimize normalized torque effort with zero tracking cost",
    1: (
        "swing-leg tracking: minimize normalized torque effort plus fixed weight-20 "
        "hip and knee angle tracking error (speeds untracked)"
    ),
}
MESH_CHOICES: Final = (20, 40)
MESH_INTERVALS_NOMINAL: Final = 40
LEVEL_DIVISORS: Final = (4, 2, 1)
CONTROL_BOUND_RANGE: Final = (0.05, 1.0)
CONTROL_BOUND_NOMINAL: Final = 1.0
MAX_ITERATIONS_RANGE: Final = (3, 1000)
MAX_ITERATIONS_NOMINAL: Final = 1000
SEGMENTS: Final = 10

# Solver settings (OpenSim Moco 4.6 CasADi/Hermite-Simpson/IPOPT).
# The convergence tolerance was tightened from 1e-6 to 1e-7 after the predeclared
# state-oracle gate failed with the original 1e-6 setting; no gate limit was changed.
TRANSCRIPTION_SCHEME: Final = "hermite-simpson"
OPTIM_CONVERGENCE_TOLERANCE: Final = 1e-7
OPTIM_CONVERGENCE_TOLERANCE_BEFORE: Final = 1e-6
OPTIM_CONSTRAINT_TOLERANCE: Final = 1e-7
HESSIAN_APPROXIMATION: Final = "limited-memory"
DYNAMICS_MODE: Final = "explicit"

# Gate limits and definitions. Not every gate was frozen before the first solve results
# existed: the control comparison rule was changed after initial results from a 0.02 switch
# margin to excluding only real bound switches with an 80% minimum, and the dynamics-defect
# magnitude gate (safety factor 4) was added after initial results existed. Both are
# disclosed per gate in problem_object(); the limits are derived from the independent oracle
# and the declared problem, never from Moco output. No numeric gate limit was relaxed.
GATE_CRITERION_IDS: Final = (
    "opensim.oc.solver-status",
    "opensim.oc.oracle-shooting-residual",
    "opensim.oc.oracle-step-halving",
    "opensim.oc.objective-error-relative",
    "opensim.oc.state-value-error",
    "opensim.oc.state-speed-error",
    "opensim.oc.control-error",
    "opensim.oc.bound-violation",
    "opensim.oc.rk4-endpoint",
    "opensim.oc.mesh-convergence",
    "opensim.oc.objective-quadrature",
)
GATES: Final = {
    "solver_status": "Solve_Succeeded",
    "objective_error_relative_max": 1e-3,
    "state_value_error_max_rad": 2e-3,
    "state_speed_error_max_rad_s": 2e-2,
    "control_error_max": 1e-2,
    "control_saturation_tolerance": 1e-9,
    "control_min_compared_fraction": 0.8,
    "bound_violation_max": 1e-6,
    "rk4_endpoint_value_max_rad": 5e-3,
    "rk4_endpoint_speed_max_rad_s": 5e-2,
    "rk4_substeps_per_interval": 2,
    "mesh_objective_change_relative_max": 1e-3,
    "mesh_noise_floor_relative": 1e-5,
    "quadrature_objective_relative_max": 1e-4,
    "dynamics_defect_magnitude_safety_factor": 4.0,
    "oracle_shooting_residual_max": 1e-9,
    "oracle_step_halving_relative_max": 1e-5,
    "oracle_segments": SEGMENTS,
    "oracle_steps_per_segment_ladder": (10, 20, 40),
}

# Shared gate declaration used by both the worker and the independent verifier.
GATE_DECLARATIONS: Final = {
    "opensim.oc.solver-status": {
        "group": "solver",
        "label": "Every mesh level solved successfully with IPOPT status Solve_Succeeded.",
        "threshold": float(len(LEVEL_DIVISORS)),
        "unit": "levels",
    },
    "opensim.oc.oracle-shooting-residual": {
        "group": "oracle",
        "label": "Independent multiple-shooting oracle maximum shooting residual bound.",
        "threshold": GATES["oracle_shooting_residual_max"],
        "unit": "1",
    },
    "opensim.oc.oracle-step-halving": {
        "group": "oracle",
        "label": "Independent oracle RK4 step-halving relative objective change bound.",
        "threshold": GATES["oracle_step_halving_relative_max"],
        "unit": "1",
    },
    "opensim.oc.objective-error-relative": {
        "group": "objective",
        "label": "Relative objective error against the independent oracle at the finest mesh.",
        "threshold": GATES["objective_error_relative_max"],
        "unit": "1",
    },
    "opensim.oc.state-value-error": {
        "group": "oracle",
        "label": "Maximum absolute hip or knee angle error against the independent oracle.",
        "threshold": GATES["state_value_error_max_rad"],
        "unit": "rad",
    },
    "opensim.oc.state-speed-error": {
        "group": "oracle",
        "label": "Maximum absolute hip or knee speed error against the independent oracle.",
        "threshold": GATES["state_speed_error_max_rad_s"],
        "unit": "rad/s",
    },
    "opensim.oc.control-error": {
        "group": "oracle",
        "label": (
            "Maximum control error against the independent oracle away from bound switches, "
            "with at least the declared compared fraction per actuator."
        ),
        "threshold": GATES["control_error_max"],
        "unit": "1",
    },
    "opensim.oc.bound-violation": {
        "group": "bounds",
        "label": (
            "Maximum endpoint, state-bound and normalized-control-bound violation (mixed units: "
            "angle endpoint/state bounds in rad, speed bounds in rad/s, normalized controls in 1)."
        ),
        "threshold": GATES["bound_violation_max"],
        "unit": "mixed (rad, rad/s, 1)",
    },
    "opensim.oc.rk4-endpoint": {
        "group": "feasibility",
        "label": (
            "Normalized endpoint error of independent RK4 re-integration of the returned "
            "controls under the hand-derived dynamics."
        ),
        "threshold": 1.0,
        "unit": "1",
    },
    "opensim.oc.mesh-convergence": {
        "group": "mesh",
        "label": (
            "Finest-mesh objective relative change bound and coarse-change ordering from "
            "worker-reported coarse-level objectives (coarse trajectories are not sealed)."
        ),
        "threshold": GATES["mesh_objective_change_relative_max"],
        "unit": "1",
    },
    "opensim.oc.objective-quadrature": {
        "group": "objective",
        "label": (
            "Relative difference between independent composite Simpson objective quadrature "
            "and Moco's finest-mesh objective."
        ),
        "threshold": GATES["quadrature_objective_relative_max"],
        "unit": "1",
    },
}

VERIFICATION_CHECK_IDS: Final = (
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
)

ORACLE_METHOD: Final = "multiple-shooting Pontryagin with RK4 integration and control clipping"

INITIAL_GUESS_DECLARATION: Final = {
    "policy": (
        "MocoCasADiSolver default bounds guess, cold start with a fresh MocoStudy "
        "at every mesh level"
    ),
    "random_seed": None,
    "randomness": "no random process exists in this deterministic problem",
}


def initial_guess_declaration() -> dict[str, Any]:
    """Return the shared declared initial-guess record."""
    return dict(INITIAL_GUESS_DECLARATION)


# Resource budgets. Re-measured on this laptop with the final 1e-7 tolerance, 1000
# iteration cap and local-infeasibility escalation across all five presets at mesh N=20
# and N=40 (including the independent oracle): the slowest unprotected full ladder is
# nominal prediction N=40 at 33.81-36.02 s wall (34.30 s CPU); the slowest N=20 ladder is
# prediction at 23.12 s wall (20.42 s CPU); the protected execute_preflighted measurement
# is 71.86 s (including sandbox startup/staging and seal verification); peak unprotected
# worker memory is 140,034,048 bytes working set / 366,497,792 bytes pagefile. The 200 s
# wall budget is a ~2.8x margin over the measured protected execution and ~5.6x the
# slowest unprotected ladder; 150 s CPU is ~4.4x the measured unprotected CPU; the 1 GiB
# memory budget is ~2.93x measured pagefile peak and ~7.7x measured working set peak.
WALL_SECONDS: Final = 200.0
CPU_SECONDS: Final = 150
MEMORY_BYTES: Final = 1 * 1024 * 1024 * 1024

SUMMARY_FIELDS: Final = (
    "objective",
    "objective_effort",
    "objective_tracking",
    "relative_objective_error",
    "state_value_error_max_rad",
    "state_speed_error_max_rad_s",
    "control_error_max",
    "bound_violation_max",
    "rk4_endpoint_value_error_rad",
    "rk4_endpoint_speed_error_rad_s",
    "mesh_relative_change_fine",
    "mesh_relative_change_coarse",
    "quadrature_relative_error",
    "oracle_shooting_residual_max",
    "oracle_step_halving_relative_change",
    "oracle_discretization_error",
    "dynamics_defect_value_max",
    "dynamics_defect_speed_max",
    "peak_control_abs",
    "peak_torque_nm",
    "final_constraint_violation",
)


@dataclass(frozen=True, slots=True)
class BodySpec:
    """One rigid segment of the planar swing leg."""

    name: str
    mass_kg: float
    com_m: tuple[float, float, float]
    inertia_kg_m2: tuple[float, float, float, float, float, float]
    parent: str
    parent_offset_m: tuple[float, float, float]
    coordinate: str


@dataclass(frozen=True, slots=True)
class ActuatorSpec:
    """One ideal pin-joint torque actuator."""

    name: str
    coordinate: str
    optimal_force_nm: float
    min_control: float = -1.0
    max_control: float = 1.0


@dataclass(frozen=True, slots=True)
class CoordinateSpec:
    """One generalized coordinate of the planar swing leg."""

    name: str
    joint: str


@dataclass(frozen=True, slots=True)
class TaskStatement:
    """One named optimal-control problem statement."""

    code: int
    name: str
    statement: str


COORDINATES: Final = (
    CoordinateSpec("hip_angle", "hip"),
    CoordinateSpec("knee_angle", "knee"),
)
BODY_SPECS: Final = (
    BodySpec(
        "thigh",
        8.0,
        (0.0, -0.18, 0.0),
        (0.12, 0.12, 0.12, 0.0, 0.0, 0.0),
        "ground",
        HIP_OFFSET_M,
        "hip",
    ),
    BodySpec(
        "shank",
        5.0,
        (0.0, -0.20, 0.0),
        (0.09, 0.09, 0.09, 0.0, 0.0, 0.0),
        "thigh",
        KNEE_OFFSET_M,
        "knee",
    ),
)
ACTUATOR_SPECS: Final = (
    ActuatorSpec("tau_hip", "hip_angle", 40.0),
    ActuatorSpec("tau_knee", "knee_angle", 20.0),
)

TASK_PRESETS: Final[dict[str, dict[str, float]]] = {
    "prediction": {},
    "prediction-bounded": {"f.opensim.oc-control-bound": 0.24},
    "tracking": {"f.opensim.oc-task": 1.0},
    "prediction-infeasible": {"f.opensim.oc-control-bound": 0.05},
    "prediction-iteration-capped": {"f.opensim.oc-max-iterations": 3.0},
}


def reference_angles(time_s: float) -> tuple[float, float]:
    """The smooth synthetic tracking reference (minimum-jerk hip, sine-squared knee)."""
    s = min(1.0, max(0.0, float(time_s) / DURATION_S))
    hip = -0.35 + 0.85 * (10.0 * s**3 - 15.0 * s**4 + 6.0 * s**5)
    knee = -0.3 - 0.6 * math.sin(math.pi * s) ** 2
    return (hip, knee)


def _task_statement(code: int) -> dict[str, Any]:
    naming = {
        0: {
            "task_name": TASK_NAMES[0],
            "problem_statement": TASK_STATEMENTS[0],
            "objective_terms": [
                {
                    "term": "effort",
                    "type": "MocoControlGoal",
                    "weight": 1.0,
                    "exponent": 2.0,
                    "integrand": "u_hip^2 + u_knee^2",
                    "unit": "1",
                    "applies": "always",
                }
            ],
            "tracking_weight": 0.0,
        },
        1: {
            "task_name": TASK_NAMES[1],
            "problem_statement": TASK_STATEMENTS[1],
            "objective_terms": [
                {
                    "term": "effort",
                    "type": "MocoControlGoal",
                    "weight": 1.0,
                    "exponent": 2.0,
                    "integrand": "u_hip^2 + u_knee^2",
                    "unit": "1",
                    "applies": "always",
                },
                {
                    "term": "tracking",
                    "type": "MocoStateTrackingGoal",
                    "weight": TRACKING_WEIGHT,
                    "state_weights": {
                        "hip_angle_value": 1.0,
                        "knee_angle_value": 1.0,
                        "hip_angle_speed": 0.0,
                        "knee_angle_speed": 0.0,
                    },
                    "integrand": "20 * ((hip_angle - hip_ref)^2 + (knee_angle - knee_ref)^2)",
                    "unit": "1/rad^2 applied to squared radian angle errors; the integrated "
                    "objective term has unit s",
                    "applies": "only for the tracking task",
                },
            ],
            "tracking_weight": TRACKING_WEIGHT,
        },
    }
    return {"code": code, **naming[code]}


def objective_term_names(task: int) -> tuple[str, ...]:
    """The declared objective term names for one task code."""
    code = int(task)
    if code not in TASK_NAMES:
        raise ValueError("the task code is not declared")
    return tuple(str(term["term"]) for term in _task_statement(code)["objective_terms"])


def methods_declaration(
    *,
    task: int,
    segments: int,
    steps_per_segment: int,
    coarse_steps_per_segment: int,
    tracking_weight: float,
) -> dict[str, Any]:
    """The shared declared methods record for one task and oracle configuration."""
    code = int(task)
    if code not in TASK_NAMES:
        raise ValueError("the task code is not declared")
    return {
        "optimal_control": {
            "method_id": "opensim.moco.casadisolver.hermite-simpson",
            "method_version": "1.0.0",
            "engine_method": "OpenSim MocoStudy + MocoCasADiSolver/IPOPT",
            "transcription_scheme": TRANSCRIPTION_SCHEME,
        },
        "task": {
            "task": TASK_NAMES[code],
            "task_value": code,
            "statement": TASK_STATEMENTS[code],
        },
        "independent_oracle": {
            "method_id": "pure-python.multiple-shooting.pontryagin",
            "method_version": "1.0.0",
            "engine_method": "hand-derived planar dynamics with RK4 multiple shooting",
            "segments": int(segments),
            "steps_per_segment": int(steps_per_segment),
            "coarse_steps_per_segment": int(coarse_steps_per_segment),
            "tracking_weight": float(tracking_weight),
            "control_clipping": "normalized control clipped to [-bound, +bound]",
        },
        "rk4_reintegration": {
            "method_id": "pure-python.rk4.reintegration",
            "method_version": "1.0.0",
            "substeps_per_interval": int(GATES["rk4_substeps_per_interval"]),
            "controls": "piecewise linear interpolation between returned samples",
        },
        "objective_quadrature": {
            "method_id": "pure-python.composite-simpson.quadrature",
            "method_version": "1.0.0",
            "rule": "composite Simpson on uniform output grid else trapezoid",
        },
        "dynamics_defect": {
            "method_id": "pure-python.one-interval-rk4.defect",
            "method_version": "1.0.0",
            "evaluated_with": "hand-derived independent dynamics",
        },
    }


def problem_object() -> dict[str, Any]:
    """The admitted optimal-control problem statement as a canonical JSON object."""
    return {
        "schema": PROBLEM_SCHEMA,
        "model": {
            "model_name": MODEL_NAME,
            "model_file": MODEL_FILE,
            "degrees_of_freedom": 2,
            "planar_plane": "xy",
            "gravity_m_s2": [0.0, -GRAVITY_M_S2, 0.0],
            "frames": {
                "opensim_ground": "right-handed x forward, y up, z right; gravity -y",
                "joint_hinge": "each PinJoint rotates about the z axis in its parent frame",
            },
            "bodies": [
                {
                    "name": spec.name,
                    "mass_kg": spec.mass_kg,
                    "com_m": list(spec.com_m),
                    "inertia_kg_m2": list(spec.inertia_kg_m2),
                    "parent": spec.parent,
                    "parent_offset_m": list(spec.parent_offset_m),
                    "joint": spec.coordinate,
                }
                for spec in BODY_SPECS
            ],
            "joint_offsets_m": {"hip": list(HIP_OFFSET_M), "knee": list(KNEE_OFFSET_M)},
            "coordinates": [spec.name for spec in COORDINATES],
            "actuators": [
                {
                    "name": spec.name,
                    "coordinate": spec.coordinate,
                    "type": "CoordinateActuator",
                    "optimal_force_nm": spec.optimal_force_nm,
                    "generalized_torque": "optimal_force_nm * normalized_control",
                    "normalized_control_nominal_bounds": [
                        spec.min_control,
                        spec.max_control,
                    ],
                }
                for spec in ACTUATOR_SPECS
            ],
        },
        "dynamics": {
            "description": (
                "Planar two-link rigid-body swing leg with a fixed hip PinJoint at the "
                "ground offset (0, 1, 0) and a knee PinJoint at (0, -0.42, 0) on the thigh; "
                "gravity acts in -y; ideal torque actuators apply generalized torques "
                "tau = optimal_force * normalized control; no contacts, springs, friction "
                "or wrapping surfaces."
            ),
            "equation": "M(q) qdd + h(q, qd) = B tau, tau = [40*u_hip, 20*u_knee]",
            "state_order": [
                "hip_angle",
                "knee_angle",
                "hip_angle_speed",
                "knee_angle_speed",
            ],
            "control_order": ["tau_hip", "tau_knee"],
            "reference": {
                "file": REFERENCE_FILE,
                "sample_period_s": REFERENCE_SAMPLE_PERIOD_S,
                "rows": REFERENCE_ROWS,
                "columns": [
                    "time",
                    "/jointset/hip/hip_angle/value",
                    "/jointset/knee/knee_angle/value",
                ],
                "definition": (
                    "hip_angle = minimum-jerk -0.35 to 0.5 rad over 0.6 s; "
                    "knee_angle = -0.3 - 0.6 sin^2(pi t / 0.6) rad"
                ),
            },
        },
        "bounds": {
            "time_s": [0.0, DURATION_S],
            "initial_state": list(INITIAL_STATE),
            "terminal_state": list(TERMINAL_STATE),
            "state_bounds": {
                "hip_angle_value": list(STATE_BOUNDS["hip_angle_value"]),
                "knee_angle_value": list(STATE_BOUNDS["knee_angle_value"]),
                "hip_angle_speed": list(STATE_BOUNDS["hip_angle_speed"]),
                "knee_angle_speed": list(STATE_BOUNDS["knee_angle_speed"]),
            },
            "control_bound_factor": "f.opensim.oc-control-bound",
            "control_bound_range": list(CONTROL_BOUND_RANGE),
            "control_bound_nominal": CONTROL_BOUND_NOMINAL,
            "control_bounds_are": "symmetric normalized bounds [-bound, +bound] per actuator",
        },
        "tasks": [_task_statement(0), _task_statement(1)],
        "task_choice": {"factor": "f.opensim.oc-task", "choices": [0, 1], "nominal": 0},
        "factors": {
            "f.opensim.oc-task": {
                "unit": "1",
                "choices": [0, 1],
                "nominal": 0,
                "meaning": "0 = prediction, 1 = tracking; choices only, not a continuum",
            },
            "f.opensim.oc-control-bound": {
                "unit": "1",
                "range": list(CONTROL_BOUND_RANGE),
                "nominal": CONTROL_BOUND_NOMINAL,
                "meaning": (
                    "admitted symmetric normalized control magnitude bound; a value in the "
                    "admitted range is not a guarantee of solver success, and low bounds may "
                    "legitimately end unsuccessfully (for example bound 0.2 at N=20 fails "
                    "mesh convergence)"
                ),
            },
            "f.opensim.oc-mesh-intervals": {
                "unit": "1",
                "choices": list(MESH_CHOICES),
                "nominal": MESH_INTERVALS_NOMINAL,
                "meaning": "finest mesh interval count N; each run solves N/4, N/2, N",
            },
            "f.opensim.oc-max-iterations": {
                "unit": "1",
                "range": list(MAX_ITERATIONS_RANGE),
                "nominal": MAX_ITERATIONS_NOMINAL,
                "meaning": "integer IPOPT iteration budget per solve",
            },
            "tracking_weight": {
                "fixed": TRACKING_WEIGHT,
                "unit": "1/rad^2",
                "meaning": "fixed in the problem statement, not a factor; applied equally "
                "to hip and knee angle value errors; speeds untracked",
            },
        },
        "mesh": {
            "finest_choices": list(MESH_CHOICES),
            "ladder_rule": "level mesh intervals = [N/4, N/2, N]",
            "levels": 3,
            "transcription_scheme": TRANSCRIPTION_SCHEME,
            "coarse_objective_source": (
                "mesh convergence uses the worker-reported coarse-level objectives because "
                "coarse trajectories are not sealed; only the finest trajectory and its "
                "objective are independently verified"
            ),
        },
        "solver": {
            "engine": "OpenSim 4.6",
            "library": "Moco",
            "solver_class": "MocoCasADiSolver",
            "optimizer": f"IPOPT {IPOPT_VERSION} + MUMPS {MUMPS_VERSION}",
            "ipopt_version": IPOPT_VERSION,
            "mumps_version": MUMPS_VERSION,
            "transcription_scheme": TRANSCRIPTION_SCHEME,
            "optim_convergence_tolerance": OPTIM_CONVERGENCE_TOLERANCE,
            "optim_convergence_tolerance_history": {
                "before": OPTIM_CONVERGENCE_TOLERANCE_BEFORE,
                "after": OPTIM_CONVERGENCE_TOLERANCE,
                "change": (
                    "tightened from 1e-6 to 1e-7 after the predeclared state-oracle gate "
                    "failed at 1e-6 because L-BFGS stopped early along a flat effort "
                    "direction; measured N=20 max state error: 1e-6 -> 3.97e-3 rad, "
                    "1e-7 -> 1.53e-4 rad (223 iterations, 12.6 s), 1e-8 -> 7.9e-5 rad "
                    "(393 iterations), exact Hessian at 1e-6 -> 6.5e-5 rad"
                ),
                "gates_changed": False,
                "note": (
                    "the predeclared state-oracle gate limits (2e-3 rad values, 2e-2 "
                    "rad/s speeds) and all other gates were left unchanged; only the "
                    "IPOPT convergence tolerance and the maximum-iterations factor "
                    "range/nominal [3, 1000]/1000 were adjusted so the solve can "
                    "converge along the flat direction"
                ),
            },
            "optim_constraint_tolerance": OPTIM_CONSTRAINT_TOLERANCE,
            "optim_hessian_approximation": HESSIAN_APPROXIMATION,
            "multibody_dynamics_mode": DYNAMICS_MODE,
            "parallel": 0,
            "initial_guess": (
                "MocoCasADiSolver default bounds guess; cold start with a fresh MocoStudy "
                "at each mesh level; the solver settings are identical at every level"
            ),
            "random_seed": None,
            "randomness": (
                "no random process, sampling or stochastic seed exists in this deterministic "
                "problem; seed 0 is carried only by the platform protocol"
            ),
        },
        "gates": {
            "all_must_pass": True,
            "timing_policy": (
                "Timing relative to evaluation is stated on each gate. The control "
                "comparison rule and the dynamics-defect magnitude gate were changed or "
                "added after initial solve results existed; both are disclosed on their "
                "gate entries, with limits derived from the independent oracle and the "
                "declared problem, never from Moco output."
            ),
            "solver_status": {
                "fixed_before_evaluation": True,
                "required": "Solve_Succeeded",
                "success_required": True,
                "at_every_level": True,
            },
            "objective_oracle": {
                "fixed_before_evaluation": True,
                "relative_error_max": GATES["objective_error_relative_max"],
                "evaluated_at": "finest mesh",
                "reference": "independent multiple-shooting Pontryagin oracle",
            },
            "state_oracle": {
                "fixed_before_evaluation": True,
                "value_error_max_rad": GATES["state_value_error_max_rad"],
                "speed_error_max_rad_s": GATES["state_speed_error_max_rad_s"],
                "evaluated_at": "finest mesh",
                "meaning": "max |state - oracle| over samples and both joints",
            },
            "control_oracle": {
                "fixed_before_evaluation": False,
                "disclosure": (
                    "The comparison rule changed after initial solve results existed, "
                    "before this final qualification run: an earlier 0.02 switch margin "
                    "was replaced by classifying saturated samples at 1e-9 and excluding "
                    "only samples adjacent to a saturated/interior classification change "
                    "(a real bound switch), comparing all remaining samples including "
                    "saturated arcs, and requiring at least 80% compared per actuator. "
                    "Why: the 0.02 margin could hide real errors on saturated arcs and "
                    "blur switch localization. The 1e-2 error limit was not changed; the "
                    "rule uses only the independent oracle controls and declared bound, "
                    "never Moco output."
                ),
                "error_max": GATES["control_error_max"],
                "evaluated_at": "finest mesh",
                "saturation_tolerance": GATES["control_saturation_tolerance"],
                "min_compared_fraction": GATES["control_min_compared_fraction"],
                "away_from_bound_switch_definition": (
                    "Per actuator, classify each oracle sample as saturated when "
                    "abs(abs(u) - control_bound) <= 1e-9 normalized control units or "
                    "interior otherwise. Exclude a sample only when its classification "
                    "differs from an adjacent output-grid sample (a real bound switch; "
                    "end samples use their single adjacent sample). Compare all remaining "
                    "samples, saturated arcs included, with the same 1e-2 maximum "
                    "absolute control error limit. Record compared and excluded counts "
                    "per actuator and require at least 80% of samples compared for each "
                    "actuator, or the gate fails."
                ),
            },
            "bounds": {
                "fixed_before_evaluation": True,
                "bound_violation_max": GATES["bound_violation_max"],
                "includes": "initial and terminal endpoint constraints, state value and "
                "speed bounds, and normalized control bounds",
            },
            "rk4_endpoint": {
                "fixed_before_evaluation": True,
                "value_error_max_rad": GATES["rk4_endpoint_value_max_rad"],
                "speed_error_max_rad_s": GATES["rk4_endpoint_speed_max_rad_s"],
                "substeps_per_interval": GATES["rk4_substeps_per_interval"],
                "meaning": "independent RK4 re-integration of the returned controls under "
                "the hand-derived dynamics reaches the declared terminal state; a "
                "feasibility check, never the source of the trajectory",
            },
            "mesh_convergence": {
                "fixed_before_evaluation": True,
                "relative_change_max": GATES["mesh_objective_change_relative_max"],
                "noise_floor_relative": GATES["mesh_noise_floor_relative"],
                "definition": (
                    "d_fine = |J(N) - J(N/2)| / J(N); d_coarse = |J(N/2) - J(N/4)| / J(N); "
                    "pass requires d_fine <= relative_change_max and "
                    "d_fine <= max(d_coarse, noise_floor_relative)"
                ),
                "coarse_data_source": (
                    "coarse-level objectives are worker-reported because coarse trajectories "
                    "are not sealed; the finest trajectory is independently checked"
                ),
            },
            "objective_quadrature": {
                "fixed_before_evaluation": True,
                "relative_error_max": GATES["quadrature_objective_relative_max"],
                "meaning": "independent composite Simpson quadrature of the returned "
                "states, controls and reference under the declared objective matches "
                "Moco's objective at the finest mesh",
            },
            "dynamics_defect_magnitude": {
                "fixed_before_evaluation": False,
                "disclosure": (
                    "This bounded magnitude gate was added after initial solve results "
                    "existed, before this final qualification run, because the existing "
                    "dynamics-defect check compared sealed columns with recomputation but "
                    "did not bound the defect magnitude itself. The safety factor 4 and "
                    "both limits derive only from the independent multiple-shooting oracle "
                    "trajectory's Hermite-Simpson midpoint defect and never from Moco "
                    "output."
                ),
                "value_unit": "rad",
                "speed_unit": "rad/s",
                "safety_factor": GATES["dynamics_defect_magnitude_safety_factor"],
                "theoretical_local_error": (
                    "Hermite-Simpson collocation uses a cubic Hermite segment per mesh "
                    "interval H = 0.6 s / N; for a smooth trajectory the cubic Hermite "
                    "interpolation defect is O(H^4) for angle values (rad) and speeds "
                    "(rad/s), so halving H divides the local defect by about 16."
                ),
                "estimation_from_independent_oracle": (
                    "On the independent multiple-shooting Pontryagin oracle trajectory "
                    "(never on Moco output), evaluate oracle states and controls at mesh "
                    "nodes t_k = kH and true oracle states at midpoints t_k + H/2; evaluate "
                    "endpoint derivatives f_k, f_{k+1} with the hand-derived dynamics; form "
                    "p_mid = (y_k + y_{k+1})/2 + (H/8)(f_k - f_{k+1}); take the maximum "
                    "absolute difference |p_mid - y_oracle(t_k + H/2)| separately for angle "
                    "values (rad) and speeds (rad/s) over all mesh intervals."
                ),
                "limit": (
                    "value_limit = 4 * oracle_value_defect (rad); speed_limit = 4 * "
                    "oracle_speed_defect (rad/s); the factor 4 covers discrete midpoint "
                    "sampling of the continuous maximum and the difference between Moco "
                    "cubic Hermite collocation and the independent output-interval "
                    "RK4/linear-control defect evaluator."
                ),
                "derivation_reference_prediction_nominal": {
                    "n20": {
                        "H_s": 0.03,
                        "oracle_value_defect_rad": 3.619245268730864e-05,
                        "oracle_speed_defect_rad_s": 0.001307133938635019,
                        "value_limit_rad": 0.00014476981074923457,
                        "speed_limit_rad_s": 0.005228535754540076,
                    },
                    "n40": {
                        "H_s": 0.015,
                        "oracle_value_defect_rad": 2.314427659848295e-06,
                        "oracle_speed_defect_rad_s": 8.329999598366555e-05,
                        "value_limit_rad": 9.25771063939318e-06,
                        "speed_limit_rad_s": 0.0003331999839346622,
                    },
                    "observed_halving_ratios": {
                        "value": 15.64,
                        "speed": 15.69,
                        "expected_for_H4": 16,
                    },
                },
                "evaluation": (
                    "pipeline independent verification recomputes the sealed-trajectory "
                    "local_dynamics_defect (rad, rad/s), requires value <= value_limit and "
                    "speed <= speed_limit, and reports the dimensionless max ratio; the "
                    "sealed-vs-recomputed column check remains <= 1e-9."
                ),
            },
            "oracle_self_convergence": {
                "fixed_before_evaluation": True,
                "shooting_residual_max": GATES["oracle_shooting_residual_max"],
                "step_halving_relative_max": GATES["oracle_step_halving_relative_max"],
                "segments": GATES["oracle_segments"],
                "rk4_steps_per_segment_ladder": list(GATES["oracle_steps_per_segment_ladder"]),
                "meaning": (
                    "the independent pure-Python multiple-shooting Pontryagin oracle "
                    "must reach shooting residual <= 1e-9 and objective step-halving "
                    "relative change <= 1e-5; otherwise the run is refused as gate_failed"
                ),
            },
            "outcomes": {
                "closed_vocabulary": [
                    "solved",
                    "infeasible",
                    "iteration_limit",
                    "not_converged",
                    "gate_failed",
                ],
                "local_infeasibility_meaning": (
                    "An Infeasible_Problem_Detected status means IPOPT converged to a "
                    "point of local infeasibility of the transcription at that mesh; "
                    "this is not a proof that the continuous problem is infeasible."
                ),
                "local_infeasibility_escalation": (
                    "When a coarser level reports Infeasible_Problem_Detected, the finest "
                    "level is solved cold start with the same settings and budget before "
                    "classifying. Only if the finest level also reports it is the outcome "
                    "infeasible, reported at the finest level; otherwise the outcome is "
                    "not_converged with a reason stating which level was locally "
                    "infeasible and that the mesh ladder is incomplete. Neither case "
                    "ever publishes a trajectory."
                ),
            },
        },
        "presets": {
            "prediction": {
                "statement": TASK_NAMES[0],
            },
            "prediction-bounded": {
                "f.opensim.oc-control-bound": 0.24,
                "statement": TASK_NAMES[0],
                "note": "bound is active on the optimal control",
            },
            "tracking": {
                "f.opensim.oc-task": 1.0,
                "statement": TASK_NAMES[1],
            },
            "prediction-infeasible": {
                "f.opensim.oc-control-bound": 0.05,
                "statement": TASK_NAMES[0],
                "note": "honest expected-failure case; must end as a failed run",
            },
            "prediction-iteration-capped": {
                "f.opensim.oc-max-iterations": 3.0,
                "statement": TASK_NAMES[0],
                "note": "honest expected-failure case; must end as a failed run",
            },
        },
        "budgets": {
            "wall_seconds": WALL_SECONDS,
            "cpu_seconds": CPU_SECONDS,
            "memory_bytes": MEMORY_BYTES,
            "scope": "whole worker process, including the full mesh ladder and oracle",
            "measured_unprotected_full_ladder_seconds": [33.805, 36.016],
            "measured_protected_execute_preflighted_seconds": 71.86,
            "measured_peak_working_set_bytes": 140034048,
            "measured_peak_pagefile_bytes": 366497792,
            "measured_case_ladders_seconds": {
                "prediction-n20": 23.122,
                "prediction-n40": 36.016,
                "prediction-bounded-n20": 22.446,
                "prediction-bounded-n40": 30.993,
                "tracking-n20": 8.08,
                "tracking-n40": 7.834,
                "prediction-infeasible-n20": 9.891,
                "prediction-infeasible-n40": 17.202,
                "prediction-iteration-capped-n20": 1.848,
                "prediction-iteration-capped-n40": 1.376,
            },
            "margin": (
                "200 s wall is ~2.8x the measured protected execution (71.86 s) and "
                "~5.6x the slowest unprotected full ladder (36.02 s); 150 s CPU is ~4.4x "
                "the measured unprotected CPU (34.30 s); 1 GiB memory is ~2.93x measured "
                "pagefile peak and ~7.7x measured working set peak"
            ),
        },
        "assumptions": [
            "Authored synthetic planar two-link rigid-body swing-leg model; not human motion "
            "and not a subject-specific or anatomically validated model.",
            "Fixed ground; ideal frictionless PinJoints about z; gravity acts in -y; no "
            "contacts, muscles, tendons, ligaments, wrapping surfaces or external loads.",
            "Ideal joint-space torque actuators with torque linear in normalized control; "
            "control bounds are symmetric factor-controlled normalized bounds.",
            "The prediction and tracking problems are distinct named problem statements; "
            "tracking applies a fixed weight-20 (unit 1/rad^2) squared angle tracking cost "
            "equally to the hip and knee angle values and does not track speeds.",
            "Rest-to-rest endpoint constraints: initial and terminal angles and speeds are "
            "fixed exactly as declared; no initial-guess trajectory is loaded from data.",
            "Deterministic problem: no random process, no sampling and no stochastic seed "
            "exists; each mesh level starts from a fresh MocoCasADiSolver default bounds "
            "guess (cold start).",
            "Independent verification is numerical verification against a pure-Python "
            "hand-derived dynamics model and multiple-shooting Pontryagin oracle on this "
            "declared synthetic fixture; it is not empirical validation.",
        ],
        "limitations": [
            "Synthetic planar two-degree-of-freedom swing leg only; no foot, no three-"
            "dimensional motion, no human motion, no measured data and no clinical claim.",
            "Torque actuators are ideal; no muscle physiology, activation dynamics or "
            "reflex control is modelled.",
            "The MuJoCo comparison is limited to physically equivalent joint angle, joint "
            "speed and generalized acceleration at the same state and torque; optimal "
            "controls, objective values and solver residuals are not equivalent across "
            "engines and MuJoCo does not optimize here.",
            "The returned solution is a local extremal of the declared discretized "
            "objective subject to the declared constraints; no uniqueness, global "
            "optimality, physiological optimality or empirical validity is claimed.",
            "The independent oracle is a multiple-shooting Pontryagin solver with clipped "
            "controls; when it does not converge the run is refused as gate_failed rather "
            "than accepted without an independent reference.",
            "An IPOPT Infeasible_Problem_Detected status means IPOPT converged to a point "
            "of local infeasibility of the transcription at that mesh; this is not a proof "
            "that the continuous problem is infeasible.",
            "The admitted control-bound range [0.05, 1.0] is not a guarantee of solver "
            "success; low bounds may legitimately end unsuccessfully (for example bound "
            "0.2 at N=20 fails mesh convergence).",
            "Worker-reported values that cannot be independently recomputed from sealed "
            "data include per-level IPOPT iteration counts, per-level wall times, IPOPT "
            "final infeasibilities, and the final NLP constraint violation; they are "
            "labelled worker-reported in verification and never silently skipped.",
        ],
        "claim_ceiling": (
            "Numerical qualification of real OpenSim 4.6 Moco (MocoCasADiSolver with IPOPT) "
            "constrained optimal control on one declared authored synthetic planar swing-leg "
            "fixture, with predeclared feasibility, objective, mesh, oracle and quadrature "
            "gates. Not human motion, not a controller, not subject-specific, not "
            "clinically or empirically validated."
        ),
    }
