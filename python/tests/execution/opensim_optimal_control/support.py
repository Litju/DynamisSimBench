"""Process helpers and fixture setup for the real OpenSim optimal-control suite."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from dynamisbench.adapters.opensim.optimal_control import (
    case,
    contract,
    native_descriptors,
    pins,
)
from dynamisbench.execution import (
    WorkerCommand,
    WorkerEnvironmentManifest,
    preflight_run,
)
from dynamisbench.execution.contracts import (
    canonical_worker_request_bytes,
    parse_worker_response,
)
from dynamisbench.execution.native_harvest import NativeHarvestRequest
from dynamisbench.execution.preflight import PreflightedRun
from dynamisbench.planning import PlanningContext, plan_study
from dynamisbench.workspace import initialize_workspace
from tests.execution.support import ExecutionFixture, adapter_identity, write_source_asset

WORKER_PROJECT = Path(__file__).resolve().parents[3] / "worker-opensim"
MODULE = "dynamisbench.adapters.opensim.optimal_control.worker"
PINNED_OPEN_SIM_DISTRIBUTION = "4.6"


def worker_python() -> Path:
    configured = os.environ.get("DYNAMISBENCH_OPENSIM_PYTHON")
    candidate = (
        Path(configured)
        if configured
        else WORKER_PROJECT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    if not candidate.is_file():
        message = (
            f"the isolated OpenSim worker environment is not provisioned at {candidate}; "
            "run `uv sync --frozen --project worker-opensim` in python/"
        )
        if os.environ.get("DYNAMISBENCH_REQUIRE_OPENSIM") == "1":
            pytest.fail(message)
        pytest.skip(message)
    return candidate


def qualification_environment(scratch: Path) -> dict[str, str]:
    values = {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
        "TZ": "UTC",
    }
    if os.name == "nt":
        for name in ("SYSTEMROOT", "WINDIR"):
            if name in os.environ:
                values[name] = os.environ[name]
        values["TEMP"] = str(scratch)
        values["TMP"] = str(scratch)
    else:
        values["HOME"] = str(scratch)
        values["LANG"] = "C.UTF-8"
        values["LC_ALL"] = "C.UTF-8"
        values["TMPDIR"] = str(scratch)
    return values


def run_worker(
    arguments: tuple[str, ...], *, stdin: bytes = b"", timeout_s: int = 900
) -> subprocess.CompletedProcess[bytes]:
    with pytest.MonkeyPatch.context() as monkeypatch:
        import shutil
        import tempfile

        scratch = Path(tempfile.mkdtemp(prefix="dynamisbench-opensim-oc-"))
        monkeypatch.setenv("TMP", str(scratch))
        try:
            return subprocess.run(
                [str(worker_python()), "-I", "-m", MODULE, *arguments],
                cwd=scratch,
                env=qualification_environment(scratch),
                input=stdin,
                capture_output=True,
                timeout=timeout_s,
                check=False,
            )
        finally:
            shutil.rmtree(scratch, ignore_errors=True)


def run_worker_code(code: str, *, timeout_s: int = 900) -> dict[str, Any]:
    """Run a short script in the isolated OpenSim interpreter and parse its JSON result."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        import shutil
        import tempfile

        scratch = Path(tempfile.mkdtemp(prefix="dynamisbench-opensim-oc-code-"))
        monkeypatch.setenv("TMP", str(scratch))
        try:
            completed = subprocess.run(
                [str(worker_python()), "-I", "-c", code],
                cwd=scratch,
                env=qualification_environment(scratch),
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
    if completed.returncode != 0:
        pytest.fail(
            f"the OpenSim optimal-control control script failed: {completed.stderr[-4000:]}"
        )
    try:
        payload = json.loads(completed.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError) as error:
        pytest.fail(f"the OpenSim optimal-control control script did not emit JSON: {error}")
    assert isinstance(payload, dict)
    return payload


def worker_identity() -> dict[str, Any]:
    completed = run_worker(("--identity",), timeout_s=180)
    if completed.returncode != 0:
        pytest.fail(
            "the OpenSim optimal-control worker identity command failed: "
            f"{completed.stderr[-2000:].decode(errors='replace')}"
        )
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        pytest.fail(
            f"the OpenSim optimal-control worker identity did not emit one JSON object: {error}"
        )
    assert isinstance(payload, dict)
    return payload


def optimal_control_setup(
    root: Path,
    *,
    implementation_digest: str | None = None,
    timeout_seconds: float = 600.0,
    values: dict[str, float] | None = None,
) -> tuple[ExecutionFixture, PreflightedRun, NativeHarvestRequest, str]:
    source = root / "source"
    evidence = root / "evidence"
    source.mkdir()
    evidence.mkdir()
    workspace = initialize_workspace(source, evidence)
    for path, content in (
        (pins.MODEL_SOURCE_PATH, contract.model_bytes()),
        (pins.REFERENCE_SOURCE_PATH, contract.reference_bytes()),
        (pins.PROBLEM_SOURCE_PATH, contract.problem_bytes()),
    ):
        write_source_asset(workspace, path, content)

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
    nominal = {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}
    selected = dict(nominal)
    if values is not None:
        selected.update({str(key): float(item) for key, item in values.items()})
    factor_case = (
        case.nominal_factor_case()
        if selected == nominal
        else case.factor_case("custom-preset", selected)
    )
    plan = plan_study(study, world, factor_cases=(factor_case,))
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
    identity = implementation_digest or str(worker_identity()["implementation_digest"])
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
        command=WorkerCommand(program=str(worker_python()), arguments=("-I", "-m", MODULE)),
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
        pytest.fail(f"the OpenSim optimal-control admission was refused: {reasons}")
    request = admission.request
    configuration = case.configuration_from_values(selected)
    native = NativeHarvestRequest(
        policy=native_descriptors.OPENSIM_OC_POLICY,
        descriptor=native_descriptors.descriptor_for(configuration.mesh_intervals),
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


def execute_worker_request(
    request_bytes: bytes, *, timeout_s: int = 900
) -> tuple[subprocess.CompletedProcess[bytes], Path]:
    """Run the unprotected worker process on one request in a fresh scratch directory."""
    import shutil
    import tempfile

    scratch = Path(tempfile.mkdtemp(prefix="dynamisbench-opensim-oc-run-"))
    try:
        completed = subprocess.run(
            [str(worker_python()), "-I", "-m", MODULE],
            cwd=scratch,
            env=qualification_environment(scratch),
            input=request_bytes,
            capture_output=True,
            timeout=timeout_s,
            check=False,
        )
    except Exception:
        shutil.rmtree(scratch, ignore_errors=True)
        raise
    return completed, scratch


def parse_response(completed: subprocess.CompletedProcess[bytes]):
    return parse_worker_response(completed.stdout)
