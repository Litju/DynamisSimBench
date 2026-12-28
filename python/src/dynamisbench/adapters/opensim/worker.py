"""The isolated OpenSim worker of the planar-leg scaling/IK realization.

Launched by the engine-independent supervisor as a fixed vector
(``python -I -m dynamisbench.adapters.opensim.worker``): one canonical protocol-v1 request on
stdin, a rebuilt minimal environment, a deadline, and a scratch working directory it does not
own. It does exactly this:

    parse one v1 request
    -> prove it names this adapter and the pinned OpenSim authority (semantic digests)
    -> read the configuration from the RunSpec's factor assignments, refusing a value
       outside the qualified domain
    -> prove the running engine and installed implementation are the request's identity
    -> validate the model XML subset and marker recordings (units, frames, grid, missingness)
    -> scale with the real OpenSim ScaleTool and solve with the real InverseKinematicsTool
    -> write native/ (model, run record, synchronized samples, index) for the supervisor
    -> emit one bounded diagnostic line on stderr and one valid v1 response on stdout

``--identity`` prints the implementation identity (the qualification interface the pipeline
uses to select the environment); no other argument is accepted.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final, NoReturn

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from dynamisbench.adapters.opensim import (
    case,
    contract,
    engine,
    fixture,
    model_subset,
    native_descriptors,
    pins,
)
from dynamisbench.adapters.opensim.identity import (
    OpenSimImplementationIdentity,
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
from dynamisbench.identity import canonical_semantic_bytes

__all__ = ["DIAGNOSTIC_PREFIX", "main", "verify_authority", "write_native"]

DIAGNOSTIC_PREFIX: Final = "DYNAMISBENCH_OPENSIM_DIAGNOSTIC "
_MAX_FAILURE_MESSAGE: Final = 200
_RECORD_SCHEMA: Final = "dynamisbench.opensim.scaling-ik.native-record/1"
_MODEL_SCHEMA: Final = "dynamisbench.opensim.scaling-ik.model/1"


def _python_version() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


def _write_stdout(payload: bytes) -> None:
    sys.stdout.buffer.write(payload)
    sys.stdout.buffer.flush()


def _write_stderr(line: str) -> None:
    sys.stderr.write(line.rstrip("\n") + "\n")
    sys.stderr.flush()


def _refuse_process(message: str) -> NoReturn:
    _write_stderr(f"dynamisbench opensim worker: {message}")
    raise SystemExit(2)


def _identity() -> OpenSimImplementationIdentity:
    """The installed implementation identity, after verifying the packaged assets."""
    contract.verify_package_assets()
    model_subset.validate_model_xml(contract.model_bytes())
    from dynamisbench.identity import canonical_semantic_bytes as _canonical

    del _canonical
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


def verify_authority(request: WorkerRequest) -> case.OpenSimConfiguration:
    """Prove the request names exactly the compiled OpenSim realization; return its config."""
    adapter = request.adapter
    for label, observed, expected in (
        ("adapter id", adapter.adapter_id, pins.ADAPTER_ID),
        ("adapter version", adapter.adapter_version, pins.ADAPTER_VERSION),
        ("engine", adapter.engine, contract.ENGINE),
        ("engine version", adapter.engine_version, contract.ENGINE_VERSION),
        ("protocol version", adapter.protocol_version, WORKER_PROTOCOL_VERSION),
    ):
        if observed != expected:
            raise pins.OpenSimAuthorityError(f"the request's {label} is not the OpenSim adapter's")
    if (
        tuple(adapter.capabilities) != pins.CAPABILITIES
        or tuple(request.required_capabilities) != pins.CAPABILITIES
    ):
        raise pins.OpenSimAuthorityError(
            "the request's capabilities are not the single analysis capability"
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
            raise pins.OpenSimAuthorityError(f"the request's {label} is not the OpenSim authority")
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
                f"the request's {label} semantic digest is not the pinned OpenSim definition"
            )
    if spec.seed != pins.SEED:
        raise pins.OpenSimAuthorityError(f"the OpenSim realization runs seed {pins.SEED} only")
    if tuple(spec.outcomes) != (pins.OUTCOME,):
        raise pins.OpenSimAuthorityError(f"the OpenSim realization produces only {pins.OUTCOME!r}")
    return case.configuration_from_assignments(spec.factors)


def verify_installed(request: WorkerRequest, identity: OpenSimImplementationIdentity) -> None:
    """Bind the admitted request to the files, engine and interpreter that will execute it."""
    if request.adapter.engine_version != engine.opensim_version():
        raise pins.OpenSimAuthorityError("the installed engine is not the request's engine version")
    if not _in_series(_python_version()):
        raise pins.OpenSimAuthorityError(
            "the worker's CPython is outside the qualified 3.12 series"
        )
    if request.adapter.implementation_digest != identity.digest:
        raise pins.OpenSimAuthorityError(
            "the request's implementation digest is not the installed OpenSim implementation"
        )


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


def _criterion(
    identifier: str,
    group: str,
    description: str,
    observed: float,
    threshold: float,
    unit: str,
) -> dict[str, Any]:
    return {
        "criterion_id": identifier,
        "group": group,
        "label": description,
        "unit": unit,
        "bound": f"<= {threshold:g}",
        "rationale": description,
        "value": observed,
        "status": "pass" if observed <= threshold else "fail",
    }


def _checks(result: engine.EngineResult) -> list[dict[str, Any]]:
    criteria = fixture.metadata_object()["fit_criteria"]
    return [
        _criterion(
            "opensim.scaling.scale-factor-error",
            "scaling",
            "Largest absolute difference between observed and declared subject scale factor.",
            result.max_scale_factor_error,
            float(criteria["scale_factor_error_max"]),
            "1",
        ),
        _criterion(
            "opensim.scaling.marker-pair-error",
            "scaling",
            "Largest residual between measured and scaled-model marker-pair distances.",
            result.max_scaling_pair_error_m,
            float(criteria["scaling_pair_error_max_m"]),
            "m",
        ),
        _criterion(
            "opensim.ik.marker-rms",
            "ik",
            "Largest per-frame RMS Euclidean marker residual over the declared markers.",
            result.max_marker_rms_m,
            float(criteria["ik_marker_rms_max_m"]),
            "m",
        ),
        _criterion(
            "opensim.ik.marker-max",
            "ik",
            "Largest per-frame and per-marker Euclidean residual over the declared markers.",
            result.max_marker_max_m,
            float(criteria["ik_marker_max_max_m"]),
            "m",
        ),
    ]


def _model_descriptor(result: engine.EngineResult) -> dict[str, Any]:
    metadata = fixture.metadata_object()
    return {
        "schema": _MODEL_SCHEMA,
        "model_sha256": contract.MODEL_SHA256,
        "scaled_model_sha256": result.scaled_model_sha256,
        "engine": contract.ENGINE,
        "engine_version": contract.ENGINE_VERSION,
        "model_name": fixture.MODEL_NAME,
        "units": metadata["units"],
        "frames": metadata["frames"],
        "bodies": [
            {
                "name": spec.name,
                "parent": spec.parent,
                "mass_kg": result.body_masses_kg[spec.name],
                "scale_factors": list(result.scale_factors[spec.name]),
                "parent_offset_m": list(spec.parent_offset_m),
            }
            for spec in fixture.BODY_SPECS
        ],
        "coordinates": [
            {
                "name": spec.name,
                "unit": "1",
                "range_rad": list(result.coordinate_ranges_rad[spec.name]),
                "native_default_rad": spec.default_rad,
            }
            for spec in fixture.COORDINATES
        ],
        "markers": [
            {
                "name": spec.name,
                "body": spec.body,
                "local_position_m": list(spec.position_m),
                "weight": result.marker_weights[spec.name],
            }
            for spec in fixture.MARKERS
        ],
        "metadata_sha256": contract.METADATA_SHA256,
        "claim": contract.EXECUTION_CLAIM,
    }


def _record(
    request: WorkerRequest,
    configuration: case.OpenSimConfiguration,
    result: engine.EngineResult,
    identity: OpenSimImplementationIdentity,
    trajectory_sha256: str,
    checks: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "schema": _RECORD_SCHEMA,
        "run_id": str(request.run_id),
        "execution_fingerprint": request.execution_fingerprint.hex,
        "implementation_digest": identity.digest,
        "engine": contract.ENGINE,
        "engine_version": contract.ENGINE_VERSION,
        "python_version": _python_version(),
        "model_sha256": contract.MODEL_SHA256,
        "source_asset_sha256": {
            "model": contract.MODEL_SHA256,
            "static_markers": contract.STATIC_TRC_SHA256,
            "ik_markers": contract.IK_TRC_SHA256,
            "subject_metadata": contract.METADATA_SHA256,
        },
        "configuration": configuration.as_json_object(),
        "sample_period_s": fixture.SAMPLE_PERIOD_S,
        "duration_s": fixture.DURATION_S,
        "rows": result.rows,
        "completed": True,
        "failure": "",
        "trajectory_sha256": trajectory_sha256,
        "scale_factors": {body: list(factors) for body, factors in result.scale_factors.items()},
        "scaling": {
            "method": "measurement-pairs",
            "scale_factors": {
                body: list(factors) for body, factors in result.scale_factors.items()
            },
            "measurements": list(result.scaling_measurements),
            "max_pair_error_m": result.max_scaling_pair_error_m,
            "max_scale_factor_error": result.max_scale_factor_error,
        },
        "ik": {
            "solver": "InverseKinematicsTool",
            "accuracy": configuration.ik_accuracy,
            "marker_weights": dict(result.marker_weights),
            "sampled_rows": result.rows,
            "max_rms_marker_error_m": result.max_marker_rms_m,
            "max_max_marker_error_m": result.max_marker_max_m,
            "native_mot_angle_unit": result.native_mot_angle_unit,
            "stored_angle_unit": "rad",
            "angles_converted_to_radians": result.native_mot_angle_unit == "deg",
        },
        "checks": checks,
        "claim": contract.EXECUTION_CLAIM,
        "native_mot_angle_unit": result.native_mot_angle_unit,
        "stored_angle_unit": "rad",
        "angles_converted_to_radians": result.native_mot_angle_unit == "deg",
        "metadata_sha256": contract.METADATA_SHA256,
    }


def _native_assets(assets: Mapping[str, bytes] | None) -> dict[str, bytes]:
    if assets is not None:
        required = {
            fixture.MODEL_FILE,
            fixture.STATIC_TRC_FILE,
            fixture.IK_TRC_FILE,
            fixture.METADATA_FILE,
        }
        if set(assets) != required:
            raise contract.OpenSimModelError(
                "the worker requires exactly the four admitted OpenSim fixture assets"
            )
        return {name: bytes(content) for name, content in assets.items()}
    return {
        fixture.MODEL_FILE: contract.model_bytes(),
        fixture.STATIC_TRC_FILE: contract.asset_bytes(contract.STATIC_TRC_ASSET_PATH),
        fixture.IK_TRC_FILE: contract.asset_bytes(contract.IK_TRC_ASSET_PATH),
        fixture.METADATA_FILE: contract.asset_bytes(contract.METADATA_ASSET_PATH),
    }


def write_native(
    directory: Path,
    request: WorkerRequest,
    configuration: case.OpenSimConfiguration,
    *,
    assets: Mapping[str, bytes] | None = None,
    identity: OpenSimImplementationIdentity | None = None,
) -> dict[str, Any]:
    """Run the configured scaling/IK and write its native output into ``directory``.

    ``assets`` and ``identity`` are supplied by the protected worker from the measured input
    view and measured source snapshot. The unprotected worker leaves both unset and uses the
    packaged assets and installed identity.
    """
    if identity is None:
        identity = _identity()
    verify_installed(request, identity)
    admitted = _native_assets(assets)
    model_bytes = admitted[fixture.MODEL_FILE]
    model_subset.validate_model_xml(model_bytes)
    result = engine.run_scaling_ik(
        model_bytes=model_bytes,
        assets=admitted,
        ik_accuracy=configuration.ik_accuracy,
        hip_marker_weight=configuration.hip_marker_weight,
        scratch=directory,
    )
    names = native_descriptors.OPENSIM_SAMPLE_COLUMNS
    if tuple(result.columns) != names:
        raise contract.OpenSimEngineError("the native sample columns are not the declared schema")
    samples = _parquet_bytes(names, [result.columns[name] for name in names])
    trajectory_sha256 = hashlib.sha256(samples).hexdigest()
    checks = _checks(result)
    files = {
        "model.json": _json_bytes(_model_descriptor(result)),
        "record.json": _json_bytes(
            _record(request, configuration, result, identity, trajectory_sha256, checks)
        ),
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
        "checks": checks,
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

    try:
        configuration = verify_authority(request)
        outcome = write_native(Path.cwd(), request, configuration)
    except (contract.OpenSimError, ValueError) as error:
        message = _failure_message(error)
        _write_stderr(f"dynamisbench opensim worker: {message}")
        _write_response(_response(request, status=WorkerStatus.FAILED, message=message))
        return 0
    except Exception as error:  # noqa: BLE001 - fail closed without leaking a traceback
        message = f"the OpenSim run failed ({type(error).__name__})"
        _write_stderr(f"dynamisbench opensim worker: {message}")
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
            },
            sort_keys=True,
        )
    )
    _write_response(
        _response(
            request,
            status=WorkerStatus.COMPLETED,
            message=(
                "OpenSim scaling and inverse kinematics solved; native output written for harvest"
            ),
        )
    )
    return 0


def _print_identity() -> int:
    try:
        identity = _identity()
    except (contract.OpenSimError, ValueError) as error:
        _write_stderr(f"dynamisbench opensim worker: {_failure_message(error)}")
        return 2
    _write_stdout(canonical_semantic_bytes(identity.as_json_object()) + b"\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    """The fixed entry point. Only ``--identity`` is a qualification interface."""
    arguments = sys.argv[1:] if argv is None else argv
    if arguments == ["--identity"]:
        return _print_identity()
    if arguments:
        _write_stderr("dynamisbench opensim worker: no arguments are accepted except --identity")
        return 2
    return _run_protocol()


if __name__ == "__main__":
    raise SystemExit(main())
