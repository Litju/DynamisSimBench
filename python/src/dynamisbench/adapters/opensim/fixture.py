"""Declared planar leg fixture for the RES-1006 OpenSim scaling/IK adapter.

Pure Python; no engine import. Every geometric, marker, scaling-measurement, coordinate and
synthetic motion value the OpenSim model and the checked-in marker recordings are generated
from is stated here once, so the model, the recordings, the metadata asset and the
independent tests agree by construction rather than by a duplicated constant.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Final

__all__ = [
    "BODY_NAMES",
    "COORDINATES",
    "COORDINATE_NAMES",
    "DURATION_S",
    "GRAVITY_M_S2",
    "IK_TRC_FILE",
    "MARKERS",
    "MARKER_NAMES",
    "MEASUREMENTS",
    "METADATA_FILE",
    "MODEL_FILE",
    "MODEL_NAME",
    "ROWS",
    "SAMPLE_PERIOD_S",
    "STATIC_POSE_RAD",
    "STATIC_TIMES_S",
    "STATIC_TRC_FILE",
    "SUBJECT_SCALE_FACTORS",
    "TIMES_S",
    "BodySpec",
    "CoordinateSpec",
    "MarkerSpec",
    "MeasurementSpec",
    "metadata_object",
    "true_coordinates",
]

MODEL_NAME: Final = "planar_leg"
MODEL_FILE: Final = "planar_leg.osim"
STATIC_TRC_FILE: Final = "static_scaling.trc"
IK_TRC_FILE: Final = "ik_trial.trc"
METADATA_FILE: Final = "subject_metadata.json"

GRAVITY_M_S2: Final = 9.80665
SAMPLE_PERIOD_S: Final = 0.01
DURATION_S: Final = 2.0
ROWS: Final = 201
TIMES_S: Final = tuple(round(index * SAMPLE_PERIOD_S, 6) for index in range(ROWS))
STATIC_TIMES_S: Final = (0.0, 0.5, 1.0)


@dataclass(frozen=True, slots=True)
class CoordinateSpec:
    """One PinJoint coordinate about the model's z axis."""

    name: str
    joint: str
    range_deg: tuple[float, float]
    default_rad: float


@dataclass(frozen=True, slots=True)
class BodySpec:
    """One rigid segment and its offset from the parent frame."""

    name: str
    mass_kg: float
    com_m: tuple[float, float, float]
    inertia_kg_m2: tuple[float, float, float]
    parent: str
    parent_offset_m: tuple[float, float, float]
    coordinate: CoordinateSpec


@dataclass(frozen=True, slots=True)
class MarkerSpec:
    """One marker attached to a segment frame."""

    name: str
    body: str
    position_m: tuple[float, float, float]
    weight: float | str


@dataclass(frozen=True, slots=True)
class MeasurementSpec:
    """One OpenSim ScaleTool marker-pair measurement for a body scale."""

    name: str
    marker_a: str
    marker_b: str
    body: str


COORDINATES: Final = (
    CoordinateSpec("hip_flexion", "thigh_joint", (-30.0, 120.0), 0.0),
    CoordinateSpec("knee_flexion", "shank_joint", (-150.0, 5.0), 0.0),
    CoordinateSpec("ankle_dorsiflexion", "foot_joint", (-40.0, 40.0), 0.0),
)
BODY_SPECS: Final = (
    BodySpec(
        "thigh",
        8.0,
        (0.0, -0.2, 0.0),
        (0.1, 0.02, 0.1),
        "ground",
        (0.0, 0.9, 0.0),
        COORDINATES[0],
    ),
    BodySpec(
        "shank",
        4.0,
        (0.0, -0.2, 0.0),
        (0.05, 0.01, 0.05),
        "thigh",
        (0.0, -0.4, 0.0),
        COORDINATES[1],
    ),
    BodySpec(
        "foot",
        1.0,
        (0.05, -0.02, 0.0),
        (0.005, 0.002, 0.005),
        "shank",
        (0.0, -0.4, 0.0),
        COORDINATES[2],
    ),
)
BODY_NAMES: Final = tuple(spec.name for spec in BODY_SPECS)
COORDINATE_NAMES: Final = tuple(spec.name for spec in COORDINATES)

MARKERS: Final = (
    MarkerSpec("hip", "thigh", (0.0, 0.0, 0.05), "hip-marker-weight"),
    MarkerSpec("knee_prox", "thigh", (0.0, -0.4, 0.05), 1.0),
    MarkerSpec("thigh_mid", "thigh", (0.0, -0.2, 0.05), 1.0),
    MarkerSpec("knee_dist", "shank", (0.0, 0.0, 0.05), 1.0),
    MarkerSpec("ankle", "shank", (0.0, -0.4, 0.05), 1.0),
    MarkerSpec("shank_mid", "shank", (0.0, -0.2, 0.05), 1.0),
    MarkerSpec("toe", "foot", (0.1, 0.0, 0.02), 1.0),
    MarkerSpec("heel", "foot", (-0.03, 0.0, 0.02), 1.0),
)
MARKER_NAMES: Final = tuple(spec.name for spec in MARKERS)

MEASUREMENTS: Final = (
    MeasurementSpec("thigh_length", "hip", "knee_prox", "thigh"),
    MeasurementSpec("shank_length", "knee_dist", "ankle", "shank"),
    MeasurementSpec("foot_length", "heel", "toe", "foot"),
)

SUBJECT_SCALE_FACTORS: Final[dict[str, tuple[float, float, float]]] = {
    "thigh": (1.10, 1.10, 1.10),
    "shank": (1.06, 1.06, 1.06),
    "foot": (0.95, 0.95, 0.95),
}

STATIC_POSE_RAD: Final[dict[str, float]] = {
    "hip_flexion": math.radians(10.0),
    "knee_flexion": math.radians(-30.0),
    "ankle_dorsiflexion": math.radians(5.0),
}


def true_coordinates(time_s: float) -> dict[str, float]:
    """The synthetic subject's smooth planar coordinate trajectory, in radians.

    The knee coordinate remains negative (OpenSim flexion sign) and the ankle positive
    (dorsiflexion sign) over the declared 2 s trial, inside every coordinate range.
    """
    phase = 2.0 * math.pi * 0.5 * time_s
    hip = math.radians(20.0 + 30.0 * math.sin(phase))
    knee = -math.radians(40.0 + 30.0 * (0.5 - 0.5 * math.cos(phase)))
    ankle = math.radians(10.0 * math.sin(phase + 0.5))
    return {
        "hip_flexion": hip,
        "knee_flexion": knee,
        "ankle_dorsiflexion": ankle,
    }


def metadata_object() -> dict[str, Any]:
    """The admitted subject/model metadata asset, as a canonical JSON object."""
    return {
        "schema": "dynamisbench.opensim.subject-metadata/1",
        "subject_id": "synthetic-subject-scale-1",
        "modality": "synthetic optical marker trajectories generated from the declared "
        "planar subject model; not recorded human motion",
        "rights": "Authored synthetic fixture for DynamisSimBench RES-1006; no human, "
        "clinical or third-party data; no third-party redistribution restriction",
        "units": {
            "length": "m",
            "mass": "kg",
            "time": "s",
            "angle": "1 (SI radian in canonical and stored native samples)",
        },
        "frames": {
            "opensim_ground": "right-handed x forward, y up, z right; gravity -y",
            "frictionless_floor": "not modelled; no contacts admitted",
            "canonical_world": "right-handed x anterior, y left, z up; gravity -z",
        },
        "synchronization": {
            "sample_rate_hz": 100.0,
            "sample_period_s": SAMPLE_PERIOD_S,
            "time_origin": "first sample t = 0.0; time basis relative_to_start",
            "static_time_range_s": [0.0, 1.0],
            "static_frames": len(STATIC_TIMES_S),
            "ik_time_range_s": [0.0, DURATION_S],
            "ik_frames": ROWS,
            "marker_file_units": "m",
            "mot_native_angle_unit": "deg",
            "canonical_angle_unit": "rad",
        },
        "coordinate_mapping": [
            {
                "coordinate": "hip_flexion",
                "canonical_quantity": "q.opensim.hip-flexion",
                "sign_transform": "identity",
                "frame": "joint-hinge",
                "axis": "z",
                "zero_pose": "declared anatomical zero posture",
                "unit": "1",
            },
            {
                "coordinate": "knee_flexion",
                "canonical_quantity": "q.opensim.knee-flexion",
                "sign_transform": "negate",
                "frame": "joint-hinge",
                "axis": "z",
                "zero_pose": "declared anatomical zero posture",
                "unit": "1",
            },
            {
                "coordinate": "ankle_dorsiflexion",
                "canonical_quantity": "q.opensim.ankle-dorsiflexion",
                "sign_transform": "identity",
                "frame": "joint-hinge",
                "axis": "z",
                "zero_pose": "declared anatomical zero posture",
                "unit": "1",
            },
        ],
        "markers": [
            {
                "name": spec.name,
                "body": spec.body,
                "local_position_m": list(spec.position_m),
                "weight": spec.weight,
            }
            for spec in MARKERS
        ],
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
            "subject_scale_factors": {
                body: list(factors) for body, factors in SUBJECT_SCALE_FACTORS.items()
            },
            "total_mass_kg": sum(spec.mass_kg for spec in BODY_SPECS),
        },
        "external_loads": {
            "admitted": False,
            "declared": "gravity only; no external force, load or contact model is admitted "
            "by this realization",
        },
        "scaling": {
            "method": "OpenSim ScaleTool measurement-based marker-pair distances",
            "time_range_s": [0.0, 1.0],
            "preserve_mass_distribution": True,
            "measurements": [
                {
                    "name": spec.name,
                    "markers": [spec.marker_a, spec.marker_b],
                    "body": spec.body,
                    "axes": "X Y Z",
                }
                for spec in MEASUREMENTS
            ],
            "expected_scale_factors": {
                body: list(factors) for body, factors in SUBJECT_SCALE_FACTORS.items()
            },
        },
        "ik": {
            "solver": "OpenSim InverseKinematicsTool weighted least squares",
            "nominal_accuracy": 1e-5,
            "marker_weights": {spec.name: spec.weight for spec in MARKERS},
        },
        "fit_criteria": {
            "scaling_pair_error_max_m": 0.001,
            "ik_marker_rms_max_m": 0.01,
            "ik_marker_max_max_m": 0.02,
            "scale_factor_error_max": 1e-5,
        },
        "missingness": {
            "policy": "none admitted; every required marker must be finite at every frame",
            "missing_marker_column": "refused",
            "nonfinite_value": "refused",
            "duplicate_or_nonmonotonic_time": "refused",
            "unknown_marker": "refused",
        },
        "uncertainty": {
            "characterization": "synthetic noise-free fixture; only numerical solver and "
            "residual tolerance apply; no measurement uncertainty is claimed",
        },
        "limitations": [
            "Synthetic planar three-segment model in the sagittal plane; not a human model.",
            "No contacts, muscles, actuators, external loads or dynamics are admitted.",
            "Numerical qualification of scaling and inverse kinematics only; no empirical, "
            "clinical or subject-specific validity claim.",
        ],
    }
