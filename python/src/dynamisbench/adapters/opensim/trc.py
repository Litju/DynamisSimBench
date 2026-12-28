"""Bounded TRC marker-recording parser and writer for the OpenSim fixture.

Pure Python; no engine import. The parser admits only the declared modality: a bounded
UTF-8 OpenSim .trc marker file in metres with the exact required marker set, finite
coordinates, strictly increasing time and a declared sample rate. Missing markers,
unknown markers, non-finite values, non-monotonic or duplicate times, wrong units and
malformed rows are refused with a bounded reason; nothing is guessed or filled.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

__all__ = [
    "MAX_TRC_BYTES",
    "TrcData",
    "TrcError",
    "parse_trc",
    "write_trc_bytes",
]

MAX_TRC_BYTES: Final = 8 * 1024 * 1024
_MAX_TEXT: Final = 200


class TrcError(ValueError):
    """A marker recording is outside the admitted TRC subset."""

    def __init__(self, message: str) -> None:
        super().__init__(message[:_MAX_TEXT])


@dataclass(frozen=True, slots=True)
class TrcData:
    """The validated content of one marker recording."""

    sample_rate_hz: float
    units: str
    marker_names: tuple[str, ...]
    times: tuple[float, ...]
    frames: tuple[Mapping[str, tuple[float, float, float]], ...]

    def marker_column(self, marker: str) -> tuple[tuple[float, float, float], ...]:
        return tuple(frame[marker] for frame in self.frames)


def _parse_xyz(tokens: Sequence[str]) -> tuple[float, float, float]:
    if len(tokens) != 3:
        raise TrcError("a marker coordinate must have exactly three components")
    try:
        values = tuple(float(token) for token in tokens)
    except ValueError as error:
        raise TrcError("a marker coordinate is not numeric") from error
    if any(not math.isfinite(value) for value in values):
        raise TrcError("a marker coordinate is not finite")
    return values  # type: ignore[return-value]


def parse_trc(raw: bytes, *, expected_markers: Sequence[str]) -> TrcData:
    """Parse one bounded TRC recording, refusing anything outside the admitted subset."""
    if len(raw) > MAX_TRC_BYTES:
        raise TrcError("the TRC recording exceeds the admitted byte bound")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise TrcError("the TRC recording is not valid UTF-8") from error
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    if len(lines) < 6:
        raise TrcError("the TRC recording is truncated")
    if not lines[0].startswith("PathFileType"):
        raise TrcError("the TRC recording lacks its PathFileType header")
    header_fields = [token.strip() for token in lines[1].split("\t")]
    if header_fields[:5] != [
        "DataRate",
        "CameraRate",
        "NumFrames",
        "NumMarkers",
        "Units",
    ]:
        raise TrcError("the TRC recording has an unexpected column header")
    meta = [token for token in lines[2].split("\t") if token != ""]
    if len(meta) < 5:
        raise TrcError("the TRC recording lacks its metadata row")
    try:
        data_rate = float(meta[0])
        num_frames = int(float(meta[2]))
        num_markers = int(float(meta[3]))
    except ValueError as error:
        raise TrcError("the TRC metadata row is not numeric") from error
    units = meta[4].strip().lower()
    if units != "m":
        raise TrcError(f"the TRC recording declares units {units!r}, not metres 'm'")
    if not (math.isfinite(data_rate) and data_rate > 0.0):
        raise TrcError("the TRC sample rate must be positive and finite")
    if num_frames <= 0 or num_markers <= 0:
        raise TrcError("the TRC frame and marker counts must be positive")
    expected = tuple(expected_markers)
    if len(set(expected)) != len(expected):
        raise TrcError("the expected marker list has duplicates")
    name_tokens = [token.strip() for token in lines[3].split("\t") if token.strip() != ""]
    if len(name_tokens) < 2 or name_tokens[0] != "Frame#":
        raise TrcError("the TRC marker header is malformed")
    marker_names = tuple(name_tokens[2:])
    if len(marker_names) != num_markers:
        raise TrcError("the TRC marker header does not match NumMarkers")
    if len(set(marker_names)) != len(marker_names):
        raise TrcError("the TRC recording contains duplicate marker names")
    if set(marker_names) != set(expected):
        missing = sorted(set(expected) - set(marker_names))
        extra = sorted(set(marker_names) - set(expected))
        raise TrcError(f"the TRC marker set is not admitted (missing {missing}, extra {extra})")
    data_lines = lines[5:]
    if len(data_lines) != num_frames:
        raise TrcError(
            f"the TRC recording has {len(data_lines)} data rows, not the declared {num_frames}"
        )
    times: list[float] = []
    frames: list[dict[str, tuple[float, float, float]]] = []
    previous_time: float | None = None
    for row_index, line in enumerate(data_lines, start=1):
        tokens = [token.strip() for token in line.split("\t") if token.strip() != ""]
        if len(tokens) != 2 + 3 * len(marker_names):
            raise TrcError(
                f"the TRC data row {row_index} has {len(tokens)} fields, not "
                f"{2 + 3 * len(marker_names)}"
            )
        try:
            frame_number = int(tokens[0])
            time = float(tokens[1])
        except ValueError as error:
            raise TrcError(
                f"the TRC data row {row_index} has a non-numeric frame or time"
            ) from error
        if frame_number != row_index:
            raise TrcError(f"the TRC row {row_index} is not frame {row_index}")
        if not math.isfinite(time):
            raise TrcError(f"the TRC row {row_index} has a non-finite time")
        if previous_time is not None and time <= previous_time:
            raise TrcError(f"the TRC time is not strictly increasing at row {row_index}")
        previous_time = time
        frame: dict[str, tuple[float, float, float]] = {}
        for index, marker in enumerate(marker_names):
            start = 2 + 3 * index
            frame[marker] = _parse_xyz(tokens[start : start + 3])
        times.append(time)
        frames.append(frame)
    return TrcData(
        sample_rate_hz=data_rate,
        units=units,
        marker_names=marker_names,
        times=tuple(times),
        frames=tuple(frames),
    )


def write_trc_bytes(
    *,
    filename: str,
    times: Sequence[float],
    frames: Sequence[Mapping[str, tuple[float, float, float]]],
    marker_names: Sequence[str],
    sample_rate_hz: float = 100.0,
) -> bytes:
    """Render deterministic TRC bytes for one synthetic marker recording."""
    if len(times) != len(frames) or not times:
        raise TrcError("a TRC recording needs one marker frame per timestamp")
    lines = [
        f"PathFileType\t4\t(X/Y/Z)\t{filename}",
        "DataRate\tCameraRate\tNumFrames\tNumMarkers\tUnits\tOrigDataRate\t"
        "OrigDataStartFrame\tOrigNumFrames",
        f"{sample_rate_hz:.6f}\t{sample_rate_hz:.6f}\t{len(times)}\t{len(marker_names)}\t"
        f"m\t{sample_rate_hz:.6f}\t1\t{len(times)}",
        "Frame#\tTime\t" + "\t\t".join(marker_names) + "\t",
        "\t"
        + "\t".join(
            f"X{index + 1}\tY{index + 1}\tZ{index + 1}" for index in range(len(marker_names))
        ),
    ]
    for row, (time, frame) in enumerate(zip(times, frames, strict=True), start=1):
        cells = []
        for marker in marker_names:
            x, y, z = frame[marker]
            cells.append(f"{x:.10f}\t{y:.10f}\t{z:.10f}")
        lines.append(f"{row}\t{time:.6f}\t" + "\t".join(cells))
    return ("\n".join(lines) + "\n").encode("utf-8")
