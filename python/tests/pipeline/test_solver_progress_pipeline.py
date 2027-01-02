"""Coordinator mapping and API exposure of optional solver progress."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

import dynamisbench.pipeline.coordinator as coordinator_module
from dynamisbench.api import API_V1_PREFIX, create_app
from dynamisbench.execution import PreflightDecision, RunLifecycleState
from dynamisbench.execution.solver_progress import (
    OUTCOME_PREFIX,
    PROGRESS_PREFIX,
    SolverOutcome,
    SolverProgress,
    parse_solver_line,
)
from dynamisbench.pipeline.coordinator import (
    ROUTE_PREPARATION_MESSAGE,
    RunCoordinator,
    RunProgress,
    _failed_execution_message,
    _solver_progress_observer,
)
from dynamisbench.workspace import initialize_workspace
from tests.api.workspace_routes import HEADERS, open_route


def _line(prefix: str, payload: dict[str, Any]) -> bytes:
    text = prefix + json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return text.encode("ascii") + b"\n"


def _progress_line(iteration: int, **overrides: Any) -> bytes:
    payload: dict[str, Any] = {
        "inf_du": 0.25,
        "inf_pr": 0.5,
        "iteration": iteration,
        "level": 1,
        "levels": 3,
        "max_iterations": 500,
        "mesh_intervals": 10,
        "objective": 0.125,
    }
    payload.update(overrides)
    return _line(PROGRESS_PREFIX, payload)


def _outcome_line(outcome: str = "infeasible") -> bytes:
    payload: dict[str, Any] = {
        "constraint_violation": 0.75,
        "iterations": 3,
        "level": 1,
        "levels": 3,
        "max_iterations": 500,
        "mesh_intervals": 10,
        "outcome": outcome,
        "reason": "constraint violation above tolerance",
        "rejected_objective": 0.5,
        "solver_status": "Infeasible_Problem_Detected",
    }
    return _line(OUTCOME_PREFIX, payload)


def test_run_progress_serialises_solver_fields_and_defaults_to_none() -> None:
    progress = RunProgress("run-0000000000-001", "ws", "study", "case", {})
    payload = progress.as_json_object()
    assert payload["solver"] is None
    assert payload["solver_outcome"] is None

    _solver_progress_observer(progress)(_progress_line(4))
    _solver_progress_observer(progress)(_outcome_line("iteration_limit"))
    payload = progress.as_json_object()
    assert payload["solver"] == {
        "level": 1,
        "levels": 3,
        "mesh_intervals": 10,
        "max_iterations": 500,
        "iteration": 4,
        "objective": 0.125,
        "inf_pr": 0.5,
        "inf_du": 0.25,
    }
    assert payload["solver_outcome"]["outcome"] == "iteration_limit"
    assert payload["solver_outcome"]["rejected_objective"] == 0.5


def test_solver_observer_keeps_latest_valid_progress_and_ignores_invalid_lines() -> None:
    progress = RunProgress("run-0000000000-001", "ws", "study", "case", {})
    observe = _solver_progress_observer(progress)
    observe(_progress_line(1))
    observe(b"not a solver line\n")
    observe(_progress_line(2, objective=0.25))
    observe(_progress_line(3) + b"garbage")
    assert isinstance(progress.solver, SolverProgress)
    assert progress.solver.iteration == 2
    assert progress.solver.objective == 0.25
    assert progress.solver_outcome is None
    observe(_outcome_line("gate_failed"))
    assert isinstance(progress.solver_outcome, SolverOutcome)
    assert progress.solver_outcome.outcome == "gate_failed"
    assert isinstance(parse_solver_line(_outcome_line()), SolverOutcome)


def test_failed_execution_message_states_a_solver_outcome_plainly() -> None:
    progress = RunProgress("run-0000000000-001", "ws", "study", "case", {})
    assert _failed_execution_message(progress) == "sealed as evidence of a failed execution"
    _solver_progress_observer(progress)(_outcome_line("infeasible"))
    assert (
        _failed_execution_message(progress)
        == "optimization unsuccessful: infeasible; sealed as evidence of a failed execution"
    )


class _FakeResult:
    def __init__(self, state: RunLifecycleState) -> None:
        self.state = state
        self.refusals: tuple[object, ...] = ()


class _FakeSupervised:
    def __init__(self, state: RunLifecycleState) -> None:
        self.result = _FakeResult(state)
        self.finalized = False

    def finalize(self) -> SimpleNamespace:
        self.finalized = True
        return SimpleNamespace(evidence_digest=SimpleNamespace(hex="a" * 64))


def _run_execute(
    monkeypatch: pytest.MonkeyPatch,
    *,
    adapter: object,
    emit_lines: tuple[bytes, ...],
    result_state: RunLifecycleState,
    read_result: Any = None,
    derived_outcome: str = "succeeded",
) -> tuple[RunProgress, dict[str, Any]]:
    captured: dict[str, Any] = {}
    request = SimpleNamespace(
        run_id="run-0000000000-001",
        execution_fingerprint="f" * 64,
        adapter="adapter",
    )
    prepared = SimpleNamespace(
        planned_run=object(),
        realization=SimpleNamespace(realization_id="rl.test", version="1.0.0"),
        environment=object(),
        selection=SimpleNamespace(manifest=object()),
        benchmark=object(),
        scenario=object(),
        system_under_test=object(),
        study=SimpleNamespace(study_id="st.test", version="1.0.0"),
        case_id="case",
        configuration={},
        experiment=None,
    )
    monkeypatch.setattr(
        coordinator_module,
        "preflight_run",
        lambda *args, **kwargs: SimpleNamespace(
            report=SimpleNamespace(decision=PreflightDecision.READY, refusals=()),
            request=request,
        ),
    )
    monkeypatch.setattr(coordinator_module, "prepare_execution_inputs", lambda *a, **k: object())
    monkeypatch.setattr(coordinator_module, "_adapter_for", lambda identifier, version: adapter)

    def fake_execute(admission: object, **kwargs: Any) -> _FakeSupervised:
        captured.update(kwargs)
        observer = kwargs["stderr_line_observer"]
        if observer is not None:
            for line in emit_lines:
                observer(line)
        return _FakeSupervised(result_state)

    monkeypatch.setattr(coordinator_module, "execute_preflighted", fake_execute)
    monkeypatch.setattr(
        coordinator_module,
        "semantic_sha256",
        lambda value: SimpleNamespace(hex="c" * 64),
    )
    monkeypatch.setattr(
        coordinator_module,
        "derive_run",
        lambda *args, **kwargs: SimpleNamespace(
            evidence_digest=SimpleNamespace(hex="b" * 64),
            manifest=SimpleNamespace(outcome=SimpleNamespace(value=derived_outcome)),
        ),
    )
    monkeypatch.setattr(
        coordinator_module,
        "read_run",
        lambda *args, **kwargs: (
            read_result
            if read_result is not None
            else SimpleNamespace(status="verified", reasons=(), verification=())
        ),
    )
    coordinator = RunCoordinator()
    progress = RunProgress("run-0000000000-001", "ws", "st.test", "case", {})

    def route_for(_prepared: object) -> object:
        captured["preparing"] = (progress.state, progress.message)
        return object()

    monkeypatch.setattr(coordinator, "_route_for", route_for)
    coordinator._execute(object(), prepared, progress)  # pyright: ignore[reportArgumentType, reportPrivateUsage]
    return progress, captured


@pytest.mark.parametrize(
    ("adapter", "expected_observer"),
    [
        pytest.param(SimpleNamespace(REPORTS_SOLVER_PROGRESS=True), True, id="declared-true"),
        pytest.param(SimpleNamespace(REPORTS_SOLVER_PROGRESS=False), False, id="declared-false"),
        pytest.param(SimpleNamespace(), False, id="not-declared"),
    ],
)
def test_coordinator_passes_observer_only_when_adapter_declares_it_and_maps_outcome(
    monkeypatch: pytest.MonkeyPatch,
    adapter: object,
    expected_observer: bool,
) -> None:
    progress, captured = _run_execute(
        monkeypatch,
        adapter=adapter,
        emit_lines=(_progress_line(2), _outcome_line("infeasible")),
        result_state=RunLifecycleState.FAILED,
    )

    assert (captured["stderr_line_observer"] is not None) is expected_observer
    assert progress.state == "failed"
    if expected_observer:
        assert isinstance(progress.solver, SolverProgress)
        assert progress.solver.iteration == 2
        assert isinstance(progress.solver_outcome, SolverOutcome)
        assert progress.solver_outcome.outcome == "infeasible"
        assert (
            progress.message
            == "optimization unsuccessful: infeasible; sealed as evidence of a failed execution"
        )
    else:
        assert progress.solver is None
        assert progress.solver_outcome is None
        assert progress.message == "sealed as evidence of a failed execution"
    payload = progress.as_json_object()
    assert (payload["solver"] is not None) is expected_observer
    assert (payload["solver_outcome"] is not None) is expected_observer


def test_a_solver_outcome_line_never_changes_a_completed_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    progress, captured = _run_execute(
        monkeypatch,
        adapter=SimpleNamespace(REPORTS_SOLVER_PROGRESS=True),
        emit_lines=(_progress_line(1), _outcome_line("not_converged")),
        result_state=RunLifecycleState.COMPLETED,
    )

    assert captured["stderr_line_observer"] is not None
    assert captured["preparing"] == ("preflight", ROUTE_PREPARATION_MESSAGE)
    assert progress.state == "completed", progress.message
    assert progress.message == "executed, sealed, normalized, verified and assessed"
    assert isinstance(progress.solver_outcome, SolverOutcome)
    assert progress.solver_outcome.outcome == "not_converged"
    assert progress.as_json_object()["state"] == "completed"


def test_coordinator_ends_failed_with_message_naming_failed_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    progress, _captured = _run_execute(
        monkeypatch,
        adapter=SimpleNamespace(REPORTS_SOLVER_PROGRESS=True),
        emit_lines=(),
        result_state=RunLifecycleState.COMPLETED,
        derived_outcome="failed",
        read_result=SimpleNamespace(
            status="failed",
            reasons=(
                "independent verification checks did not pass: "
                "summary-fields, derived-native-columns",
            ),
            verification=(
                {"check_id": "summary-fields", "status": "fail"},
                {"check_id": "derived-native-columns", "status": "fail"},
                {"check_id": "objective-oracle", "status": "pass"},
            ),
        ),
    )
    assert progress.state == "failed"
    assert progress.derived_outcome == "failed"
    assert "summary-fields" in progress.message
    assert "derived-native-columns" in progress.message
    assert progress.message.startswith("derived verification failed checks:")


class _ProgressService:
    def __init__(self, responses: dict[str, dict[str, Any]]) -> None:
        self._responses = responses
        self.closed = False

    def progress(self, workspace: object, run_id: str) -> dict[str, Any] | None:
        return self._responses.get(run_id)

    def close(self) -> None:
        self.closed = True


def test_progress_route_exposes_typed_solver_fields_and_stays_compatible(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    evidence = tmp_path / "evidence"
    initialize_workspace(source, evidence)
    progress = RunProgress("run-0000000000-001", "ws", "st.test", "case", {})
    _solver_progress_observer(progress)(_progress_line(5))
    _solver_progress_observer(progress)(_outcome_line("infeasible"))
    modern = progress.as_json_object()

    legacy = RunProgress("run-0000000000-002", "ws", "st.test", "case", {}).as_json_object()
    del legacy["solver"]
    del legacy["solver_outcome"]

    service = _ProgressService({"run-0000000000-001": modern, "run-0000000000-002": legacy})
    with TestClient(create_app(run_service=cast(Any, service))) as api:
        workspace_id = str(open_route(api, source, evidence)["workspace_id"])
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs"

        response = api.get(f"{base}/run-0000000000-001/progress", headers=HEADERS)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["solver"] == modern["solver"]
        assert body["solver_outcome"] == modern["solver_outcome"]
        assert body["state"] == modern["state"]

        compatible = api.get(f"{base}/run-0000000000-002/progress", headers=HEADERS)
        assert compatible.status_code == 200, compatible.text
        assert compatible.json()["solver"] is None
        assert compatible.json()["solver_outcome"] is None

        schema = api.get("/openapi.json").json()
        response_schema = schema["components"]["schemas"]["RunProgressResponse"]
        properties = response_schema["properties"]
        assert "solver" in properties
        assert "solver_outcome" in properties
        assert "solver" not in response_schema.get("required", [])
        assert "solver_outcome" not in response_schema.get("required", [])
        progress_schema = schema["components"]["schemas"]["SolverProgressView"]["properties"]
        assert set(progress_schema) == {
            "level",
            "levels",
            "mesh_intervals",
            "max_iterations",
            "iteration",
            "objective",
            "inf_pr",
            "inf_du",
        }
        outcome_schema = schema["components"]["schemas"]["SolverOutcomeView"]["properties"]
        assert set(outcome_schema) == {
            "outcome",
            "solver_status",
            "level",
            "levels",
            "mesh_intervals",
            "max_iterations",
            "iterations",
            "constraint_violation",
            "rejected_objective",
            "reason",
        }
