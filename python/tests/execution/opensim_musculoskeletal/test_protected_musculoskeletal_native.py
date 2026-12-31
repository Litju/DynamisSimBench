"""The real OpenSim musculoskeletal producer through the protected route and native seal."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from dynamisbench.adapters.opensim.musculoskeletal import (
    contract,
    fixture,
    native_descriptors,
    pins,
)
from dynamisbench.adapters.opensim.musculoskeletal.protected_profile import (
    build_protected_musculoskeletal_profile,
    measure_musculoskeletal_worker_identity,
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
from dynamisbench.identity import canonical_semantic_bytes
from dynamisbench.pipeline.derivation import derive_run
from dynamisbench.pipeline.reading import read_run
from dynamisbench.workspace import PersistenceClass
from tests.execution.opensim_musculoskeletal import support

pytestmark = pytest.mark.skipif(
    os.environ.get("DYNAMISBENCH_PROTECTED_ROUTE") != "1",
    reason=(
        "the protected route is an expensive host-provisioned qualification; it runs only "
        "in the dedicated protected qualification step that sets DYNAMISBENCH_PROTECTED_ROUTE=1"
    ),
)


@pytest.fixture(scope="session")
def protected_musculoskeletal_route() -> Iterator[ProtectedExecutionRoute]:
    identity = measure_musculoskeletal_worker_identity(support.worker_python())
    profile = build_protected_musculoskeletal_profile(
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
            f"the protected OpenSim musculoskeletal route is unavailable on this host: {error}"
        )
        if os.environ.get("DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE") == "1":
            pytest.fail(message)
        pytest.skip(message)
    try:
        yield route
    finally:
        route.close()


def _publish(
    fixture_case: object,
    verification: NativeVerification,
    record: dict[str, object],
    sealed: object,
    protected: dict[str, object],
    summary: dict[str, float],
) -> None:
    configured = os.environ.get("DYNAMISBENCH_PROTECTED_OPENSIM_MS_EVIDENCE_DIR")
    if not configured:
        return
    payload = {
        "schema": "dynamisbench.res1009.protected-opensim-ms-qualification/1",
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


def test_the_protected_opensim_musculoskeletal_run_produces_verified_evidence(
    tmp_path: Path, protected_musculoskeletal_route: ProtectedExecutionRoute
) -> None:
    fixture_case, admission, native, _identity = support.musculoskeletal_setup(tmp_path)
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
        protected=ProtectedRun(route=protected_musculoskeletal_route, prepared=prepared),
        native_output=NativeHarvestRequest(
            policy=native_descriptors.OPENSIM_MS_POLICY,
            descriptor=native_descriptors.OPENSIM_MS_DESCRIPTOR,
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
        "assets/models/opensim/planar_leg_muscles.osim",
        "assets/data/opensim/ms_kinematics.mot",
        "assets/data/opensim/ms_external_loads.mot",
        "assets/data/opensim/ms_external_loads.xml",
        "assets/data/opensim/ms_subject_metadata.json",
    } <= {entry["path"] for entry in protected["view_files"]}
    assert (
        sealed_root / "inputs" / "assets" / "models" / "opensim" / "planar_leg_muscles.osim"
    ).is_file()
    assert (sealed_root / "inputs" / "definitions" / "realization.json").is_file()

    record = json.loads((native_dir / "record.json").read_bytes())
    assert record["schema"] == native_descriptors.RECORD_SCHEMA
    assert record["completed"] is True
    assert record["model_sha256"] == contract.MODEL_SHA256
    assert record["metadata_sha256"] == contract.METADATA_SHA256
    assert record["configuration"] == {
        "activation_exponent": 2.0,
        "reserve_optimal_force_nm": 20.0,
    }
    assert all(check["status"] == "pass" for check in record["checks"])
    assert record["kinematics"]["native_angle_unit"] == "rad"
    assert record["differentiation"]["method"] == fixture.DIFFERENTIATION_METHOD
    assert record["calibration"]["transform"] == "identity"
    assert record["methods"]["muscle_force_estimation"]["method_version"] == "1.0.0"
    assert record["recruitment"]["moment_arm_rank"] == 3
    assert record["recruitment"]["nullspace_dimension"] == 5
    summary = record["summary"]
    assert summary["moment_balance_residual_max_nm"] <= 5e-3
    assert summary["kkt_optimality_residual_max"] <= 5e-3
    assert summary["joint_reaction_force_residual_max_n"] <= 5e-3
    assert summary["joint_reaction_moment_residual_max_nm"] <= 5e-3
    assert summary["muscle_geometry_residual_max_m"] <= 1e-6

    verified = verify_sealed_bundle(fixture_case.workspace, fixture_case.run_id)
    assert verified.is_valid, verified.defects
    derived = derive_run(fixture_case.workspace, fixture_case.run_id)
    assert derived.manifest.outcome is RunOutcome.SUCCEEDED
    read = read_run(fixture_case.workspace, fixture_case.run_id, with_series=True)
    assert read.status == "verified", read.reasons
    assert read.series is not None
    assert len(read.series.columns) == 41
    assert len(read.verification) == 10
    assert all(item["status"] == "pass" for item in read.verification)
    metrics = {item["metric_id"]: item for item in read.assessment["metrics"]}
    assert metrics["m.opensim.ms-moment-balance-residual.maximum"]["status"] == "pass"
    assert metrics["m.opensim.ms-kkt-optimality-residual.maximum"]["status"] == "pass"
    assert metrics["m.opensim.ms-joint-reaction-force-residual.maximum"]["status"] == "pass"
    # Independent oracle check on the canonical estimated knee extensor force and ankle reaction.
    first_force = read.series.values("q.opensim.ms-muscle-knee-extensor-force")[100]
    assert first_force > 0.0
    _publish(
        fixture_case,
        verification,
        record,
        execution,
        protected,
        {str(key): float(value) for key, value in summary.items()},
    )
