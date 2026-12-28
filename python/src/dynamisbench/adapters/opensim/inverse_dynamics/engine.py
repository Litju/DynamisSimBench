"""Engine-facing OpenSim 4.6 inverse-dynamics module for RES-1007.

This is the only module in the inverse-dynamics adapter that imports OpenSim. It is
imported only by the isolated worker (and by the offline fixture generator running in the
same isolated worker environment), never by the application runtime (ADR-001, ADR-018).

It validates the materialized model, kinematics, ExternalLoads XML and force/moment/CoP
table, applies the declared CoP x-offset, differentiates the kinematics with the declared
uniform-grid fourth-order method, runs OpenSim's real InverseDynamicsSolver with model
gravity and one connected ExternalForce, and writes native output columns including the
independent pure-Python analytical moments and residuals.
"""

from __future__ import annotations

import functools
import math
import os
import sys
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

# OpenSim's Linux package __init__ prepends its bundled folder to PATH and LD_LIBRARY_PATH;
# sanitized protected-worker environments omit PATH, so seed a bounded default first.
os.environ.setdefault(
    "PATH",
    r"C:\Windows\System32" if os.name == "nt" else "/usr/local/bin:/usr/bin:/bin",
)

import opensim as osim

from dynamisbench.adapters.opensim import contract as base_contract
from dynamisbench.adapters.opensim import model_subset
from dynamisbench.adapters.opensim.inverse_dynamics import analytic, fixture, motion

osim.Logger.setLevel(osim.Logger.Level_Off)

__all__ = [
    "EngineResult",
    "generate_assets",
    "opensim_version",
    "run_inverse_dynamics",
]

_MAX_TOOL_FILE_BYTES: Final = 4 * 1024 * 1024


@contextmanager
def _silent_native_stdout():
    """Send native C++ stdout to bounded stderr without opening a device path."""
    sys.stdout.flush()
    saved = os.dup(1)
    try:
        os.dup2(2, 1)
        yield
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)


def _silence_native_stdout(function: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with _silent_native_stdout():
            return function(*args, **kwargs)

    return wrapper


def opensim_version() -> str:
    """Return the normalized major.minor.patch release of the running native library."""
    text = str(osim.GetVersionAndDate())
    if "4.6" not in text:
        raise base_contract.OpenSimEngineError("the OpenSim library is not release 4.6")
    return "4.6.0"


@dataclass(frozen=True, slots=True)
class EngineResult:
    """The bounded native result of one synchronized inverse-dynamics execution."""

    columns: Mapping[str, tuple[float, ...]]
    rows: int
    kinematics_in_degrees: bool
    kinematics_converted_to_radians: bool
    applied_cop_offset_x_m: float
    max_moment_residual_nm: float
    max_synchronization_time_error_s: float
    kinetic_energy_max_j: float


def _external_columns_for_fixture() -> dict[str, tuple[float, ...]]:
    frames = [fixture.external_load(time_s) for time_s in fixture.TIMES_S]
    return {
        "ground_force_vx": tuple(frame["force_x"] for frame in frames),
        "ground_force_vy": tuple(frame["force_y"] for frame in frames),
        "ground_force_vz": tuple(frame["force_z"] for frame in frames),
        "ground_force_px": tuple(frame["cop_x"] for frame in frames),
        "ground_force_py": tuple(frame["cop_y"] for frame in frames),
        "ground_force_pz": tuple(frame["cop_z"] for frame in frames),
        "ground_torque_x": tuple(frame["torque_x"] for frame in frames),
        "ground_torque_y": tuple(frame["torque_y"] for frame in frames),
        "ground_torque_z": tuple(frame["torque_z"] for frame in frames),
    }


def _inverse_dynamics_model_bytes() -> bytes:
    """Return the reviewed model bytes with an ID-specific XML provenance comment."""
    source = base_contract.model_bytes()
    anchor = b'<Model name="planar_leg">'
    if anchor not in source:
        raise base_contract.OpenSimModelError("the reviewed planar-leg model has no Model anchor")
    comment = (
        b"\n\t\t<!-- RES-1007 inverse-dynamics fixture copy; semantics identical to the "
        b"reviewed planar-leg model. -->"
    )
    return source.replace(anchor, anchor + comment, 1)


def generate_assets(scratch: Path) -> dict[str, bytes]:
    """Generate the deterministic five-asset RES-1007 fixture."""
    scratch.mkdir(parents=True, exist_ok=True)
    from dynamisbench.identity import canonical_semantic_bytes

    coordinates = {
        name: tuple(fixture.true_coordinates(time_s)[name] for time_s in fixture.TIMES_S)
        for name in fixture.COORDINATE_NAMES
    }
    return {
        fixture.MODEL_FILE: _inverse_dynamics_model_bytes(),
        fixture.KINEMATICS_FILE: motion.write_kinematics_mot_bytes(
            filename=fixture.KINEMATICS_FILE,
            times=fixture.TIMES_S,
            coordinates=coordinates,
            in_degrees=False,
        ),
        fixture.EXTERNAL_LOADS_FILE: motion.write_external_loads_mot_bytes(
            filename=fixture.EXTERNAL_LOADS_FILE,
            times=fixture.TIMES_S,
            columns=_external_columns_for_fixture(),
        ),
        fixture.EXTERNAL_LOADS_XML_FILE: motion.write_external_loads_xml_bytes(),
        fixture.METADATA_FILE: canonical_semantic_bytes(fixture.metadata_object()),
    }


@_silence_native_stdout
def run_inverse_dynamics(
    *,
    model_bytes: bytes,
    assets: Mapping[str, bytes],
    cop_offset_x_m: float,
    scratch: Path,
) -> EngineResult:
    """Run real OpenSim inverse dynamics on the admitted synchronized fixture."""
    model_subset.validate_model_xml(model_bytes)
    if not math.isfinite(cop_offset_x_m):
        raise base_contract.OpenSimEngineError("the CoP x-offset is not finite")
    metadata_bytes = assets.get(fixture.METADATA_FILE)
    if metadata_bytes is None:
        raise base_contract.OpenSimEngineError("the materialized metadata asset is absent")
    from dynamisbench.identity import canonical_semantic_bytes

    try:
        import json

        metadata = json.loads(metadata_bytes)
    except (ValueError, UnicodeDecodeError) as error:
        raise base_contract.OpenSimEngineError("the metadata asset is not JSON") from error
    if (
        metadata != fixture.metadata_object()
        or canonical_semantic_bytes(fixture.metadata_object()) != metadata_bytes
    ):
        raise base_contract.OpenSimEngineError(
            "the subject metadata is not the declared fixture metadata"
        )
    kinematics_bytes = assets.get(fixture.KINEMATICS_FILE)
    external_loads_bytes = assets.get(fixture.EXTERNAL_LOADS_FILE)
    external_loads_xml_bytes = assets.get(fixture.EXTERNAL_LOADS_XML_FILE)
    if kinematics_bytes is None or external_loads_bytes is None or external_loads_xml_bytes is None:
        raise base_contract.OpenSimEngineError("a materialized inverse-dynamics asset is absent")
    try:
        kinematics = motion.parse_kinematics_mot(kinematics_bytes)
        external_xml = motion.parse_external_loads_xml(external_loads_xml_bytes)
        external_data = motion.parse_external_loads_mot(
            external_loads_bytes, expected_datafile=external_xml.datafile
        )
    except motion.MotionError as error:
        raise base_contract.OpenSimEngineError(
            f"the inverse-dynamics input is refused: {error}"
        ) from error
    synchronization_error = max(
        abs(left - right) for left, right in zip(kinematics.times, external_data.times, strict=True)
    )
    loads = motion.load_frames(external_data, cop_offset_x_m=cop_offset_x_m)
    analyzed = analytic.evaluate_series(kinematics.times, kinematics.coordinates, loads)

    work = scratch / "inverse-dynamics-work"
    if work.exists():
        raise base_contract.OpenSimEngineError("the OpenSim working directory already exists")
    work.mkdir(parents=True)
    (work / fixture.MODEL_FILE).write_bytes(model_bytes)
    effective_columns = {name: tuple(values) for name, values in external_data.columns.items()}
    effective_columns["ground_force_px"] = tuple(
        value + cop_offset_x_m for value in external_data.columns["ground_force_px"]
    )
    (work / fixture.EXTERNAL_LOADS_FILE).write_bytes(
        motion.write_external_loads_mot_bytes(
            filename=fixture.EXTERNAL_LOADS_FILE,
            times=external_data.times,
            columns=effective_columns,
        )
    )
    previous = Path.cwd()
    os.chdir(work)
    try:
        try:
            model = osim.Model(str(work / fixture.MODEL_FILE))
            storage = osim.Storage(str(work / fixture.EXTERNAL_LOADS_FILE))
            force = osim.ExternalForce()
            force.setName(external_xml.name)
            force.setAppliedToBodyName(external_xml.applied_to_body)
            force.setForceExpressedInBodyName(external_xml.force_expressed_in_body)
            force.setPointExpressedInBodyName(external_xml.point_expressed_in_body)
            force.setForceIdentifier(external_xml.force_identifier)
            force.setPointIdentifier(external_xml.point_identifier)
            force.setTorqueIdentifier(external_xml.torque_identifier)
            force.setDataSource(storage)
            model.addForce(force)
            model.finalizeFromProperties()
            model.finalizeConnections()
            state = model.initSystem()
            solver = osim.InverseDynamicsSolver(model)
        except Exception as error:  # noqa: BLE001 - engine failure is a bounded refusal
            raise base_contract.OpenSimEngineError(
                f"OpenSim inverse-dynamics setup failed: {type(error).__name__}"
            ) from error

        moments: list[tuple[float, float, float]] = []
        origins: dict[str, list[tuple[float, float, float]]] = {
            body: [] for body in fixture.BODY_NAMES
        }
        markers: dict[str, list[tuple[float, float, float]]] = {
            marker: [] for marker in fixture.MARKER_NAMES
        }
        for index, time_s in enumerate(kinematics.times):
            state.setTime(time_s)
            q = tuple(kinematics.coordinates[name][index] for name in fixture.COORDINATE_NAMES)
            speeds = tuple(analyzed.speeds[j][index] for j in range(3))
            accelerations = tuple(analyzed.accelerations[j][index] for j in range(3))
            for name, value in zip(fixture.COORDINATE_NAMES, q, strict=True):
                model.getCoordinateSet().get(name).setValue(state, value)
            try:
                model.realizePosition(state)
            except Exception as error:  # noqa: BLE001
                raise base_contract.OpenSimEngineError(
                    f"OpenSim position realization failed: {type(error).__name__}"
                ) from error
            for body_name in fixture.BODY_NAMES:
                point = model.getBodySet().get(body_name).getPositionInGround(state)
                origins[body_name].append(
                    (float(point.get(0)), float(point.get(1)), float(point.get(2)))
                )
            for marker_name in fixture.MARKER_NAMES:
                marker = model.getMarkerSet().get(marker_name)
                point = marker.getLocationInGround(state)
                markers[marker_name].append(
                    (float(point.get(0)), float(point.get(1)), float(point.get(2)))
                )
            for name, value in zip(fixture.COORDINATE_NAMES, speeds, strict=True):
                model.getCoordinateSet().get(name).setSpeedValue(state, value)
            udot = osim.Vector(3, 0.0)
            for j, value in enumerate(accelerations):
                udot.set(j, value)
            try:
                generated = solver.solve(state, udot)
            except Exception as error:  # noqa: BLE001
                raise base_contract.OpenSimEngineError(
                    f"OpenSim inverse dynamics failed: {type(error).__name__}"
                ) from error
            moments.append(
                (
                    float(generated.get(0)),
                    float(generated.get(1)),
                    float(generated.get(2)),
                )
            )
    finally:
        os.chdir(previous)

    residuals: list[tuple[float, float, float]] = []
    residual_max: list[float] = []
    for index in range(fixture.ROWS):
        observed = moments[index]
        expected = analyzed.moments[index]
        row = tuple(abs(observed[j] - expected[j]) for j in range(3))
        residuals.append((row[0], row[1], row[2]))
        residual_max.append(max(row))

    columns: dict[str, tuple[float, ...]] = {"t": kinematics.times}
    for coordinate_index, name in enumerate(fixture.COORDINATE_NAMES):
        columns[f"coordinate.{name}.angle"] = kinematics.coordinates[name]
        columns[f"coordinate.{name}.speed"] = analyzed.speeds[coordinate_index]
        columns[f"coordinate.{name}.acceleration"] = analyzed.accelerations[coordinate_index]
        columns[f"joint.{name}.moment"] = tuple(row[coordinate_index] for row in moments)
        columns[f"joint.{name}.analytic_moment"] = tuple(
            row[coordinate_index] for row in analyzed.moments
        )
        columns[f"joint.{name}.moment_residual"] = tuple(row[coordinate_index] for row in residuals)
        columns[f"joint.{name}.power"] = tuple(
            moments[index][coordinate_index] * analyzed.speeds[coordinate_index][index]
            for index in range(fixture.ROWS)
        )
    columns["joint.moment_residual.max"] = tuple(residual_max)
    columns["external_force.x"] = tuple(frame.force_x for frame in loads)
    columns["external_force.y"] = tuple(frame.force_y for frame in loads)
    columns["external_force.z"] = tuple(frame.force_z for frame in loads)
    columns["external_cop.x"] = tuple(frame.cop_x for frame in loads)
    columns["external_cop.y"] = tuple(frame.cop_y for frame in loads)
    columns["external_cop.z"] = tuple(frame.cop_z for frame in loads)
    columns["external_moment.x"] = tuple(frame.torque_x for frame in loads)
    columns["external_moment.y"] = tuple(frame.torque_y for frame in loads)
    columns["external_moment.z"] = tuple(frame.torque_z for frame in loads)
    columns["kinetic.total"] = analyzed.kinetic_energy
    for body_name in fixture.BODY_NAMES:
        for axis_index, axis in enumerate(("x", "y", "z")):
            columns[f"body.{body_name}.origin.{axis}"] = tuple(
                origins[body_name][index][axis_index] for index in range(fixture.ROWS)
            )
    for marker_name in fixture.MARKER_NAMES:
        for axis_index, axis in enumerate(("x", "y", "z")):
            columns[f"marker.{marker_name}.model.{axis}"] = tuple(
                markers[marker_name][index][axis_index] for index in range(fixture.ROWS)
            )
    if any(not math.isfinite(value) for column in columns.values() for value in column):
        raise base_contract.OpenSimEngineError("a native output value is not finite")
    return EngineResult(
        columns=columns,
        rows=fixture.ROWS,
        kinematics_in_degrees=kinematics.native_angle_unit == "deg",
        kinematics_converted_to_radians=kinematics.angles_converted_to_radians,
        applied_cop_offset_x_m=cop_offset_x_m,
        max_moment_residual_nm=max(residual_max),
        max_synchronization_time_error_s=synchronization_error,
        kinetic_energy_max_j=max(analyzed.kinetic_energy),
    )
