"""Declared planar-leg measured-motion inverse-dynamics fixture for RES-1007.

Pure Python; no engine import. The model geometry, joint coordinates, synthetic kinematic
trajectory, synchronized synthetic ground-reaction force/moment/CoP functions, method
versions and criteria are stated once here. The generated assets, the OpenSim worker, the
pure-Python analytical oracle, the pipeline verification and the tests all derive from this
declaration.
"""

from __future__ import annotations

import math
from typing import Any, Final

from dynamisbench.adapters.opensim import fixture as base_fixture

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
    "GRAVITY_M_S2",
    "KINEMATICS_FILE",
    "MARKERS",
    "MARKER_NAMES",
    "METADATA_FILE",
    "MODEL_FILE",
    "MODEL_NAME",
    "ROWS",
    "SAMPLE_PERIOD_S",
    "TIMES_S",
    "external_load",
    "metadata_object",
    "true_coordinates",
]

MODEL_NAME: Final = base_fixture.MODEL_NAME
MODEL_FILE: Final = base_fixture.MODEL_FILE
KINEMATICS_FILE: Final = "id_kinematics.mot"
EXTERNAL_LOADS_FILE: Final = "id_external_loads.mot"
EXTERNAL_LOADS_XML_FILE: Final = "id_external_loads.xml"
METADATA_FILE: Final = "id_subject_metadata.json"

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

ACTIVE_EXTERNAL_FORCE_NAME: Final = "ground_force"
EXTERNAL_LOAD_APPLIED_BODY: Final = "foot"
EXTERNAL_LOAD_FORCE_EXPRESSED_IN: Final = "ground"
EXTERNAL_LOAD_POINT_EXPRESSED_IN: Final = "ground"
EXTERNAL_LOAD_FORCE_IDENTIFIER: Final = "ground_force_v"
EXTERNAL_LOAD_POINT_IDENTIFIER: Final = "ground_force_p"
EXTERNAL_LOAD_TORQUE_IDENTIFIER: Final = "ground_torque_"

EXTERNAL_FORCE_COLUMNS: Final = (
    "ground_force_vx",
    "ground_force_vy",
    "ground_force_vz",
    "ground_force_px",
    "ground_force_py",
    "ground_force_pz",
    "ground_torque_x",
    "ground_torque_y",
    "ground_torque_z",
)
EXTERNAL_LOAD_UNITS: Final = {
    "force": "N",
    "point": "m",
    "torque": "N*m",
    "time": "s",
}

DIFFERENTIATION_METHOD: Final = "uniform-fourth-order-finite-difference"
DIFFERENTIATION_METHOD_VERSION: Final = "1.0.0"
FILTER_POLICY: Final = "none"
CALIBRATION_METHOD: Final = "identity-declared-si-input"
CALIBRATION_METHOD_VERSION: Final = "1.0.0"


def true_coordinates(time_s: float) -> dict[str, float]:
    """The synthetic smooth planar coordinate trajectory, in radians."""
    return base_fixture.true_coordinates(time_s)


def external_load(time_s: float) -> dict[str, float]:
    """The declared synthetic ground-reaction force, CoP and free moment, in SI units.

    The force and CoP are expressed in the OpenSim ground frame (x forward, y up, z
    right); positive ``force_y`` is an upward force applied to the foot, and positive
    ``torque_z`` is right-handed about +z. The waveform is an authored synthetic trial,
    not measured human data.
    """
    phase = 2.0 * math.pi * 0.5 * time_s
    return {
        "force_x": 18.0 * math.sin(phase + 0.20),
        "force_y": 130.0 + 20.0 * math.sin(phase),
        "force_z": 0.0,
        "cop_x": 0.045 + 0.012 * math.sin(phase + 0.80),
        "cop_y": 0.0,
        "cop_z": 0.0,
        "torque_x": 0.0,
        "torque_y": 0.0,
        "torque_z": 1.5 * math.sin(phase + 0.40),
    }


def metadata_object() -> dict[str, Any]:
    """The admitted inverse-dynamics fixture metadata, as a canonical JSON object."""
    return {
        "schema": "dynamisbench.opensim.inverse-dynamics.subject-metadata/1",
        "subject_id": "synthetic-subject-id-1",
        "modality": (
            "synthetic planar kinematic trial and synchronized synthetic ground-reaction "
            "force, moment and centre-of-pressure waveforms generated from declared smooth "
            "functions; not recorded human motion and not measured force-plate data"
        ),
        "rights": (
            "Authored synthetic fixture for DynamisSimBench RES-1007; no human, clinical or "
            "third-party data; no third-party redistribution restriction"
        ),
        "units": {
            "length": "m",
            "mass": "kg",
            "time": "s",
            "angle": "1 (SI radian in stored/effective kinematics; degrees are converted "
            "only when the kinematics .mot header declares inDegrees=yes)",
            "force": "N",
            "moment": "N*m",
            "energy": "J",
            "power": "W",
        },
        "frames": {
            "opensim_ground": "right-handed x forward, y up, z right; gravity -y",
            "canonical_world": "right-handed x anterior, y left, z up; gravity -z",
            "joint_hinge": "each PinJoint rotates about the z axis in its parent frame",
            "external_load_expression": "ground",
        },
        "synchronization": {
            "sample_rate_hz": 100.0,
            "sample_period_s": SAMPLE_PERIOD_S,
            "time_origin": "first sample t = 0.0; time basis relative_to_start",
            "trial_time_range_s": [0.0, DURATION_S],
            "frames": ROWS,
            "kinematics_external_loads_time_error_max_s": 1e-9,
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
                "applied; a non-identity calibration declaration is refused."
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
                "canonical_quantity": "q.opensim.hip-flexion",
                "canonical_moment_quantity": "q.opensim.id-hip-flexion-moment",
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
                "canonical_quantity": "q.opensim.knee-flexion",
                "canonical_moment_quantity": "q.opensim.id-knee-flexion-moment",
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
                "canonical_quantity": "q.opensim.ankle-dorsiflexion",
                "canonical_moment_quantity": "q.opensim.id-ankle-dorsiflexion-moment",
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
            "configuration_parameter": {
                "factor_id": "f.opensim.id-cop-offset-x",
                "parameter": "cop-offset-x",
                "meaning": "explicit sensitivity x-offset added to the declared CoP before "
                "load application; nominal 0 m; the input artifact bytes are preserved and "
                "the applied offset is recorded in configuration",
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
        "solver": {
            "engine": "opensim",
            "engine_version": "4.6.0",
            "solver": "OpenSim InverseDynamicsSolver",
            "applied_loads": "model gravity plus one ExternalForce on the foot connected "
            "to the validated external-load Storage data source",
            "returned_quantity": "net generalized joint moments conjugate to the three "
            "PinJoint coordinates, in N*m, with OpenSim coordinate signs",
            "precision": "float64",
            "claim_boundary": "net generalized joint moments only; not muscle forces, not "
            "joint contact loads and not individual biological estimates",
        },
        "fit_criteria": {
            "moment_residual_max_nm": 0.001,
            "synchronization_time_error_max_s": 1e-9,
            "kinetic_energy_residual_max_j": 1e-6,
        },
        "uncertainty": {
            "characterization": (
                "synthetic noise-free fixture; only numerical solver residual and declared "
                "finite-difference truncation/assessment residuals apply; no measurement "
                "uncertainty and no empirical validity claimed"
            ),
            "moment_verification_tolerance_nm": 0.001,
            "synchronization_tolerance_s": 1e-9,
            "kinetic_energy_tolerance_j": 1e-6,
        },
        "limitations": [
            "Synthetic planar three-segment model in the sagittal plane; not a human model "
            "and not measured human motion or measured force-plate data.",
            "Three ideal PinJoints about z with fixed ground; no contacts, muscles, "
            "actuators, joint reaction/contact loads or individual muscle estimates.",
            "External loads are one declared synthetic ground reaction force/moment/CoP "
            "assigned to the foot; no other external load, contact model or inferred force "
            "is admitted.",
            "Numerical qualification of net generalized joint moments only; no empirical, "
            "clinical or subject-specific validity claim.",
            "No publicly licensed measured motion/force comparator compatible with this "
            "bounded planar model subset is included; the independent analytical multibody "
            "oracle and OpenSim solver agreement are numerical verification, not empirical "
            "validation.",
        ],
    }
