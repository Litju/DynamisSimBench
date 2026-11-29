"""The real squat producer through the supervisor's native harvest and seal gate."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from dynamisbench.adapters.mujoco.squat import case, contract, pins
from dynamisbench.evidence import RunOutcome, verify_sealed_bundle
from dynamisbench.execution import (
    ExecutionSealError,
    RefusalCode,
    RunLifecycleState,
    WorkerCommand,
    WorkerEnvironmentManifest,
    execute_preflighted,
    preflight_run,
)
from dynamisbench.execution.contracts import canonical_worker_request_bytes
from dynamisbench.execution.native_contract import NativeVerification
from dynamisbench.execution.native_descriptors import SQUAT_DESCRIPTOR, SQUAT_POLICY
from dynamisbench.execution.native_harvest import NativeHarvestRequest
from dynamisbench.execution.preflight import PreflightedRun
from dynamisbench.planning import PlanningContext, plan_study
from dynamisbench.workspace import PersistenceClass, initialize_workspace
from tests.execution.mujoco.support import _qualification_environment, worker_python
from tests.execution.support import ExecutionFixture, adapter_identity, write_source_asset

MODULE = "dynamisbench.adapters.mujoco.squat.worker"


def _worker_identity(scratch: Path) -> str:
    scratch.mkdir()
    completed = subprocess.run(
        [str(worker_python()), "-I", "-m", MODULE, "--identity"],
        cwd=scratch,
        env=_qualification_environment(scratch),
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    return str(json.loads(completed.stdout)["implementation_digest"])


def _squat_setup(
    root: Path,
    *,
    implementation_digest: str | None = None,
    timeout_seconds: float = 300.0,
) -> tuple[ExecutionFixture, PreflightedRun, NativeHarvestRequest, str]:
    source = root / "source"
    evidence = root / "evidence"
    source.mkdir()
    evidence.mkdir()
    workspace = initialize_workspace(source, evidence)
    write_source_asset(workspace, pins.MODEL_SOURCE_PATH, contract.model_bytes())

    benchmark = case.benchmark_release()
    realization = case.realization_definition()
    environments = tuple(
        case.environment_definition(platform_tag=tag)
        for tag in sorted(pins.ENVIRONMENT_SEMANTIC_DIGESTS)
    )
    platform_id = pins.environment_id_for(pins.platform_tag())
    environment = next(item for item in environments if str(item.environment_id) == platform_id)
    system_under_test = case.system_under_test()
    study = case.study_definition()
    world = PlanningContext(
        benchmarks=(benchmark,),
        realizations=(realization,),
        systems_under_test=(system_under_test,),
        environments=environments,
    )
    plan = plan_study(study, world, factor_cases=(case.nominal_factor_case(),))
    run = next(item for item in plan.runs if str(item.spec.environment.identifier) == platform_id)
    fixture = ExecutionFixture(
        workspace=workspace,
        run=run,
        realization=realization,
        environment=environment,
        benchmark=benchmark,
        system_under_test=system_under_test,
        study=study,
    )

    identity = implementation_digest or _worker_identity(root / "identity")
    adapter = adapter_identity(
        pins.CAPABILITIES,
        engine=contract.ENGINE,
        engine_version=contract.ENGINE_VERSION,
        adapter_id=pins.ADAPTER_ID,
        adapter_version=pins.ADAPTER_VERSION,
        implementation_digest=identity,
    )
    manifest = WorkerEnvironmentManifest(
        environment=run.spec.environment,
        adapter=adapter,
        command=WorkerCommand(
            program=str(worker_python()),
            arguments=("-I", "-m", MODULE),
        ),
        timeout_seconds=timeout_seconds,
        max_log_bytes=256 * 1024,
    )
    admission = preflight_run(
        fixture.run_id,
        fixture.run,
        realization=fixture.realization,
        environment=fixture.environment,
        manifest=manifest,
        workspace=fixture.workspace,
    )
    if not admission.ready or admission.request is None:
        reasons = "; ".join(item.message for item in admission.report.refusals)
        pytest.fail(f"the real squat admission was refused: {reasons}")
    request = admission.request
    native = NativeHarvestRequest(
        policy=SQUAT_POLICY,
        descriptor=SQUAT_DESCRIPTOR,
        run_id=request.run_id,
        execution_fingerprint=request.execution_fingerprint,
        adapter=request.adapter,
        admission_binding_digest=hashlib.sha256(
            canonical_worker_request_bytes(request)
        ).hexdigest(),
        input_view_digest=contract.MODEL_SHA256,
        runtime_closure_digest=identity,
    )
    return fixture, admission, native, identity


def _staging(fixture: ExecutionFixture) -> Path:
    return fixture.workspace.location(PersistenceClass.STAGING).path / fixture.run_id


def test_the_real_squat_worker_produces_a_verified_native_set(tmp_path: Path) -> None:
    fixture, admission, native, identity = _squat_setup(tmp_path)

    supervised = execute_preflighted(admission, native_output=native)

    assert supervised.result.state is RunLifecycleState.COMPLETED
    native_dir = _staging(fixture) / "native"
    assert {path.name for path in native_dir.iterdir()} == {
        "index.json",
        "model.json",
        "record.json",
        "samples.parquet",
        "state.parquet",
        "verification.json",
    }
    verification = NativeVerification.model_validate_json(
        (native_dir / "verification.json").read_bytes()
    )
    assert verification.outcome == "verified"
    assert verification.admission_binding_digest == native.admission_binding_digest
    assert verification.input_view_digest == contract.MODEL_SHA256
    assert verification.runtime_closure_digest == identity
    assert verification.process_tree_empty
    assert verification.stdin_delivered
    assert verification.producer_completed

    record = json.loads((native_dir / "record.json").read_bytes())
    assert record["completed"] is True
    assert record["run_id"] == native.run_id
    assert record["model_sha256"] == contract.MODEL_SHA256
    assert record["implementation_digest"] == identity
    assert record["steps"] == 5500
    assert abs(record["duration_s"] - 5.5) < 1e-6

    samples = pq.ParquetFile(native_dir / "samples.parquet")
    assert samples.metadata.num_rows == 551
    assert samples.metadata.num_columns == 311
    samples.close()
    state = pq.ParquetFile(native_dir / "state.parquet")
    assert state.metadata.num_rows == 551
    assert state.metadata.num_columns == 114
    state.close()

    sealed = supervised.finalize()
    assert sealed.manifest.outcome is RunOutcome.SUCCEEDED
    sealed_check = verify_sealed_bundle(fixture.workspace, fixture.run_id)
    assert sealed_check.is_valid
    assert sealed_check.bundle is not None
    assert "native/verification.json" in {
        entry.relative_path for entry in sealed_check.bundle.manifest.files
    }


def test_a_real_worker_with_the_wrong_implementation_digest_never_seals_native(
    tmp_path: Path,
) -> None:
    fixture, admission, native, _identity = _squat_setup(tmp_path, implementation_digest="0" * 64)

    supervised = execute_preflighted(admission, native_output=native)

    assert supervised.result.state is RunLifecycleState.FAILED
    assert any(item.code is RefusalCode.WORKER_FAILED for item in supervised.result.refusals)
    assert not (_staging(fixture) / "native").exists()
    with pytest.raises(ExecutionSealError):
        supervised.finalize(RunOutcome.SUCCEEDED)
    assert supervised.finalize().manifest.outcome is RunOutcome.FAILED


def test_a_timed_out_real_worker_never_seals_native(tmp_path: Path) -> None:
    fixture, admission, native, _identity = _squat_setup(tmp_path, timeout_seconds=0.5)

    supervised = execute_preflighted(admission, native_output=native)

    assert supervised.result.state is RunLifecycleState.TIMED_OUT
    assert not (_staging(fixture) / "native").exists()
    with pytest.raises(ExecutionSealError):
        supervised.finalize(RunOutcome.SUCCEEDED)
    assert supervised.finalize().manifest.outcome is RunOutcome.FAILED
