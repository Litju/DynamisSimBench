"""Strict parser and deterministic writer for the RES-1007 OpenSim motion and load files.

Pure Python; no engine import. Kinematics are an OpenSim Storage-style ``.mot`` file with
the declared time grid and three planar coordinates; external loads are an OpenSim
``ExternalLoads`` XML subset referencing an OpenSim Storage-style ``.mot`` file with one
ground-frame force, centre-of-pressure and free-moment column triple for the foot. Missing,
extra, nonfinite, off-grid, desynchronized or unknown content is refused with a bounded
reason; no value is guessed, interpolated or filled.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ElementTree
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from dynamisbench.adapters.opensim.inverse_dynamics import fixture
from dynamisbench.adapters.opensim.inverse_dynamics.analytic import ExternalLoadFrame

__all__ = [
    "MAX_MOT_BYTES",
    "MAX_XML_BYTES",
    "ExternalLoadSpec",
    "ExternalLoadsData",
    "MotionData",
    "MotionError",
    "load_frames",
    "parse_external_loads_mot",
    "parse_external_loads_xml",
    "parse_kinematics_mot",
    "write_external_loads_mot_bytes",
    "write_external_loads_xml_bytes",
    "write_kinematics_mot_bytes",
]

MAX_MOT_BYTES: Final = 8 * 1024 * 1024
MAX_XML_BYTES: Final = 256 * 1024
_MAX_TEXT: Final = 200
_TIME_TOLERANCE_S: Final = 1e-9
_VALUE_TOLERANCE: Final = 1e-9

_KINEMATICS_COLUMNS: Final = ("time", *fixture.COORDINATE_NAMES)
_EXTERNAL_COLUMNS: Final = ("time", *fixture.EXTERNAL_FORCE_COLUMNS)

_EXTERNAL_LOAD_TAGS: Final = frozenset(
    {
        "OpenSimDocument",
        "ExternalLoads",
        "objects",
        "groups",
        "ExternalForce",
        "applied_to_body",
        "force_expressed_in_body",
        "point_expressed_in_body",
        "force_identifier",
        "point_identifier",
        "torque_identifier",
        "appliesForce",
        "datafile",
    }
)


class MotionError(ValueError):
    """A kinematics or external-load file is outside the admitted subset."""

    def __init__(self, message: str) -> None:
        super().__init__(message[:_MAX_TEXT])


@dataclass(frozen=True, slots=True)
class MotionData:
    """The validated kinematics recording after unit conversion to radians."""

    sample_rate_hz: float
    times: tuple[float, ...]
    coordinates: dict[str, tuple[float, ...]]
    native_angle_unit: str
    angles_converted_to_radians: bool


@dataclass(frozen=True, slots=True)
class ExternalLoadSpec:
    """The validated ExternalLoads XML assignment."""

    name: str
    applied_to_body: str
    force_expressed_in_body: str
    point_expressed_in_body: str
    force_identifier: str
    point_identifier: str
    torque_identifier: str
    datafile: str


@dataclass(frozen=True, slots=True)
class ExternalLoadsData:
    """The validated synchronized external-load columns."""

    spec: ExternalLoadSpec
    sample_rate_hz: float
    times: tuple[float, ...]
    columns: dict[str, tuple[float, ...]]


def _parse_storage(
    raw: bytes,
    *,
    label: str,
    max_bytes: int,
    required_columns: Sequence[str],
) -> tuple[dict[str, str], tuple[str, ...], dict[str, tuple[float, ...]], tuple[float, ...]]:
    if len(raw) > max_bytes:
        raise MotionError(f"the {label} exceeds its admitted byte bound")
    if b"\x00" in raw:
        raise MotionError(f"the {label} contains a NUL byte")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise MotionError(f"the {label} is not valid UTF-8") from error
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    try:
        end = next(index for index, line in enumerate(lines) if line.strip().lower() == "endheader")
    except StopIteration as error:
        raise MotionError(f"the {label} has no endheader") from error
    if end < 2 or end + 2 > len(lines):
        raise MotionError(f"the {label} is truncated")
    header: dict[str, str] = {}
    for line in lines[1:end]:
        stripped = line.strip()
        if not stripped:
            continue
        if "=" not in stripped:
            raise MotionError(f"the {label} has a malformed header line")
        key, value = stripped.split("=", 1)
        key = key.strip().lower()
        if not key or key in header:
            raise MotionError(f"the {label} has a duplicate or empty header key")
        header[key] = value.strip()
    if header.get("version") != "1":
        raise MotionError(f"the {label} does not declare Storage version 1")
    try:
        declared_rows = int(header["nrows"])
        declared_columns = int(header["ncolumns"])
    except (KeyError, ValueError) as error:
        raise MotionError(f"the {label} lacks numeric nRows/nColumns") from error
    if declared_rows <= 0 or declared_columns <= 0:
        raise MotionError(f"the {label} row and column counts must be positive")
    columns = tuple(lines[end + 1].split())
    if not columns or columns[0] != "time":
        raise MotionError(f"the {label} column header does not start with time")
    if len(columns) != declared_columns or len(set(columns)) != len(columns):
        raise MotionError(f"the {label} column header does not match nColumns")
    required = tuple(required_columns)
    if set(columns) != set(required) or len(columns) != len(required):
        missing = sorted(set(required) - set(columns))
        extra = sorted(set(columns) - set(required))
        raise MotionError(
            f"the {label} columns are not admitted (missing {missing}, extra {extra})"
        )
    data_lines = lines[end + 2 :]
    if len(data_lines) != declared_rows:
        raise MotionError(
            f"the {label} has {len(data_lines)} data rows, not the declared {declared_rows}"
        )
    column_values: dict[str, list[float]] = {name: [] for name in columns[1:]}
    times: list[float] = []
    previous_time: float | None = None
    for row_index, line in enumerate(data_lines, start=1):
        tokens = line.split()
        if len(tokens) != len(columns):
            raise MotionError(
                f"the {label} row {row_index} has {len(tokens)} fields, not {len(columns)}"
            )
        try:
            numbers = [float(token) for token in tokens]
        except ValueError as error:
            raise MotionError(f"the {label} row {row_index} is not numeric") from error
        if any(not math.isfinite(number) for number in numbers):
            raise MotionError(f"the {label} row {row_index} contains a non-finite value")
        time_value = numbers[0]
        if previous_time is not None and time_value <= previous_time:
            raise MotionError(f"the {label} time is not strictly increasing at row {row_index}")
        previous_time = time_value
        times.append(time_value)
        for name, number in zip(columns[1:], numbers[1:], strict=True):
            column_values[name].append(number)
    return (
        header,
        columns,
        {name: tuple(values) for name, values in column_values.items()},
        tuple(times),
    )


def _check_declared_grid(times: Sequence[float], label: str) -> float:
    expected = fixture.TIMES_S
    if len(times) != len(expected):
        raise MotionError(f"the {label} has {len(times)} rows, not the declared {fixture.ROWS}")
    for index, (observed, wanted) in enumerate(zip(times, expected, strict=True), start=1):
        if abs(observed - wanted) > _TIME_TOLERANCE_S:
            raise MotionError(
                f"the {label} time at row {index} is off the declared 10 ms sample grid"
            )
    period = times[1] - times[0]
    if abs(period - fixture.SAMPLE_PERIOD_S) > _TIME_TOLERANCE_S:
        raise MotionError(f"the {label} sample period is not the declared 10 ms")
    if abs((times[-1] - times[0]) - fixture.DURATION_S) > _TIME_TOLERANCE_S:
        raise MotionError(f"the {label} duration is not the declared 2 s trial")
    return 1.0 / period


def parse_kinematics_mot(raw: bytes) -> MotionData:
    """Parse and validate the synchronized kinematics recording."""
    header, _columns, values, times = _parse_storage(
        raw,
        label="kinematics .mot",
        max_bytes=MAX_MOT_BYTES,
        required_columns=_KINEMATICS_COLUMNS,
    )
    raw_degrees = header.get("indegrees")
    if raw_degrees is None:
        raise MotionError("the kinematics .mot must declare inDegrees=yes or inDegrees=no")
    unit_flag = raw_degrees.strip().lower()
    if unit_flag not in {"yes", "no"}:
        raise MotionError(f"the kinematics .mot declares inDegrees={raw_degrees!r}")
    sample_rate = _check_declared_grid(times, "kinematics .mot")
    if abs(sample_rate - fixture.SAMPLE_RATE_HZ) > 1e-6:
        raise MotionError("the kinematics .mot sample rate is not 100 Hz")
    converted = unit_flag == "yes"
    factor = math.pi / 180.0 if converted else 1.0
    converted_values: dict[str, tuple[float, ...]] = {}
    for spec in fixture.COORDINATES:
        raw_values = values[spec.name]
        if converted:
            raw_values = tuple(value * factor for value in raw_values)
        low = math.radians(spec.range_deg[0]) - _VALUE_TOLERANCE
        high = math.radians(spec.range_deg[1]) + _VALUE_TOLERANCE
        if any(value < low or value > high for value in raw_values):
            raise MotionError(
                f"coordinate {spec.name!r} lies outside its declared range in the kinematics .mot"
            )
        converted_values[spec.name] = raw_values
    return MotionData(
        sample_rate_hz=sample_rate,
        times=times,
        coordinates=converted_values,
        native_angle_unit="deg" if converted else "rad",
        angles_converted_to_radians=converted,
    )


def parse_external_loads_xml(raw: bytes) -> ExternalLoadSpec:
    """Parse the strict ExternalLoads XML subset admitted for this realization."""
    if len(raw) > MAX_XML_BYTES:
        raise MotionError("the ExternalLoads XML exceeds its admitted byte bound")
    if b"\x00" in raw:
        raise MotionError("the ExternalLoads XML contains a NUL byte")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise MotionError("the ExternalLoads XML is not valid UTF-8") from error
    upper = text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise MotionError("the ExternalLoads XML declares a doctype or entity and is refused")
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as error:
        raise MotionError("the ExternalLoads XML is malformed") from error
    if root.tag != "OpenSimDocument":
        raise MotionError("the ExternalLoads XML root is not OpenSimDocument")
    unknown_tags = {element.tag for element in root.iter()} - _EXTERNAL_LOAD_TAGS
    if unknown_tags:
        raise MotionError(
            f"the ExternalLoads XML contains unsupported elements {sorted(unknown_tags)}"
        )
    children = list(root)
    if len(children) != 1 or children[0].tag != "ExternalLoads":
        raise MotionError("the ExternalLoads XML must contain exactly one ExternalLoads")
    loads = children[0]
    if loads.attrib.get("name") != "external_loads":
        raise MotionError("the ExternalLoads element is not named 'external_loads'")
    loads_children = {child.tag: child for child in loads}
    if set(loads_children) != {"objects", "groups", "datafile"} or len(list(loads)) != 3:
        raise MotionError("the ExternalLoads XML must contain exactly objects, groups and datafile")
    groups = loads_children["groups"]
    if list(groups):
        raise MotionError("the admitted ExternalLoads groups container must be empty")
    objects = loads_children["objects"]
    forces = list(objects)
    if len(forces) != 1 or forces[0].tag != "ExternalForce":
        raise MotionError("the ExternalLoads XML must contain exactly one ExternalForce")
    force = forces[0]
    if force.attrib.get("name") != fixture.ACTIVE_EXTERNAL_FORCE_NAME:
        raise MotionError("the ExternalForce name is not the declared ground-reaction load")
    fields = {child.tag: (child.text or "").strip() for child in force}
    required_fields = {
        "applied_to_body",
        "force_expressed_in_body",
        "point_expressed_in_body",
        "force_identifier",
        "point_identifier",
        "torque_identifier",
    }
    if not required_fields.issubset(fields):
        raise MotionError("the ExternalForce lacks a declared body, frame or identifier")
    allowed_fields = required_fields | {"appliesForce"}
    if set(fields) - allowed_fields or len(list(force)) != len(fields):
        raise MotionError("the ExternalForce contains an unsupported field")
    if fields.get("appliesForce", "true").lower() != "true":
        raise MotionError("the ExternalForce must declare appliesForce=true")
    expected = {
        "applied_to_body": fixture.EXTERNAL_LOAD_APPLIED_BODY,
        "force_expressed_in_body": fixture.EXTERNAL_LOAD_FORCE_EXPRESSED_IN,
        "point_expressed_in_body": fixture.EXTERNAL_LOAD_POINT_EXPRESSED_IN,
        "force_identifier": fixture.EXTERNAL_LOAD_FORCE_IDENTIFIER,
        "point_identifier": fixture.EXTERNAL_LOAD_POINT_IDENTIFIER,
        "torque_identifier": fixture.EXTERNAL_LOAD_TORQUE_IDENTIFIER,
    }
    for key, wanted in expected.items():
        if fields[key] != wanted:
            raise MotionError(f"the ExternalForce {key} is not the declared {wanted!r}")
    datafile = (loads_children["datafile"].text or "").strip()
    if datafile != fixture.EXTERNAL_LOADS_FILE:
        raise MotionError(
            f"the ExternalLoads datafile is not the declared {fixture.EXTERNAL_LOADS_FILE!r}"
        )
    return ExternalLoadSpec(
        name=fixture.ACTIVE_EXTERNAL_FORCE_NAME,
        applied_to_body=fields["applied_to_body"],
        force_expressed_in_body=fields["force_expressed_in_body"],
        point_expressed_in_body=fields["point_expressed_in_body"],
        force_identifier=fields["force_identifier"],
        point_identifier=fields["point_identifier"],
        torque_identifier=fields["torque_identifier"],
        datafile=datafile,
    )


def parse_external_loads_mot(raw: bytes, *, expected_datafile: str) -> ExternalLoadsData:
    """Parse and validate the synchronized external-load data file."""
    header, _columns, values, times = _parse_storage(
        raw,
        label="external-loads .mot",
        max_bytes=MAX_MOT_BYTES,
        required_columns=_EXTERNAL_COLUMNS,
    )
    if header.get("indegrees", "").lower() == "yes":
        raise MotionError("the external-loads .mot does not admit an angle-unit conversion")
    sample_rate = _check_declared_grid(times, "external-loads .mot")
    if abs(sample_rate - fixture.SAMPLE_RATE_HZ) > 1e-6:
        raise MotionError("the external-loads .mot sample rate is not 100 Hz")
    spec = ExternalLoadSpec(
        name=fixture.ACTIVE_EXTERNAL_FORCE_NAME,
        applied_to_body=fixture.EXTERNAL_LOAD_APPLIED_BODY,
        force_expressed_in_body=fixture.EXTERNAL_LOAD_FORCE_EXPRESSED_IN,
        point_expressed_in_body=fixture.EXTERNAL_LOAD_POINT_EXPRESSED_IN,
        force_identifier=fixture.EXTERNAL_LOAD_FORCE_IDENTIFIER,
        point_identifier=fixture.EXTERNAL_LOAD_POINT_IDENTIFIER,
        torque_identifier=fixture.EXTERNAL_LOAD_TORQUE_IDENTIFIER,
        datafile=expected_datafile,
    )
    return ExternalLoadsData(
        spec=spec,
        sample_rate_hz=sample_rate,
        times=times,
        columns=values,
    )


def load_frames(
    data: ExternalLoadsData, *, cop_offset_x_m: float = 0.0
) -> tuple[ExternalLoadFrame, ...]:
    """Return one synchronized external-load frame per sample with the applied CoP offset."""
    if not math.isfinite(cop_offset_x_m):
        raise MotionError("the CoP x-offset is not finite")
    frames: list[ExternalLoadFrame] = []
    for index in range(len(data.times)):
        frames.append(
            ExternalLoadFrame(
                force_x=data.columns["ground_force_vx"][index],
                force_y=data.columns["ground_force_vy"][index],
                force_z=data.columns["ground_force_vz"][index],
                cop_x=data.columns["ground_force_px"][index] + cop_offset_x_m,
                cop_y=data.columns["ground_force_py"][index],
                cop_z=data.columns["ground_force_pz"][index],
                torque_x=data.columns["ground_torque_x"][index],
                torque_y=data.columns["ground_torque_y"][index],
                torque_z=data.columns["ground_torque_z"][index],
            )
        )
    return tuple(frames)


def _format_mot_value(value: float) -> str:
    """Format a storage sample at cross-platform-safe precision."""
    rounded = round(float(value), 12)
    if rounded == 0.0:
        rounded = 0.0
    return f"{rounded:.12g}"


def write_kinematics_mot_bytes(
    *,
    filename: str,
    times: Sequence[float],
    coordinates: Mapping[str, Sequence[float]],
    in_degrees: bool = False,
) -> bytes:
    """Render deterministic OpenSim Storage-style kinematics bytes."""
    if len(times) != len(fixture.TIMES_S) or tuple(float(t) for t in times) != fixture.TIMES_S:
        raise MotionError("the writer accepts only the declared sample grid")
    lines = [
        f"Coordinates {filename}",
        "version=1",
        f"nRows={len(times)}",
        f"nColumns={1 + len(fixture.COORDINATE_NAMES)}",
        f"inDegrees={'yes' if in_degrees else 'no'}",
        "endheader",
        "time\t" + "\t ".join(fixture.COORDINATE_NAMES),
    ]
    for index, time_s in enumerate(times):
        values = " ".join(
            _format_mot_value(coordinates[name][index]) for name in fixture.COORDINATE_NAMES
        )
        lines.append(f"{time_s:.6f}\t{values}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def write_external_loads_mot_bytes(
    *,
    filename: str,
    times: Sequence[float],
    columns: Mapping[str, Sequence[float]],
) -> bytes:
    """Render deterministic OpenSim Storage-style external-load bytes."""
    if len(times) != len(fixture.TIMES_S) or tuple(float(t) for t in times) != fixture.TIMES_S:
        raise MotionError("the writer accepts only the declared sample grid")
    if set(columns) != set(fixture.EXTERNAL_FORCE_COLUMNS):
        raise MotionError("the writer requires exactly the declared external-load columns")
    lines = [
        f"External Loads {filename}",
        "version=1",
        f"nRows={len(times)}",
        f"nColumns={1 + len(fixture.EXTERNAL_FORCE_COLUMNS)}",
        "endheader",
        "time\t" + "\t ".join(fixture.EXTERNAL_FORCE_COLUMNS),
    ]
    for index, time_s in enumerate(times):
        values = " ".join(
            _format_mot_value(columns[name][index]) for name in fixture.EXTERNAL_FORCE_COLUMNS
        )
        lines.append(f"{time_s:.6f}\t{values}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def write_external_loads_xml_bytes(*, datafile: str = fixture.EXTERNAL_LOADS_FILE) -> bytes:
    """Render deterministic OpenSim ExternalLoads XML bytes for the declared assignment."""
    return (
        '<?xml version="1.0" encoding="UTF-8" ?>\n'
        '<OpenSimDocument Version="40600">\n'
        '  <ExternalLoads name="external_loads">\n'
        "    <objects>\n"
        '      <ExternalForce name="ground_force">\n'
        "        <applied_to_body>foot</applied_to_body>\n"
        "        <force_expressed_in_body>ground</force_expressed_in_body>\n"
        "        <point_expressed_in_body>ground</point_expressed_in_body>\n"
        "        <force_identifier>ground_force_v</force_identifier>\n"
        "        <point_identifier>ground_force_p</point_identifier>\n"
        "        <torque_identifier>ground_torque_</torque_identifier>\n"
        "      </ExternalForce>\n"
        "    </objects>\n"
        "    <groups />\n"
        f"    <datafile>{datafile}</datafile>\n"
        "  </ExternalLoads>\n"
        "</OpenSimDocument>\n"
    ).encode()


def read_path_bytes(path: Path, *, limit: int) -> bytes:
    """Read one bounded file, refusing a symlink, non-regular file or oversize payload."""
    try:
        info = path.lstat()
    except OSError as error:
        raise MotionError(f"the file {path.name!r} is absent or unreadable") from error
    if path.is_symlink() or not path.is_file():
        raise MotionError(f"the file {path.name!r} is not a regular file")
    if info.st_size <= 0 or info.st_size > limit:
        raise MotionError(f"the file {path.name!r} is empty or above its byte bound")
    return path.read_bytes()
