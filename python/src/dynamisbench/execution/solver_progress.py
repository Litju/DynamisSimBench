"""Strict, bounded parsing of the optional solver stderr protocol.

This module is engine-independent and side-effect free. It defines the two line kinds a
worker may emit on stderr for solver visibility and turns one complete line into a frozen,
typed value. Everything else is rejected by returning ``None``: a different prefix, an
extra or missing key, a duplicate key, a value of the wrong type, a non-finite number, an
out-of-range number, a non-printable or non-ASCII character, an unknown outcome or an
oversized line. Worker bytes are untrusted display data and must never raise an exception,
become verification input or influence a run's state.

The binding wire format is documented in ``PROTOCOL.md``: one ASCII line, newline
terminated, bounded by 512 bytes for progress and 2048 bytes for an outcome, with a fixed
prefix followed by compact canonical JSON with sorted keys and finite numbers only.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Final, Literal, NoReturn, cast

__all__ = [
    "MAX_MAX_ITERATIONS",
    "MAX_MESH_INTERVALS",
    "MAX_OUTCOME_LINE_BYTES",
    "MAX_PROGRESS_LINE_BYTES",
    "MAX_REASON_CHARACTERS",
    "MAX_SOLVER_LEVELS",
    "MAX_SOLVER_STATUS_CHARACTERS",
    "OUTCOME_PREFIX",
    "OUTCOME_PREFIX_BYTES",
    "PROGRESS_PREFIX",
    "PROGRESS_PREFIX_BYTES",
    "SOLVER_OUTCOMES",
    "SolverLine",
    "SolverOutcome",
    "SolverOutcomeCode",
    "SolverProgress",
    "parse_solver_line",
    "parse_solver_outcome_line",
    "parse_solver_progress_line",
]

PROGRESS_PREFIX: Final = "dynamisbench-solver-progress/1 "
OUTCOME_PREFIX: Final = "dynamisbench-solver-outcome/1 "
PROGRESS_PREFIX_BYTES: Final = PROGRESS_PREFIX.encode("ascii")
OUTCOME_PREFIX_BYTES: Final = OUTCOME_PREFIX.encode("ascii")

MAX_PROGRESS_LINE_BYTES: Final = 512
MAX_OUTCOME_LINE_BYTES: Final = 2048
MAX_SOLVER_LEVELS: Final = 1000
MAX_MESH_INTERVALS: Final = 1_000_000
MAX_MAX_ITERATIONS: Final = 10_000_000
MAX_REASON_CHARACTERS: Final = 240
MAX_SOLVER_STATUS_CHARACTERS: Final = 128

type SolverOutcomeCode = Literal["infeasible", "iteration_limit", "not_converged", "gate_failed"]
SOLVER_OUTCOMES: Final[frozenset[str]] = frozenset(
    {"infeasible", "iteration_limit", "not_converged", "gate_failed"}
)

_PROGRESS_KEYS: Final[frozenset[str]] = frozenset(
    {
        "inf_du",
        "inf_pr",
        "iteration",
        "level",
        "levels",
        "max_iterations",
        "mesh_intervals",
        "objective",
    }
)
_OUTCOME_KEYS: Final[frozenset[str]] = frozenset(
    {
        "constraint_violation",
        "iterations",
        "level",
        "levels",
        "max_iterations",
        "mesh_intervals",
        "outcome",
        "reason",
        "rejected_objective",
        "solver_status",
    }
)


@dataclass(frozen=True, slots=True)
class SolverProgress:
    """One validated progress sample from a running solver; display data only."""

    level: int
    levels: int
    mesh_intervals: int
    max_iterations: int
    iteration: int
    objective: float | None
    inf_pr: float | None
    inf_du: float | None

    def as_json_object(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "levels": self.levels,
            "mesh_intervals": self.mesh_intervals,
            "max_iterations": self.max_iterations,
            "iteration": self.iteration,
            "objective": self.objective,
            "inf_pr": self.inf_pr,
            "inf_du": self.inf_du,
        }


@dataclass(frozen=True, slots=True)
class SolverOutcome:
    """One validated unsuccessful-solver outcome line; diagnostic evidence only."""

    outcome: SolverOutcomeCode
    solver_status: str
    level: int
    levels: int
    mesh_intervals: int
    max_iterations: int
    iterations: int
    constraint_violation: float | None
    rejected_objective: float | None
    reason: str

    def as_json_object(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "solver_status": self.solver_status,
            "level": self.level,
            "levels": self.levels,
            "mesh_intervals": self.mesh_intervals,
            "max_iterations": self.max_iterations,
            "iterations": self.iterations,
            "constraint_violation": self.constraint_violation,
            "rejected_objective": self.rejected_objective,
            "reason": self.reason,
        }


type SolverLine = SolverProgress | SolverOutcome


class _InvalidLineError(Exception):
    """Internal rejection signal; never leaves this module."""


def _reject_constant(value: str) -> NoReturn:
    raise _InvalidLineError(f"non-finite JSON constant {value}")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _InvalidLineError(f"duplicate key {key}")
        result[key] = value
    return result


def _payload_text(line: object, *, prefix: bytes, max_bytes: int) -> str | None:
    """Validate the byte frame and return the JSON payload, or ``None``."""
    if not isinstance(line, (bytes, bytearray)):
        return None
    raw = bytes(line)
    if len(raw) > max_bytes:
        return None
    if raw.endswith(b"\n"):
        raw = raw[:-1]
    if not raw.startswith(prefix):
        return None
    if any(byte < 0x20 or byte > 0x7E for byte in raw):
        return None
    payload = raw[len(prefix) :]
    if len(payload) < 2 or payload[0] != ord("{") or payload[-1] != ord("}"):
        return None
    try:
        return payload.decode("ascii")
    except UnicodeDecodeError:
        return None


def _json_object(text: str, keys: frozenset[str]) -> dict[str, Any]:
    try:
        parsed = json.loads(
            text,
            parse_constant=_reject_constant,
            object_pairs_hook=_unique_object,
        )
    except (ValueError, TypeError, RecursionError) as error:
        raise _InvalidLineError("payload is not one JSON value") from error
    if type(parsed) is not dict:
        raise _InvalidLineError("payload is not a JSON object")
    if set(parsed) != keys:
        raise _InvalidLineError("key set does not match the schema")
    return parsed


def _integer(
    obj: dict[str, Any],
    key: str,
    *,
    minimum: int,
    maximum: int | None = None,
) -> int:
    value = obj[key]
    if type(value) is not int:
        raise _InvalidLineError(f"{key} is not an integer")
    if value < minimum or (maximum is not None and value > maximum):
        raise _InvalidLineError(f"{key} is out of range")
    return value


def _number(
    obj: dict[str, Any],
    key: str,
    *,
    nullable: bool,
    minimum: float | None = None,
) -> float | None:
    value = obj[key]
    if value is None:
        if nullable:
            return None
        raise _InvalidLineError(f"{key} is not a number")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _InvalidLineError(f"{key} is not a number")
    try:
        number = float(value)
    except OverflowError as error:
        raise _InvalidLineError(f"{key} is not finite") from error
    if not math.isfinite(number):
        raise _InvalidLineError(f"{key} is not finite")
    if minimum is not None and number < minimum:
        raise _InvalidLineError(f"{key} is out of range")
    return number


def _printable_text(value: Any, *, maximum: int, allow_empty: bool) -> str:
    if type(value) is not str:
        raise _InvalidLineError("text field is not a string")
    if len(value) > maximum or (not allow_empty and not value):
        raise _InvalidLineError("text field is out of range")
    if any(ord(character) < 0x20 or ord(character) > 0x7E for character in value):
        raise _InvalidLineError("text field is not printable ASCII")
    return value


def _progress_from_text(text: str) -> SolverProgress:
    obj = _json_object(text, _PROGRESS_KEYS)
    levels = _integer(obj, "levels", minimum=1, maximum=MAX_SOLVER_LEVELS)
    level = _integer(obj, "level", minimum=1, maximum=levels)
    mesh_intervals = _integer(obj, "mesh_intervals", minimum=1, maximum=MAX_MESH_INTERVALS)
    max_iterations = _integer(obj, "max_iterations", minimum=1, maximum=MAX_MAX_ITERATIONS)
    iteration = _integer(obj, "iteration", minimum=0, maximum=max_iterations)
    objective = _number(obj, "objective", nullable=True)
    inf_pr = _number(obj, "inf_pr", nullable=True, minimum=0.0)
    inf_du = _number(obj, "inf_du", nullable=True, minimum=0.0)
    return SolverProgress(
        level=level,
        levels=levels,
        mesh_intervals=mesh_intervals,
        max_iterations=max_iterations,
        iteration=iteration,
        objective=objective,
        inf_pr=inf_pr,
        inf_du=inf_du,
    )


def _outcome_from_text(text: str) -> SolverOutcome:
    obj = _json_object(text, _OUTCOME_KEYS)
    levels = _integer(obj, "levels", minimum=1, maximum=MAX_SOLVER_LEVELS)
    level = _integer(obj, "level", minimum=1, maximum=levels)
    mesh_intervals = _integer(obj, "mesh_intervals", minimum=1, maximum=MAX_MESH_INTERVALS)
    max_iterations = _integer(obj, "max_iterations", minimum=1, maximum=MAX_MAX_ITERATIONS)
    iterations = _integer(obj, "iterations", minimum=0, maximum=max_iterations)
    outcome = obj["outcome"]
    if type(outcome) is not str or outcome not in SOLVER_OUTCOMES:
        raise _InvalidLineError("outcome is not in the closed vocabulary")
    solver_status = _printable_text(
        obj["solver_status"],
        maximum=MAX_SOLVER_STATUS_CHARACTERS,
        allow_empty=False,
    )
    reason = _printable_text(
        obj["reason"],
        maximum=MAX_REASON_CHARACTERS,
        allow_empty=True,
    )
    constraint_violation = _number(obj, "constraint_violation", nullable=True, minimum=0.0)
    rejected_objective = _number(obj, "rejected_objective", nullable=True)
    return SolverOutcome(
        outcome=cast(SolverOutcomeCode, outcome),
        solver_status=solver_status,
        level=level,
        levels=levels,
        mesh_intervals=mesh_intervals,
        max_iterations=max_iterations,
        iterations=iterations,
        constraint_violation=constraint_violation,
        rejected_objective=rejected_objective,
        reason=reason,
    )


def parse_solver_progress_line(line: bytes) -> SolverProgress | None:
    """Parse one complete progress line, or return ``None`` for anything invalid."""
    try:
        text = _payload_text(line, prefix=PROGRESS_PREFIX_BYTES, max_bytes=MAX_PROGRESS_LINE_BYTES)
        if text is None:
            return None
        return _progress_from_text(text)
    except Exception:  # noqa: BLE001 - worker bytes must never raise
        return None


def parse_solver_outcome_line(line: bytes) -> SolverOutcome | None:
    """Parse one complete outcome line, or return ``None`` for anything invalid."""
    try:
        text = _payload_text(line, prefix=OUTCOME_PREFIX_BYTES, max_bytes=MAX_OUTCOME_LINE_BYTES)
        if text is None:
            return None
        return _outcome_from_text(text)
    except Exception:  # noqa: BLE001 - worker bytes must never raise
        return None


def parse_solver_line(line: bytes) -> SolverLine | None:
    """Parse either solver line kind by its exact prefix, or return ``None``."""
    try:
        if not isinstance(line, (bytes, bytearray)):
            return None
        raw = bytes(line)
        if raw.startswith(PROGRESS_PREFIX_BYTES):
            return parse_solver_progress_line(raw)
        if raw.startswith(OUTCOME_PREFIX_BYTES):
            return parse_solver_outcome_line(raw)
        return None
    except Exception:  # noqa: BLE001 - worker bytes must never raise
        return None
