"""Native replay views of a verified squat run for the existing Laboratory.

The playback frames, phase spans and recording summary come from the sealed native
``samples.parquet`` and ``record.json`` of the verified execution bundle. The RES-569
canonical series is deliberately a one-quantity slice; the Laboratory's display channels are
therefore native channels (converted to the packaged Laboratory's display units and names)
and are labelled as such by the recording claim. Nothing here invents a measurement or
re-grids a sample.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from dynamisbench.adapters.mujoco.squat import case, native
from dynamisbench.normalization.canonical import NormalizationError, read_native_columns

__all__ = ["ReplayData", "frame_columns", "replay_from_native"]

_DEG: Final = 180.0 / math.pi


@dataclass(frozen=True, slots=True)
class ReplayData:
    """The native replay columns and commanded phase spans of one verified run."""

    t: tuple[float, ...]
    groups: dict[str, dict[str, tuple[float, ...]]]
    phase_spans: tuple[dict[str, Any], ...]


def _deg(values: tuple[float, ...]) -> tuple[float, ...]:
    return tuple(value * _DEG for value in values)


def replay_from_native(record: Mapping[str, Any], samples_bytes: bytes) -> ReplayData:
    """Read the sealed native tables once and build the Laboratory's three frame groups."""
    joints = tuple(record.get("joint_names") or case.JOINT_NAMES)
    bodies = tuple(record.get("body_names") or case.BODY_NAMES)
    points = tuple(record.get("contact_points") or case.CONTACT_POINTS)
    columns = native.sample_columns(joints, bodies, points)
    try:
        table = read_native_columns(samples_bytes, columns=("t", *columns))
    except NormalizationError as error:
        raise NormalizationError(f"the native replay table is unreadable: {error}") from error

    def values(name: str) -> tuple[float, ...]:
        return table.columns[name]

    def scaled(name: str, factor: float) -> tuple[float, ...]:
        return tuple(value * factor for value in values(name))

    pose: dict[str, tuple[float, ...]] = {}
    for body in bodies:
        for axis in "xyz":
            pose[f"{body}.p{axis}"] = values(f"body.{body}.position.{axis}")
        for axis in "wxyz":
            pose[f"{body}.q{axis}"] = values(f"body.{body}.quaternion.{axis}")

    kinematics: dict[str, tuple[float, ...]] = {}
    for joint in joints:
        kinematics[f"{joint}.angle_deg"] = scaled(f"joint.{joint}.angle", _DEG)
        kinematics[f"{joint}.reference_deg"] = scaled(f"joint.{joint}.reference", _DEG)
        kinematics[f"{joint}.velocity_deg_s"] = scaled(f"joint.{joint}.velocity", _DEG)
    for axis in "xyz":
        kinematics[f"com.{axis}"] = values(f"com.position.{axis}")
        kinematics[f"com_v.{axis}"] = values(f"com.velocity.{axis}")
        kinematics[f"bar.{axis}"] = values(f"bar.position.{axis}")
        kinematics[f"bar_v.{axis}"] = values(f"bar.velocity.{axis}")
    kinematics["bar_tilt_deg"] = scaled("bar.tilt", _DEG)
    kinematics["trunk_inclination_deg"] = scaled("trunk.inclination", _DEG)
    kinematics["pelvis_height_m"] = values("pelvis.height")
    kinematics["depth_intent_deg"] = scaled("intent.depth", _DEG)
    kinematics["phase_code"] = values("phase.commanded")

    threshold = float(record.get("loaded_threshold_n", 5.0))
    heel_points = {
        side: tuple(point for point in points if point.startswith(f"{side}_") and "heel" in point)
        for side in ("l", "r")
    }
    foot_points = {
        side: tuple(point for point in points if point.startswith(f"{side}_"))
        for side in ("l", "r")
    }
    loads = {point: values(f"contact.{point}.normal") for point in points}
    count = len(table.t)
    loaded_contacts = tuple(
        float(sum(1 for point in points if loads[point][index] > threshold))
        for index in range(count)
    )
    heel_share: list[float] = []
    for index in range(count):
        shares: list[float] = []
        for side in ("l", "r"):
            total = sum(loads[point][index] for point in foot_points[side])
            heel = sum(loads[point][index] for point in heel_points[side])
            shares.append(heel / total if total > 1e-9 else 0.0)
        heel_share.append(min(shares))

    kinetics: dict[str, tuple[float, ...]] = {}
    for joint in joints:
        kinetics[f"{joint}.torque_nm"] = values(f"joint.{joint}.torque")
    for side in ("left", "right"):
        for axis in "xyz":
            kinetics[f"grf_{side}.{axis}"] = values(f"grf.{side}.{axis}")
    for axis in "xy":
        kinetics[f"cop.{axis}"] = values(f"cop.both.{axis}")
    for side in ("left", "right"):
        for axis in "xy":
            kinetics[f"cop_{side}.{axis}"] = values(f"cop.{side}.{axis}")
    for point in points:
        kinetics[f"contact.{point}.normal_n"] = loads[point]
        kinetics[f"contact.{point}.x"] = values(f"contact.{point}.position.x")
        kinetics[f"contact.{point}.y"] = values(f"contact.{point}.position.y")
    kinetics["grf_planned_vertical_n"] = values("plan.vertical_grf")
    kinetics["cop_margin_m"] = values("margin.cop")
    kinetics["xcom_margin_m"] = values("margin.xcom")
    kinetics["actuator_power_w"] = values("actuator.power")
    kinetics["shelf_force_n"] = values("shelf.force")
    kinetics["activation_max"] = values("actuator.activation_peak")
    kinetics["heel_load_fraction"] = tuple(heel_share)
    kinetics["loaded_contacts"] = loaded_contacts

    codes = values("phase.commanded")
    phases: list[dict[str, Any]] = []
    start = 0
    for index in range(1, count + 1):
        if index == count or codes[index] != codes[start]:
            code = int(round(codes[start]))
            phase = (
                native.COMMANDED_PHASES[code]
                if 0 <= code < len(native.COMMANDED_PHASES)
                else "unknown"
            )
            phases.append(
                {
                    "phase": phase,
                    "start_s": round(table.t[start], 9),
                    "end_s": round(table.t[index - 1], 9),
                }
            )
            start = index

    return ReplayData(
        t=table.t,
        groups={
            "pose": {name: pose[name] for name in sorted(pose)},
            "kinematics": {name: kinematics[name] for name in sorted(kinematics)},
            "kinetics": {name: kinetics[name] for name in sorted(kinetics)},
        },
        phase_spans=tuple(phases),
    )


def frame_columns(replay: ReplayData, group: str) -> list[tuple[str, list[float]]]:
    """One frame group as the Arrow encoder expects it: ``t`` first, then catalogued columns."""
    columns = replay.groups.get(group)
    if columns is None:
        raise KeyError(group)
    return [("t", list(replay.t)), *((name, list(columns[name])) for name in columns)]
