"""The real OpenSim optimal-control producer through the protected route and seal."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from dynamisbench.adapters.opensim.optimal_control import (
    contract,
    fixture,
    native_descriptors,
    pins,
)
from dynamisbench.adapters.opensim.optimal_control.protected_profile import (
    build_protected_optimal_control_profile,
    measure_optimal_control_worker_identity,
)
from dynamisbench.evidence import RunOutcome, verify_sealed_bundle
from dynamisbench.execution import (
    RunLifecycleState,
    execute_preflighted,
    prepare_execution_inputs,
)
from dynamisbench.execution.native_contract import NATIVE_VERIFICATION_FILE, NativeVerification
from dynamisbench.execution.native_harvest import NativeHarvestRequest
from dynamisbench.execution.protected_launch import (
    ProtectedExecutionRoute,
    ProtectedLaunchError,
    ProtectedRun,
    prepare_protected_route,
)
from dynamisbench.execution.protected_profile import PROTECTED_SUPERVISOR_RECORD_NAME
from dynamisbench.execution.solver_progress import (
    PROGRESS_PREFIX_BYTES,
    SolverProgress,
    parse_solver_line,
)
from dynamisbench.identity import canonical_semantic_bytes
from dynamisbench.pipeline.reading import read_run
from dynamisbench.pipeline.service import LocalRunService
from dynamisbench.workspace import PersistenceClass
from tests.execution.opensim_optimal_control import support

pytestmark = pytest.mark.skipif(
    os.environ.get("DYNAMISBENCH_PROTECTED_ROUTE") != "1",
    reason=(
        "the protected route is an expensive host-provisioned qualification; it runs only "
        "in the dedicated protected qualification step that sets DYNAMISBENCH_PROTECTED_ROUTE=1"
    ),
)


@pytest.fixture(scope="session")
def protected_optimal_control_route() -> Iterator[ProtectedExecutionRoute]:
    identity = measure_optimal_control_worker_identity(support.worker_python())
    profile = build_protected_optimal_control_profile(
        pins.platform_tag(),
        adapter_implementation_digest=str(identity["implementation_digest"]),
        engine_version=str(identity["engine_version"]),
        python_version=str(identity["python_version"]),
    )
    scratch_root = os.environ.get("DYNAMISBENCH_PROTECTED_SCRATCH_ROOT") or os.environ.get(
        "DYNAMISBENCH_RES555_B2_SCRATCH_ROOT"
    )
    try:
        route = prepare_protected_route(
            worker_python=support.worker_python(),
            profile=profile,
            scratch_root=Path(scratch_root) if scratch_root else None,
        )
    except ProtectedLaunchError as error:
        message = (
            f"the protected OpenSim optimal-control route is unavailable on this host: {error}"
        )
        if os.environ.get("DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE") == "1":
            pytest.fail(message)
        pytest.skip(message)
    try:
        yield route
    finally:
        route.close()


def _prepared_execution(
    fixture_case: object,
    admission: object,
) -> tuple[object, NativeHarvestRequest]:
    assert admission.request is not None  # type: ignore[attr-defined]
    prepared = prepare_execution_inputs(
        admission.request.run_id,
        fixture_case.run,  # type: ignore[attr-defined]
        benchmark=fixture_case.benchmark,  # type: ignore[attr-defined]
        scenario=fixture_case.benchmark.scenarios[0],  # type: ignore[attr-defined]
        realization=fixture_case.realization,  # type: ignore[attr-defined]
        system_under_test=fixture_case.system_under_test,  # type: ignore[attr-defined]
        environment=fixture_case.environment,  # type: ignore[attr-defined]
        manifest=admission.manifest,  # type: ignore[attr-defined]
        workspace=fixture_case.workspace,  # type: ignore[attr-defined]
    )
    native = NativeHarvestRequest(
        policy=native_descriptors.OPENSIM_OC_POLICY,
        descriptor=native_descriptors.descriptor_for(40),
        run_id=admission.request.run_id,
        execution_fingerprint=admission.request.execution_fingerprint,
        adapter=admission.request.adapter,
    )
    return prepared, native


def _assert_failed_protected_identity(fixture_case: object, run_id: str) -> None:
    sealed_root = (
        fixture_case.workspace.location(PersistenceClass.SEALED_EVIDENCE).path  # type: ignore[attr-defined]
        / run_id
    )
    assert (sealed_root / "inputs" / "manifest.json").is_file()
    read = read_run(fixture_case.workspace, run_id, with_series=False)  # type: ignore[attr-defined]
    assert read.status == "failed", read.reasons
    assert read.realization_id == pins.REALIZATION_ID
    service = LocalRunService()
    try:
        entries = service.runs(fixture_case.workspace)["runs"]  # type: ignore[attr-defined]
        entry = next(item for item in entries if item["run_id"] == run_id)
        assert entry["realization_id"] == pins.REALIZATION_ID
    finally:
        service.close()


def _publish(
    fixture_case: object,
    verification: NativeVerification,
    record: dict[str, object],
    sealed: object,
    protected: dict[str, object],
    summary: dict[str, float],
) -> None:
    configured = os.environ.get("DYNAMISBENCH_PROTECTED_OPENSIM_OC_EVIDENCE_DIR")
    if not configured:
        return
    payload = {
        "schema": "dynamisbench.res1010.protected-opensim-oc-qualification/1",
        "platform": pins.platform_tag(),
        "run_id": fixture_case.run_id,  # type: ignore[attr-defined]
        "protected": protected,
        "verification": verification.model_dump(mode="json"),
        "producer_record": record,
        "summary": summary,
        "sealed_evidence_digest": sealed.evidence_digest.hex,  # type: ignore[attr-defined]
        "sealed_manifest_outcome": sealed.manifest.outcome.value,  # type: ignore[attr-defined]
    }
    directory = Path(configured)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{pins.platform_tag()}.json").write_bytes(canonical_semantic_bytes(payload))


def test_the_protected_opensim_optimal_control_run_produces_verified_evidence(
    tmp_path: Path, protected_optimal_control_route: ProtectedExecutionRoute
) -> None:
    fixture_case, admission, native, _identity = support.optimal_control_setup(tmp_path)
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
    supervised = execute_preflighted(
        admission,
        protected=ProtectedRun(route=protected_optimal_control_route, prepared=prepared),
        native_output=NativeHarvestRequest(
            policy=native_descriptors.OPENSIM_OC_POLICY,
            descriptor=native_descriptors.OPENSIM_OC_DESCRIPTOR,
            run_id=native.run_id,
            execution_fingerprint=native.execution_fingerprint,
            adapter=native.adapter,
        ),
    )
    result = supervised.result
    assert result.state is RunLifecycleState.COMPLETED, result.refusals
    assert result.refusals == ()
    assert result.worker_exit_code == 0
    assert result.stdin_delivered is True
    assert result.process_tree_cleaned is True
    assert result.worker_reaped is True
    assert result.seal_outcome is RunOutcome.SUCCEEDED

    execution = supervised.finalize()
    assert execution.manifest.outcome is RunOutcome.SUCCEEDED
    sealed_root = (
        fixture_case.workspace.location(PersistenceClass.SEALED_EVIDENCE).path / fixture_case.run_id
    )
    native_dir = sealed_root / "native"
    assert {path.name for path in native_dir.iterdir()} == {
        "index.json",
        "model.json",
        "record.json",
        "samples.parquet",
        NATIVE_VERIFICATION_FILE,
    }
    verification = NativeVerification.model_validate_json(
        (native_dir / NATIVE_VERIFICATION_FILE).read_bytes()
    )
    assert verification.outcome == "verified"
    assert verification.process_tree_empty is True
    assert verification.stdin_delivered is True
    assert verification.producer_completed is True
    protected = json.loads((sealed_root / PROTECTED_SUPERVISOR_RECORD_NAME).read_bytes())
    assert protected["state"] == "completed"
    assert protected["refusals"] == []
    assert protected["native_outcome"] == "verified"
    assert verification.input_view_digest == protected["view_before_digest"]
    assert verification.input_view_digest == protected["view_after_digest"]
    assert verification.runtime_closure_digest == protected["runtime_closure_sha256"]
    assert all(check["passed"] for check in protected["checks"]), [
        check for check in protected["checks"] if not check["passed"]
    ]
    assert protected["source_runtime_digest"] == protected["snapshot_runtime_digest"]
    assert protected["post_runtime_digest"] == protected["snapshot_runtime_digest"]
    assert {
        "evidence_mode",
        "probe_file",
        "native_probe_set",
        "native_probes",
        "input_view_unchanged",
        "runtime_unchanged",
        "production_entry_identity",
        "scratch_within_limit",
        "external_isolation",
        "network_denied",
    } <= {str(check["name"]) for check in protected["checks"]}
    assert protected["process"]["tree_cleaned"] is True
    assert {
        "assets/models/opensim/swing_leg.osim",
        "assets/data/opensim/oc_reference.sto",
        "assets/data/opensim/oc_problem.json",
    } <= {entry["path"] for entry in protected["view_files"]}
    assert (sealed_root / "inputs" / "manifest.json").is_file()
    assert (sealed_root / "inputs" / "assets" / "models" / "opensim" / "swing_leg.osim").is_file()
    assert (sealed_root / "inputs" / "definitions" / "realization.json").is_file()

    record = json.loads((native_dir / "record.json").read_bytes())
    assert record["schema"] == native_descriptors.RECORD_SCHEMA
    assert record["completed"] is True
    assert record["model_sha256"] == contract.MODEL_SHA256
    assert record["reference_sha256"] == contract.REFERENCE_SHA256
    assert record["problem_sha256"] == contract.PROBLEM_SHA256
    assert record["configuration"] == {
        "task": "prediction",
        "task_value": 0,
        "control_bound": 1.0,
        "mesh_intervals": 40,
        "max_iterations": 1000,
    }
    assert all(gate["status"] == "pass" for gate in record["gates"]), [
        gate for gate in record["gates"] if gate["status"] != "pass"
    ]
    assert record["rows"] == fixture.MESH_INTERVALS_NOMINAL * 2 + 1
    summary = record["summary"]
    assert summary["relative_objective_error"] <= 1e-3
    assert summary["bound_violation_max"] <= 1e-6
    assert summary["quadrature_relative_error"] <= 1e-4
    assert record["progress_mode"] == "live-subinterpreter"
    stderr = (sealed_root / "logs" / "worker.stderr.txt").read_bytes()
    progress_lines = [
        line for line in stderr.splitlines(keepends=True) if line.startswith(PROGRESS_PREFIX_BYTES)
    ]
    assert 0 < len(progress_lines) <= 400
    saw_finest_progress = False
    for line in progress_lines:
        item = parse_solver_line(line)
        assert isinstance(item, SolverProgress)
        if item.level == 3 and item.iteration > 0:
            saw_finest_progress = True
    assert saw_finest_progress

    verified = verify_sealed_bundle(fixture_case.workspace, fixture_case.run_id)
    assert verified.is_valid, verified.defects
    _publish(
        fixture_case,
        verification,
        record,
        execution,
        protected,
        {str(key): float(value) for key, value in summary.items()},
    )


def test_protected_failed_timed_out_and_canceled_runs_seal_inputs_and_identity(
    tmp_path: Path, protected_optimal_control_route: ProtectedExecutionRoute
) -> None:
    nominal = {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}

    # Failed solve (infeasible bound) with a pinned profile for its factors, reusing the
    # already-opened runtime snapshot from the session route.
    failed_values = {**nominal, "f.opensim.oc-control-bound": 0.05}
    base_profile = protected_optimal_control_route.profile
    failed_profile = build_protected_optimal_control_profile(
        str(base_profile.platform),
        adapter_implementation_digest=base_profile.adapter_implementation_digest,
        engine_version=str(base_profile.engine_version),
        python_version=str(base_profile.python_version),
        factors=failed_values,
    )
    failed_route = replace(protected_optimal_control_route, profile=failed_profile)
    failed_root = tmp_path / "failed"
    failed_root.mkdir()
    fixture_case, admission, _native, _identity = support.optimal_control_setup(
        failed_root, values=failed_values
    )
    prepared, native = _prepared_execution(fixture_case, admission)
    supervised = execute_preflighted(
        admission,
        protected=ProtectedRun(route=failed_route, prepared=prepared),  # type: ignore[arg-type]
        native_output=native,
    )
    assert supervised.result.state is RunLifecycleState.FAILED
    assert supervised.finalize().manifest.outcome is RunOutcome.FAILED
    _assert_failed_protected_identity(fixture_case, fixture_case.run_id)

    # Canceled run.
    canceled_root = tmp_path / "canceled"
    canceled_root.mkdir()
    canceled_case, canceled_admission, _native, _identity = support.optimal_control_setup(
        canceled_root
    )
    cancel_prepared, cancel_native = _prepared_execution(canceled_case, canceled_admission)
    cancel = threading.Event()

    def observe(line: bytes) -> None:
        progress = parse_solver_line(line)
        if isinstance(progress, SolverProgress) and progress.iteration >= 1:
            cancel.set()

    canceled = execute_preflighted(
        canceled_admission,
        protected=ProtectedRun(
            route=protected_optimal_control_route,
            prepared=cancel_prepared,  # type: ignore[arg-type]
        ),
        native_output=cancel_native,
        cancel_event=cancel,
        stderr_line_observer=observe,
    )
    assert canceled.result.state is RunLifecycleState.CANCELED
    assert canceled.finalize().manifest.outcome is RunOutcome.FAILED
    _assert_failed_protected_identity(canceled_case, canceled_case.run_id)

    # Timed-out run.
    timed_root = tmp_path / "timed_out"
    timed_root.mkdir()
    timed_case, timed_admission, _native, _identity = support.optimal_control_setup(
        timed_root, timeout_seconds=0.2
    )
    timed_prepared, timed_native = _prepared_execution(timed_case, timed_admission)
    timed = execute_preflighted(
        timed_admission,
        protected=ProtectedRun(
            route=protected_optimal_control_route,
            prepared=timed_prepared,  # type: ignore[arg-type]
        ),
        native_output=timed_native,
    )
    assert timed.result.state is RunLifecycleState.TIMED_OUT
    assert timed.finalize().manifest.outcome is RunOutcome.FAILED
    _assert_failed_protected_identity(timed_case, timed_case.run_id)
