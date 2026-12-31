"""Declared planar-leg muscle-actuated musculoskeletal fixture for RES-1009.

Pure Python; no engine import. The muscle geometry, Hill-type muscle parameters, reserve
actuators, recruitment settings, method versions, criteria and claim ceiling are stated once
here. The deterministic model renderer, the isolated OpenSim worker, the independent
pure-Python oracles, the pipeline verification and the tests all derive from this declaration.

The fixture is an authored synthetic planar three-segment leg with eight two-point
Thelen2003 muscles crossing the hip, knee and ankle and three ideal joint-space reserve
actuators. It is not human data, not a validated subject model and not measured physiology.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Final

from dynamisbench.adapters.opensim import fixture as base_fixture
from dynamisbench.adapters.opensim.inverse_dynamics import fixture as id_fixture

__all__ = [
    "ACTIVE_EXTERNAL_FORCE_NAME",
    "BODY_NAMES",
    "BODY_SPECS",
    "COORDINATES",
    "COORDINATE_NAMES",
    "DIFFERENTIATION_METHOD",
    "DIFFERENTIATION_METHOD_VERSION",
    "DURATION_S",
    "EXTERNAL_FORCE_COLUMNS",
    "EXTERNAL_LOADS_FILE",
    "EXTERNAL_LOADS_XML_FILE",
    "EXTERNAL_LOAD_APPLIED_BODY",
    "EXTERNAL_LOAD_FORCE_EXPRESSED_IN",
    "EXTERNAL_LOAD_FORCE_IDENTIFIER",
    "EXTERNAL_LOAD_POINT_EXPRESSED_IN",
    "EXTERNAL_LOAD_POINT_IDENTIFIER",
    "EXTERNAL_LOAD_TORQUE_IDENTIFIER",
    "EXTERNAL_LOAD_UNITS",
    "FILTER_POLICY",
    "GRAVITY_M_S2",
    "KINEMATICS_FILE",
    "MARKERS",
    "MARKER_NAMES",
    "METADATA_FILE",
    "METHODS",
    "MODEL_FILE",
    "MODEL_NAME",
    "MUSCLES",
    "MUSCLE_NAMES",
    "MUSCLE_SPECS",
    "RESERVES",
    "RESERVE_NAMES",
    "RESERVE_SPECS",
    "ROWS",
    "SAMPLE_PERIOD_S",
    "SAMPLE_RATE_HZ",
    "TIMES_S",
    "MuscleSpec",
    "ReserveSpec",
    "external_load",
    "metadata_object",
    "true_coordinates",
]

MODEL_NAME: Final = base_fixture.MODEL_NAME
MODEL_FILE: Final = "planar_leg_muscles.osim"
KINEMATICS_FILE: Final = "ms_kinematics.mot"
EXTERNAL_LOADS_FILE: Final = "ms_external_loads.mot"
EXTERNAL_LOADS_XML_FILE: Final = "ms_external_loads.xml"
METADATA_FILE: Final = "ms_subject_metadata.json"

GRAVITY_M_S2: Final = base_fixture.GRAVITY_M_S2
SAMPLE_PERIOD_S: Final = base_fixture.SAMPLE_PERIOD_S
DURATION_S: Final = base_fixture.DURATION_S
ROWS: Final = base_fixture.ROWS
TIMES_S: Final = base_fixture.TIMES_S
SAMPLE_RATE_HZ: Final = 100.0

COORDINATE_NAMES: Final = base_fixture.COORDINATE_NAMES
COORDINATES: Final = base_fixture.COORDINATES
BODY_NAMES: Final = base_fixture.BODY_NAMES
BODY_SPECS: Final = base_fixture.BODY_SPECS
MARKER_NAMES: Final = base_fixture.MARKER_NAMES
MARKERS: Final = base_fixture.MARKERS

ACTIVE_EXTERNAL_FORCE_NAME: Final = id_fixture.ACTIVE_EXTERNAL_FORCE_NAME
EXTERNAL_LOAD_APPLIED_BODY: Final = id_fixture.EXTERNAL_LOAD_APPLIED_BODY
EXTERNAL_LOAD_FORCE_EXPRESSED_IN: Final = id_fixture.EXTERNAL_LOAD_FORCE_EXPRESSED_IN
EXTERNAL_LOAD_POINT_EXPRESSED_IN: Final = id_fixture.EXTERNAL_LOAD_POINT_EXPRESSED_IN
EXTERNAL_LOAD_FORCE_IDENTIFIER: Final = id_fixture.EXTERNAL_LOAD_FORCE_IDENTIFIER
EXTERNAL_LOAD_POINT_IDENTIFIER: Final = id_fixture.EXTERNAL_LOAD_POINT_IDENTIFIER
EXTERNAL_LOAD_TORQUE_IDENTIFIER: Final = id_fixture.EXTERNAL_LOAD_TORQUE_IDENTIFIER
EXTERNAL_FORCE_COLUMNS: Final = id_fixture.EXTERNAL_FORCE_COLUMNS
EXTERNAL_LOAD_UNITS: Final = dict(id_fixture.EXTERNAL_LOAD_UNITS)

DIFFERENTIATION_METHOD: Final = id_fixture.DIFFERENTIATION_METHOD
DIFFERENTIATION_METHOD_VERSION: Final = id_fixture.DIFFERENTIATION_METHOD_VERSION
FILTER_POLICY: Final = id_fixture.FILTER_POLICY
CALIBRATION_METHOD: Final = id_fixture.CALIBRATION_METHOD
CALIBRATION_METHOD_VERSION: Final = id_fixture.CALIBRATION_METHOD_VERSION

# Declared method identities (distinct methods, never automatic conversions between them).
METHODS: Final = {
    "muscle_force_estimation": {
        "method_id": "opensim.static-optimization.muscle-force",
        "method_version": "1.0.0",
        "engine_method": "OpenSim StaticOptimization analysis",
    },
    "muscle_activation_analysis": {
        "method_id": "opensim.muscle-analysis.activation",
        "method_version": "1.0.0",
        "engine_method": "OpenSim MuscleAnalysis analysis and Thelen2003Muscle equilibrium",
    },
    "joint_reaction_analysis": {
        "method_id": "opensim.joint-reaction.modeled",
        "method_version": "1.0.0",
        "engine_method": "OpenSim JointReaction analysis",
    },
}

# Hill-type muscle model assumptions (Thelen 2003 defaults in OpenSim 4.6).
MUSCLE_MODEL_TYPE: Final = "Thelen2003Muscle"
MUSCLE_FMAX_TENDON_STRAIN: Final = 0.04
MUSCLE_FMAX_MUSCLE_STRAIN: Final = 0.6
MUSCLE_KSHAPE_ACTIVE: Final = 0.45
MUSCLE_KSHAPE_PASSIVE: Final = 5.0
MUSCLE_AF: Final = 0.25
MUSCLE_FLEN: Final = 1.4
MUSCLE_FV_LINEAR_EXTRAP_THRESHOLD: Final = 0.95
MUSCLE_MAX_CONTRACTION_VELOCITY: Final = 10.0
MUSCLE_MIN_CONTROL: Final = 0.01
MUSCLE_MAX_CONTROL: Final = 1.0

ACCEPTANCE_CRITERION: Final = 1e-9
MAXIMUM_ITERATIONS: Final = 300

# Default (pinned model) reserve optimal force; a qualified factor scales all three reserves.
RESERVE_OPTIMAL_FORCE_NM: Final = 20.0
RESERVE_MIN_CONTROL: Final = -1.0
RESERVE_MAX_CONTROL: Final = 1.0


@dataclass(frozen=True, slots=True)
class MuscleSpec:
    """One declared two-point Thelen2003 muscle path and its parameters."""

    name: str
    origin_body: str
    origin_m: tuple[float, float, float]
    insertion_body: str
    insertion_m: tuple[float, float, float]
    max_isometric_force_n: float
    optimal_fiber_length_m: float
    tendon_slack_length_m: float
    pennation_angle_at_optimal_rad: float = 0.0
    min_control: float = MUSCLE_MIN_CONTROL
    max_control: float = MUSCLE_MAX_CONTROL


@dataclass(frozen=True, slots=True)
class ReserveSpec:
    """One ideal joint-space reserve coordinate actuator."""

    name: str
    coordinate: str
    optimal_force_nm: float = RESERVE_OPTIMAL_FORCE_NM
    min_control: float = RESERVE_MIN_CONTROL
    max_control: float = RESERVE_MAX_CONTROL


MUSCLE_SPECS: Final = (
    MuscleSpec(
        "hip_flexor",
        "ground",
        (0.06, 1.02, 0.0),
        "thigh",
        (0.04, -0.12, 0.0),
        1200.0,
        0.11,
        0.1024,
    ),
    MuscleSpec(
        "hip_extensor",
        "ground",
        (-0.08, 0.92, 0.0),
        "thigh",
        (-0.04, -0.12, 0.0),
        1400.0,
        0.09,
        0.0734,
    ),
    MuscleSpec(
        "knee_extensor",
        "thigh",
        (0.05, -0.15, 0.0),
        "shank",
        (0.058, 0.055, 0.0),
        1500.0,
        0.08,
        0.1867,
    ),
    MuscleSpec(
        "knee_flexor",
        "thigh",
        (-0.05, -0.15, 0.0),
        "shank",
        (-0.032, -0.073, 0.0),
        900.0,
        0.08,
        0.1864,
    ),
    MuscleSpec(
        "ankle_plantarflexor",
        "shank",
        (-0.035, -0.22, 0.0),
        "foot",
        (-0.045, -0.02, 0.0),
        1800.0,
        0.06,
        0.14,
    ),
    MuscleSpec(
        "ankle_dorsiflexor",
        "shank",
        (0.035, -0.20, 0.0),
        "foot",
        (0.06, -0.02, 0.0),
        600.0,
        0.06,
        0.161,
    ),
    MuscleSpec(
        "rectus_femoris",
        "ground",
        (0.07, 1.00, 0.0),
        "shank",
        (0.04, 0.03, 0.0),
        900.0,
        0.16,
        0.32,
    ),
    MuscleSpec(
        "gastrocnemius",
        "thigh",
        (-0.045, -0.32, 0.0),
        "foot",
        (-0.045, -0.02, 0.0),
        1200.0,
        0.14,
        0.291,
    ),
)
MUSCLE_NAMES: Final = tuple(spec.name for spec in MUSCLE_SPECS)
MUSCLES: Final = MUSCLE_SPECS

RESERVE_SPECS: Final = (
    ReserveSpec("reserve_hip_flexion", "hip_flexion"),
    ReserveSpec("reserve_knee_flexion", "knee_flexion"),
    ReserveSpec("reserve_ankle_dorsiflexion", "ankle_dorsiflexion"),
)
RESERVE_NAMES: Final = tuple(spec.name for spec in RESERVE_SPECS)
RESERVES: Final = RESERVE_SPECS


def true_coordinates(time_s: float) -> dict[str, float]:
    """The synthetic smooth planar coordinate trajectory, in radians."""
    return base_fixture.true_coordinates(time_s)


def external_load(time_s: float) -> dict[str, float]:
    """The declared synthetic ground-reaction force, CoP and free moment, in SI units."""
    return id_fixture.external_load(time_s)


def fit_criteria() -> dict[str, float]:
    """The declared numerical acceptance bounds for worker and pipeline checks."""
    return {
        # Force and moment balance of estimated muscle/reserve forces against the independent
        # inverse-dynamics net moment oracle (N*m).
        "moment_balance_residual_max_nm": 5e-3,
        # Max absolute difference between OpenSim force storage and independent oracle
        # activation * inextensible-tendon active force (N).
        "muscle_force_consistency_residual_max_n": 0.05,
        # KKT optimality residual of the independent recruitment QP (dimensionless gradient).
        "kkt_optimality_residual_max": 5e-3,
        # OpenSim JointReaction versus independent Newton-Euler subtree oracle (N, N*m).
        "joint_reaction_force_residual_max_n": 5e-3,
        "joint_reaction_moment_residual_max_nm": 5e-3,
        # OpenSim InverseDynamicsSolver net generalized moments against the independent
        # planar multibody oracle (N*m).
        "net_moment_oracle_residual_max_nm": 1e-6,
        # MuscleAnalysis muscle-tendon length and moment arms against the independent geometry
        # oracle (m).
        "muscle_geometry_residual_max_m": 1e-6,
        # Synchronization tolerance between kinematics and external-load recordings (s).
        "synchronization_time_error_max_s": 1e-9,
        # Control bounds violation tolerance (dimensionless).
        "control_bound_violation_max": 1e-9,
    }


def metadata_object() -> dict[str, Any]:
    """The admitted musculoskeletal fixture metadata, as a canonical JSON object."""
    criteria = fit_criteria()
    return {
        "schema": "dynamisbench.opensim.musculoskeletal.subject-metadata/1",
        "subject_id": "synthetic-musculoskeletal-subject-1",
        "modality": (
            "synthetic planar kinematic trial, synchronized synthetic ground-reaction force, "
            "moment and centre-of-pressure waveform, and an authored synthetic muscle-actuated "
            "planar leg with eight two-point Thelen2003 muscles and three ideal joint-space "
            "reserve actuators; not recorded human motion, not measured muscle force or EMG, "
            "not measured force-plate data and not a validated subject model"
        ),
        "rights": (
            "Authored synthetic fixture for DynamisSimBench RES-1009; no human, clinical or "
            "third-party data; no third-party redistribution restriction"
        ),
        "units": {
            "length": "m",
            "mass": "kg",
            "time": "s",
            "angle": "1 (SI radian in stored/effective kinematics and muscle pennation; "
            "degrees are converted only when the kinematics .mot header declares inDegrees=yes)",
            "force": "N (muscle-tendon force and joint-reaction force)",
            "moment": "N*m (net generalized moment, reserve generalized force, joint-reaction "
            "moment)",
            "energy": "J",
            "power": "W",
        },
        "frames": {
            "opensim_ground": "right-handed x forward, y up, z right; gravity -y",
            "canonical_world": "right-handed x anterior, y left, z up; gravity -z",
            "joint_hinge": "each PinJoint rotates about the z axis in its parent frame",
            "external_load_expression": "ground",
            "muscle_path": "two straight-line PathPoints; force acts along the line from the "
            "insertion point toward the origin point, tension magnitude positive",
            "joint_reaction": "OpenSim JointReaction on the child body expressed in the "
            "OpenSim ground frame at the joint centre",
        },
        "synchronization": {
            "sample_rate_hz": SAMPLE_RATE_HZ,
            "sample_period_s": SAMPLE_PERIOD_S,
            "time_origin": "first sample t = 0.0; time basis relative_to_start",
            "trial_time_range_s": [0.0, DURATION_S],
            "frames": ROWS,
            "kinematics_external_loads_time_error_max_s": criteria[
                "synchronization_time_error_max_s"
            ],
            "resampling_or_interpolation": "not admitted; both recordings must share the "
            "declared 100 Hz sample grid exactly",
        },
        "calibration": {
            "status": "declared identity",
            "transform": "identity",
            "method": CALIBRATION_METHOD,
            "method_version": CALIBRATION_METHOD_VERSION,
            "description": (
                "Inputs must already be calibrated SI data expressed in the declared ground "
                "frame. No runtime scale, rotation or translation calibration is inferred or "
                "applied; a non-identity calibration declaration is refused. The authored "
                "musculoskeletal model is a declared synthetic reference model, not a "
                "subject-calibrated or empirically calibrated model."
            ),
        },
        "kinematics": {
            "format": "OpenSim .mot (Storage) with header, endheader and tab/whitespace columns",
            "required_columns": ["time", *COORDINATE_NAMES],
            "native_angle_unit": "rad when inDegrees=no; deg admitted only with inDegrees=yes "
            "and converted to rad before solving, with the conversion recorded",
            "coordinates": [
                {
                    "coordinate": spec.name,
                    "joint": spec.joint,
                    "range_rad": [
                        math.radians(spec.range_deg[0]),
                        math.radians(spec.range_deg[1]),
                    ],
                    "native_default_rad": spec.default_rad,
                }
                for spec in COORDINATES
            ],
            "missingness": {
                "policy": "none admitted; every required coordinate must be finite at every "
                "frame of the exact declared grid",
                "missing_or_extra_column": "refused",
                "nonfinite_value": "refused",
                "duplicate_or_nonmonotonic_time": "refused",
                "off_grid_time": "refused",
            },
        },
        "coordinate_mapping": [
            {
                "coordinate": "hip_flexion",
                "canonical_quantity": "q.opensim.ms-hip-flexion",
                "canonical_moment_quantity": "q.opensim.ms-hip-net-moment",
                "sign_transform_angle": "identity",
                "sign_transform_moment": "identity",
                "frame": "joint-hinge",
                "axis": "z",
                "zero_pose": "declared anatomical zero posture",
                "unit": "1",
                "moment_unit": "N*m",
            },
            {
                "coordinate": "knee_flexion",
                "canonical_quantity": "q.opensim.ms-knee-flexion",
                "canonical_moment_quantity": "q.opensim.ms-knee-net-moment",
                "sign_transform_angle": "negate",
                "sign_transform_moment": "negate",
                "frame": "joint-hinge",
                "axis": "z",
                "zero_pose": "declared anatomical zero posture",
                "unit": "1",
                "moment_unit": "N*m",
            },
            {
                "coordinate": "ankle_dorsiflexion",
                "canonical_quantity": "q.opensim.ms-ankle-dorsiflexion",
                "canonical_moment_quantity": "q.opensim.ms-ankle-net-moment",
                "sign_transform_angle": "identity",
                "sign_transform_moment": "identity",
                "frame": "joint-hinge",
                "axis": "z",
                "zero_pose": "declared anatomical zero posture",
                "unit": "1",
                "moment_unit": "N*m",
            },
        ],
        "external_loads": {
            "admitted": True,
            "format": "OpenSim ExternalLoads XML referencing an OpenSim .mot data file",
            "xml_file": EXTERNAL_LOADS_XML_FILE,
            "data_file": EXTERNAL_LOADS_FILE,
            "assignment": {
                "external_force_name": ACTIVE_EXTERNAL_FORCE_NAME,
                "applied_to_body": EXTERNAL_LOAD_APPLIED_BODY,
                "force_expressed_in_body": EXTERNAL_LOAD_FORCE_EXPRESSED_IN,
                "point_expressed_in_body": EXTERNAL_LOAD_POINT_EXPRESSED_IN,
                "force_identifier": EXTERNAL_LOAD_FORCE_IDENTIFIER,
                "point_identifier": EXTERNAL_LOAD_POINT_IDENTIFIER,
                "torque_identifier": EXTERNAL_LOAD_TORQUE_IDENTIFIER,
            },
            "required_columns": ["time", *EXTERNAL_FORCE_COLUMNS],
            "units": dict(EXTERNAL_LOAD_UNITS),
            "sign_convention": (
                "Components are the ground-reaction wrench applied to the foot at the "
                "ground-frame centre of pressure: positive force_y is upward force on the "
                "foot; positive torque_z is right-handed about +z. The planar PinJoint "
                "generalized moments depend on force_x, force_y, torque_z and CoP x/y; "
                "force_z, torque_x and torque_y are preserved and reported but do not "
                "contribute to the three planar z-hinge moments."
            ),
            "centre_of_pressure": {
                "expressed_in": "ground",
                "declared_plane": "cop_y = 0, cop_z = 0 for the synthetic planar trial; "
                "values are validated finite and preserved",
            },
            "missingness": {
                "policy": "external loads are required; zero or absent loads are never inferred",
                "absent_xml_or_data_file": "refused",
                "missing_or_extra_column": "refused",
                "unknown_body_or_identifier": "refused",
                "nonfinite_value": "refused",
                "desynchronized_time": "refused",
            },
        },
        "filtering_and_differentiation": {
            "filter_policy": FILTER_POLICY,
            "filter_description": "no low-pass filter, smoothing or resampling is applied",
            "differentiation_method": DIFFERENTIATION_METHOD,
            "method_version": DIFFERENTIATION_METHOD_VERSION,
            "sample_grid": "uniform 10 ms grid over 2.0 s (201 frames)",
            "interior_formula": "fourth-order central differences using i-2, i-1, i+1, i+2",
            "boundary_formula": (
                "fourth-order one-sided differences using the first/last boundary samples "
                "(five points for velocity, six for acceleration)"
            ),
            "rationale": (
                "A single declared deterministic differentiation method on the synchronized "
                "uniform grid; no hidden engine smoothing, finite-difference order or "
                "filtering default is accepted as scientific authority."
            ),
        },
        "anthropometry": {
            "segments": [
                {
                    "body": spec.name,
                    "parent": spec.parent,
                    "parent_offset_m": list(spec.parent_offset_m),
                    "mass_kg": spec.mass_kg,
                    "com_m": list(spec.com_m),
                    "inertia_kg_m2": list(spec.inertia_kg_m2),
                    "coordinate": spec.coordinate.name,
                    "range_deg": list(spec.coordinate.range_deg),
                }
                for spec in BODY_SPECS
            ],
            "total_mass_kg": sum(spec.mass_kg for spec in BODY_SPECS),
        },
        "musculoskeletal_model": {
            "model_name": MODEL_NAME,
            "model_type": MUSCLE_MODEL_TYPE,
            "muscles": [
                {
                    "name": spec.name,
                    "model_type": MUSCLE_MODEL_TYPE,
                    "path_points": [
                        {
                            "name": "p1",
                            "body": spec.origin_body,
                            "location_m": list(spec.origin_m),
                            "role": "origin",
                        },
                        {
                            "name": "p2",
                            "body": spec.insertion_body,
                            "location_m": list(spec.insertion_m),
                            "role": "insertion",
                        },
                    ],
                    "max_isometric_force_n": spec.max_isometric_force_n,
                    "optimal_fiber_length_m": spec.optimal_fiber_length_m,
                    "tendon_slack_length_m": spec.tendon_slack_length_m,
                    "pennation_angle_at_optimal_rad": spec.pennation_angle_at_optimal_rad,
                    "max_contraction_velocity_per_s": MUSCLE_MAX_CONTRACTION_VELOCITY,
                    "min_control": spec.min_control,
                    "max_control": spec.max_control,
                    "crosses_coordinates": [
                        name for name in COORDINATE_NAMES if _muscle_crosses_joint(spec, name)
                    ],
                }
                for spec in MUSCLE_SPECS
            ],
            "reserve_actuators": [
                {
                    "name": spec.name,
                    "model_type": "CoordinateActuator",
                    "coordinate": spec.coordinate,
                    "declared_nominal_optimal_force_nm": spec.optimal_force_nm,
                    "min_control": spec.min_control,
                    "max_control": spec.max_control,
                    "meaning": (
                        "ideal joint-space coordinate actuator standing for unmodeled "
                        "structures or residual error; not a muscle and not a measured force; "
                        "the configured optimal force scales all reserves"
                    ),
                }
                for spec in RESERVE_SPECS
            ],
            "muscle_geometry_convention": (
                "Each muscle has exactly two fixed PathPoints (origin p1, insertion p2) on "
                "declared bodies; path length is the Euclidean distance between the two "
                "points; tendon acts along the line from insertion toward origin; moment arm "
                "is the signed perpendicular distance from the joint centre to that line, "
                "equal to -d(length)/dq; no wrapping surfaces, via points, moving path points "
                "or conditional path points are admitted."
            ),
            "force_length_velocity_assumptions": {
                "model": "OpenSim 4.6 Thelen2003Muscle with default curves and parameters",
                "max_isometric_force_n": "declared per muscle",
                "optimal_fiber_length_m": "declared per muscle",
                "tendon_slack_length_m": "declared per muscle",
                "pennation_angle_at_optimal_rad": 0.0,
                "max_contraction_velocity_per_s": MUSCLE_MAX_CONTRACTION_VELOCITY,
                "FmaxTendonStrain": MUSCLE_FMAX_TENDON_STRAIN,
                "FmaxMuscleStrain": MUSCLE_FMAX_MUSCLE_STRAIN,
                "KshapeActive": MUSCLE_KSHAPE_ACTIVE,
                "KshapePassive": MUSCLE_KSHAPE_PASSIVE,
                "Af": MUSCLE_AF,
                "Flen": MUSCLE_FLEN,
                "fv_linear_extrap_threshold": MUSCLE_FV_LINEAR_EXTRAP_THRESHOLD,
                "activation_time_constant_s": 0.015,
                "deactivation_time_constant_s": 0.05,
                "minimum_activation": MUSCLE_MIN_CONTROL,
                "activation_dynamics": (
                    "not integrated by static optimization; static optimization treats the "
                    "control parameter as steady-state activation in [min_control, "
                    "max_control] and uses the inexensible-tendon active force at activation 1 "
                    "as the linear force scale (passive fiber force is excluded from that "
                    "linearized constraint); MuscleAnalysis with equilibrated compliant "
                    "tendons independently reports the full Hill-type fiber state at the "
                    "estimated activation"
                ),
            },
            "recruitment_assumptions": {
                "method": METHODS["muscle_force_estimation"],
                "objective": (
                    "minimize the sum of |control|^activation_exponent over actuator control "
                    "parameters (steady-state activation for muscles, normalized control for "
                    "reserve actuators) at each frame, squared at the nominal activation "
                    "exponent 2; the activation exponent is a declared qualified factor"
                ),
                "activation_exponent_range": [1.75, 3.0],
                "activation_exponent_nominal": 2.0,
                "constraints": (
                    "at each frame, the generalized accelerations produced by the actuators "
                    "with overridden actuation equal the target motion accelerations derived "
                    "from the declared state splines for all three unconstrained coordinates; "
                    "controls satisfy declared box bounds"
                ),
                "optimizer": "SimTK InteriorPoint (IPOPT) through OpenSim StaticOptimization",
                "convergence_criterion": ACCEPTANCE_CRITERION,
                "max_iterations": MAXIMUM_ITERATIONS,
                "reserve_treatment": (
                    "three CoordinateActuator reserves at the hip, knee and ankle with control "
                    "bounds [-1, 1] and a common optimal generalized force configured by the "
                    "declared reserve factor (nominal 20 N*m, qualified range [5, 35] N*m); "
                    "reserves are ideal joint-space actuators, not muscles, and their "
                    "generalized force appears in the modeled pin-axis joint reaction moment"
                ),
                "identifiability": (
                    "eight muscles cross three independent planar joint-moment constraints "
                    "plus three reserve actuators; the muscle moment-arm matrix has rank 3 "
                    "and a five-dimensional null space, so muscle force sharing is "
                    "underdetermined by joint moments alone and is selected only by the "
                    "declared minimum-effort objective and bounds. Estimated forces are one "
                    "recruitment-dependent solution, not unique physiological forces, not "
                    "EMG-derived activations and not measured forces."
                ),
            },
            "muscle_activation_analysis_assumptions": {
                "method": METHODS["muscle_activation_analysis"],
                "inputs": (
                    "declared kinematics/speeds, estimated static-optimization activation "
                    "per muscle, and muscle fiber equilibrium computed by OpenSim "
                    "Model.equilibrateMuscles at each frame"
                ),
                "reported_quantities": [
                    "muscle-tendon length",
                    "fiber length and normalized fiber length",
                    "fiber velocity and normalized fiber velocity",
                    "pennation angle",
                    "fiber force, active fiber force and passive fiber force",
                    "active/passive force along tendon",
                    "fiber and tendon powers",
                    "moment arms and muscle generalized moments per coordinate",
                ],
                "limitations": (
                    "computed at the static-optimization activation with equilibration of "
                    "compliant-tendon fibers; no electromechanical delay, no reflexive "
                    "control, no subject-specific activation dynamics calibration, no EMG "
                    "comparator"
                ),
            },
            "joint_reaction_assumptions": {
                "method": METHODS["joint_reaction_analysis"],
                "solver": "OpenSim JointReaction analysis",
                "forces_source": (
                    "full-precision actuator force storage written from the static-optimization "
                    "force storage and re-read by JointReaction"
                ),
                "joints": ["thigh_joint", "shank_joint", "foot_joint"],
                "apply_on_bodies": "child",
                "express_in_frame": "ground",
                "force_units": "N",
                "moment_units": "N*m",
                "point_units": "m",
                "interpretation": (
                    "modeled joint reaction wrench computed from the declared model, gravity, "
                    "ground-frame external load, estimated muscle forces and reserve actuator "
                    "generalized forces; reserve actuators are ideal joint-space torques and "
                    "contribute to the pin-axis reaction moment; modeled reactions are not "
                    "directly measured joint contact forces"
                ),
            },
        },
        "load_and_coordinate_conventions": {
            "gravity": [0.0, -GRAVITY_M_S2, 0.0],
            "positive_force": (
                "muscle-tendon tension positive along the path from insertion to origin"
            ),
            "positive_activation": (
                "dimensionless steady-state activation in [0.01, 1] for muscles; reserve "
                "control in [-1, 1]"
            ),
            "positive_joint_reaction": (
                "force along positive OpenSim ground axis acting on the child body; positive "
                "moment right-handed about +z"
            ),
            "estimated_vs_measured": (
                "all muscle forces and activations are model estimates from static "
                "optimization; all joint reactions are modeled OpenSim JointReaction outputs; "
                "none is a measured force, measured EMG or net joint moment; net generalized "
                "joint moments from inverse dynamics are retained only as a separate balance "
                "reference"
            ),
        },
        "fit_criteria": criteria,
        "uncertainty": {
            "characterization": (
                "synthetic noise-free fixture; only numerical solver, optimizer, skeletal "
                "oracle and muscle-physiology approximation residuals apply; no measurement "
                "uncertainty, no stochastic process and no empirical validity claimed"
            ),
            "moment_balance_tolerance_nm": criteria["moment_balance_residual_max_nm"],
            "kkt_optimality_tolerance": criteria["kkt_optimality_residual_max"],
            "muscle_force_consistency_tolerance_n": criteria[
                "muscle_force_consistency_residual_max_n"
            ],
            "joint_reaction_force_tolerance_n": criteria["joint_reaction_force_residual_max_n"],
            "joint_reaction_moment_tolerance_nm": criteria["joint_reaction_moment_residual_max_nm"],
            "net_moment_oracle_tolerance_nm": criteria["net_moment_oracle_residual_max_nm"],
            "synchronization_tolerance_s": criteria["synchronization_time_error_max_s"],
        },
        "limitations": [
            "Synthetic planar three-segment model with eight authored two-point Thelen2003 "
            "muscles and three ideal reserve actuators; not a human model, not subject-"
            "specific, not anatomically validated and not measured human motion or force-plate "
            "data.",
            "Estimated muscle forces and activations are a minimum-effort static-optimization "
            "recruitment solution, not unique physiological muscle forces, not measured forces, "
            "not EMG and not directly inferred net joint moments; muscle force sharing is "
            "underdetermined without additional recruitment/measurement assumptions.",
            "Muscle geometry uses straight two-point paths with no wrapping surfaces, via "
            "points or compartment pressure; moment arms and force-length operating ranges are "
            "synthetic.",
            "Static optimization ignores activation dynamics, electromechanical delay, "
            "co-contraction beyond the declared objective, tendon compliance (linearized "
            "inextensible-tendon active force) and any neural control; MuscleAnalysis reports "
            "equilibrated compliant-tendon fiber states separately.",
            "Reserve actuators are ideal joint-space generalized forces standing for unmodeled "
            "structures/residual error; their use is not physiological and their generalized "
            "force contributes to the modeled pin-axis joint reaction moment.",
            "Joint reactions are modeled OpenSim JointReaction outputs for ideal PinJoints "
            "under the declared external load and estimated muscle/reserve forces; they are "
            "not measured joint contact forces and exclude contact mechanics, ligaments and "
            "joint compressive stiffness.",
            "Numerical agreement with the independent geometry, Thelen muscle-force, "
            "recruitment KKT, multibody moment and Newton-Euler joint-reaction oracles is "
            "numerical verification only, not empirical validation; no publicly licensed "
            "measured EMG, muscle-force or joint-reaction comparator is included.",
        ],
    }


def _muscle_crosses_joint(spec: MuscleSpec, coordinate: str) -> bool:
    """Whether the muscle's two path points lie on different sides of the named joint."""
    depth = {"ground": 0, "thigh": 1, "shank": 2, "foot": 3}
    joint_depth = {"hip_flexion": 1, "knee_flexion": 2, "ankle_dorsiflexion": 3}[coordinate]
    first = depth[spec.origin_body]
    second = depth[spec.insertion_body]
    return (first < joint_depth <= second) or (second < joint_depth <= first)
