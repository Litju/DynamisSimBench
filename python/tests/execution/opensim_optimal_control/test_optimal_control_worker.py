"""Real OpenSim Moco optimal-control worker, native and structured-stderr tests."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from dynamisbench.adapters.opensim import dependencies
from dynamisbench.adapters.opensim.optimal_control import (
    contract,
    fixture,
    native_descriptors,
    pins,
)
from dynamisbench.evidence import verify_sealed_bundle
from dynamisbench.execution import (
    RefusalCode,
    RunLifecycleState,
    execute_preflighted,
    prepare_execution_inputs,
)
from dynamisbench.execution.contracts import (
    WorkerStatus,
    canonical_worker_request_bytes,
    parse_worker_response,
)
from dynamisbench.execution.input_binding import build_worker_input_binding
from dynamisbench.execution.solver_progress import (
    OUTCOME_PREFIX_BYTES,
    PROGRESS_PREFIX_BYTES,
    SolverOutcome,
    SolverProgress,
    parse_solver_line,
    parse_solver_outcome_line,
    parse_solver_progress_line,
)
from dynamisbench.identity import canonical_semantic_bytes
from dynamisbench.planning.runspec import run_spec_fingerprint
from dynamisbench.workspace import PersistenceClass
from tests.execution.opensim_optimal_control import support

_NOMINAL = {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}


def _values(case_id: str, **overrides: float) -> dict[str, float]:
    return {
        **_NOMINAL,
        **{str(key): float(value) for key, value in fixture.TASK_PRESETS[case_id].items()},
        **{str(key): float(value) for key, value in overrides.items()},
    }


def _request_bytes(tmp_path: Path, values: dict[str, float] | None) -> bytes:
    _fixture, admission, _native, _identity = support.optimal_control_setup(tmp_path, values=values)
    assert admission.request is not None
    return canonical_worker_request_bytes(admission.request)


def _mutated_request_bytes(tmp_path: Path, *, factor_id: str, value: float) -> bytes:
    _fixture, admission, _native, _identity = support.optimal_control_setup(tmp_path, values=None)
    assert admission.request is not None
    request = admission.request
    factors = tuple(
        assignment.model_copy(update={"value": value})
        if str(assignment.factor_id) == factor_id
        else assignment
        for assignment in request.run_spec.factors
    )
    spec = request.run_spec.model_copy(update={"factors": factors})
    mutated = request.model_copy(
        update={"run_spec": spec, "execution_fingerprint": run_spec_fingerprint(spec)}
    )
    return canonical_worker_request_bytes(mutated)


def _lines(stderr: bytes, prefix: bytes) -> list[bytes]:
    return [line for line in stderr.splitlines(keepends=True) if line.startswith(prefix)]


OUTCOME_PREFIX = OUTCOME_PREFIX_BYTES
PROGRESS_PREFIX = PROGRESS_PREFIX_BYTES


def _assert_no_native_outputs(scratch: Path) -> None:
    assert not (scratch / "native").exists()
    assert not list(scratch.rglob("*.parquet"))
    assert not list(scratch.rglob("delete_this_to_stop_optimization__*"))


def test_worker_identity_is_clean_pinned_and_complete() -> None:
    payload = support.worker_identity()
    assert payload["schema"] == pins.IMPLEMENTATION_IDENTITY_SCHEMA
    assert payload["adapter_id"] == pins.ADAPTER_ID
    assert payload["adapter_version"] == pins.ADAPTER_VERSION
    assert payload["engine"] == contract.ENGINE
    assert payload["engine_version"] == contract.ENGINE_VERSION
    assert payload["protocol_version"] == 1
    assert payload["capabilities"] == ["trajectory_optimization"]
    assert payload["model_sha256"] == contract.MODEL_SHA256
    assert payload["asset_sha256"] == {
        "model": contract.MODEL_SHA256,
        "reference": contract.REFERENCE_SHA256,
        "problem": contract.PROBLEM_SHA256,
    }
    closure = payload["dependency_closure"]
    assert closure["lockfile_sha256"] == dependencies.LOCKFILE_SHA256
    assert closure["digest"] == dependencies.closure_digest(
        tuple((name, version) for name, version in closure["packages"])
    )
    assert (
        tuple((name, version) for name, version in closure["packages"])
        == dependencies.APPROVED_DEPENDENCIES
    )
    assert payload["platform"] == pins.platform_tag()
    manifest = {entry["path"]: entry["sha256"] for entry in payload["source_manifest"]}
    assert manifest["assets/swing_leg.osim"] == contract.MODEL_SHA256
    assert manifest["assets/oc_reference.sto"] == contract.REFERENCE_SHA256
    assert manifest["assets/oc_problem.json"] == contract.PROBLEM_SHA256
    assert set(manifest) == set(pins.ADAPTER_SOURCE_FILES)
    digest = hashlib.sha256(
        canonical_request_json_bytes(
            {key: value for key, value in payload.items() if key != "implementation_digest"}
        )
    ).hexdigest()
    assert digest == payload["implementation_digest"]


def canonical_request_json_bytes(value: Any) -> bytes:
    from dynamisbench.identity import canonical_semantic_bytes

    return canonical_semantic_bytes(value)


def test_worker_rejects_unknown_arguments() -> None:
    completed = support.run_worker(("--not-a-mode",), timeout_s=120)
    assert completed.returncode == 2
    assert completed.stdout == b""


def _assert_progress_lines(stderr: bytes) -> list[SolverProgress]:
    progress_lines = _lines(stderr, PROGRESS_PREFIX)
    assert len(progress_lines) <= 400
    parsed: list[SolverProgress] = []
    for line in progress_lines:
        assert len(line) <= 512
        item = parse_solver_progress_line(line)
        assert isinstance(item, SolverProgress), line
        assert parse_solver_line(line) == item
        parsed.append(item)
    return parsed


def _load_record(scratch: Path) -> dict[str, Any]:
    return json.loads((scratch / "native" / "record.json").read_bytes())


def test_tracking_real_worker_succeeds_with_verified_native_and_protocol_lines(
    tmp_path: Path,
) -> None:
    request_bytes = _request_bytes(tmp_path, _values("tracking"))
    completed, scratch = support.execute_worker_request(request_bytes, timeout_s=600)
    try:
        assert completed.returncode == 0, completed.stderr[-2000:]
        response = parse_worker_response(completed.stdout)
        assert response.status is WorkerStatus.COMPLETED, response.message
        native = scratch / "native"
        assert {item.name for item in native.iterdir()} == {
            "index.json",
            "model.json",
            "record.json",
            "samples.parquet",
        }
        assert not _lines(completed.stderr, OUTCOME_PREFIX)
        progress = _assert_progress_lines(completed.stderr)
        assert progress
        starts = [item for item in progress if item.iteration == 0 and item.objective is None]
        assert {item.level for item in starts} == {1, 2, 3}
        for level, expected_mesh in ((1, 10), (2, 20), (3, 40)):
            level_lines = [item for item in progress if item.level == level]
            assert level_lines
            assert level_lines[0].iteration == 0 and level_lines[0].objective is None
            assert level_lines[-1].iteration == max(item.iteration for item in level_lines)
            assert all(item.mesh_intervals == expected_mesh for item in level_lines)
            assert all(item.levels == 3 and item.max_iterations == 1000 for item in level_lines)
        record = _load_record(scratch)
        assert record["schema"] == native_descriptors.RECORD_SCHEMA
        assert record["completed"] is True and record["failure"] == ""
        assert record["task"] == "tracking"
        assert "tracking" in record["task_statement"]
        assert record["configuration"] == {
            "task": "tracking",
            "task_value": 1,
            "control_bound": 1.0,
            "mesh_intervals": 40,
            "max_iterations": 1000,
        }
        assert record["rows"] == 81
        assert record["finest_mesh_intervals"] == 40
        assert record["sample_spacing_s"] == pytest.approx(0.0075)
        assert record["problem_sha256"] == contract.PROBLEM_SHA256
        assert record["source_asset_sha256"] == {
            "model": contract.MODEL_SHA256,
            "reference": contract.REFERENCE_SHA256,
            "problem": contract.PROBLEM_SHA256,
        }
        assert [level["mesh_intervals"] for level in record["levels"]] == [10, 20, 40]
        assert all(level["status"] == "Solve_Succeeded" for level in record["levels"])
        assert all(
            isinstance(level["iterations"], int) and 0 < level["iterations"] <= 1000
            for level in record["levels"]
        )
        assert all(
            level["final_infeasibilities"]["constraint_violation"] is not None
            for level in record["levels"]
        )
        assert all(level["wall_time_s"] > 0.0 for level in record["levels"])
        assert {gate["criterion_id"] for gate in record["gates"]} == {
            "opensim.oc.solver-status",
            "opensim.oc.oracle-shooting-residual",
            "opensim.oc.oracle-step-halving",
            "opensim.oc.objective-error-relative",
            "opensim.oc.state-value-error",
            "opensim.oc.state-speed-error",
            "opensim.oc.control-error",
            "opensim.oc.bound-violation",
            "opensim.oc.rk4-endpoint",
            "opensim.oc.mesh-convergence",
            "opensim.oc.objective-quadrature",
        }
        assert all(gate["status"] == "pass" for gate in record["gates"])
        assert record["solver"]["ipopt_version"] == fixture.IPOPT_VERSION
        assert record["solver"]["mumps_version"] == fixture.MUMPS_VERSION
        assert record["solver"]["optimizer"] == (
            f"IPOPT {fixture.IPOPT_VERSION} + MUMPS {fixture.MUMPS_VERSION}"
        )
        assert record["progress_mode"] == "live-subinterpreter"
        assert record["summary"]["objective"] == pytest.approx(0.1152855, abs=2e-5)
        assert record["summary"]["objective_tracking"] > 0.0
        assert (
            record["control_comparison"][0]["compared"]
            + record["control_comparison"][0]["excluded"]
            == 81
        )
        assert all(item["compared_fraction"] >= 0.8 for item in record["control_comparison"])
        samples_bytes = (native / "samples.parquet").read_bytes()
        assert record["trajectory_sha256"] == hashlib.sha256(samples_bytes).hexdigest()
        parquet = pq.ParquetFile(native / "samples.parquet")
        assert parquet.metadata.num_rows == 81
        assert parquet.metadata.num_columns == len(native_descriptors.OPENSIM_OC_SAMPLE_COLUMNS)
        assert tuple(parquet.schema_arrow.names) == native_descriptors.OPENSIM_OC_SAMPLE_COLUMNS
        table = parquet.read()
        times = table.column("t").to_pylist()
        assert times[0] == pytest.approx(0.0) and times[-1] == pytest.approx(0.6)
        assert max(abs(value) for value in table.column("control.tau_hip").to_pylist()) <= 1.0
        model = json.loads((native / "model.json").read_bytes())
        assert model["schema"] == native_descriptors.MODEL_SCHEMA
        assert model["model_sha256"] == contract.MODEL_SHA256
        assert model["units"]["objective"].startswith("s (")
        assert "J" not in model["units"]["objective"]
        assert model["units"]["tracking_weight"] == "1/rad^2"
        assert "1/rad^2/s" not in json.dumps(model)
        assert not list(scratch.rglob("delete_this_to_stop_optimization__*"))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _prepared_native(
    fixture_case: Any,
    admission: Any,
    native: Any,
    identity: str,
) -> Any:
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
    return replace(
        native,
        admission_binding_digest=hashlib.sha256(canonical_semantic_bytes(binding)).hexdigest(),
    )


def test_live_progress_lines_arrive_before_the_level_finishes(tmp_path: Path) -> None:
    fixture_case, admission, native, identity = support.optimal_control_setup(
        tmp_path, values=_values("tracking")
    )
    assert admission.request is not None
    native = _prepared_native(fixture_case, admission, native, identity)
    arrivals: list[tuple[float, SolverProgress]] = []

    def observe(line: bytes) -> None:
        parsed = parse_solver_line(line)
        if isinstance(parsed, SolverProgress):
            arrivals.append((time.monotonic(), parsed))

    started = time.monotonic()
    supervised = execute_preflighted(
        admission,
        stderr_line_observer=observe,
        native_output=native,
    )
    finished = time.monotonic()
    result = supervised.result
    assert result.state is RunLifecycleState.COMPLETED, result.refusals
    assert arrivals
    early_level_three = [
        (stamp, item) for stamp, item in arrivals if item.level == 3 and item.iteration > 0
    ]
    assert early_level_three, arrivals
    assert early_level_three[0][0] < finished - 0.10
    assert early_level_three[0][0] > started
    execution = supervised.finalize()
    assert execution.manifest.outcome.value == "succeeded"
    sealed_root = (
        fixture_case.workspace.location(PersistenceClass.SEALED_EVIDENCE).path / fixture_case.run_id
    )
    record = json.loads((sealed_root / "native" / "record.json").read_bytes())
    assert record["progress_mode"] == "live-subinterpreter"


def test_cancel_mid_solve_kills_worker_and_seals_canceled_without_native(
    tmp_path: Path,
) -> None:
    fixture_case, admission, native, identity = support.optimal_control_setup(
        tmp_path, values=_values("tracking")
    )
    assert admission.request is not None
    native = _prepared_native(fixture_case, admission, native, identity)
    cancel = threading.Event()
    canceller = threading.Event()

    def observe(line: bytes) -> None:
        parsed = parse_solver_line(line)
        if isinstance(parsed, SolverProgress) and parsed.level == 1 and parsed.iteration >= 1:
            canceller.set()
            cancel.set()

    started = time.monotonic()
    supervised = execute_preflighted(
        admission,
        cancel_event=cancel,
        stderr_line_observer=observe,
        native_output=native,
    )
    elapsed = time.monotonic() - started
    result = supervised.result
    assert canceller.is_set()
    assert result.state is RunLifecycleState.CANCELED
    assert {item.code for item in result.refusals} == {RefusalCode.WORKER_CANCELED}
    assert result.worker_reaped and result.process_tree_cleaned
    assert elapsed < 20.0
    execution = supervised.finalize()
    assert execution.manifest.outcome.value == "failed"
    sealed_root = (
        fixture_case.workspace.location(PersistenceClass.SEALED_EVIDENCE).path / fixture_case.run_id
    )
    assert not (sealed_root / "native").exists()
    assert not list(sealed_root.rglob("*.parquet"))
    verified = verify_sealed_bundle(fixture_case.workspace, fixture_case.run_id)
    assert verified.is_valid, verified.defects


def test_subinterpreter_unavailable_falls_back_to_post_solve_progress() -> None:
    payload = support.run_worker_code(
        """
import json, sys, tempfile
from pathlib import Path
from dynamisbench.adapters.opensim.optimal_control import contract, engine

sys.modules["_xxsubinterpreters"] = None
progress = []
result = engine.run_optimal_control(
    model_bytes=contract.model_bytes(),
    reference_bytes=contract.reference_bytes(),
    problem_bytes=contract.problem_bytes(),
    task=1,
    control_bound=1.0,
    mesh_intervals=20,
    max_iterations=1000,
    scratch=Path(tempfile.mkdtemp()),
    progress=lambda payload, force: progress.append((force, payload)),
)
print(json.dumps({
    "progress_mode": result.progress_mode,
    "progress_count": len(progress),
    "first_force": progress[0][0] if progress else None,
    "first_iteration": progress[0][1]["iteration"] if progress else None,
    "first_objective": progress[0][1]["objective"] if progress else "missing",
    "last_force": progress[-1][0] if progress else None,
}))
""",
        timeout_s=240,
    )
    assert payload["progress_mode"] == "post-solve-fallback"
    assert payload["progress_count"] > 0
    assert payload["first_force"] is True
    assert payload["first_iteration"] == 0
    assert payload["first_objective"] is None


def test_live_reader_early_death_and_failed_start_clean_descriptors() -> None:
    payload = support.run_worker_code(
        """
import json, tempfile, time
from pathlib import Path
from dynamisbench.adapters.opensim.optimal_control import engine

scratch = Path(tempfile.mkdtemp())
pipe = engine._LiveProgressPipe(
    capture_path=scratch / "capture.log",
    level=1,
    levels=3,
    mesh_intervals=10,
    max_iterations=10,
)
engine._LIVE_PROGRESS_CODE = "raise RuntimeError('early child death')"
started = pipe.start()

original_import = engine.importlib.import_module
class BadInterpreters:
    def create(self):
        raise RuntimeError("subinterpreter create failed")
def patched_import(name):
    if name == "_xxsubinterpreters":
        return BadInterpreters()
    return original_import(name)
engine.importlib.import_module = patched_import
failed_start_pipe = engine._LiveProgressPipe(
    capture_path=scratch / "failed-start.log",
    level=1,
    levels=3,
    mesh_intervals=10,
    max_iterations=10,
)
failed_started = failed_start_pipe.start()
engine.importlib.import_module = original_import
print(json.dumps({
    "started": started,
    "live": pipe.live,
    "errors": list(pipe.errors),
    "read_fd": pipe._read_fd,
    "write_fd": pipe._write_fd,
    "failed_started": failed_started,
    "failed_start_read_fd": failed_start_pipe._read_fd,
    "failed_start_write_fd": failed_start_pipe._write_fd,
    "failed_start_live": failed_start_pipe.live,
}))
""",
        timeout_s=240,
    )
    assert payload["started"] is False
    assert payload["live"] is False
    assert payload["errors"] == ["RunFailedError"]
    assert payload["read_fd"] is None
    assert payload["write_fd"] is None
    assert payload["failed_started"] is False
    assert payload["failed_start_read_fd"] is None
    assert payload["failed_start_write_fd"] is None
    assert payload["failed_start_live"] is False


def test_live_reader_mid_solve_death_drains_pipe_without_epipe_or_block() -> None:
    payload = support.run_worker_code(
        """
import json, os, tempfile, time
from pathlib import Path
from dynamisbench.adapters.opensim.optimal_control import engine

scratch = Path(tempfile.mkdtemp())
capture_path = scratch / "capture.log"
pipe = engine._LiveProgressPipe(
    capture_path=capture_path,
    level=1,
    levels=3,
    mesh_intervals=10,
    max_iterations=10,
)
engine._LIVE_PROGRESS_CODE = (
    "import os, time\\n"
    "os.write(__READY_FD__, b'1')\\n"
    "time.sleep(0.05)\\n"
    "raise RuntimeError('mid-solve child death')\\n"
)
started = pipe.start()
time.sleep(0.2)
errors_before_write = list(pipe.errors)
started_write = time.perf_counter()
for _ in range(256):
    os.write(1, b"x" * 4096)
elapsed = time.perf_counter() - started_write
pipe.finish()
print(json.dumps({
    "started": started,
    "errors": list(pipe.errors),
    "errors_before_write": errors_before_write,
    "elapsed": elapsed,
    "capture_size": capture_path.stat().st_size if capture_path.exists() else 0,
    "live": pipe.live,
}))
""",
        timeout_s=240,
    )
    assert payload["started"] is True
    assert payload["errors"] == ["RunFailedError"]
    assert payload["errors_before_write"] == ["RunFailedError"]
    assert payload["elapsed"] < 5.0
    assert payload["capture_size"] >= 1
    assert payload["live"] is False


def _assert_successful_native(scratch: Path, task_name: str) -> dict[str, Any]:
    record = _load_record(scratch)
    assert record["task"] == task_name
    assert all(gate["status"] == "pass" for gate in record["gates"]), [
        gate for gate in record["gates"] if gate["status"] != "pass"
    ]
    return record


def test_prediction_real_worker_succeeds(tmp_path: Path) -> None:
    request_bytes = _request_bytes(tmp_path, _values("prediction"))
    completed, scratch = support.execute_worker_request(request_bytes, timeout_s=600)
    try:
        assert completed.returncode == 0, completed.stderr[-2000:]
        response = parse_worker_response(completed.stdout)
        assert response.status is WorkerStatus.COMPLETED, response.message
        record = _assert_successful_native(scratch, "prediction")
        assert record["configuration"]["task_value"] == 0
        assert record["summary"]["objective_tracking"] == 0.0
        assert record["summary"]["objective"] == pytest.approx(0.0265092, abs=2e-5)
        _assert_progress_lines(completed.stderr)
        assert not _lines(completed.stderr, OUTCOME_PREFIX)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def test_prediction_bounded_real_worker_succeeds_with_active_bound(tmp_path: Path) -> None:
    request_bytes = _request_bytes(tmp_path, _values("prediction-bounded"))
    completed, scratch = support.execute_worker_request(request_bytes, timeout_s=600)
    try:
        assert completed.returncode == 0, completed.stderr[-2000:]
        response = parse_worker_response(completed.stdout)
        assert response.status is WorkerStatus.COMPLETED, response.message
        record = _assert_successful_native(scratch, "prediction")
        assert record["configuration"]["control_bound"] == 0.24
        parquet = pq.ParquetFile(scratch / "native" / "samples.parquet")
        table = parquet.read()
        hip_controls = table.column("control.tau_hip").to_pylist()
        knee_controls = table.column("control.tau_knee").to_pylist()
        assert max(abs(value) for value in hip_controls) == pytest.approx(0.24, abs=1e-6)
        assert max(abs(value) for value in knee_controls) <= 0.24
        assert record["summary"]["objective"] == pytest.approx(0.0268464, abs=2e-5)
        hip_comparison = record["control_comparison"][0]
        assert hip_comparison["compared"] + hip_comparison["excluded"] == 81
        assert hip_comparison["compared_fraction"] >= 0.8
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


@pytest.mark.parametrize("mesh", [20, 40])
def test_infeasible_bound_real_worker_fails_with_typed_outcome_and_no_native(
    tmp_path: Path, mesh: int
) -> None:
    request_bytes = _request_bytes(
        tmp_path,
        _values("prediction-infeasible", **{"f.opensim.oc-mesh-intervals": float(mesh)}),
    )
    completed, scratch = support.execute_worker_request(request_bytes, timeout_s=600)
    try:
        assert completed.returncode == 0
        response = parse_worker_response(completed.stdout)
        assert response.status is WorkerStatus.FAILED
        assert "rejected iterate is not a result" in (response.message or "")
        outcome_lines = _lines(completed.stderr, OUTCOME_PREFIX)
        assert len(outcome_lines) == 1
        assert len(outcome_lines[0]) <= 2048
        outcome = parse_solver_outcome_line(outcome_lines[0])
        assert isinstance(outcome, SolverOutcome)
        assert parse_solver_line(outcome_lines[0]) == outcome
        assert outcome.outcome == "infeasible"
        assert outcome.solver_status == "Infeasible_Problem_Detected"
        assert outcome.level == 3 and outcome.levels == 3
        assert outcome.mesh_intervals == mesh
        assert outcome.max_iterations == 1000
        assert 0 <= outcome.iterations <= 1000
        assert outcome.constraint_violation is None or outcome.constraint_violation >= 0.0
        assert outcome.rejected_objective is not None
        assert "local infeasibility of the transcription" in outcome.reason
        assert "not a proof that the continuous problem is infeasible" in outcome.reason
        _assert_progress_lines(completed.stderr)
        _assert_no_native_outputs(scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def test_coarse_local_infeasibility_with_finest_solved_is_not_converged(
    tmp_path: Path,
) -> None:
    values = _values(
        "prediction",
        **{
            "f.opensim.oc-control-bound": 0.19,
            "f.opensim.oc-mesh-intervals": 20.0,
        },
    )
    request_bytes = _request_bytes(tmp_path, values)
    completed, scratch = support.execute_worker_request(request_bytes, timeout_s=600)
    try:
        assert completed.returncode == 0
        response = parse_worker_response(completed.stdout)
        assert response.status is WorkerStatus.FAILED
        outcome_lines = _lines(completed.stderr, OUTCOME_PREFIX)
        assert len(outcome_lines) == 1
        outcome = parse_solver_outcome_line(outcome_lines[0])
        assert isinstance(outcome, SolverOutcome)
        assert outcome.outcome == "not_converged"
        assert outcome.outcome != "infeasible"
        assert outcome.solver_status == "Infeasible_Problem_Detected"
        assert outcome.level == 1 and outcome.levels == 3
        assert outcome.mesh_intervals == 5
        assert "local infeasibility of the transcription" in outcome.reason
        assert "mesh ladder incomplete" in outcome.reason
        assert "not proof the continuous problem is infeasible" in outcome.reason
        assert "rejected iterate is not a result" in outcome.reason
        progress = _assert_progress_lines(completed.stderr)
        assert any(item.level == 3 and item.mesh_intervals == 20 for item in progress)
        _assert_no_native_outputs(scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def test_real_solver_banner_versions_are_parsed_and_mismatch_or_absence_refused() -> None:
    payload = support.run_worker_code(
        """
import json, tempfile
from pathlib import Path
from dynamisbench.adapters.opensim.optimal_control import contract, engine, fixture

scratch = Path(tempfile.mkdtemp())
capture_path = scratch / "capture.txt"
capture_path.write_text(
    "This is Ipopt version 3.14.16, running with linear solver MUMPS 5.6.2.\\n"
)
capture = engine._NativeStdoutCapture(
    capture_path=capture_path,
    level=1,
    levels=3,
    mesh_intervals=10,
    max_iterations=10,
    on_progress=None,
)
capture._parse_file()
results = {
    "ipopt": capture.result.ipopt_version,
    "mumps": capture.result.mumps_version,
    "validated": list(
        engine._validated_solver_versions(
            capture.result.ipopt_version, capture.result.mumps_version
        )
    ),
    "pins": [fixture.IPOPT_VERSION, fixture.MUMPS_VERSION],
}
for name, versions in (
    ("missing", (None, "5.6.2")),
    ("mismatch", ("3.14.17", "5.6.2")),
):
    try:
        engine._validated_solver_versions(*versions)
    except contract.OpenSimEngineError as error:
        results[name] = str(error)
    else:
        results[name] = None
print(json.dumps(results, sort_keys=True))
""",
        timeout_s=240,
    )
    assert payload["ipopt"] == "3.14.16"
    assert payload["mumps"] == "5.6.2"
    assert payload["validated"] == ["3.14.16", "5.6.2"]
    assert payload["pins"] == [fixture.IPOPT_VERSION, fixture.MUMPS_VERSION]
    assert "did not report both IPOPT and MUMPS versions" in payload["missing"]
    assert "not the pinned IPOPT" in payload["mismatch"]


def test_iteration_capped_real_worker_fails_with_typed_outcome_and_no_native(
    tmp_path: Path,
) -> None:
    request_bytes = _request_bytes(tmp_path, _values("prediction-iteration-capped"))
    completed, scratch = support.execute_worker_request(request_bytes, timeout_s=600)
    try:
        assert completed.returncode == 0
        response = parse_worker_response(completed.stdout)
        assert response.status is WorkerStatus.FAILED
        outcome_lines = _lines(completed.stderr, OUTCOME_PREFIX)
        assert len(outcome_lines) == 1
        outcome = parse_solver_outcome_line(outcome_lines[0])
        assert isinstance(outcome, SolverOutcome)
        assert outcome.outcome == "iteration_limit"
        assert outcome.solver_status == "Maximum_Iterations_Exceeded"
        assert outcome.level == 1 and outcome.levels == 3
        assert outcome.mesh_intervals == 10
        assert outcome.max_iterations == 3
        assert 0 <= outcome.iterations <= 3
        progress = _assert_progress_lines(completed.stderr)
        assert progress
        assert progress[0].iteration == 0 and progress[0].objective is None
        assert progress[-1].iteration == max(item.iteration for item in progress)
        _assert_no_native_outputs(scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


@pytest.mark.parametrize(
    ("factor_id", "value"),
    [
        ("f.opensim.oc-task", 0.5),
        ("f.opensim.oc-control-bound", 0.04),
        ("f.opensim.oc-control-bound", 1.01),
        ("f.opensim.oc-mesh-intervals", 30.0),
        ("f.opensim.oc-max-iterations", 2.0),
        ("f.opensim.oc-max-iterations", 1001.0),
    ],
)
def test_out_of_range_configuration_is_refused_without_native_output(
    tmp_path: Path, factor_id: str, value: float
) -> None:
    request_bytes = _mutated_request_bytes(tmp_path, factor_id=factor_id, value=value)
    completed, scratch = support.execute_worker_request(request_bytes, timeout_s=120)
    try:
        assert completed.returncode == 0
        response = parse_worker_response(completed.stdout)
        assert response.status is WorkerStatus.FAILED
        assert response.message
        assert not _lines(completed.stderr, OUTCOME_PREFIX)
        _assert_no_native_outputs(scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def test_tampered_assets_are_refused_by_the_worker_without_native_output(
    tmp_path: Path,
) -> None:
    request_path = tmp_path / "request.json"
    request_path.write_bytes(_request_bytes(tmp_path, None))
    code = r"""
import copy, json, sys, tempfile
from pathlib import Path
from dynamisbench.adapters.opensim.optimal_control import contract, fixture, worker
from dynamisbench.execution.contracts import parse_worker_request
from dynamisbench.identity import canonical_semantic_bytes

request = parse_worker_request(Path(sys.argv[1]).read_bytes())
identity = worker._identity()
configuration = worker.verify_authority(request)
base = {
    fixture.MODEL_FILE: contract.model_bytes(),
    fixture.REFERENCE_FILE: contract.reference_bytes(),
    fixture.PROBLEM_FILE: contract.problem_bytes(),
}
tampered_problem = fixture.problem_object()
tampered_problem = copy.deepcopy(tampered_problem)
tampered_problem["gates"]["objective_oracle"]["relative_error_max"] = 0.002
bad_model = base[fixture.MODEL_FILE].replace(b"<mass>8</mass>", b"<mass>9</mass>", 1)
bad_reference = base[fixture.REFERENCE_FILE].replace(
    b"0.000000\t-0.35\t-0.3\n", b"0.000000\t-0.30\t-0.3\n", 1
)
bad_problem = canonical_semantic_bytes(tampered_problem)
cases = {
    "model": {**base, fixture.MODEL_FILE: bad_model},
    "reference": {**base, fixture.REFERENCE_FILE: bad_reference},
    "problem": {**base, fixture.PROBLEM_FILE: bad_problem},
}
results = {}
for name, assets in cases.items():
    scratch = Path(tempfile.mkdtemp())
    try:
        worker.write_native(scratch, request, configuration, assets=assets, identity=identity)
    except Exception as error:
        results[name] = {
            "error": type(error).__name__,
            "message": str(error)[:160],
            "native": (scratch / "native").exists(),
            "files": sorted(p.name for p in scratch.rglob("*")),
        }
    else:
        results[name] = {"error": None, "native": True}
print(json.dumps(results, sort_keys=True))
"""
    completed = subprocess.run(
        [str(support.worker_python()), "-I", "-c", code, str(request_path)],
        cwd=tmp_path,
        env=support.qualification_environment(tmp_path),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    results = json.loads(completed.stdout.strip().splitlines()[-1])
    for name in ("model", "reference", "problem"):
        result = results[name]
        assert result["error"] in {"OpenSimEngineError", "OpenSimModelError"}, result
        assert result["native"] is False
        assert not [item for item in result["files"] if item.endswith(".parquet")]
