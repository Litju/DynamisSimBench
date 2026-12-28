"""Engine-facing OpenSim 4.6 scaling and inverse-kinematics module.

This is the ONLY module in the OpenSim adapter that imports the engine. It is imported only
by the isolated worker (and by the offline fixture generator running in the same isolated
worker environment), never by the application runtime (ADR-001, ADR-018).

It compiles the pinned planar-leg model from materialized bytes, scales it with the real
OpenSim ScaleTool from declared marker-pair measurements, runs the real OpenSim
InverseKinematicsTool with declared marker weights and solver accuracy, and independently
recomputes marker residuals and segment origins from the scaled model and solved
coordinates for the native output tables.
"""

from __future__ import annotations

import functools
import hashlib
import math
import os
import re
import sys
import xml.etree.ElementTree as ElementTree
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

from dynamisbench.adapters.opensim import contract, fixture, model_subset, trc

# OpenSim's native logger writes to stdout by default, which would corrupt the worker's
# one-line JSON protocol and the generator's JSON output. Every failure is turned into a
# bounded exception and reported by our own protocol, so silence the native logger.
osim.Logger.setLevel(osim.Logger.Level_Off)

__all__ = [
    "EngineResult",
    "generate_assets",
    "opensim_version",
    "run_scaling_ik",
]

_MAX_TOOL_FILE_BYTES: Final = 4 * 1024 * 1024
_COORDINATE_COLUMNS_SOURCE_ORDER: Final = fixture.COORDINATE_NAMES


@contextmanager
def _silent_native_stdout():
    """Send native C++ stdout (tool summaries, solver chatter) to bounded stderr.

    The worker protocol writes exactly one JSON line to stdout; OpenSim's C++ tools write
    directly to file descriptor 1, so Python-level redirection is not enough. Redirecting
    to stderr avoids opening any device path that a protected sandbox may not allowlist.
    """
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
    """Return the normalized major.minor.patch release of the running native library.

    Upstream OpenSim 4.6 reports ``version 4.6-...``; the adapter protocol uses the
    normalized three-component pin ``4.6.0``.
    """
    text = str(osim.GetVersionAndDate())
    match = re.search(r"version\s+(\d+)\.(\d+)(?:\.(\d+))?", text)
    if match is None:
        raise contract.OpenSimEngineError("the OpenSim library did not report its version")
    major, minor, patch = match.group(1), match.group(2), match.group(3) or "0"
    return f"{major}.{minor}.{patch}"


def _build_source_model() -> Any:
    model = osim.Model()
    model.setName(fixture.MODEL_NAME)
    model.setGravity(osim.Vec3(0.0, -fixture.GRAVITY_M_S2, 0.0))
    ground = model.getGround()
    bodies: dict[str, Any] = {"ground": ground}
    for spec in fixture.BODY_SPECS:
        body = osim.Body(
            spec.name,
            spec.mass_kg,
            osim.Vec3(*spec.com_m),
            osim.Inertia(*spec.inertia_kg_m2),
        )
        model.addBody(body)
        parent = bodies.get(spec.parent)
        if parent is None:
            raise contract.OpenSimEngineError(f"body parent {spec.parent!r} is undefined")
        joint = osim.PinJoint(
            spec.coordinate.joint,
            parent,
            osim.Vec3(*spec.parent_offset_m),
            osim.Vec3(0.0, 0.0, 0.0),
            body,
            osim.Vec3(0.0, 0.0, 0.0),
            osim.Vec3(0.0, 0.0, 0.0),
        )
        model.addJoint(joint)
        coordinate = joint.updCoordinate()
        coordinate.setName(spec.coordinate.name)
        coordinate.setRangeMin(math.radians(spec.coordinate.range_deg[0]))
        coordinate.setRangeMax(math.radians(spec.coordinate.range_deg[1]))
        coordinate.setDefaultValue(spec.coordinate.default_rad)
        bodies[spec.name] = body
    for marker in fixture.MARKERS:
        body = bodies.get(marker.body)
        if body is None:
            raise contract.OpenSimEngineError(f"marker body {marker.body!r} is undefined")
        model.addMarker(osim.Marker(marker.name, body, osim.Vec3(*marker.position_m)))
    model.finalizeFromProperties()
    model.finalizeConnections()
    return model


def _scaled_subject_model(source_path: Path) -> Any:
    model = osim.Model(str(source_path))
    state = model.initSystem()
    scales = osim.ScaleSet()
    for body_name, factors in fixture.SUBJECT_SCALE_FACTORS.items():
        scale = osim.Scale()
        scale.setSegmentName(body_name)
        scale.setScaleFactors(osim.Vec3(*factors))
        scale.setApply(True)
        scales.cloneAndAppend(scale)
    if not model.scale(state, scales, True):
        raise contract.OpenSimEngineError("the declared subject scale set did not apply")
    model.finalizeFromProperties()
    model.finalizeConnections()
    return model


def _marker_positions(
    model: Any, coordinates: Mapping[str, float]
) -> dict[str, tuple[float, float, float]]:
    state = model.initSystem()
    for name, value in coordinates.items():
        model.getCoordinateSet().get(name).setValue(state, value)
    model.realizePosition(state)
    result: dict[str, tuple[float, float, float]] = {}
    for index in range(model.getMarkerSet().getSize()):
        marker = model.getMarkerSet().get(index)
        point = marker.getLocationInGround(state)
        result[marker.getName()] = (float(point.get(0)), float(point.get(1)), float(point.get(2)))
    return result


@_silence_native_stdout
def generate_assets(scratch: Path) -> dict[str, bytes]:
    """Generate the pinned model and synthetic marker recordings deterministically."""
    scratch.mkdir(parents=True, exist_ok=True)
    model_path = scratch / fixture.MODEL_FILE
    source = _build_source_model()
    source.printToXML(str(model_path))
    subject = _scaled_subject_model(model_path)
    static_frame = _marker_positions(subject, fixture.STATIC_POSE_RAD)
    static_frames = [static_frame for _ in fixture.STATIC_TIMES_S]
    dynamic_frames = [
        _marker_positions(subject, fixture.true_coordinates(time_s)) for time_s in fixture.TIMES_S
    ]
    from dynamisbench.identity import canonical_semantic_bytes

    return {
        fixture.MODEL_FILE: model_path.read_bytes().replace(b"\r\n", b"\n"),
        fixture.STATIC_TRC_FILE: trc.write_trc_bytes(
            filename=fixture.STATIC_TRC_FILE,
            times=fixture.STATIC_TIMES_S,
            frames=static_frames,
            marker_names=fixture.MARKER_NAMES,
        ),
        fixture.IK_TRC_FILE: trc.write_trc_bytes(
            filename=fixture.IK_TRC_FILE,
            times=fixture.TIMES_S,
            frames=dynamic_frames,
            marker_names=fixture.MARKER_NAMES,
        ),
        fixture.METADATA_FILE: canonical_semantic_bytes(fixture.metadata_object()),
    }


@dataclass(frozen=True, slots=True)
class EngineResult:
    """The bounded result of one scaling and inverse-kinematics execution."""

    columns: Mapping[str, tuple[float, ...]]
    scale_factors: dict[str, tuple[float, float, float]]
    scaling_measurements: tuple[dict[str, Any], ...]
    marker_weights: dict[str, float]
    coordinate_ranges_rad: dict[str, tuple[float, float]]
    body_masses_kg: dict[str, float]
    scaled_model_sha256: str
    max_scale_factor_error: float
    max_scaling_pair_error_m: float
    max_marker_rms_m: float
    max_marker_max_m: float
    rows: int
    native_mot_angle_unit: str


def _scale_setup_xml() -> str:
    measurements = []
    for spec in fixture.MEASUREMENTS:
        measurements.append(
            f"""          <Measurement name="{spec.name}">
            <apply>true</apply>
            <MarkerPairSet>
              <objects>
                <MarkerPair name="pair">
                  <markers>{spec.marker_a} {spec.marker_b}</markers>
                </MarkerPair>
              </objects>
            </MarkerPairSet>
            <BodyScaleSet>
              <objects>
                <BodyScale name="{spec.body}">
                  <axes>X Y Z</axes>
                </BodyScale>
              </objects>
            </BodyScaleSet>
          </Measurement>"""
        )
    return f"""<?xml version="1.0" encoding="UTF-8" ?>
<OpenSimDocument Version="40500">
  <ScaleTool name="opensim_fixture_scaling">
    <notes>RES-1006 declared measurement-based scaling fixture.</notes>
    <mass>13</mass>
    <height>0</height>
    <age>0</age>
    <GenericModelMaker name="generic_model_maker">
      <model_file>{fixture.MODEL_FILE}</model_file>
      <marker_set_file>Unassigned</marker_set_file>
    </GenericModelMaker>
    <ModelScaler name="model_scaler">
      <apply>true</apply>
      <scaling_order>measurements</scaling_order>
      <MeasurementSet name="measurements">
        <objects>
{chr(10).join(measurements)}
        </objects>
        <groups/>
      </MeasurementSet>
      <ScaleSet name="scale_set">
        <objects/>
        <groups/>
      </ScaleSet>
      <marker_file>{fixture.STATIC_TRC_FILE}</marker_file>
      <time_range>0 1</time_range>
      <preserve_mass_distribution>true</preserve_mass_distribution>
      <output_model_file>scaled_model.osim</output_model_file>
      <output_scale_file>scale_set.xml</output_scale_file>
    </ModelScaler>
    <MarkerPlacer name="marker_placer">
      <apply>false</apply>
      <max_marker_movement>10</max_marker_movement>
      <offset_threshold>0.0001</offset_threshold>
      <marker_file>{fixture.STATIC_TRC_FILE}</marker_file>
      <time_range>0 1</time_range>
      <output_model_file>placed_model.osim</output_model_file>
      <output_marker_set_file>Unassigned</output_marker_set_file>
      <output_motion_file>Unassigned</output_motion_file>
      <preserve_marker_placement>false</preserve_marker_placement>
    </MarkerPlacer>
  </ScaleTool>
</OpenSimDocument>
"""


def _ik_setup_xml(weights: Mapping[str, float], accuracy: float) -> str:
    tasks = []
    for marker in fixture.MARKERS:
        tasks.append(
            f'        <IKMarkerTask name="{marker.name}">\n'
            f"          <apply>true</apply>\n"
            f"          <weight>{weights[marker.name]!r}</weight>\n"
            f"        </IKMarkerTask>"
        )
    return f"""<?xml version="1.0" encoding="UTF-8" ?>
<OpenSimDocument Version="40500">
  <InverseKinematicsTool name="opensim_fixture_ik">
    <results_directory>./</results_directory>
    <model_file>scaled_model.osim</model_file>
    <constraint_weight>Inf</constraint_weight>
    <accuracy>{accuracy!r}</accuracy>
    <time_range>0 {fixture.DURATION_S}</time_range>
    <output_motion_file>ik.mot</output_motion_file>
    <report_errors>true</report_errors>
    <IKTaskSet name="ik_tasks">
      <objects>
{chr(10).join(tasks)}
      </objects>
      <groups/>
    </IKTaskSet>
    <marker_file>{fixture.IK_TRC_FILE}</marker_file>
    <coordinate_file></coordinate_file>
    <report_marker_locations>false</report_marker_locations>
  </InverseKinematicsTool>
</OpenSimDocument>
"""


def _read_bounded(path: Path, label: str) -> bytes:
    try:
        info = path.lstat()
    except OSError as error:
        raise contract.OpenSimEngineError(f"{label} was not written") from error
    if not path.is_file() or info.st_size <= 0 or info.st_size > _MAX_TOOL_FILE_BYTES:
        raise contract.OpenSimEngineError(f"{label} is absent, empty or above its byte bound")
    return path.read_bytes()


def _parse_scale_set(content: bytes) -> dict[str, tuple[float, float, float]]:
    try:
        root = ElementTree.fromstring(content.decode("utf-8"))
    except (UnicodeDecodeError, ElementTree.ParseError) as error:
        raise contract.OpenSimEngineError("the OpenSim scale set is not readable XML") from error
    scales: dict[str, tuple[float, float, float]] = {}
    for element in root.iter("Scale"):
        segment = element.findtext("segment", "").strip()
        if segment not in fixture.BODY_NAMES:
            continue
        tokens = element.findtext("scales", "").split()
        if len(tokens) != 3:
            raise contract.OpenSimEngineError("a body scale does not have three factors")
        try:
            values = tuple(float(token) for token in tokens)
        except ValueError as error:
            raise contract.OpenSimEngineError("a body scale is not numeric") from error
        if any(not math.isfinite(value) or value <= 0.0 for value in values):
            raise contract.OpenSimEngineError("a body scale is not positive and finite")
        if segment in scales:
            raise contract.OpenSimEngineError("a body appears twice in the scale set")
        scales[segment] = (values[0], values[1], values[2])
    missing = sorted(set(fixture.BODY_NAMES) - set(scales))
    if missing:
        raise contract.OpenSimEngineError(f"the scale set lacks bodies {missing}")
    return scales


def _parse_ik_mot(
    content: bytes,
) -> tuple[tuple[float, ...], dict[str, tuple[float, ...]], str]:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise contract.OpenSimEngineError("the IK motion file is not UTF-8") from error
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    try:
        end = lines.index("endheader")
    except ValueError as error:
        raise contract.OpenSimEngineError("the IK motion file has no endheader") from error
    header = lines[:end]
    degrees = False
    for line in header:
        if line.strip().lower() == "indegrees=yes":
            degrees = True
        elif line.strip().lower() == "indegrees=no":
            degrees = False
    if end + 1 >= len(lines):
        raise contract.OpenSimEngineError("the IK motion file has no column header")
    columns = [token for token in lines[end + 1].split("\t") if token.strip() != ""]
    if not columns or columns[0] != "time":
        raise contract.OpenSimEngineError("the IK motion file does not start with time")
    coordinate_columns = tuple(columns[1:])
    if set(coordinate_columns) != set(fixture.COORDINATE_NAMES) or len(coordinate_columns) != len(
        fixture.COORDINATE_NAMES
    ):
        raise contract.OpenSimEngineError("the IK motion coordinates are not the declared set")
    rows = [line for line in lines[end + 2 :] if line.strip() != ""]
    if len(rows) != fixture.ROWS:
        raise contract.OpenSimEngineError(
            f"the IK motion file has {len(rows)} rows, not the declared {fixture.ROWS}"
        )
    times: list[float] = []
    by_column: dict[str, list[float]] = {name: [] for name in coordinate_columns}
    for row_index, line in enumerate(rows, start=1):
        tokens = line.split()
        if len(tokens) != 1 + len(coordinate_columns):
            raise contract.OpenSimEngineError(
                f"the IK motion row {row_index} has an unexpected field count"
            )
        try:
            time_value = float(tokens[0])
            values = [float(token) for token in tokens[1:]]
        except ValueError as error:
            raise contract.OpenSimEngineError(
                f"the IK motion row {row_index} is not numeric"
            ) from error
        if any(not math.isfinite(value) for value in (time_value, *values)):
            raise contract.OpenSimEngineError(f"the IK motion row {row_index} is not finite")
        if abs(time_value - fixture.TIMES_S[row_index - 1]) > 1e-9:
            raise contract.OpenSimEngineError(
                f"the IK motion row {row_index} is off the declared sample grid"
            )
        times.append(time_value)
        for column, value in zip(coordinate_columns, values, strict=True):
            by_column[column].append(math.radians(value) if degrees else value)
    if tuple(times) != fixture.TIMES_S:
        raise contract.OpenSimEngineError("the IK motion time grid is not the declared grid")
    return (
        tuple(times),
        {name: tuple(values) for name, values in by_column.items()},
        "deg" if degrees else "rad",
    )


def _distance(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


@_silence_native_stdout
def run_scaling_ik(
    *,
    model_bytes: bytes,
    assets: Mapping[str, bytes],
    ik_accuracy: float,
    hip_marker_weight: float,
    scratch: Path,
) -> EngineResult:
    """Run real OpenSim scaling and inverse kinematics on the admitted fixture."""
    model_subset.validate_model_xml(model_bytes)
    metadata_bytes = assets.get(fixture.METADATA_FILE)
    if metadata_bytes is None:
        raise contract.OpenSimEngineError("the materialized subject metadata asset is absent")
    from dynamisbench.identity import canonical_semantic_bytes

    try:
        import json

        metadata = json.loads(metadata_bytes)
    except (ValueError, UnicodeDecodeError) as error:
        raise contract.OpenSimEngineError("the subject metadata asset is not JSON") from error
    if (
        metadata != fixture.metadata_object()
        or canonical_semantic_bytes(fixture.metadata_object()) != metadata_bytes
    ):
        raise contract.OpenSimEngineError(
            "the subject metadata is not the declared fixture metadata"
        )
    static_bytes = assets.get(fixture.STATIC_TRC_FILE)
    ik_bytes = assets.get(fixture.IK_TRC_FILE)
    if static_bytes is None or ik_bytes is None:
        raise contract.OpenSimEngineError("a materialized marker recording is absent")
    try:
        static = trc.parse_trc(static_bytes, expected_markers=fixture.MARKER_NAMES)
        trial = trc.parse_trc(ik_bytes, expected_markers=fixture.MARKER_NAMES)
    except trc.TrcError as error:
        raise contract.OpenSimEngineError(f"the marker recording is refused: {error}") from error
    if static.sample_rate_hz != 100.0 or trial.sample_rate_hz != 100.0:
        raise contract.OpenSimEngineError("the marker recordings must be declared at 100 Hz")
    if len(trial.times) != fixture.ROWS or any(
        abs(a - b) > 1e-9 for a, b in zip(trial.times, fixture.TIMES_S, strict=True)
    ):
        raise contract.OpenSimEngineError("the IK marker recording is not on the declared grid")

    weights: dict[str, float] = {}
    for marker in fixture.MARKERS:
        weights[marker.name] = (
            hip_marker_weight if marker.weight == "hip-marker-weight" else float(marker.weight)
        )
    if any(not math.isfinite(value) or value <= 0.0 for value in weights.values()):
        raise contract.OpenSimEngineError("a marker weight is not positive and finite")

    work = scratch / "opensim-work"
    if work.exists():
        raise contract.OpenSimEngineError("the OpenSim working directory already exists")
    work.mkdir(parents=True)
    (work / fixture.MODEL_FILE).write_bytes(model_bytes)
    (work / fixture.STATIC_TRC_FILE).write_bytes(static_bytes)
    (work / fixture.IK_TRC_FILE).write_bytes(ik_bytes)
    (work / "scale_setup.xml").write_text(_scale_setup_xml(), encoding="utf-8", newline="\n")
    (work / "ik_setup.xml").write_text(
        _ik_setup_xml(weights, ik_accuracy), encoding="utf-8", newline="\n"
    )
    previous = Path.cwd()
    os.chdir(work)
    try:
        try:
            osim.ScaleTool("scale_setup.xml").run()
        except Exception as error:  # noqa: BLE001 - engine failure is a bounded refusal
            raise contract.OpenSimEngineError(
                f"OpenSim scaling failed: {type(error).__name__}"
            ) from error
        scale_set_bytes = _read_bounded(work / "scale_set.xml", "the OpenSim scale set")
        scaled_model_bytes = _read_bounded(work / "scaled_model.osim", "the scaled model")
        scale_factors = _parse_scale_set(scale_set_bytes)
        expected_factors = fixture.SUBJECT_SCALE_FACTORS
        max_scale_error = max(
            abs(observed - expected)
            for body in fixture.BODY_NAMES
            for observed, expected in zip(scale_factors[body], expected_factors[body], strict=True)
        )
        scaled_path = work / "scaled_model.osim"
        scaled = osim.Model(str(scaled_path))
        scaled_state = scaled.initSystem()
        for name, value in fixture.STATIC_POSE_RAD.items():
            scaled.getCoordinateSet().get(name).setValue(scaled_state, value)
        scaled.realizePosition(scaled_state)
        model_marker_positions: dict[str, tuple[float, float, float]] = {}
        for index in range(scaled.getMarkerSet().getSize()):
            marker = scaled.getMarkerSet().get(index)
            point = marker.getLocationInGround(scaled_state)
            model_marker_positions[marker.getName()] = (
                float(point.get(0)),
                float(point.get(1)),
                float(point.get(2)),
            )
        scaling_measurements = []
        max_pair_error = 0.0
        for spec in fixture.MEASUREMENTS:
            measured_distances = [
                _distance(frame[spec.marker_a], frame[spec.marker_b]) for frame in static.frames
            ]
            measured_distance = sum(measured_distances) / len(measured_distances)
            model_distance = _distance(
                model_marker_positions[spec.marker_a], model_marker_positions[spec.marker_b]
            )
            error = abs(measured_distance - model_distance)
            max_pair_error = max(max_pair_error, error)
            scaling_measurements.append(
                {
                    "name": spec.name,
                    "markers": [spec.marker_a, spec.marker_b],
                    "body": spec.body,
                    "measured_distance_m": measured_distance,
                    "scaled_model_distance_m": model_distance,
                    "error_m": error,
                }
            )

        try:
            osim.InverseKinematicsTool("ik_setup.xml").run()
        except Exception as error:  # noqa: BLE001
            raise contract.OpenSimEngineError(
                f"OpenSim inverse kinematics failed: {type(error).__name__}"
            ) from error
        ik_bytes_out = _read_bounded(work / "ik.mot", "the IK motion file")
        times, coordinates, native_unit = _parse_ik_mot(ik_bytes_out)
    finally:
        os.chdir(previous)

    # Independent residual and segment-origin recomputation from the scaled model and the
    # solved coordinates against the measured marker frames.
    scaled = osim.Model(str(scaled_path))
    state = scaled.initSystem()
    model_rows: list[dict[str, tuple[float, float, float]]] = []
    body_rows: list[dict[str, tuple[float, float, float]]] = []
    for index in range(fixture.ROWS):
        for name in fixture.COORDINATE_NAMES:
            scaled.getCoordinateSet().get(name).setValue(state, coordinates[name][index])
        scaled.realizePosition(state)
        markers_here: dict[str, tuple[float, float, float]] = {}
        for marker_index in range(scaled.getMarkerSet().getSize()):
            marker = scaled.getMarkerSet().get(marker_index)
            point = marker.getLocationInGround(state)
            markers_here[marker.getName()] = (
                float(point.get(0)),
                float(point.get(1)),
                float(point.get(2)),
            )
        model_rows.append(markers_here)
        bodies_here: dict[str, tuple[float, float, float]] = {}
        for body_name in fixture.BODY_NAMES:
            body = scaled.getBodySet().get(body_name)
            point = body.getPositionInGround(state)
            bodies_here[body_name] = (
                float(point.get(0)),
                float(point.get(1)),
                float(point.get(2)),
            )
        body_rows.append(bodies_here)

    errors: dict[str, list[float]] = {name: [] for name in fixture.MARKER_NAMES}
    rms_values: list[float] = []
    max_values: list[float] = []
    for index in range(fixture.ROWS):
        measured_frame = trial.frames[index]
        squared = 0.0
        row_max = 0.0
        for marker_name in fixture.MARKER_NAMES:
            residual = _distance(model_rows[index][marker_name], measured_frame[marker_name])
            errors[marker_name].append(residual)
            squared += residual * residual
            row_max = max(row_max, residual)
        rms_values.append(math.sqrt(squared / len(fixture.MARKER_NAMES)))
        max_values.append(row_max)

    columns: dict[str, tuple[float, ...]] = {"t": times}
    for name in fixture.COORDINATE_NAMES:
        columns[f"coordinate.{name}.angle"] = coordinates[name]
    columns["marker.error.rms"] = tuple(rms_values)
    columns["marker.error.max"] = tuple(max_values)
    for marker_name in fixture.MARKER_NAMES:
        columns[f"marker.{marker_name}.error"] = tuple(errors[marker_name])
    for body_name in fixture.BODY_NAMES:
        for axis_index, axis in enumerate(("x", "y", "z")):
            columns[f"body.{body_name}.origin.{axis}"] = tuple(
                body_rows[index][body_name][axis_index] for index in range(fixture.ROWS)
            )
    for marker_name in fixture.MARKER_NAMES:
        for axis_index, axis in enumerate(("x", "y", "z")):
            columns[f"marker.{marker_name}.model.{axis}"] = tuple(
                model_rows[index][marker_name][axis_index] for index in range(fixture.ROWS)
            )
    for marker_name in fixture.MARKER_NAMES:
        for axis_index, axis in enumerate(("x", "y", "z")):
            columns[f"marker.{marker_name}.measured.{axis}"] = tuple(
                trial.frames[index][marker_name][axis_index] for index in range(fixture.ROWS)
            )
    if any(not math.isfinite(value) for column in columns.values() for value in column):
        raise contract.OpenSimEngineError("a native output value is not finite")

    return EngineResult(
        columns=columns,
        scale_factors=scale_factors,
        scaling_measurements=tuple(scaling_measurements),
        marker_weights=weights,
        coordinate_ranges_rad={
            spec.name: (math.radians(spec.range_deg[0]), math.radians(spec.range_deg[1]))
            for spec in fixture.COORDINATES
        },
        body_masses_kg={spec.name: spec.mass_kg for spec in fixture.BODY_SPECS},
        scaled_model_sha256=hashlib.sha256(scaled_model_bytes).hexdigest(),
        max_scale_factor_error=max_scale_error,
        max_scaling_pair_error_m=max_pair_error,
        max_marker_rms_m=max(rms_values),
        max_marker_max_m=max(max_values),
        rows=fixture.ROWS,
        native_mot_angle_unit=native_unit,
    )
