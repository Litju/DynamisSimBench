"""The supervisor's optional stderr line observer is live, bounded and exception-safe."""

from __future__ import annotations

import ctypes
import os
import threading
import time
from pathlib import Path

import pytest

from dynamisbench.evidence import verify_sealed_bundle
from dynamisbench.execution import (
    RefusalCode,
    RunLifecycleState,
    execute_preflighted,
)
from dynamisbench.execution.solver_progress import (
    SolverOutcome,
    SolverProgress,
    parse_solver_line,
)
from dynamisbench.workspace import PersistenceClass
from tests.execution.support import (
    ExecutionFixture,
    build_fixture,
    preflight,
    worker_manifest,
)

PROGRESS_WORKER = Path(__file__).resolve().parent / "workers" / "progress_worker.py"


def _pid_is_alive(pid: int) -> bool:
    if os.name == "nt":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_until(predicate, *, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def _manifest(
    fixture: ExecutionFixture,
    mode: str,
    *,
    timeout_seconds: float = 30.0,
    max_log_bytes: int = 256 * 1024,
):
    return worker_manifest(
        fixture,
        script=PROGRESS_WORKER,
        arguments=(mode,),
        timeout_seconds=timeout_seconds,
        max_log_bytes=max_log_bytes,
    )


def test_progress_lines_arrive_before_the_worker_exits(tmp_path: Path) -> None:
    fixture = build_fixture(tmp_path)
    manifest = _manifest(fixture, "stream-and-sleep")
    cancel = threading.Event()
    received: list[bytes] = []
    arrived = threading.Event()

    def observe(line: bytes) -> None:
        received.append(line)
        arrived.set()

    outcomes = []
    started = time.monotonic()
    runner = threading.Thread(
        target=lambda: outcomes.append(
            execute_preflighted(
                preflight(fixture, manifest),
                cancel_event=cancel,
                stderr_line_observer=observe,
            )
        )
    )
    runner.start()
    try:
        assert arrived.wait(10.0), "the progress line did not arrive while the worker slept"
        assert runner.is_alive()
        assert time.monotonic() - started < 10.0
        assert len(received) >= 1
        parsed = parse_solver_line(received[0])
        assert isinstance(parsed, SolverProgress)
        assert parsed.iteration == 0
        assert received[0].startswith(b"dynamisbench-solver-progress/1 ")
        assert received[0].endswith(b"\n")
        cancel.set()
        runner.join(10.0)
        assert not runner.is_alive()
        result = outcomes[0].result
        assert result.state is RunLifecycleState.CANCELED
        assert {item.code for item in result.refusals} == {RefusalCode.WORKER_CANCELED}
        assert result.worker_reaped
        assert result.process_tree_cleaned
        assert result.worker_pid is not None
        assert not _pid_is_alive(result.worker_pid)
    finally:
        cancel.set()
        runner.join(10.0)


def test_cancel_while_streaming_stops_the_worker_and_keeps_its_log(tmp_path: Path) -> None:
    fixture = build_fixture(tmp_path)
    manifest = _manifest(fixture, "stream-forever")
    cancel = threading.Event()
    received: list[SolverProgress] = []
    arrived = threading.Event()

    def observe(line: bytes) -> None:
        parsed = parse_solver_line(line)
        if isinstance(parsed, SolverProgress):
            received.append(parsed)
            if len(received) >= 3:
                arrived.set()
                cancel.set()

    started = time.monotonic()
    result = execute_preflighted(
        preflight(fixture, manifest),
        cancel_event=cancel,
        stderr_line_observer=observe,
    ).result
    elapsed = time.monotonic() - started

    assert arrived.is_set()
    assert len(received) >= 3
    assert result.state is RunLifecycleState.CANCELED
    assert {item.code for item in result.refusals} == {RefusalCode.WORKER_CANCELED}
    assert result.worker_reaped
    assert result.process_tree_cleaned
    assert result.worker_pid is not None
    assert not _pid_is_alive(result.worker_pid)
    assert elapsed < 15.0
    assert result.log_reference == "logs/worker.stderr.txt"


def test_a_blocking_stderr_observer_cannot_delay_timeout_or_cleanup(tmp_path: Path) -> None:
    fixture = build_fixture(tmp_path)
    manifest = _manifest(fixture, "stream-and-sleep", timeout_seconds=0.4)
    entered = threading.Event()
    release = threading.Event()

    def block(line: bytes) -> None:
        entered.set()
        release.wait(60.0)

    outcomes = []
    runner = threading.Thread(
        target=lambda: outcomes.append(
            execute_preflighted(preflight(fixture, manifest), stderr_line_observer=block)
        )
    )
    started = time.monotonic()
    runner.start()
    try:
        assert entered.wait(10.0)
        runner.join(10.0)
        elapsed = time.monotonic() - started
        assert not runner.is_alive()
        result = outcomes[0].result
        assert result.state is RunLifecycleState.TIMED_OUT
        assert {item.code for item in result.refusals} == {RefusalCode.WORKER_TIMEOUT}
        assert result.worker_reaped
        assert result.process_tree_cleaned
        assert result.worker_pid is not None
        assert not _pid_is_alive(result.worker_pid)
        assert elapsed < 10.0
    finally:
        release.set()
        runner.join(10.0)


def test_a_raising_stderr_observer_cannot_fail_a_completed_run(tmp_path: Path) -> None:
    fixture = build_fixture(tmp_path)
    manifest = _manifest(fixture, "noise-and-valid")
    seen: list[bytes] = []

    def raise_always(line: bytes) -> None:
        seen.append(line)
        raise RuntimeError("observer failure")

    supervised = execute_preflighted(
        preflight(fixture, manifest), stderr_line_observer=raise_always
    )
    result = supervised.result

    assert result.state is RunLifecycleState.COMPLETED
    assert result.refusals == ()
    assert len(seen) == 2
    assert isinstance(parse_solver_line(seen[0]), SolverProgress)
    assert isinstance(parse_solver_line(seen[1]), SolverOutcome)
    assert supervised.finalize().manifest.outcome.value == "succeeded"


def test_noise_oversize_and_non_ascii_lines_never_reach_the_observer(tmp_path: Path) -> None:
    fixture = build_fixture(tmp_path)
    manifest = _manifest(fixture, "noise-and-valid")
    received: list[bytes] = []

    supervised = execute_preflighted(
        preflight(fixture, manifest), stderr_line_observer=received.append
    )
    result = supervised.result

    assert result.state is RunLifecycleState.COMPLETED
    assert len(received) == 2
    first = parse_solver_line(received[0])
    second = parse_solver_line(received[1])
    assert isinstance(first, SolverProgress)
    assert first.iteration == 2
    assert isinstance(second, SolverOutcome)
    assert second.outcome == "iteration_limit"
    assert not result.stderr_truncated
    written = (
        fixture.workspace.location(PersistenceClass.STAGING).path
        / fixture.run_id
        / "logs"
        / "worker.stderr.txt"
    ).read_bytes()
    assert b"ordinary diagnostic line\n" in written
    assert b"x" * 4096 in written
    assert b'{"truncated":' in written
    assert b"\xc3\xa9" in written


def test_a_flood_beyond_the_queue_drops_oldest_and_never_blocks_return(
    tmp_path: Path,
) -> None:
    fixture = build_fixture(tmp_path)
    manifest = _manifest(fixture, "flood")
    entered = threading.Event()
    release = threading.Event()
    observed: list[int] = []

    def observe(line: bytes) -> None:
        parsed = parse_solver_line(line)
        if isinstance(parsed, SolverProgress):
            observed.append(parsed.iteration)
            if len(observed) == 1:
                entered.set()
                release.wait(60.0)

    outcomes = []
    started = time.monotonic()
    runner = threading.Thread(
        target=lambda: outcomes.append(
            execute_preflighted(preflight(fixture, manifest), stderr_line_observer=observe)
        )
    )
    runner.start()
    try:
        assert entered.wait(10.0)
        runner.join(10.0)
        elapsed = time.monotonic() - started
        assert not runner.is_alive()
        assert outcomes[0].result.state is RunLifecycleState.COMPLETED
        assert elapsed < 10.0
        release.set()
        assert _wait_until(lambda: 199 in observed, timeout=5.0)
        # Which line the observer sees first depends on thread scheduling. What the bounded
        # drop-oldest queue guarantees is one in-flight line plus at most one full queue, in
        # order, ending with the newest line, with the overflow discarded.
        assert observed == sorted(set(observed))
        assert len(observed) <= 65
        assert observed[-1] == 199
    finally:
        release.set()
        runner.join(10.0)


@pytest.mark.parametrize("max_log_bytes", [256 * 1024, 128], ids=["full", "truncated"])
def test_sealed_stderr_is_identical_with_and_without_the_observer(
    tmp_path: Path, max_log_bytes: int
) -> None:
    logs: list[bytes] = []
    results = {}
    for label in ("without", "with"):
        root = tmp_path / label
        root.mkdir()
        fixture = build_fixture(root)
        manifest = _manifest(fixture, "fixed-stderr", max_log_bytes=max_log_bytes)
        received: list[bytes] = []
        supervised = execute_preflighted(
            preflight(fixture, manifest),
            stderr_line_observer=received.append if label == "with" else None,
        )
        result = supervised.result
        assert result.state is RunLifecycleState.COMPLETED
        assert result.refusals == ()
        staged = (
            fixture.workspace.location(PersistenceClass.STAGING).path
            / fixture.run_id
            / "logs"
            / "worker.stderr.txt"
        ).read_bytes()
        sealed = supervised.finalize()
        verification = verify_sealed_bundle(fixture.workspace, fixture.run_id)
        assert verification.is_valid
        assert verification.bundle is not None
        assert verification.bundle.path.joinpath("logs", "worker.stderr.txt").read_bytes() == staged
        logs.append(staged)
        results[label] = (result.stderr_truncated, result.log_reference, sealed)
        if label == "with":
            assert len(received) == 2
            assert isinstance(parse_solver_line(received[0]), SolverProgress)
            assert isinstance(parse_solver_line(received[1]), SolverOutcome)
        else:
            assert received == []
    assert logs[0] == logs[1]
    assert results["with"][0] == results["without"][0]
    assert results["with"][1] == results["without"][1]
    if max_log_bytes == 128:
        assert results["with"][0] is True
        assert len(logs[0]) == 128
    else:
        assert results["with"][0] is False
        assert b"prefix noise\n" in logs[0]
        assert b"trailing noise\n" in logs[0]
