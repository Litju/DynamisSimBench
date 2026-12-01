"""The native output of the squat worker: file names, table columns and the run record schema.

Engine-free and NumPy-free: the worker writes these files and the engine-independent
normalizer reads them, so both take the names from here and can never disagree about a
column. Native means *in the engine's own terms*: SI units, MuJoCo's world frame, the model's
joint, body and contact names, and the raw state vectors. Canonical quantities are derived from
these by :mod:`dynamisbench.normalization` according to the realization's declared mappings.

Files (all under ``native/`` of the run bundle, listed with their digests in ``index.json``):

``samples.parquet``
    One row per synchronized 10 ms snapshot: ``t`` then the named channels below.
``state.parquet``
    The raw MuJoCo state at the same instants: ``t``, ``qpos.<i>``, ``qvel.<i>``, ``act.<i>``.
``record.json``
    The run record: configuration, plan, commanded events, summary, extrema, work ledger,
    in-worker qualification checks, completion, trajectory hash and the compiled model as run.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

__all__ = [
    "COMMANDED_PHASES",
    "MODEL_FILE",
    "NATIVE_FILES",
    "RECORD_FILE",
    "RECORD_SCHEMA",
    "SAMPLES_FILE",
    "STATE_FILE",
    "sample_columns",
    "state_columns",
]

SAMPLES_FILE: Final = "samples.parquet"
STATE_FILE: Final = "state.parquet"
RECORD_FILE: Final = "record.json"
MODEL_FILE: Final = "model.json"
NATIVE_FILES: Final = (MODEL_FILE, RECORD_FILE, SAMPLES_FILE, STATE_FILE)
RECORD_SCHEMA: Final = "dynamisbench.mujoco.squat.native-record/1"

COMMANDED_PHASES: Final = ("standing", "descent", "bottom", "ascent", "return")
"""The commanded phases, in the order of their codes in ``phase.commanded``."""


def sample_columns(
    joints: Sequence[str], bodies: Sequence[str], points: Sequence[str]
) -> tuple[str, ...]:
    """Every column of ``samples.parquet`` after ``t``, in file order."""
    columns: list[str] = []
    for joint in joints:
        columns += [
            f"joint.{joint}.angle",
            f"joint.{joint}.velocity",
            f"joint.{joint}.reference",
            f"joint.{joint}.torque",
        ]
    for body in bodies:
        columns += [f"body.{body}.position.{axis}" for axis in "xyz"]
        columns += [f"body.{body}.quaternion.{axis}" for axis in "wxyz"]
    for prefix in ("com.position", "com.velocity", "bar.position", "bar.velocity"):
        columns += [f"{prefix}.{axis}" for axis in "xyz"]
    columns += ["bar.tilt"]
    for side in ("left", "right"):
        columns += [f"grf.{side}.{axis}" for axis in "xyz"]
    columns += ["plan.vertical_grf"]
    for which in ("both", "left", "right"):
        columns += [f"cop.{which}.{axis}" for axis in "xy"]
    for point in points:
        columns += [
            f"contact.{point}.normal",
            f"contact.{point}.tangential",
            f"contact.{point}.position.x",
            f"contact.{point}.position.y",
        ]
    columns += [
        "margin.cop",
        "margin.xcom",
        "actuator.power",
        "actuator.activation_peak",
        "shelf.force",
        "trunk.inclination",
        "pelvis.height",
        "intent.depth",
        "phase.commanded",
    ]
    return tuple(columns)


def state_columns(nq: int, nv: int, na: int) -> tuple[str, ...]:
    """Every column of ``state.parquet`` after ``t``."""
    return (
        *(f"qpos.{i}" for i in range(nq)),
        *(f"qvel.{i}" for i in range(nv)),
        *(f"act.{i}" for i in range(na)),
    )
