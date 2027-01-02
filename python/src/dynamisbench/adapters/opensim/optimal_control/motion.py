"""Strict parser and deterministic writer for the RES-1010 tracking reference .sto.

Pure Python; no engine import. The reference is a one-millisecond OpenSim Storage table
on the declared 0..0.6 s grid with the two state value columns expected by Moco. Missing,
extra, non-finite, off-grid, non-monotonic or out-of-range content is refused with a
bounded reason; no value is guessed, interpolated or filled.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

from dynamisbench.adapters.opensim.optimal_control import fixture

__all__ = [
    "EXPECTED_COLUMNS",
    "MAX_REFERENCE_BYTES",
    "ReferenceData",
    "ReferenceError",
    "parse_reference_sto",
    "write_reference_sto_bytes",
]

MAX_REFERENCE_BYTES: Final = 4 * 1024 * 1024
_EXPECTED_COLUMNS: Final = (
    "time",
    "/jointset/hip/hip_angle/value",
    "/jointset/knee/knee_angle/value",
)
EXPECTED_COLUMNS: Final = _EXPECTED_COLUMNS
_MAX_TEXT: Final = 200
_TIME_TOLERANCE_S: Final = 1e-9


class ReferenceError(ValueError):
    """The tracking reference file is outside the admitted subset."""

    def __init__(self, message: str) -> None:
        super().__init__(message[:_MAX_TEXT])


@dataclass(frozen=True, slots=True)
class ReferenceData:
    """The validated tracking reference values on the declared grid."""

    times: tuple[float, ...]
    hip_angle: tuple[float, ...]
    knee_angle: tuple[float, ...]


def _format_value(value: float) -> str:
    rounded = round(float(value), 12)
    if rounded == 0.0:
        rounded = 0.0
    return f"{rounded:.12g}"


def write_reference_sto_bytes() -> bytes:
    """Render the deterministic tracking reference .sto bytes."""
    lines = [
        f"Coordinates {fixture.REFERENCE_FILE}",
        "version=1",
        f"nRows={fixture.REFERENCE_ROWS}",
        f"nColumns={len(_EXPECTED_COLUMNS)}",
        "inDegrees=no",
        "endheader",
        "\t".join(_EXPECTED_COLUMNS),
    ]
    for time_s in fixture.REFERENCE_TIMES_S:
        hip, knee = fixture.reference_angles(time_s)
        lines.append(f"{time_s:.6f}\t{_format_value(hip)}\t{_format_value(knee)}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def parse_reference_sto(raw: bytes) -> ReferenceData:
    """Parse and validate the tracking reference .sto bytes."""
    if len(raw) > MAX_REFERENCE_BYTES:
        raise ReferenceError("the tracking reference exceeds its admitted byte bound")
    if b"\x00" in raw:
        raise ReferenceError("the tracking reference contains a NUL byte")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ReferenceError("the tracking reference is not valid UTF-8") from error
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    try:
        end = next(index for index, line in enumerate(lines) if line.strip().lower() == "endheader")
    except StopIteration as error:
        raise ReferenceError("the tracking reference has no endheader") from error
    if end < 2 or end + 2 > len(lines):
        raise ReferenceError("the tracking reference is truncated")
    header: dict[str, str] = {}
    for line in lines[1:end]:
        stripped = line.strip()
        if not stripped:
            continue
        if "=" not in stripped:
            raise ReferenceError("the tracking reference has a malformed header line")
        key, value = stripped.split("=", 1)
        key = key.strip().lower()
        if not key or key in header:
            raise ReferenceError("the tracking reference has a duplicate or empty header key")
        header[key] = value.strip()
    if header.get("version") != "1":
        raise ReferenceError("the tracking reference does not declare Storage version 1")
    if header.get("indegrees", "").lower() != "no":
        raise ReferenceError("the tracking reference must declare inDegrees=no")
    try:
        declared_rows = int(header["nrows"])
        declared_columns = int(header["ncolumns"])
    except (KeyError, ValueError) as error:
        raise ReferenceError("the tracking reference lacks numeric nRows/nColumns") from error
    if declared_rows != fixture.REFERENCE_ROWS:
        raise ReferenceError(
            f"the tracking reference declares {declared_rows} rows, not {fixture.REFERENCE_ROWS}"
        )
    columns = tuple(lines[end + 1].split())
    if columns != _EXPECTED_COLUMNS or declared_columns != len(columns):
        raise ReferenceError("the tracking reference columns are not the declared columns")
    data_lines = lines[end + 2 :]
    if len(data_lines) != declared_rows:
        raise ReferenceError(
            f"the tracking reference has {len(data_lines)} data rows, not {declared_rows}"
        )
    times: list[float] = []
    hip: list[float] = []
    knee: list[float] = []
    for row_index, line in enumerate(data_lines, start=1):
        tokens = line.split()
        if len(tokens) != len(columns):
            raise ReferenceError(
                f"the tracking reference row {row_index} has {len(tokens)} fields, not "
                f"{len(columns)}"
            )
        try:
            values = [float(token) for token in tokens]
        except ValueError as error:
            raise ReferenceError(
                f"the tracking reference row {row_index} is not numeric"
            ) from error
        if any(not math.isfinite(value) for value in values):
            raise ReferenceError(f"the tracking reference row {row_index} is not finite")
        times.append(values[0])
        hip.append(values[1])
        knee.append(values[2])
    for index, (observed, expected) in enumerate(
        zip(times, fixture.REFERENCE_TIMES_S, strict=True), start=1
    ):
        if abs(observed - expected) > _TIME_TOLERANCE_S:
            raise ReferenceError(
                f"the tracking reference time at row {index} is off the declared 1 ms grid"
            )
    for index, time_s in enumerate(times, start=1):
        if index > 1 and time_s <= times[index - 2]:
            raise ReferenceError("the tracking reference time is not strictly increasing")
        expected_hip, expected_knee = fixture.reference_angles(time_s)
        if abs(hip[index - 1] - expected_hip) > 1e-8:
            raise ReferenceError(
                f"the tracking reference hip value at row {index} is not the declared reference"
            )
        if abs(knee[index - 1] - expected_knee) > 1e-8:
            raise ReferenceError(
                f"the tracking reference knee value at row {index} is not the declared reference"
            )
    return ReferenceData(times=tuple(times), hip_angle=tuple(hip), knee_angle=tuple(knee))
