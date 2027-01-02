"""The solver stderr parser is strict, bounded and never raises on worker bytes."""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from typing import Any

import pytest

from dynamisbench.execution.solver_progress import (
    MAX_OUTCOME_LINE_BYTES,
    MAX_PROGRESS_LINE_BYTES,
    OUTCOME_PREFIX,
    PROGRESS_PREFIX,
    SolverOutcome,
    SolverProgress,
    parse_solver_line,
    parse_solver_outcome_line,
    parse_solver_progress_line,
)


def _line(prefix: str, payload: dict[str, Any]) -> bytes:
    text = prefix + json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return text.encode("ascii") + b"\n"


def _progress_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "inf_du": 0.25,
        "inf_pr": 0.5,
        "iteration": 4,
        "level": 2,
        "levels": 3,
        "max_iterations": 500,
        "mesh_intervals": 10,
        "objective": 0.125,
    }
    payload.update(overrides)
    return payload


def _outcome_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "constraint_violation": 0.75,
        "iterations": 3,
        "level": 1,
        "levels": 3,
        "max_iterations": 500,
        "mesh_intervals": 10,
        "outcome": "infeasible",
        "reason": "constraint violation above tolerance",
        "rejected_objective": 0.5,
        "solver_status": "Infeasible_Problem_Detected",
    }
    payload.update(overrides)
    return payload


def _progress_line(**overrides: Any) -> bytes:
    return _line(PROGRESS_PREFIX, _progress_payload(**overrides))


def _outcome_line(**overrides: Any) -> bytes:
    return _line(OUTCOME_PREFIX, _outcome_payload(**overrides))


def test_valid_progress_line_parses_into_a_frozen_value() -> None:
    parsed = parse_solver_progress_line(_progress_line())
    assert parsed is not None
    assert parsed == SolverProgress(
        level=2,
        levels=3,
        mesh_intervals=10,
        max_iterations=500,
        iteration=4,
        objective=0.125,
        inf_pr=0.5,
        inf_du=0.25,
    )
    assert parse_solver_progress_line(_progress_line().rstrip(b"\n")) == parsed
    assert parse_solver_line(_progress_line()) == parsed
    assert parsed.as_json_object() == {
        "level": 2,
        "levels": 3,
        "mesh_intervals": 10,
        "max_iterations": 500,
        "iteration": 4,
        "objective": 0.125,
        "inf_pr": 0.5,
        "inf_du": 0.25,
    }
    with pytest.raises(FrozenInstanceError):
        parsed.iteration = 9  # type: ignore[misc]


def test_level_start_progress_allows_null_measurements() -> None:
    parsed = parse_solver_progress_line(
        _progress_line(iteration=0, objective=None, inf_pr=None, inf_du=None)
    )
    assert parsed is not None
    assert parsed.iteration == 0
    assert parsed.objective is None
    assert parsed.inf_pr is None
    assert parsed.inf_du is None


@pytest.mark.parametrize(
    "outcome", ["infeasible", "iteration_limit", "not_converged", "gate_failed"]
)
def test_valid_outcome_line_parses_into_a_frozen_value(outcome: str) -> None:
    line = _outcome_line(outcome=outcome)
    parsed = parse_solver_outcome_line(line)
    assert isinstance(parsed, SolverOutcome)
    assert parsed.outcome == outcome
    assert parsed.solver_status == "Infeasible_Problem_Detected"
    assert parsed.as_json_object() == {
        "outcome": outcome,
        "solver_status": "Infeasible_Problem_Detected",
        "level": 1,
        "levels": 3,
        "mesh_intervals": 10,
        "max_iterations": 500,
        "iterations": 3,
        "constraint_violation": 0.75,
        "rejected_objective": 0.5,
        "reason": "constraint violation above tolerance",
    }
    assert parse_solver_line(line) == parsed
    with pytest.raises(FrozenInstanceError):
        parsed.iterations = 9  # type: ignore[misc]


def test_outcome_allows_null_measurements() -> None:
    parsed = parse_solver_outcome_line(
        _outcome_line(constraint_violation=None, rejected_objective=None)
    )
    assert parsed is not None
    assert parsed.constraint_violation is None
    assert parsed.rejected_objective is None


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param(_progress_payload(extra=1), id="unknown-key"),
        pytest.param({k: v for k, v in _progress_payload().items() if k != "inf_pr"}, id="missing"),
        pytest.param(_progress_payload(iteration=True), id="bool-int"),
        pytest.param(_progress_payload(iteration=1.0), id="float-iteration"),
        pytest.param(_progress_payload(objective="1.0"), id="string-objective"),
        pytest.param(_progress_payload(level=0), id="level-zero"),
        pytest.param(_progress_payload(level=4, levels=3), id="level-above-levels"),
        pytest.param(_progress_payload(levels=0), id="levels-zero"),
        pytest.param(_progress_payload(mesh_intervals=0), id="mesh-zero"),
        pytest.param(_progress_payload(max_iterations=0), id="max-iterations-zero"),
        pytest.param(_progress_payload(iteration=501), id="iteration-above-max"),
        pytest.param(_progress_payload(inf_pr=-0.1), id="negative-inf-pr"),
        pytest.param(_progress_payload(inf_du=-0.1), id="negative-inf-du"),
        pytest.param(_progress_payload(objective=None), id="objective-null-ok"),
    ],
)
def test_progress_rejects_bad_fields(payload: dict[str, Any]) -> None:
    parsed = parse_solver_progress_line(_line(PROGRESS_PREFIX, payload))
    if payload.get("objective", 0) is None:
        assert parsed is not None
    else:
        assert parsed is None


def test_progress_rejects_non_finite_numbers_and_duplicate_keys() -> None:
    for constant in ("NaN", "Infinity", "-Infinity"):
        raw = (
            PROGRESS_PREFIX.encode("ascii")
            + (
                '{"inf_du":0.25,"inf_pr":0.5,"iteration":1,"level":1,"levels":3,'
                f'"max_iterations":500,"mesh_intervals":10,"objective":{constant}}}'
            ).encode("ascii")
            + b"\n"
        )
        assert parse_solver_progress_line(raw) is None
    overflow = (
        PROGRESS_PREFIX.encode("ascii")
        + (
            '{"inf_du":0.25,"inf_pr":0.5,"iteration":1,"level":1,"levels":3,'
            '"max_iterations":500,"mesh_intervals":10,"objective":1e999}'
        ).encode("ascii")
        + b"\n"
    )
    assert parse_solver_progress_line(overflow) is None
    duplicate = (
        PROGRESS_PREFIX.encode("ascii")
        + (
            '{"inf_du":0.25,"inf_du":0.5,"inf_pr":0.5,"iteration":1,"level":1,'
            '"levels":3,"max_iterations":500,"mesh_intervals":10,"objective":0.1}'
        ).encode("ascii")
        + b"\n"
    )
    assert parse_solver_progress_line(duplicate) is None


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"outcome": "unknown"}, id="unknown-outcome"),
        pytest.param({"outcome": "solved"}, id="solved-not-an-outcome"),
        pytest.param({"outcome": 1}, id="non-string-outcome"),
        pytest.param({"solver_status": ""}, id="empty-status"),
        pytest.param({"solver_status": "bad\nstatus"}, id="status-control"),
        pytest.param({"solver_status": "café"}, id="status-non-ascii"),
        pytest.param({"solver_status": "x" * 129}, id="status-too-long"),
        pytest.param({"reason": "r" * 241}, id="reason-too-long"),
        pytest.param({"reason": "bad\x01reason"}, id="reason-control"),
        pytest.param({"reason": "naïve"}, id="reason-non-ascii"),
        pytest.param({"reason": 1}, id="reason-wrong-type"),
        pytest.param({"iterations": 501}, id="iterations-above-max"),
        pytest.param({"iterations": -1}, id="iterations-negative"),
        pytest.param({"constraint_violation": -0.1}, id="negative-violation"),
        pytest.param({"constraint_violation": "0.1"}, id="violation-wrong-type"),
        pytest.param({"rejected_objective": True}, id="rejected-objective-bool"),
        pytest.param({"level": 0}, id="level-zero"),
        pytest.param({"level": 4}, id="level-above-levels"),
    ],
)
def test_outcome_rejects_bad_fields(overrides: dict[str, Any]) -> None:
    assert parse_solver_outcome_line(_outcome_line(**overrides)) is None


def test_lines_are_bounded_by_length_and_ascii_frame() -> None:
    progress_spaces = (
        PROGRESS_PREFIX.encode("ascii")
        + b'{"inf_du":0.25,"inf_pr":0.5,"iteration":1,"level":1,"levels":3,'
        + b'"max_iterations":500,"mesh_intervals":10,"objective":0.1'
        + b" " * MAX_PROGRESS_LINE_BYTES
        + b"}\n"
    )
    assert len(progress_spaces) > MAX_PROGRESS_LINE_BYTES
    assert parse_solver_progress_line(progress_spaces) is None

    outcome_spaces = (
        OUTCOME_PREFIX.encode("ascii")
        + json.dumps(_outcome_payload(), sort_keys=True, separators=(",", ":")).encode("ascii")
        + b" "
        + b" " * MAX_OUTCOME_LINE_BYTES
        + b"\n"
    )
    assert len(outcome_spaces) > MAX_OUTCOME_LINE_BYTES
    assert parse_solver_outcome_line(outcome_spaces) is None

    # Wrong prefix, wrong kind under the other parser, truncated JSON and trailing noise.
    assert parse_solver_line(_outcome_line()).__class__ is SolverOutcome
    assert parse_solver_progress_line(_outcome_line()) is None
    assert parse_solver_outcome_line(_progress_line()) is None
    assert parse_solver_line(_progress_line()[:-2]) is None
    assert parse_solver_line(_progress_line()[:-1] + b" x\n") is None
    assert parse_solver_line(b"other" + _progress_line()) is None
    non_ascii = (
        PROGRESS_PREFIX.encode("ascii")
        + (
            '{"inf_du":0.25,"inf_pr":0.5,"iteration":1,"level":1,"levels":3,'
            '"max_iterations":500,"mesh_intervals":10,"objective":0.1}'
        )
        .encode("ascii")
        .replace(b"0.1", b"\xc3\xa9")
        + b"\n"
    )
    assert parse_solver_progress_line(non_ascii) is None
    assert parse_solver_progress_line(_progress_line()[:-1] + b" \n") is None
    assert parse_solver_progress_line(b"") is None
    assert parse_solver_progress_line(b"\n") is None


def test_parser_never_raises_on_hostile_worker_bytes() -> None:
    samples: list[object] = [
        b"",
        b"\x00\x01\x02",
        PROGRESS_PREFIX.encode("ascii") + b"\xff\xfe\n",
        PROGRESS_PREFIX.encode("ascii") + b"[" * 2000 + b"\n",
        PROGRESS_PREFIX.encode("ascii") + b"{" * 1000 + b"\n",
        OUTCOME_PREFIX.encode("ascii") + b"null\n",
        b"A" * (MAX_OUTCOME_LINE_BYTES * 4),
        b"\n\n\n",
        b" " * 4096,
        None,
        "not bytes",
        123,
        memoryview(_progress_line()),
    ]
    for sample in samples:
        assert parse_solver_line(sample) is None  # type: ignore[arg-type]
        assert parse_solver_progress_line(sample) is None  # type: ignore[arg-type]
        assert parse_solver_outcome_line(sample) is None  # type: ignore[arg-type]
