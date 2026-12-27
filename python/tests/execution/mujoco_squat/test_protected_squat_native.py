"""The real RES-595 squat producer through the protected route and native seal.

These are host-provisioned qualification tests, not production activation. The route is
reachable only by passing a ``ProtectedRun`` to ``execute_preflighted``, the profile is a
candidate awaiting the owner's D3/D4/D5/ADR-027 disposition, and nothing in the API, CLI,
desktop shell or workbench selects it.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from dynamisbench.adapters.mujoco.squat import contract, pins
from dynamisbench.evidence import RunOutcome, verify_sealed_bundle
from dynamisbench.execution import (
    ExecutionSealError,
    RefusalCode,
    RunLifecycleState,
    execute_preflighted,
    prepare_execution_inputs,
)
from dynamisbench.execution.native_contract import (
    NATIVE_DIRECTORY,
    NATIVE_VERIFICATION_FILE,
    NativeVerification,
)
from dynamisbench.execution.native_harvest import NativeHarvestRequest
from dynamisbench.execution.preflight import PreflightedRun
from dynamisbench.execution.protected_launch import (
    ProtectedExecutionRoute,
    ProtectedLaunchError,
    ProtectedRun,
    prepare_protected_route,
)
from dynamisbench.execution.protected_profile import PROTECTED_SUPERVISOR_RECORD_NAME
from dynamisbench.execution.protected_squat_profile import (
    build_protected_squat_profile,
    measure_squat_worker_identity,
)
from dynamisbench.identity import canonical_semantic_bytes
from dynamisbench.pipeline.derivation import derive_run
from dynamisbench.pipeline.reading import read_run
from dynamisbench.workspace import PersistenceClass
from tests.execution.mujoco.support import worker_python
from tests.execution.mujoco_squat.test_squat_native_worker import _squat_setup

pytestmark = pytest.mark.skipif(
    os.environ.get("DYNAMISBENCH_PROTECTED_ROUTE") != "1",
    reason=(
        "the protected route is an expensive host-provisioned qualification; it runs only "
        "in the dedicated RES-555 step that sets DYNAMISBENCH_PROTECTED_ROUTE=1"
    ),
)

_COMMITTED_SQUAT_TRAJECTORY = "6724404701cd6675a5d6b5daf7f7fa0bed000581d0d1d3dfe9f8a07efb3a1273"


@pytest.fixture(scope="session")
def protected_squat_route() -> Iterator[ProtectedExecutionRoute]:
    """One opened protected route with the measured squat profile."""
    identity = measure_squat_worker_identity(worker_python())
    profile = build_protected_squat_profile(
        pins.platform_tag(),
        adapter_implementation_digest=identity["implementation_digest"],
        engine_version=identity["engine_version"],
        python_version=identity["python_version"],
    )
    scratch_root = os.environ.get("DYNAMISBENCH_PROTECTED_SCRATCH_ROOT") or os.environ.get(
        "DYNAMISBENCH_RES555_B2_SCRATCH_ROOT"
    )
    try:
        route = prepare_protected_route(
            worker_python=worker_python(),
            profile=profile,
            scratch_root=Path(scratch_root) if scratch_root else None,
        )
    except ProtectedLaunchError as error:
        message = f"the protected squat route is unavailable on this host: {error}"
        if os.environ.get("DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE") == "1":
            pytest.fail(message)
        pytest.skip(message)
    try:
        yield route
    finally:
        route.close()


def _prepared(
    fixture: Any,
    admission: PreflightedRun,
) -> Any:
    return prepare_execution_inputs(
        fixture.run_id,
        fixture.run,
        benchmark=fixture.benchmark,
        scenario=fixture.benchmark.scenarios[0],
        realization=fixture.realization,
        system_under_test=fixture.system_under_test,
        environment=fixture.environment,
        manifest=admission.manifest,
        workspace=fixture.workspace,
    )


def _staging(fixture: Any) -> Path:
    return fixture.workspace.location(PersistenceClass.STAGING).path / fixture.run_id


def _protected_record(fixture: Any, *, sealed: bool = False) -> dict[str, Any]:
    root = (
        fixture.workspace.location(PersistenceClass.SEALED_EVIDENCE).path / fixture.run_id
        if sealed
        else _staging(fixture)
    )
    return json.loads((root / PROTECTED_SUPERVISOR_RECORD_NAME).read_bytes())


def _stderr(fixture: Any) -> str:
    path = _staging(fixture) / "logs" / "worker.stderr.txt"
    if not path.is_file():
        return "<no worker log>"
    return path.read_text(encoding="utf-8", errors="replace")[-4000:]


def _publish(
    fixture: Any,
    verification: NativeVerification,
    record: dict[str, Any],
    sealed: Any,
) -> None:
    configured = os.environ.get("DYNAMISBENCH_PROTECTED_SQUAT_EVIDENCE_DIR")
    if not configured:
        return
    protected = _protected_record(fixture, sealed=True)
    payload = {
        "schema": "dynamisbench.res555.protected-squat-qualification/1",
        "platform": pins.platform_tag(),
        "run_id": fixture.run_id,
        "protected": protected,
        "verification": verification.model_dump(mode="json"),
        "producer_record": record,
        "sealed_evidence_digest": str(sealed.evidence_digest),
        "sealed_manifest_outcome": sealed.manifest.outcome.value,
    }
    directory = Path(configured)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{pins.platform_tag()}.json").write_bytes(canonical_semantic_bytes(payload))


def test_the_protected_squat_run_produces_verified_native_evidence(
    tmp_path: Path, protected_squat_route: ProtectedExecutionRoute
) -> None:
    fixture, admission, native, _identity = _squat_setup(tmp_path)
    prepared = _prepared(fixture, admission)

    supervised = execute_preflighted(
        admission,
        protected=ProtectedRun(route=protected_squat_route, prepared=prepared),
        native_output=NativeHarvestRequest(
            policy=native.policy,
            descriptor=native.descriptor,
            run_id=native.run_id,
            execution_fingerprint=native.execution_fingerprint,
            adapter=native.adapter,
        ),
    )
    result = supervised.result

    assert result.state is RunLifecycleState.COMPLETED, (result.refusals, _stderr(fixture))
    assert result.refusals == ()
    assert result.worker_exit_code == 0
    assert result.stdin_delivered is True
    assert result.process_tree_cleaned is True
    assert result.worker_reaped is True
    assert result.seal_outcome is RunOutcome.SUCCEEDED

    staging = _staging(fixture)
    native_dir = staging / NATIVE_DIRECTORY
    assert {path.name for path in native_dir.iterdir()} == {
        "index.json",
        "model.json",
        "record.json",
        "samples.parquet",
        "state.parquet",
        NATIVE_VERIFICATION_FILE,
    }
    assert (staging / "inputs" / "binding.json").is_file()
    assert (staging / "inputs" / "manifest.json").is_file()
    assert (staging / "inputs" / "assets" / "models" / "squat" / "barbell_back_squat.xml").is_file()
    assert (staging / "inputs" / "definitions" / "benchmark.json").is_file()

    protected = _protected_record(fixture)
    verification = NativeVerification.model_validate_json(
        (native_dir / NATIVE_VERIFICATION_FILE).read_bytes()
    )
    assert protected["state"] == "completed"
    assert protected["refusals"] == []
    assert protected["native_outcome"] == "verified"
    assert (
        protected["native_verification_sha256"]
        == hashlib.sha256(canonical_semantic_bytes(verification)).hexdigest()
    )
    assert verification.admission_binding_digest == protected["binding_sha256"]
    assert verification.input_view_digest == protected["view_before_digest"]
    assert verification.input_view_digest == protected["view_after_digest"]
    assert verification.runtime_closure_digest == protected["runtime_closure_sha256"]
    assert verification.process_tree_empty is True
    assert verification.stdin_delivered is True
    assert verification.producer_completed is True
    assert all(check["passed"] for check in protected["checks"]), [
        check for check in protected["checks"] if not check["passed"]
    ]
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

    record = json.loads((native_dir / "record.json").read_bytes())
    assert admission.request is not None
    assert record["completed"] is True
    assert record["failure"] == ""
    assert record["run_id"] == str(admission.request.run_id)
    assert record["model_sha256"] == contract.MODEL_SHA256
    assert (
        record["implementation_digest"]
        == protected_squat_route.profile.adapter_implementation_digest
    )
    assert record["steps"] == 5500
    assert abs(record["duration_s"] - 5.5) < 1e-9
    assert len(record["trajectory_sha256"]) == 64
    if pins.platform_tag() == "windows-x86-64":
        # The committed RES-622 fixture was generated from the unchanged worker on
        # Windows. Cross-platform bitwise trajectory equality is not an accepted claim;
        # the Linux run records its own trajectory in the retained evidence artifact.
        assert record["trajectory_sha256"] == _COMMITTED_SQUAT_TRAJECTORY

    sealed = supervised.finalize()
    assert sealed.manifest.outcome is RunOutcome.SUCCEEDED
    check = verify_sealed_bundle(fixture.workspace, fixture.run_id)
    assert check.is_valid is True
    assert check.bundle is not None
    paths = {entry.relative_path for entry in check.bundle.manifest.files}
    assert {
        "inputs/binding.json",
        "inputs/manifest.json",
        "inputs/definitions/benchmark.json",
        "inputs/assets/models/squat/barbell_back_squat.xml",
        f"native/{NATIVE_VERIFICATION_FILE}",
        "native/samples.parquet",
        "native/state.parquet",
    } <= paths
    _publish(fixture, verification, record, sealed)

    derived_seal = derive_run(fixture.workspace, fixture.run_id)
    assert derived_seal.manifest.outcome is RunOutcome.SUCCEEDED
    read = read_run(fixture.workspace, fixture.run_id)
    assert read.status == "verified"
    checks = {item["check_id"]: item for item in read.verification}
    assert checks["time-grid"]["status"] == "pass"
    assert checks["canonical-roundtrip"]["status"] == "pass"
    assert checks["knee-flexion-oracle"]["status"] == "pass"
    oracle_value = checks["knee-flexion-oracle"]["value"]
    assert oracle_value is not None and oracle_value <= 1e-12
    assert read.claim is not None
    assert read.assessment["metrics"]
    assert all(metric["status"] == "reported" for metric in read.assessment["metrics"])


def test_the_protected_seal_refuses_tampered_native_or_input_evidence(
    tmp_path: Path, protected_squat_route: ProtectedExecutionRoute
) -> None:
    fixture, admission, native, _identity = _squat_setup(tmp_path)
    prepared = _prepared(fixture, admission)
    supervised = execute_preflighted(
        admission,
        protected=ProtectedRun(route=protected_squat_route, prepared=prepared),
        native_output=NativeHarvestRequest(
            policy=native.policy,
            descriptor=native.descriptor,
            run_id=native.run_id,
            execution_fingerprint=native.execution_fingerprint,
            adapter=native.adapter,
        ),
    )
    assert supervised.result.state is RunLifecycleState.COMPLETED, (
        supervised.result.refusals,
        _stderr(fixture),
    )
    staging = _staging(fixture)
    native_dir = staging / NATIVE_DIRECTORY
    verification_path = native_dir / NATIVE_VERIFICATION_FILE
    verification_bytes = verification_path.read_bytes()
    samples_path = native_dir / "samples.parquet"
    samples_bytes = samples_path.read_bytes()
    benchmark_path = staging / "inputs" / "definitions" / "benchmark.json"
    benchmark_bytes = benchmark_path.read_bytes()

    verification_path.write_bytes(verification_bytes + b" ")
    with pytest.raises(ExecutionSealError):
        supervised.finalize()
    verification_path.write_bytes(verification_bytes)

    samples_path.unlink()
    with pytest.raises(ExecutionSealError):
        supervised.finalize()
    samples_path.write_bytes(samples_bytes)

    benchmark_path.write_bytes(benchmark_bytes + b" ")
    with pytest.raises(ExecutionSealError):
        supervised.finalize()
    benchmark_path.write_bytes(benchmark_bytes)

    sealed = supervised.finalize()
    assert sealed.manifest.outcome is RunOutcome.SUCCEEDED
    assert verify_sealed_bundle(fixture.workspace, fixture.run_id).is_valid is True


def test_a_protected_timeout_never_harvests_native(
    tmp_path: Path, protected_squat_route: ProtectedExecutionRoute
) -> None:
    fixture, admission, native, _identity = _squat_setup(tmp_path, timeout_seconds=0.05)
    prepared = _prepared(fixture, admission)

    supervised = execute_preflighted(
        admission,
        protected=ProtectedRun(route=protected_squat_route, prepared=prepared),
        native_output=NativeHarvestRequest(
            policy=native.policy,
            descriptor=native.descriptor,
            run_id=native.run_id,
            execution_fingerprint=native.execution_fingerprint,
            adapter=native.adapter,
        ),
    )
    result = supervised.result

    assert result.state is RunLifecycleState.TIMED_OUT
    assert any(item.code is RefusalCode.WORKER_TIMEOUT for item in result.refusals)
    assert result.process_tree_cleaned is True
    assert not (_staging(fixture) / NATIVE_DIRECTORY).exists()
    with pytest.raises(ExecutionSealError):
        supervised.finalize(RunOutcome.SUCCEEDED)
    assert supervised.finalize().manifest.outcome is RunOutcome.FAILED


def test_a_canceled_protected_run_never_harvests_native(
    tmp_path: Path, protected_squat_route: ProtectedExecutionRoute
) -> None:
    import threading

    fixture, admission, native, _identity = _squat_setup(tmp_path)
    prepared = _prepared(fixture, admission)
    cancel = threading.Event()
    cancel.set()

    supervised = execute_preflighted(
        admission,
        protected=ProtectedRun(route=protected_squat_route, prepared=prepared),
        native_output=NativeHarvestRequest(
            policy=native.policy,
            descriptor=native.descriptor,
            run_id=native.run_id,
            execution_fingerprint=native.execution_fingerprint,
            adapter=native.adapter,
        ),
        cancel_event=cancel,
    )
    result = supervised.result

    assert result.state is RunLifecycleState.CANCELED
    assert any(item.code is RefusalCode.WORKER_CANCELED for item in result.refusals)
    assert result.seal_outcome is RunOutcome.FAILED
    assert not (_staging(fixture) / NATIVE_DIRECTORY).exists()


def test_a_wrong_implementation_digest_is_refused_before_any_process(
    tmp_path: Path, protected_squat_route: ProtectedExecutionRoute
) -> None:
    fixture, admission, native, _identity = _squat_setup(tmp_path, implementation_digest="0" * 64)
    prepared = _prepared(fixture, admission)

    supervised = execute_preflighted(
        admission,
        protected=ProtectedRun(route=protected_squat_route, prepared=prepared),
        native_output=NativeHarvestRequest(
            policy=native.policy,
            descriptor=native.descriptor,
            run_id=native.run_id,
            execution_fingerprint=native.execution_fingerprint,
            adapter=native.adapter,
        ),
    )
    result = supervised.result

    assert result.state is RunLifecycleState.REFUSED
    assert result.worker_pid is None
    assert any(item.code is RefusalCode.ADAPTER_ENGINE_MISMATCH for item in result.refusals)
    assert not (_staging(fixture) / NATIVE_DIRECTORY).exists()
