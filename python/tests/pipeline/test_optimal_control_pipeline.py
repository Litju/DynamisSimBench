"""End-to-end pipeline, derivation, service and API tests for optimal-control runs."""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

import dynamisbench.pipeline.service as service_module
from dynamisbench.adapters.opensim.optimal_control import (
    contract,
    fixture,
    native_descriptors,
    pins,
)
from dynamisbench.api import API_V1_PREFIX, create_app
from dynamisbench.evidence import (
    RunOutcome,
    create_staging_bundle,
    finalize_bundle,
    parse_run_id,
    verify_sealed_bundle,
)
from dynamisbench.execution import (
    RunLifecycleState,
    execute_preflighted,
    prepare_execution_inputs,
)
from dynamisbench.execution.input_binding import build_worker_input_binding
from dynamisbench.identity import canonical_semantic_bytes
from dynamisbench.pipeline import opensim_optimal_control as oc
from dynamisbench.pipeline.coordinator import RunCoordinator
from dynamisbench.pipeline.derivation import DerivationError, derive_run, derived_run_id
from dynamisbench.pipeline.reading import read_run
from dynamisbench.pipeline.service import LocalRunService, RunServiceError
from dynamisbench.workspace import PersistenceClass, initialize_workspace
from tests.api.workspace_routes import HEADERS, open_route
from tests.execution.opensim_optimal_control import support

_NOMINAL = {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}


def _values(case_id: str) -> dict[str, float]:
    return {
        **_NOMINAL,
        **{str(key): float(value) for key, value in fixture.TASK_PRESETS[case_id].items()},
    }


def _setup_run(
    tmp_path: Path,
    case_id: str | None,
    *,
    timeout_seconds: float = 300.0,
    values: dict[str, float] | None = None,
):
    selected = None if case_id is None else _values(case_id)
    if selected is not None and values is not None:
        selected = {**selected, **{str(key): float(value) for key, value in values.items()}}
    fixture_case, admission, native, identity = support.optimal_control_setup(
        tmp_path, values=selected, timeout_seconds=timeout_seconds
    )
    assert admission.request is not None
    prepared = prepare_execution_inputs(
        admission.request.run_id,
        fixture_case.run,
        benchmark=fixture_case.benchmark,
        scenario=fixture_case.benchmark.scenarios[0],
        realization=fixture_case.realization,
        system_under_test=fixture_case.system_under_test,
        environment=fixture_case.environment,
        manifest=admission.manifest,
        workspace=fixture_case.workspace,
    )
    binding = build_worker_input_binding(
        prepared,
        admission.manifest,
        runtime_closure_sha256=identity,
        isolation_profile_sha256="b" * 64,
    )
    native = replace(
        native,
        admission_binding_digest=hashlib.sha256(canonical_semantic_bytes(binding)).hexdigest(),
    )
    return fixture_case, admission, prepared, binding, native


def _finalize_success(
    fixture_case: Any,
    admission: Any,
    prepared: Any,
    binding: Any,
    native: Any,
):
    supervised = execute_preflighted(admission, native_output=native)
    assert supervised.result.state is RunLifecycleState.COMPLETED, supervised.result.refusals
    from dynamisbench.execution.protected_launch import write_protected_input_view

    staging = fixture_case.workspace.location(PersistenceClass.STAGING).path / fixture_case.run_id
    write_protected_input_view(staging / "inputs", fixture_case.workspace, prepared, binding)
    execution = supervised.finalize()
    assert execution.manifest.outcome.value == "succeeded"
    sealed = derive_run(fixture_case.workspace, fixture_case.run_id)
    assert sealed.evidence_digest.hex
    return execution, sealed


def test_prediction_end_to_end_pipeline_and_api_view(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture_case, admission, prepared, binding, native = _setup_run(tmp_path, "prediction")
    _execution, sealed = _finalize_success(fixture_case, admission, prepared, binding, native)
    read = read_run(fixture_case.workspace, fixture_case.run_id, with_series=True)
    assert read.status == "verified", read.reasons
    assert read.series is not None
    assert len(read.series.columns) == len(oc.PUBLISHED_QUANTITY_IDS)
    assert all(item["status"] == "pass" for item in read.verification), read.verification
    assert len(read.verification) == 23
    metrics = {item["metric_id"]: item for item in read.assessment["metrics"]}
    assert metrics["m.opensim.oc-objective-relative-error.maximum"]["status"] == "pass"
    assert metrics["m.opensim.oc-state-value-error.maximum"]["status"] == "pass"
    assert len(read.record["levels"]) == 3
    assert read.record["progress_mode"] == "live-subinterpreter"
    sealed_root = (
        fixture_case.workspace.location(PersistenceClass.SEALED_EVIDENCE).path / fixture_case.run_id
    )
    sealed_problem_path = sealed_root / "inputs" / "assets" / "data" / "opensim" / "oc_problem.json"
    assert sealed_problem_path.is_file()
    sealed_problem = json.loads(sealed_problem_path.read_bytes())

    def forbid_installed_problem() -> bytes:
        raise AssertionError("the installed problem asset must not be read for a run view")

    monkeypatch.setattr(contract, "problem_bytes", forbid_installed_problem)
    service = LocalRunService()
    try:
        view = service.optimal_control_view(fixture_case.workspace, fixture_case.run_id)
        assert view["status"] == "verified"
        assert view["task"] == "prediction"
        assert view["problem"] == sealed_problem
        assert sorted(view["problem"]) == sorted(fixture.problem_object())
        assert view["rows"] == 81
        assert view["finest_mesh_intervals"] == 40
        assert len(view["channels"]) == len(oc.PUBLISHED_QUANTITY_IDS)
        assert len(view["series"]) == len(native_descriptors.OPENSIM_OC_SAMPLE_COLUMNS) - 1
        assert view["progress_mode"] == "live-subinterpreter"
        assert all(gate["status"] == "pass" for gate in view["gates"])
        assert view["configuration"]["f.opensim.oc-task"] == 0.0
        with pytest.raises(RunServiceError) as raised:
            service.solver_outcome(fixture_case.workspace, fixture_case.run_id)
        assert raised.value.kind == "not_found"
    finally:
        service.close()
    with TestClient(create_app(run_service=LocalRunService())) as api:
        workspace_id = open_route(api, tmp_path / "source", tmp_path / "evidence")["workspace_id"]
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs/{fixture_case.run_id}"
        response = api.get(f"{base}/optimal-control", headers=HEADERS)
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["run_id"] == fixture_case.run_id
        assert body["status"] == "verified"
        assert body["task"] == "prediction"
        assert body["task_statement"] == fixture.TASK_STATEMENTS[0]
        assert body["problem"] == sealed_problem
        assert sorted(body["problem"]) == [
            "assumptions",
            "bounds",
            "budgets",
            "claim_ceiling",
            "dynamics",
            "factors",
            "gates",
            "limitations",
            "mesh",
            "model",
            "presets",
            "schema",
            "solver",
            "task_choice",
            "tasks",
        ]
        assert len(body["gates"]) == 11
        assert body["oracle"]["method"]
        assert body["solver"]["solver_class"] == "MocoCasADiSolver"
        assert body["solver"]["ipopt_version"] == fixture.IPOPT_VERSION
        assert body["solver"]["mumps_version"] == fixture.MUMPS_VERSION
        assert body["initial_guess"]["random_seed"] is None
        assert body["verification"] == view["verification"]
        assert len(body["verification"]) == 23
        assert all(item["status"] == "pass" for item in body["verification"])
        assert set(body["verification"][0]) == {
            "check_id",
            "category",
            "label",
            "method",
            "unit",
            "value",
            "tolerance",
            "status",
            "detail",
            "version",
            "applicability",
            "capability",
        }
        assert read.execution is not None and read.execution.bundle is not None
        assert body["execution_evidence_digest"] == read.execution.bundle.evidence_digest.hex
        assert str(tmp_path) not in response.text
        missing = api.get(f"{base}/solver-outcome", headers=HEADERS)
        assert missing.status_code == 404

    original_execution_bytes = service_module.execution_bytes

    def tamper_problem_asset(read: Any, relative: str) -> bytes:
        content = original_execution_bytes(read, relative)
        if relative.endswith("data/opensim/oc_problem.json"):
            parsed = json.loads(content)
            parsed["claim_ceiling"] = "tampered sealed problem"
            return json.dumps(parsed).encode()
        return content

    monkeypatch.setattr(service_module, "execution_bytes", tamper_problem_asset)
    service = LocalRunService()
    try:
        with pytest.raises(RunServiceError) as raised:
            service.optimal_control_view(fixture_case.workspace, fixture_case.run_id)
        assert raised.value.kind == "rejected"
        assert "digest" in str(raised.value)
    finally:
        service.close()
    with TestClient(create_app(run_service=LocalRunService())) as api:
        workspace_id = open_route(api, tmp_path / "source", tmp_path / "evidence")["workspace_id"]
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs/{fixture_case.run_id}"
        refused = api.get(f"{base}/optimal-control", headers=HEADERS)
        assert refused.status_code == 409
        assert refused.json()["error"]["code"] == "http_error"
    assert sealed.evidence_digest.hex


def test_tracking_end_to_end_pipeline_and_api_view(tmp_path: Path) -> None:
    fixture_case, admission, prepared, binding, native = _setup_run(tmp_path, "tracking")
    _finalize_success(fixture_case, admission, prepared, binding, native)
    read = read_run(fixture_case.workspace, fixture_case.run_id, with_series=True)
    assert read.status == "verified", read.reasons
    assert all(item["status"] == "pass" for item in read.verification)
    assert read.record["task"] == "tracking"
    assert read.record["summary"]["objective_tracking"] > 0.0
    with TestClient(create_app(run_service=LocalRunService())) as api:
        workspace_id = open_route(api, tmp_path / "source", tmp_path / "evidence")["workspace_id"]
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs/{fixture_case.run_id}"
        response = api.get(f"{base}/optimal-control", headers=HEADERS)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["task"] == "tracking"
        assert "tracking" in body["task_statement"]
        assert body["configuration"]["f.opensim.oc-task"] == 1.0
        assert len(body["channels"]) == len(oc.PUBLISHED_QUANTITY_IDS)


def _finalize_failed_execution(
    fixture_case: Any,
    admission: Any,
    prepared: Any,
    binding: Any,
    native: Any,
    *,
    cancel_event: threading.Event | None = None,
    observer: Any = None,
):
    from dynamisbench.execution.protected_launch import write_protected_input_view

    supervised = execute_preflighted(
        admission,
        cancel_event=cancel_event,
        stderr_line_observer=observer,
        native_output=native,
    )
    result = supervised.result
    staging = fixture_case.workspace.location(PersistenceClass.STAGING).path / fixture_case.run_id
    write_protected_input_view(staging / "inputs", fixture_case.workspace, prepared, binding)
    execution = supervised.finalize()
    assert execution.manifest.outcome.value == "failed"
    return result, fixture_case


def _failed_run(tmp_path: Path, case_id: str) -> tuple[Any, dict[str, Any]]:
    fixture_case, admission, prepared, binding, native = _setup_run(tmp_path, case_id)
    _finalize_failed_execution(fixture_case, admission, prepared, binding, native)
    sealed_root = (
        fixture_case.workspace.location(PersistenceClass.SEALED_EVIDENCE).path / fixture_case.run_id
    )
    assert not (sealed_root / "native").exists()
    assert not list(sealed_root.rglob("*.parquet"))
    with pytest.raises(DerivationError):
        derive_run(fixture_case.workspace, fixture_case.run_id)
    return fixture_case, {}


def test_infeasible_end_to_end_failed_run_and_solver_outcome_route(tmp_path: Path) -> None:
    fixture_case, _ = _failed_run(tmp_path, "prediction-infeasible")
    read = read_run(fixture_case.workspace, fixture_case.run_id, with_series=False)
    assert read.status == "failed"
    assert read.realization_id == oc.REALIZATION_ID
    service = LocalRunService()
    try:
        entries = service.runs(fixture_case.workspace)["runs"]
        entry = next(item for item in entries if item["run_id"] == fixture_case.run_id)
        assert entry["realization_id"] == oc.REALIZATION_ID
        outcome = service.solver_outcome(fixture_case.workspace, fixture_case.run_id)
        assert outcome["outcome"] == "infeasible"
        assert outcome["solver_status"] == "Infeasible_Problem_Detected"
        assert outcome["level"] == 3 and outcome["levels"] == 3
        assert outcome["mesh_intervals"] == 40
        assert outcome["max_iterations"] == 1000
        assert "local infeasibility of the transcription" in outcome["reason"]
        assert "not a proof that the continuous problem is infeasible" in outcome["reason"]
        assert outcome["rejected_objective"] is not None
        assert outcome["reason"]
        with pytest.raises(RunServiceError) as raised:
            service.optimal_control_view(fixture_case.workspace, fixture_case.run_id)
        assert raised.value.kind == "rejected"
    finally:
        service.close()
    with TestClient(create_app(run_service=LocalRunService())) as api:
        workspace_id = open_route(api, tmp_path / "source", tmp_path / "evidence")["workspace_id"]
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs/{fixture_case.run_id}"
        response = api.get(f"{base}/solver-outcome", headers=HEADERS)
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["run_id"] == fixture_case.run_id
        assert body["status"] == "failed"
        assert body["outcome"] == "infeasible"
        assert body["solver_status"] == "Infeasible_Problem_Detected"
        assert body["constraint_violation"] is not None
        assert body["rejected_objective"] is not None
        assert len(body["execution_evidence_digest"]) == 64
        refused = api.get(f"{base}/optimal-control", headers=HEADERS)
        assert refused.status_code == 409
        refusal = refused.json()["error"]
        assert refusal["code"] == "http_error"
        assert "failed" in refusal["message"].lower() or refusal["message"]


def test_iteration_capped_end_to_end_failed_run_and_solver_outcome_route(
    tmp_path: Path,
) -> None:
    fixture_case, _ = _failed_run(tmp_path, "prediction-iteration-capped")
    service = LocalRunService()
    try:
        outcome = service.solver_outcome(fixture_case.workspace, fixture_case.run_id)
        assert outcome["outcome"] == "iteration_limit"
        assert outcome["solver_status"] == "Maximum_Iterations_Exceeded"
        assert outcome["iterations"] == 3
        assert outcome["max_iterations"] == 3
        assert outcome["rejected_objective"] is not None
    finally:
        service.close()
    # Re-verify through a fresh application/service instance (after restart semantics).
    with TestClient(create_app(run_service=LocalRunService())) as api:
        workspace_id = open_route(api, tmp_path / "source", tmp_path / "evidence")["workspace_id"]
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs/{fixture_case.run_id}"
        response = api.get(f"{base}/solver-outcome", headers=HEADERS)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["outcome"] == "iteration_limit"
        assert body["iterations"] == 3
        assert body["solver_status"] == "Maximum_Iterations_Exceeded"


def test_canceled_end_to_end_pipeline_seals_failed_without_outcome_or_native(
    tmp_path: Path,
) -> None:
    fixture_case, admission, _prepared, _binding, native = _setup_run(tmp_path, "tracking")
    cancel = threading.Event()
    observed = threading.Event()

    def observe(line: bytes) -> None:
        from dynamisbench.execution.solver_progress import (
            SolverProgress,
            parse_solver_line,
        )

        parsed = parse_solver_line(line)
        if isinstance(parsed, SolverProgress) and parsed.iteration >= 1:
            observed.set()
            cancel.set()

    started = time.monotonic()
    supervised = execute_preflighted(
        admission,
        cancel_event=cancel,
        stderr_line_observer=observe,
        native_output=native,
    )
    result = supervised.result
    assert observed.is_set()
    assert result.state is RunLifecycleState.CANCELED
    assert time.monotonic() - started < 30.0
    execution = supervised.finalize()
    assert execution.manifest.outcome.value == "failed"
    sealed_root = (
        fixture_case.workspace.location(PersistenceClass.SEALED_EVIDENCE).path / fixture_case.run_id
    )
    assert not (sealed_root / "native").exists()
    assert not list(sealed_root.rglob("*.parquet"))
    read = read_run(fixture_case.workspace, fixture_case.run_id, with_series=False)
    assert read.status == "failed"
    service = LocalRunService()
    try:
        with pytest.raises(RunServiceError) as raised:
            service.solver_outcome(fixture_case.workspace, fixture_case.run_id)
        assert raised.value.kind == "not_found"
        with pytest.raises(RunServiceError):
            service.optimal_control_view(fixture_case.workspace, fixture_case.run_id)
    finally:
        service.close()
    assert verify_sealed_bundle(fixture_case.workspace, fixture_case.run_id).is_valid


def test_tampered_sealed_outputs_are_rejected_by_service_and_api(tmp_path: Path) -> None:
    fixture_case, admission, prepared, binding, native = _setup_run(tmp_path, "tracking")
    _finalize_success(fixture_case, admission, prepared, binding, native)
    sealed_root = (
        fixture_case.workspace.location(PersistenceClass.SEALED_EVIDENCE).path / fixture_case.run_id
    )
    derived_root = (
        fixture_case.workspace.location(PersistenceClass.SEALED_EVIDENCE).path
        / f"{fixture_case.run_id}-derived"
    )
    service = LocalRunService()
    try:
        assert service.optimal_control_view(fixture_case.workspace, fixture_case.run_id)
    finally:
        service.close()
    series = derived_root / "canonical" / "series.parquet"
    series.write_bytes(series.read_bytes() + b"tampered")
    service = LocalRunService()
    try:
        with pytest.raises(RunServiceError):
            service.optimal_control_view(fixture_case.workspace, fixture_case.run_id)
    finally:
        service.close()
    with TestClient(create_app(run_service=LocalRunService())) as api:
        workspace_id = open_route(api, tmp_path / "source", tmp_path / "evidence")["workspace_id"]
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs/{fixture_case.run_id}"
        response = api.get(f"{base}/optimal-control", headers=HEADERS)
        assert response.status_code == 409
        evidence = api.get(f"{base}/evidence", headers=HEADERS)
        assert evidence.status_code == 200
        assert evidence.json()["status"] == "rejected"
    assert not verify_sealed_bundle(
        fixture_case.workspace, parse_run_id(derived_run_id(fixture_case.run_id))
    ).is_valid
    assert verify_sealed_bundle(fixture_case.workspace, fixture_case.run_id).is_valid
    assert sealed_root.exists()
    assert json.loads((sealed_root / "diagnostics.json").read_bytes())["state"] == "completed"


def test_tampered_failed_stderr_outcome_is_rejected(tmp_path: Path) -> None:
    fixture_case, _ = _failed_run(tmp_path, "prediction-iteration-capped")
    sealed_root = (
        fixture_case.workspace.location(PersistenceClass.SEALED_EVIDENCE).path / fixture_case.run_id
    )
    log = sealed_root / "logs" / "worker.stderr.txt"
    log.write_bytes(log.read_bytes() + b"tampered\n")
    with TestClient(create_app(run_service=LocalRunService())) as api:
        workspace_id = open_route(api, tmp_path / "source", tmp_path / "evidence")["workspace_id"]
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs/{fixture_case.run_id}"
        response = api.get(f"{base}/solver-outcome", headers=HEADERS)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "http_error"
        assert response.json()["error"]["message"]
    assert contract.PROBLEM_SHA256


def test_catalogue_exposes_pinned_problem_only_for_optimal_control_study(
    tmp_path: Path,
) -> None:
    from tools.mujoco_squat_authority import write_workspace as write_squat_workspace
    from tools.opensim_oc_authority import write_workspace as write_oc_workspace

    oc_root = tmp_path / "oc"
    oc_root.mkdir()
    write_oc_workspace(oc_root)
    with TestClient(create_app(run_service=LocalRunService())) as api:
        workspace_id = open_route(api, oc_root / "source", oc_root / "evidence")["workspace_id"]
        response = api.get(f"{API_V1_PREFIX}/workspaces/{workspace_id}/studies", headers=HEADERS)
        assert response.status_code == 200, response.text
        studies = response.json()["studies"]
        entry = next(item for item in studies if item["study_id"] == "st.opensim.optimal-control")
        assert entry["problem"] == fixture.problem_object()
        assert sorted(entry["problem"]) == sorted(fixture.problem_object())

    squat_root = tmp_path / "squat"
    squat_root.mkdir()
    write_squat_workspace(squat_root)
    with TestClient(create_app(run_service=LocalRunService())) as api:
        workspace_id = open_route(api, squat_root / "source", squat_root / "evidence")[
            "workspace_id"
        ]
        response = api.get(f"{API_V1_PREFIX}/workspaces/{workspace_id}/studies", headers=HEADERS)
        assert response.status_code == 200, response.text
        studies = response.json()["studies"]
        assert studies
        assert all(item["problem"] is None for item in studies)


def test_failed_independent_check_seals_failed_derived_bundle_and_refuses_view(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture_case, admission, prepared, binding, native = _setup_run(
        tmp_path, "tracking", values={"f.opensim.oc-mesh-intervals": 20.0}
    )
    from dynamisbench.execution.protected_launch import write_protected_input_view

    supervised = execute_preflighted(admission, native_output=native)
    assert supervised.result.state is RunLifecycleState.COMPLETED
    staging = fixture_case.workspace.location(PersistenceClass.STAGING).path / fixture_case.run_id
    write_protected_input_view(staging / "inputs", fixture_case.workspace, prepared, binding)
    execution = supervised.finalize()
    assert execution.manifest.outcome is RunOutcome.SUCCEEDED
    original = oc.normalize_and_verify

    def failing_normalize_and_verify(
        record: Any, samples_bytes: bytes, state_bytes: bytes | None
    ) -> Any:
        series, canonical_bytes, checks = original(record, samples_bytes, state_bytes)
        mutated = tuple(
            check.model_copy(update={"status": "fail", "detail": "injected independent failure"})
            if check.check_id == "summary-fields"
            else check
            for check in checks
        )
        return series, canonical_bytes, mutated

    monkeypatch.setattr(oc, "normalize_and_verify", failing_normalize_and_verify)
    sealed = derive_run(fixture_case.workspace, fixture_case.run_id)
    assert sealed.manifest.outcome is RunOutcome.FAILED
    derived_root = fixture_case.workspace.location(
        PersistenceClass.SEALED_EVIDENCE
    ).path / derived_run_id(fixture_case.run_id)
    failure = json.loads((derived_root / "failure.json").read_bytes())
    assert "summary-fields" in failure["reason"]
    assert failure["failed_checks"] == ["summary-fields"]
    verification = json.loads((derived_root / "verification.json").read_bytes())
    failed = [item for item in verification["checks"] if item["status"] != "pass"]
    assert [item["check_id"] for item in failed] == ["summary-fields"]
    run_record = json.loads((derived_root / "run.json").read_bytes())
    assert run_record["canonical"] is False
    assert run_record["failure"] == failure["reason"]
    provenance = json.loads((derived_root / "provenance.json").read_bytes())
    assert provenance["canonical"] == {}
    assert not list(derived_root.rglob("canonical/series*"))
    read = read_run(fixture_case.workspace, fixture_case.run_id, with_series=True)
    assert read.status == "failed", read.reasons
    assert read.series is None
    assert read.failure == failure["reason"]
    assert len(read.verification) == 23
    assert any(
        item["check_id"] == "summary-fields" and item["status"] == "fail"
        for item in read.verification
    )
    service = LocalRunService()
    try:
        with pytest.raises(RunServiceError) as raised:
            service.optimal_control_view(fixture_case.workspace, fixture_case.run_id)
        assert raised.value.kind == "rejected"
        evidence = service.evidence(fixture_case.workspace, fixture_case.run_id)
        assert evidence["status"] == "failed"
        assert len(evidence["verification"]) == 23
        assert any(
            item["check_id"] == "summary-fields" and item["status"] == "fail"
            for item in evidence["verification"]
        )
        entries = service.runs(fixture_case.workspace)["runs"]
        entry = next(item for item in entries if item["run_id"] == fixture_case.run_id)
        assert entry["status"] == "failed"
        assert entry["realization_id"] == oc.REALIZATION_ID
    finally:
        service.close()
    with TestClient(create_app(run_service=LocalRunService())) as api:
        workspace_id = open_route(api, tmp_path / "source", tmp_path / "evidence")["workspace_id"]
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs/{fixture_case.run_id}"
        refused = api.get(f"{base}/optimal-control", headers=HEADERS)
        assert refused.status_code == 409
        evidence = api.get(f"{base}/evidence", headers=HEADERS)
        assert evidence.status_code == 200
        body = evidence.json()
        assert body["status"] == "failed"
        assert any(
            item["check_id"] == "summary-fields" and item["status"] == "fail"
            for item in body["verification"]
        )
        listing = api.get(f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs", headers=HEADERS)
        assert listing.status_code == 200
        entry = next(
            item for item in listing.json()["runs"] if item["run_id"] == fixture_case.run_id
        )
        assert entry["realization_id"] == oc.REALIZATION_ID


def test_succeeded_derived_bundle_with_non_pass_check_is_rejected(tmp_path: Path) -> None:
    root_a = tmp_path / "a"
    root_a.mkdir()
    fixture_case, admission, prepared, binding, native = _setup_run(
        root_a, "tracking", values={"f.opensim.oc-mesh-intervals": 20.0}
    )
    from dynamisbench.execution.protected_launch import write_protected_input_view

    supervised = execute_preflighted(admission, native_output=native)
    staging = fixture_case.workspace.location(PersistenceClass.STAGING).path / fixture_case.run_id
    write_protected_input_view(staging / "inputs", fixture_case.workspace, prepared, binding)
    execution = supervised.finalize()
    assert execution.manifest.outcome is RunOutcome.SUCCEEDED
    derive_run(fixture_case.workspace, fixture_case.run_id)
    derived_id = derived_run_id(fixture_case.run_id)
    verified = verify_sealed_bundle(fixture_case.workspace, parse_run_id(derived_id))
    assert verified.is_valid and verified.bundle is not None

    source_execution = (
        fixture_case.workspace.location(PersistenceClass.SEALED_EVIDENCE).path / fixture_case.run_id
    )
    base_document = json.loads(
        (
            verified.bundle.path
            / next(
                entry.relative_path
                for entry in verified.bundle.manifest.files
                if entry.relative_path == "verification.json"
            )
        ).read_bytes()
    )
    mutations = {
        "non-pass": lambda document: _forge_verification(document, "non-pass"),
        "empty-checks": lambda document: _forge_verification(document, "empty-checks"),
        "non-object-check": lambda document: _forge_verification(document, "non-object-check"),
        "missing-check": lambda document: _forge_verification(document, "missing-check"),
        "duplicate-check": lambda document: _forge_verification(document, "duplicate-check"),
    }
    for index, (name, mutate) in enumerate(mutations.items()):
        case_root = tmp_path / f"case-{index}"
        workspace_b = initialize_workspace(case_root / "source", case_root / "evidence")
        target_execution = (
            workspace_b.location(PersistenceClass.SEALED_EVIDENCE).path / fixture_case.run_id
        )
        target_execution.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source_execution, target_execution)
        staging_b = create_staging_bundle(workspace_b, parse_run_id(derived_id))
        for entry in verified.bundle.manifest.files:
            content = (verified.bundle.path / entry.relative_path).read_bytes()
            if entry.relative_path == "verification.json":
                document = mutate(copy.deepcopy(base_document))
                content = canonical_semantic_bytes(document)
            staging_b.write_payload(entry.relative_path, content)
        finalize_bundle(staging_b, RunOutcome.SUCCEEDED)
        read = read_run(workspace_b, fixture_case.run_id, with_series=True)
        assert read.status == "rejected", (name, read.reasons)
        assert read.series is None, name
        if name == "non-pass":
            assert any("summary-fields" in reason for reason in read.reasons), name
            assert any(
                item["check_id"] == "summary-fields" and item["status"] == "fail"
                for item in read.verification
            ), name
        else:
            assert any("check" in reason for reason in read.reasons), (name, read.reasons)


def _forge_verification(document: dict[str, Any], mode: str) -> dict[str, Any]:
    checks = document["checks"]
    if mode == "non-pass":
        for item in checks:
            if item["check_id"] == "summary-fields":
                item["status"] = "fail"
                item["detail"] = "forged non-pass check"
    elif mode == "empty-checks":
        document["checks"] = []
    elif mode == "non-object-check":
        checks.append("not-an-object")
    elif mode == "missing-check":
        document["checks"] = [item for item in checks if item["check_id"] != "summary-fields"]
    elif mode == "duplicate-check":
        checks.append(copy.deepcopy(checks[-1]))
    else:  # pragma: no cover - test helper guard
        raise AssertionError(mode)
    return document


def test_canceled_optimal_control_run_lists_realization_id(tmp_path: Path) -> None:
    fixture_case, admission, prepared, binding, native = _setup_run(
        tmp_path, "tracking", values={"f.opensim.oc-mesh-intervals": 20.0}
    )
    cancel = threading.Event()
    observed = threading.Event()

    def observe(line: bytes) -> None:
        from dynamisbench.execution.solver_progress import SolverProgress, parse_solver_line

        parsed = parse_solver_line(line)
        if isinstance(parsed, SolverProgress) and parsed.iteration >= 1:
            observed.set()
            cancel.set()

    result, _case = _finalize_failed_execution(
        fixture_case,
        admission,
        prepared,
        binding,
        native,
        cancel_event=cancel,
        observer=observe,
    )
    assert observed.is_set()
    assert result.state is RunLifecycleState.CANCELED
    read = read_run(fixture_case.workspace, fixture_case.run_id, with_series=False)
    assert read.status == "failed"
    assert read.realization_id == oc.REALIZATION_ID
    service = LocalRunService()
    try:
        entries = service.runs(fixture_case.workspace)["runs"]
        entry = next(item for item in entries if item["run_id"] == fixture_case.run_id)
        assert entry["realization_id"] == oc.REALIZATION_ID
    finally:
        service.close()
    with TestClient(create_app(run_service=LocalRunService())) as api:
        workspace_id = open_route(api, tmp_path / "source", tmp_path / "evidence")["workspace_id"]
        listing = api.get(f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs", headers=HEADERS)
        assert listing.status_code == 200
        entry = next(
            item for item in listing.json()["runs"] if item["run_id"] == fixture_case.run_id
        )
        assert entry["realization_id"] == oc.REALIZATION_ID


def test_session_only_entry_lists_realization_id_from_prepared_run(tmp_path: Path) -> None:
    workspace = initialize_workspace(tmp_path / "source", tmp_path / "evidence")
    coordinator = RunCoordinator()
    prepared = SimpleNamespace(
        planned_run=SimpleNamespace(fingerprint=SimpleNamespace(hex="a" * 64)),
        study=SimpleNamespace(study_id="st.opensim.optimal-control"),
        case_id="prediction",
        configuration={
            "f.opensim.oc-task": 0.0,
            "f.opensim.oc-control-bound": 1.0,
            "f.opensim.oc-mesh-intervals": 40.0,
            "f.opensim.oc-max-iterations": 1000.0,
        },
        realization=SimpleNamespace(realization_id=oc.REALIZATION_ID),
    )
    run_id = coordinator._next_run_id(  # pyright: ignore[reportPrivateUsage]
        workspace,
        prepared,
        reserve=True,  # pyright: ignore[reportArgumentType]
    )
    payload = coordinator.progress(workspace, run_id)
    assert payload is not None
    assert payload["realization_id"] == oc.REALIZATION_ID
    service = LocalRunService(coordinator)
    try:
        entries = service.runs(workspace)["runs"]
        entry = next(item for item in entries if item["run_id"] == run_id)
        assert entry["realization_id"] == oc.REALIZATION_ID
        assert entry["study_id"] == "st.opensim.optimal-control"
        assert entry["case_id"] == "prediction"
        assert entry["configuration"]["f.opensim.oc-task"] == 0.0
    finally:
        service.close()


@pytest.mark.parametrize("lifecycle_state", ["canceled", "timed_out"])
def test_solver_outcome_refuses_canceled_or_timed_out_run_with_outcome_line(
    tmp_path: Path, lifecycle_state: str
) -> None:
    from tools.opensim_oc_authority import write_workspace

    from dynamisbench.workspace import open_workspace

    root = tmp_path / "oc"
    root.mkdir()
    write_workspace(root)
    workspace = open_workspace(root / "source", root / "evidence")
    run_id = "run-0000000000-570"
    staging = create_staging_bundle(workspace, parse_run_id(run_id))
    staging.write_payload(
        "diagnostics.json",
        json.dumps(
            {
                "schema_version": 1,
                "run_id": run_id,
                "state": lifecycle_state,
                "refusals": [{"code": "worker_canceled", "message": "stopped"}],
            }
        ).encode(),
    )
    outcome_payload = {
        "constraint_violation": 0.5,
        "iterations": 4,
        "level": 3,
        "levels": 3,
        "max_iterations": 1000,
        "mesh_intervals": 40,
        "outcome": "not_converged",
        "reason": "outcome line written before cancellation",
        "rejected_objective": 0.25,
        "solver_status": "Infeasible_Problem_Detected",
    }
    line = (
        "dynamisbench-solver-outcome/1 "
        + json.dumps(outcome_payload, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode("ascii")
    staging.write_payload("logs/worker.stderr.txt", line)
    finalize_bundle(staging, RunOutcome.FAILED)
    service = LocalRunService()
    try:
        with pytest.raises(RunServiceError) as raised:
            service.solver_outcome(workspace, run_id)
        assert raised.value.kind == "not_found"
        assert lifecycle_state in str(raised.value)
    finally:
        service.close()
