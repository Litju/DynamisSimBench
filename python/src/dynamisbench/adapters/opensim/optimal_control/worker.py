"""The isolated OpenSim Moco optimal-control worker (RES-1010).

Launched by the engine-independent supervisor as a fixed vector
(``python -I -m dynamisbench.adapters.opensim.optimal_control.worker``): one canonical
protocol-v1 request on stdin, a rebuilt minimal environment, a deadline, and a scratch
working directory it does not own. It parses one v1 request, proves it names this adapter
and the pinned optimal-control authority, reads the configuration factor values, proves
the running engine and installed implementation are the request's identity, validates the
swing-leg model XML, tracking reference and problem statement, executes real OpenSim Moco
Hermite-Simpson optimal control over the declared mesh ladder, writes native output only
when every predeclared gate passes, emits bounded structured solver progress and outcome
lines on stderr, and emits one valid v1 response on stdout.

``--identity`` prints the implementation identity; no other argument is accepted.
"""

from __future__ import annotations

# ruff: noqa: E402 - numeric-library thread limits must be set before NumPy loads
import os

for _thread_variable in (
    "OMP_NUM_THREADS",
    "OMP_THREAD_LIMIT",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "BLIS_NUM_THREADS",
):
    os.environ.setdefault(_thread_variable, "1")
del _thread_variable

import hashlib
import json
import math
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final, NoReturn

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from dynamisbench.adapters.opensim.optimal_control import (
    case,
    contract,
    engine,
    fixture,
    model_subset,
    motion,
    native_descriptors,
    pins,
)
from dynamisbench.adapters.opensim.optimal_control.identity import (
    OpenSimOptimalControlImplementationIdentity,
    build_implementation_identity,
)
from dynamisbench.execution.contracts import (
    MAX_WORKER_MESSAGE_BYTES,
    WORKER_PROTOCOL_VERSION,
    WorkerProtocolError,
    WorkerRequest,
    WorkerResponse,
    WorkerStatus,
    parse_worker_request,
)
from dynamisbench.execution.native import (
    NATIVE_DIRECTORY,
    NATIVE_INDEX_FILE,
    NativeIndex,
    native_file_entry,
)
from dynamisbench.execution.solver_progress import (
    MAX_OUTCOME_LINE_BYTES,
    MAX_PROGRESS_LINE_BYTES,
    OUTCOME_PREFIX,
    PROGRESS_PREFIX,
)
from dynamisbench.identity import canonical_semantic_bytes

__all__ = [
    "DIAGNOSTIC_PREFIX",
    "main",
    "verify_authority",
    "write_native",
]

DIAGNOSTIC_PREFIX: Final = "DYNAMISBENCH_OPEN_SIM_OC_DIAGNOSTIC "
_MAX_FAILURE_MESSAGE: Final = 200
_MAX_PROGRESS_LINES: Final = 400
_MAX_PROGRESS_PER_SECOND: Final = 4
_RESERVED_PROGRESS_LINES: Final = 6
_PROGRESS_KEYS: Final = (
    "inf_du",
    "inf_pr",
    "iteration",
    "level",
    "levels",
    "max_iterations",
    "mesh_intervals",
    "objective",
)
_OUTCOME_KEYS: Final = (
    "constraint_violation",
    "iterations",
    "level",
    "levels",
    "max_iterations",
    "mesh_intervals",
    "outcome",
    "rejected_objective",
    "reason",
    "solver_status",
)
_SOLVER_OUTCOMES: Final = frozenset(
    {"infeasible", "iteration_limit", "not_converged", "gate_failed"}
)
_OBJECTIVE_FILE_PATTERN: Final = "delete_this_to_stop_optimization__*"


def _python_version() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


def _write_stdout(payload: bytes) -> None:
    sys.stdout.buffer.write(payload)
    sys.stdout.buffer.flush()


def _write_stderr(line: str) -> None:
    text = line.rstrip("\r\n") + "\n"
    sys.stderr.buffer.write(text.encode("utf-8"))
    sys.stderr.buffer.flush()


def _refuse_process(message: str) -> NoReturn:
    _write_stderr(f"dynamisbench opensim optimal-control worker: {message}")
    raise SystemExit(2)


def _identity() -> OpenSimOptimalControlImplementationIdentity:
    contract.verify_package_assets()
    model_subset.validate_model_xml(contract.model_bytes())
    motion.parse_reference_sto(contract.reference_bytes())
    expected_problem = canonical_semantic_bytes(fixture.problem_object())
    if contract.problem_bytes() != expected_problem:
        raise contract.OpenSimModelError(
            "the packaged problem statement is not the declared fixture problem"
        )
    return build_implementation_identity(
        engine_version=engine.opensim_version(),
        python_version=_python_version(),
        platform_tag=pins.platform_tag(),
    )


def _in_series(version: str) -> bool:
    def parts(text: str) -> tuple[int, ...]:
        return tuple(int(piece) for piece in text.split("."))

    lower, upper = pins.PYTHON_SERIES
    return parts(lower) <= parts(version) < parts(upper)


def verify_authority(request: WorkerRequest) -> case.OpenSimOptimalControlConfiguration:
    """Prove the request names exactly the compiled optimal-control realization."""
    adapter = request.adapter
    for label, observed, expected in (
        ("adapter id", adapter.adapter_id, pins.ADAPTER_ID),
        ("adapter version", adapter.adapter_version, pins.ADAPTER_VERSION),
        ("engine", adapter.engine, contract.ENGINE),
        ("engine version", adapter.engine_version, contract.ENGINE_VERSION),
        ("protocol version", adapter.protocol_version, WORKER_PROTOCOL_VERSION),
    ):
        if observed != expected:
            raise pins.OpenSimAuthorityError(
                f"the request's {label} is not the optimal-control adapter's"
            )
    if (
        tuple(adapter.capabilities) != pins.CAPABILITIES
        or tuple(request.required_capabilities) != pins.CAPABILITIES
    ):
        raise pins.OpenSimAuthorityError(
            "the request's capabilities are not the single trajectory_optimization capability"
        )
    spec = request.run_spec
    platform = pins.platform_tag()
    for label, observed, expected in (
        ("benchmark", spec.benchmark.identifier, pins.BENCHMARK_ID),
        ("benchmark version", spec.benchmark.version, pins.BENCHMARK_VERSION),
        ("scenario", spec.scenario.identifier, pins.SCENARIO_ID),
        ("scenario version", spec.scenario.version, pins.SCENARIO_VERSION),
        ("realization", spec.realization.identifier, pins.REALIZATION_ID),
        ("realization version", spec.realization.version, pins.REALIZATION_VERSION),
        ("system under test", spec.system_under_test.identifier, pins.SUT_ID),
        ("system under test version", spec.system_under_test.version, pins.SUT_VERSION),
        ("environment", spec.environment.identifier, pins.environment_id_for(platform)),
        ("environment version", spec.environment.version, pins.ENVIRONMENT_VERSION),
    ):
        if str(observed) != str(expected):
            raise pins.OpenSimAuthorityError(
                f"the request's {label} is not the optimal-control authority"
            )
    for label, observed, expected in (
        ("benchmark", spec.benchmark.semantic_digest, pins.BENCHMARK_SEMANTIC_DIGEST),
        ("scenario", spec.scenario.semantic_digest, pins.SCENARIO_SEMANTIC_DIGEST),
        ("realization", spec.realization.semantic_digest, pins.REALIZATION_SEMANTIC_DIGEST),
        ("system under test", spec.system_under_test.semantic_digest, pins.SUT_SEMANTIC_DIGEST),
        (
            "environment",
            spec.environment.semantic_digest,
            pins.environment_semantic_digest_for(platform),
        ),
    ):
        if observed != expected:
            raise pins.OpenSimAuthorityError(
                f"the request's {label} semantic digest is not the pinned "
                "optimal-control definition"
            )
    if spec.seed != pins.SEED:
        raise pins.OpenSimAuthorityError(
            f"the optimal-control realization runs seed {pins.SEED} only"
        )
    if tuple(spec.outcomes) != (pins.OUTCOME,):
        raise pins.OpenSimAuthorityError(
            f"the optimal-control realization produces only {pins.OUTCOME!r}"
        )
    return case.configuration_from_assignments(spec.factors)


def verify_installed(
    request: WorkerRequest, identity: OpenSimOptimalControlImplementationIdentity
) -> None:
    """Bind the admitted request to the engine, interpreter and implementation that execute it."""
    if request.adapter.engine_version != engine.opensim_version():
        raise pins.OpenSimAuthorityError("the installed engine is not the request's engine version")
    if not _in_series(_python_version()):
        raise pins.OpenSimAuthorityError(
            "the worker's CPython is outside the qualified 3.12 series"
        )
    if request.adapter.implementation_digest != identity.digest:
        raise pins.OpenSimAuthorityError(
            "the request's implementation digest is not the installed optimal-control "
            "implementation"
        )


class _ProgressEmitter:
    """Rate-limited bounded protocol progress and outcome writer."""

    def __init__(self, *, write: Callable[[str], None] = _write_stderr) -> None:
        self._write = write
        self._lock = threading.Lock()
        self._times: deque[float] = deque()
        self._emitted = 0
        self._last_iteration: dict[int, int] = {}

    @staticmethod
    def _payload_line(prefix: str, payload: Mapping[str, Any], limit: int) -> bytes:
        encoded = (
            prefix
            + json.dumps(
                dict(payload),
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
                allow_nan=False,
            )
            + "\n"
        ).encode("ascii")
        if len(encoded) > limit:
            raise contract.OpenSimEngineError("a structured solver stderr line exceeds its bound")
        return encoded

    def emit(self, payload: Mapping[str, Any], force: bool) -> None:
        keys = set(payload)
        if keys != set(_PROGRESS_KEYS):
            return
        level = int(payload["level"])
        iteration = int(payload["iteration"])
        with self._lock:
            if force and self._last_iteration.get(level) == iteration:
                return
            limit = _MAX_PROGRESS_LINES if force else _MAX_PROGRESS_LINES - _RESERVED_PROGRESS_LINES
            if self._emitted >= limit:
                return
            now = time.monotonic()
            while self._times and now - self._times[0] >= 1.0:
                self._times.popleft()
            if len(self._times) >= _MAX_PROGRESS_PER_SECOND:
                if not force:
                    return
                wait = 1.0 - (now - self._times[0]) + 0.001
                if wait > 0.0:
                    time.sleep(wait)
                now = time.monotonic()
                while self._times and now - self._times[0] >= 1.0:
                    self._times.popleft()
            try:
                line = self._payload_line(PROGRESS_PREFIX, payload, MAX_PROGRESS_LINE_BYTES)
            except (TypeError, ValueError, contract.OpenSimEngineError):
                return
            self._write(line.decode("ascii").rstrip("\n"))
            self._times.append(now)
            self._emitted += 1
            self._last_iteration[level] = iteration

    def outcome(self, failure: engine.SolverFailure) -> None:
        with self._lock:
            payload = {
                "constraint_violation": (
                    float(failure.constraint_violation)
                    if isinstance(failure.constraint_violation, (int, float))
                    and math.isfinite(float(failure.constraint_violation))
                    and float(failure.constraint_violation) >= 0.0
                    else None
                ),
                "iterations": int(failure.iterations),
                "level": int(failure.level),
                "levels": int(failure.levels),
                "max_iterations": int(failure.max_iterations),
                "mesh_intervals": int(failure.mesh_intervals),
                "outcome": (
                    failure.outcome if failure.outcome in _SOLVER_OUTCOMES else "not_converged"
                ),
                "rejected_objective": (
                    float(failure.rejected_objective)
                    if isinstance(failure.rejected_objective, (int, float))
                    and math.isfinite(float(failure.rejected_objective))
                    else None
                ),
                "reason": _printable_reason(failure.reason),
                "solver_status": _printable_status(failure.solver_status),
            }
            if set(payload) != set(_OUTCOME_KEYS):
                raise contract.OpenSimEngineError("the outcome line keys are not the protocol set")
            line = self._payload_line(OUTCOME_PREFIX, payload, MAX_OUTCOME_LINE_BYTES)
            self._write(line.decode("ascii").rstrip("\n"))


def _printable_reason(text: str) -> str:
    cleaned = "".join(character if 0x20 <= ord(character) <= 0x7E else " " for character in text)
    return cleaned[:240]


def _printable_status(text: str) -> str:
    cleaned = "".join(character if 0x20 <= ord(character) <= 0x7E else " " for character in text)
    cleaned = cleaned.strip()[:128]
    return cleaned or "Unknown"


def _column(values: Any) -> pa.Array:
    return pa.array(np.ascontiguousarray(values, dtype=np.float64), type=pa.float64())


def _parquet_bytes(names: tuple[str, ...], columns: list[Any]) -> bytes:
    schema = pa.schema([pa.field(name, pa.float64(), nullable=False) for name in names])
    table = pa.Table.from_arrays([_column(values) for values in columns], schema=schema)
    sink = pa.BufferOutputStream()
    pq.write_table(
        table,
        sink,
        compression="zstd",
        compression_level=3,
        use_dictionary=False,
        write_statistics=False,
        store_schema=True,
    )
    return sink.getvalue().to_pybytes()


def _finite(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _finite(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(item) for item in value]
    if isinstance(value, np.ndarray):
        return [_finite(item) for item in value.tolist()]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        number = float(value)
        if not math.isfinite(number):
            raise contract.OpenSimEngineError("a recorded value is not finite")
        return number
    return value


def _json_bytes(value: Any) -> bytes:
    return canonical_semantic_bytes(_finite(value))


def _model_descriptor() -> dict[str, Any]:
    problem = fixture.problem_object()
    return {
        "schema": native_descriptors.MODEL_SCHEMA,
        "model_sha256": contract.MODEL_SHA256,
        "reference_sha256": contract.REFERENCE_SHA256,
        "problem_sha256": contract.PROBLEM_SHA256,
        "engine": contract.ENGINE,
        "engine_version": contract.ENGINE_VERSION,
        "model_name": fixture.MODEL_NAME,
        "units": {
            "length": "m",
            "mass": "kg",
            "time": "s",
            "angle": "1 (SI radian; planar generalized angle about z)",
            "angular_speed": "1 (radian per second)",
            "control": "1 (normalized actuator control)",
            "torque": "N*m (generalized torque about z)",
            "objective": "s (time integral of dimensionless squared controls and "
            "1/rad^2-weighted squared angle errors)",
            "tracking_weight": "1/rad^2",
        },
        "frames": problem["model"]["frames"],
        "bodies": problem["model"]["bodies"],
        "coordinates": problem["model"]["coordinates"],
        "actuators": problem["model"]["actuators"],
        "methods": {
            "optimal_control": "OpenSim Moco MocoCasADiSolver/IPOPT Hermite-Simpson",
            "independent_oracle": "pure-Python multiple-shooting Pontryagin with RK4",
            "rk4_reintegration": "pure-Python RK4 under hand-derived dynamics",
            "objective_quadrature": "pure-Python composite Simpson quadrature",
        },
        "claims": {
            "execution_claim": contract.EXECUTION_CLAIM,
            "claim_limit": contract.CLAIM_LIMIT,
            "problem_schema": fixture.PROBLEM_SCHEMA,
        },
        "limitations": problem["limitations"],
        "claim": contract.EXECUTION_CLAIM,
    }


def _record(
    request: WorkerRequest,
    configuration: case.OpenSimOptimalControlConfiguration,
    result: engine.EngineResult,
    identity: OpenSimOptimalControlImplementationIdentity,
    trajectory_sha256: str,
) -> dict[str, Any]:
    problem = fixture.problem_object()
    return {
        "schema": native_descriptors.RECORD_SCHEMA,
        "run_id": str(request.run_id),
        "execution_fingerprint": request.execution_fingerprint.hex,
        "implementation_digest": identity.digest,
        "engine": contract.ENGINE,
        "engine_version": contract.ENGINE_VERSION,
        "python_version": _python_version(),
        "model_sha256": contract.MODEL_SHA256,
        "reference_sha256": contract.REFERENCE_SHA256,
        "problem_sha256": contract.PROBLEM_SHA256,
        "source_asset_sha256": {
            "model": contract.MODEL_SHA256,
            "reference": contract.REFERENCE_SHA256,
            "problem": contract.PROBLEM_SHA256,
        },
        "configuration": configuration.as_json_object(),
        "task": result.task_name,
        "task_statement": result.task_statement,
        "duration_s": fixture.DURATION_S,
        "rows": result.rows,
        "finest_mesh_intervals": result.mesh_intervals,
        "sample_spacing_s": result.sample_spacing_s,
        "completed": True,
        "failure": "",
        "trajectory_sha256": trajectory_sha256,
        "levels": list(result.levels),
        "oracle": dict(result.oracle),
        "control_comparison": list(result.control_comparison),
        "progress_mode": result.progress_mode,
        "gates": list(result.gates),
        "methods": dict(result.methods),
        "solver": dict(result.solver),
        "initial_guess": dict(result.initial_guess),
        "assumptions": list(problem["assumptions"]),
        "limitations": list(problem["limitations"]),
        "claim": contract.EXECUTION_CLAIM,
        "summary": dict(result.summary),
    }


def _native_assets(assets: Mapping[str, bytes] | None) -> dict[str, bytes]:
    required = {
        fixture.MODEL_FILE,
        fixture.REFERENCE_FILE,
        fixture.PROBLEM_FILE,
    }
    if assets is not None:
        if set(assets) != required:
            raise contract.OpenSimModelError(
                "the worker requires exactly the three admitted optimal-control fixture assets"
            )
        return {name: bytes(content) for name, content in assets.items()}
    return {
        fixture.MODEL_FILE: contract.model_bytes(),
        fixture.REFERENCE_FILE: contract.reference_bytes(),
        fixture.PROBLEM_FILE: contract.problem_bytes(),
    }


def _cleanup_stop_files(directory: Path) -> None:
    for leftover in directory.glob(_OBJECTIVE_FILE_PATTERN):
        try:
            leftover.unlink()
        except OSError:
            pass


def write_native(
    directory: Path,
    request: WorkerRequest,
    configuration: case.OpenSimOptimalControlConfiguration,
    *,
    assets: Mapping[str, bytes] | None = None,
    identity: OpenSimOptimalControlImplementationIdentity | None = None,
    progress: Callable[[Mapping[str, Any], bool], None] | None = None,
) -> dict[str, Any]:
    """Run the configured optimal-control problem and write native output on success."""
    if identity is None:
        identity = _identity()
    verify_installed(request, identity)
    admitted = _native_assets(assets)
    if progress is None:
        progress_callback: Callable[[Mapping[str, Any], bool], None] = _ProgressEmitter().emit
    else:
        progress_callback = progress
    try:
        result = engine.run_optimal_control(
            model_bytes=admitted[fixture.MODEL_FILE],
            reference_bytes=admitted[fixture.REFERENCE_FILE],
            problem_bytes=admitted[fixture.PROBLEM_FILE],
            task=configuration.task,
            control_bound=configuration.control_bound,
            mesh_intervals=configuration.mesh_intervals,
            max_iterations=configuration.max_iterations,
            scratch=directory,
            progress=progress_callback,
        )
    finally:
        _cleanup_stop_files(directory)
    names = native_descriptors.OPENSIM_OC_SAMPLE_COLUMNS
    if tuple(result.columns) != names:
        raise contract.OpenSimEngineError(
            "the native sample columns are not the declared optimal-control schema"
        )
    samples = _parquet_bytes(names, [result.columns[name] for name in names])
    trajectory_sha256 = hashlib.sha256(samples).hexdigest()
    record = _record(request, configuration, result, identity, trajectory_sha256)
    files = {
        "model.json": _json_bytes(_model_descriptor()),
        "record.json": _json_bytes(record),
        "samples.parquet": samples,
    }
    target = directory / NATIVE_DIRECTORY
    target.mkdir(parents=False, exist_ok=False)
    for name, content in files.items():
        (target / name).write_bytes(content)
    index = NativeIndex(
        run_id=request.run_id,
        execution_fingerprint=request.execution_fingerprint,
        adapter=request.adapter,
        files=tuple(native_file_entry(name, content) for name, content in sorted(files.items())),
    )
    (target / NATIVE_INDEX_FILE).write_bytes(canonical_semantic_bytes(index))
    return {
        "trajectory_sha256": trajectory_sha256,
        "completed": True,
        "rows": result.rows,
        "duration_s": fixture.DURATION_S,
        "implementation_digest": identity.digest,
        "problem_sha256": contract.PROBLEM_SHA256,
        "gates": list(result.gates),
        "summary": dict(result.summary),
    }


def _response(
    request: WorkerRequest, *, status: WorkerStatus, message: str | None = None
) -> WorkerResponse:
    return WorkerResponse(
        run_id=request.run_id,
        execution_fingerprint=request.execution_fingerprint,
        environment=request.environment,
        adapter=request.adapter,
        status=status,
        message=message,
    )


def _write_response(response: WorkerResponse) -> None:
    _write_stdout(canonical_semantic_bytes(response) + b"\n")


def _failure_message(error: BaseException) -> str:
    text = str(error).strip() or type(error).__name__
    return text[:_MAX_FAILURE_MESSAGE]


def _run_protocol() -> int:
    raw = sys.stdin.buffer.read(MAX_WORKER_MESSAGE_BYTES + 1)
    try:
        if len(raw) > MAX_WORKER_MESSAGE_BYTES:
            raise WorkerProtocolError("the request exceeds the worker protocol message bound")
        request = parse_worker_request(raw)
    except WorkerProtocolError as error:
        _refuse_process(f"request is not valid protocol v1: {error}")

    emitter = _ProgressEmitter()
    try:
        configuration = verify_authority(request)
        outcome = write_native(Path.cwd(), request, configuration, progress=emitter.emit)
    except engine.SolverFailure as failure:
        emitter.outcome(failure)
        message = _failure_message(failure)
        _write_stderr(f"dynamisbench opensim optimal-control worker: {message}")
        _write_response(_response(request, status=WorkerStatus.FAILED, message=message))
        return 0
    except (contract.OpenSimError, ValueError) as error:
        message = _failure_message(error)
        _write_stderr(f"dynamisbench opensim optimal-control worker: {message}")
        _write_response(_response(request, status=WorkerStatus.FAILED, message=message))
        return 0
    except Exception as error:  # noqa: BLE001 - fail closed without leaking a traceback
        message = f"the OpenSim optimal-control run failed ({type(error).__name__})"
        _write_stderr(f"dynamisbench opensim optimal-control worker: {message}")
        _write_response(_response(request, status=WorkerStatus.FAILED, message=message))
        return 0
    _write_stderr(
        DIAGNOSTIC_PREFIX
        + json.dumps(
            {
                "trajectory_sha256": outcome["trajectory_sha256"],
                "completed": outcome["completed"],
                "rows": outcome["rows"],
                "duration_s": outcome["duration_s"],
                "implementation_digest": outcome["implementation_digest"],
                "problem_sha256": outcome["problem_sha256"],
            },
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    _write_response(
        _response(
            request,
            status=WorkerStatus.COMPLETED,
            message=("OpenSim Moco optimal control completed; native output written for harvest"),
        )
    )
    return 0


def _print_identity() -> int:
    try:
        identity = _identity()
    except (contract.OpenSimError, ValueError) as error:
        _write_stderr(f"dynamisbench opensim optimal-control worker: {_failure_message(error)}")
        return 2
    _write_stdout(canonical_semantic_bytes(identity.as_json_object()) + b"\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    """The fixed entry point. Only ``--identity`` is a qualification interface."""
    arguments = sys.argv[1:] if argv is None else argv
    if arguments == ["--identity"]:
        return _print_identity()
    if arguments:
        _write_stderr(
            "dynamisbench opensim optimal-control worker: no arguments are accepted except "
            "--identity"
        )
        return 2
    return _run_protocol()


if __name__ == "__main__":
    raise SystemExit(main())
