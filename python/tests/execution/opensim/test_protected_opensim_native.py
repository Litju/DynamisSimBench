"""The real OpenSim scaling/IK producer through the protected route and native seal."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from dynamisbench.adapters.opensim import contract, fixture, native_descriptors, pins
from dynamisbench.adapters.opensim.protected_profile import (
    build_protected_opensim_profile,
    measure_opensim_worker_identity,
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
from tests.execution.opensim import support

pytestmark = pytest.mark.skipif(
    os.environ.get("DYNAMISBENCH_PROTECTED_ROUTE") != "1",
    reason=(
        "the protected route is an expensive host-provisioned qualification; it runs only "
        "in the dedicated protected qualification step that sets DYNAMISBENCH_PROTECTED_ROUTE=1"
    ),
)


@pytest.fixture(scope="session")
def protected_opensim_route() -> Iterator[ProtectedExecutionRoute]:
    identity = measure_opensim_worker_identity(support.worker_python())
    profile = build_protected_opensim_profile(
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
        message = f"the protected OpenSim route is unavailable on this host: {error}"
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
    truth_recovery_max_angle_error_rad: float,
) -> None:
    configured = os.environ.get("DYNAMISBENCH_PROTECTED_OPENSIM_EVIDENCE_DIR")
    if not configured:
        return
    payload = {
        "schema": "dynamisbench.res1006.protected-opensim-qualification/1",
        "platform": pins.platform_tag(),
        "run_id": fixture_case.run_id,  # type: ignore[attr-defined]
        "protected": protected,
        "verification": verification.model_dump(mode="json"),
        "producer_record": record,
        "truth_recovery_max_angle_error_rad": truth_recovery_max_angle_error_rad,
        "sealed_evidence_digest": sealed.evidence_digest.hex,  # type: ignore[attr-defined]
        "sealed_manifest_outcome": sealed.manifest.outcome.value,  # type: ignore[attr-defined]
    }
    directory = Path(configured)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{pins.platform_tag()}.json").write_bytes(canonical_semantic_bytes(payload))


def test_the_protected_opensim_run_produces_verified_native_and_derived_evidence(
    tmp_path: Path, protected_opensim_route: ProtectedExecutionRoute
) -> None:
    fixture_case, admission, native, _identity = support.opensim_setup(tmp_path)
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
        protected=ProtectedRun(route=protected_opensim_route, prepared=prepared),
        native_output=NativeHarvestRequest(
            policy=native_descriptors.OPENSIM_POLICY,
            descriptor=native_descriptors.OPENSIM_DESCRIPTOR,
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
        "assets/models/opensim/planar_leg.osim",
        "assets/data/opensim/static_scaling.trc",
        "assets/data/opensim/ik_trial.trc",
        "assets/data/opensim/subject_metadata.json",
    } <= {entry["path"] for entry in protected["view_files"]}
    assert (sealed_root / "inputs" / "assets" / "models" / "opensim" / "planar_leg.osim").is_file()
    assert (sealed_root / "inputs" / "definitions" / "realization.json").is_file()

    record = json.loads((native_dir / "record.json").read_bytes())
    assert record["schema"] == native_descriptors.RECORD_SCHEMA
    assert record["completed"] is True
    assert record["model_sha256"] == contract.MODEL_SHA256
    assert record["metadata_sha256"] == contract.METADATA_SHA256
    assert record["configuration"] == {"ik_accuracy": 1e-5, "hip_marker_weight": 1.0}
    assert all(check["status"] == "pass" for check in record["checks"])
    assert record["angles_converted_to_radians"] is True
    assert record["native_mot_angle_unit"] == "deg"
    assert record["stored_angle_unit"] == "rad"

    verified = verify_sealed_bundle(fixture_case.workspace, fixture_case.run_id)
    assert verified.is_valid, verified.defects
    derived = derive_run(fixture_case.workspace, fixture_case.run_id)
    assert derived.manifest.outcome is RunOutcome.SUCCEEDED
    read = read_run(fixture_case.workspace, fixture_case.run_id, with_series=True)
    assert read.status == "verified", read.reasons
    assert read.series is not None
    assert len(read.series.columns) == 5
    assert len(read.verification) == 6
    assert all(item["status"] == "pass" for item in read.verification)
    metrics = {item["metric_id"]: item for item in read.assessment["metrics"]}
    assert metrics["m.opensim.ik-marker-rms.maximum"]["status"] == "pass"
    assert metrics["m.opensim.ik-marker-max.maximum"]["status"] == "pass"
    truth_error = 0.0
    for quantity_id, coordinate, sign in (
        ("q.opensim.hip-flexion", "hip_flexion", 1.0),
        ("q.opensim.knee-flexion", "knee_flexion", -1.0),
        ("q.opensim.ankle-dorsiflexion", "ankle_dorsiflexion", 1.0),
    ):
        observed = read.series.values(quantity_id)
        for sample_time, value in zip(read.series.t, observed, strict=True):
            expected = sign * fixture.true_coordinates(sample_time)[coordinate]
            truth_error = max(truth_error, abs(value - expected))
    assert truth_error < 1e-3, truth_error
    _publish(fixture_case, verification, record, execution, protected, truth_error)
