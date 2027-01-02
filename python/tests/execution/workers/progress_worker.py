#!/usr/bin/env python
"""Test-only worker that emits solver protocol lines on stderr while it runs."""

from __future__ import annotations

import json
import sys
import time
from typing import Any, NoReturn

MAX_MESSAGE_BYTES = 1024 * 1024
PROGRESS_PREFIX = "dynamisbench-solver-progress/1 "
OUTCOME_PREFIX = "dynamisbench-solver-outcome/1 "


def _refuse(message: str) -> NoReturn:
    sys.stderr.write(f"progress worker: {message}\n")
    raise SystemExit(2)


def _request() -> dict[str, Any]:
    raw = sys.stdin.buffer.read(MAX_MESSAGE_BYTES + 1)
    if len(raw) > MAX_MESSAGE_BYTES:
        _refuse("request exceeds the protocol message bound")
    try:
        request = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        _refuse("request is not one JSON object")
    if not isinstance(request, dict) or request.get("protocol_version") != 1:
        _refuse("request is not protocol v1")
    return request


def _progress(iteration: int) -> bytes:
    payload = {
        "inf_du": 0.25,
        "inf_pr": 0.5,
        "iteration": iteration,
        "level": 1,
        "levels": 3,
        "max_iterations": 1000,
        "mesh_intervals": 10,
        "objective": 0.125,
    }
    text = PROGRESS_PREFIX + json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return text.encode("ascii") + b"\n"


def _outcome() -> bytes:
    payload = {
        "constraint_violation": 0.75,
        "iterations": 3,
        "level": 1,
        "levels": 3,
        "max_iterations": 3,
        "mesh_intervals": 10,
        "outcome": "iteration_limit",
        "reason": "iteration budget exhausted",
        "rejected_objective": 0.5,
        "solver_status": "Maximum_Iterations_Exceeded",
    }
    text = OUTCOME_PREFIX + json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return text.encode("ascii") + b"\n"


def _write_stderr(data: bytes) -> None:
    sys.stderr.buffer.write(data)
    sys.stderr.buffer.flush()


def _write_response(request: dict[str, Any]) -> None:
    response = {
        "adapter": request["adapter"],
        "environment": request["environment"],
        "execution_fingerprint": request["execution_fingerprint"],
        "message": "progress test worker completed",
        "protocol_version": 1,
        "run_id": request["run_id"],
        "schema_version": 1,
        "status": "completed",
    }
    sys.stdout.write(json.dumps(response, sort_keys=True, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "stream-and-sleep"
    request = _request()

    if mode == "stream-and-sleep":
        _write_stderr(_progress(0))
        time.sleep(60)
        return 0
    if mode == "stream-forever":
        iteration = 0
        while True:
            _write_stderr(_progress(iteration))
            iteration += 1
            time.sleep(0.01)
    if mode == "flood":
        for iteration in range(200):
            _write_stderr(_progress(iteration))
        _write_response(request)
        return 0
    if mode == "noise-and-valid":
        _write_stderr(b"ordinary diagnostic line\n")
        _write_stderr(PROGRESS_PREFIX.encode("ascii") + b'{"bad": "\xc3\xa9"}\n')
        oversized = _progress(1)[:-1] + b" " * 600 + b"\n"
        _write_stderr(oversized)
        _write_stderr(b"x" * 4096 + b"\n")
        _write_stderr(_progress(2))
        _write_stderr(_outcome())
        _write_stderr(PROGRESS_PREFIX.encode("ascii") + b'{"truncated":')
        _write_response(request)
        return 0
    if mode == "fixed-stderr":
        _write_stderr(b"prefix noise\n")
        _write_stderr(_progress(1))
        _write_stderr(_outcome())
        _write_stderr(b"trailing noise\n")
        _write_response(request)
        return 0
    _refuse(f"unknown mode {mode!r}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
