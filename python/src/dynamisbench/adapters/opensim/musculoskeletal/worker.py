"""The isolated OpenSim worker of the planar-leg musculoskeletal realization (RES-1009).

Launched by the engine-independent supervisor as a fixed vector
(``python -I -m dynamisbench.adapters.opensim.musculoskeletal.worker``): one canonical
protocol-v1 request on stdin, a rebuilt minimal environment, a deadline, and a scratch
working directory it does not own. It parses one v1 request, proves it names this adapter and
the pinned musculoskeletal authority (semantic digests), reads the configuration factor
values, proves the running engine and installed implementation are the request's identity,
validates the muscle-actuated model XML, kinematics and external-load recordings, executes
real OpenSim StaticOptimization, MuscleAnalysis and JointReaction, writes native output, and
emits one bounded diagnostic line on stderr and one valid v1 response on stdout.

``--identity`` prints the implementation identity; no other argument is accepted.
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

from dynamisbench.adapters.opensim.musculoskeletal import (
    case,
    contract,
    engine,
    fixture,
    model_subset,
    native_descriptors,
    pins,
)
from dynamisbench.adapters.opensim.musculoskeletal.identity import (
    OpenSimMusculoskeletalImplementationIdentity,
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

DIAGNOSTIC_PREFIX: Final = "DYNAMISBENCH_OPENSIM_MS_DIAGNOSTIC "
_MAX_FAILURE_MESSAGE: Final = 200


def _python_version() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


def _write_stdout(payload: bytes) -> None:
    sys.stdout.buffer.write(payload)
    sys.stdout.buffer.flush()


def _write_stderr(line: str) -> None:
    sys.stderr.write(line.rstrip("\n") + "\n")
    sys.stderr.flush()


def _refuse_process(message: str) -> NoReturn:
    _write_stderr(f"dynamisbench opensim musculoskeletal worker: {message}")
    raise SystemExit(2)


def _identity() -> OpenSimMusculoskeletalImplementationIdentity:
    contract.verify_package_assets()
    model_subset.validate_model_xml(contract.model_bytes())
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


def verify_authority(request: WorkerRequest) -> case.OpenSimMusculoskeletalConfiguration:
    """Prove the request names exactly the compiled musculoskeletal realization."""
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
                f"the request's {label} is not the musculoskeletal adapter's"
            )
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
            raise pins.OpenSimAuthorityError(
                f"the request's {label} is not the musculoskeletal authority"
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
                "musculoskeletal definition"
            )
    if spec.seed != pins.SEED:
        raise pins.OpenSimAuthorityError(
            f"the musculoskeletal realization runs seed {pins.SEED} only"
        )
    if tuple(spec.outcomes) != (pins.OUTCOME,):
        raise pins.OpenSimAuthorityError(
            f"the musculoskeletal realization produces only {pins.OUTCOME!r}"
        )
    return case.configuration_from_assignments(spec.factors)


def verify_installed(
    request: WorkerRequest, identity: OpenSimMusculoskeletalImplementationIdentity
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
            "the request's implementation digest is not the installed musculoskeletal "
            "implementation"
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
    criteria = fixture.fit_criteria()
    summary = result.summary
    return [
        _criterion(
            "opensim.ms.moment-balance-residual",
            "force-balance",
            "Largest absolute difference between estimated muscle/reserve generalized moments "
            "and OpenSim net generalized joint moments.",
            float(summary["moment_balance_residual_max_nm"]),
            float(criteria["moment_balance_residual_max_nm"]),
            "N*m",
        ),
        _criterion(
            "opensim.ms.muscle-force-consistency",
            "muscle-physiology",
            "Largest absolute difference between OpenSim static-optimization force output and "
            "the independent control times inextensible-tendon Thelen active force oracle.",
            float(summary["muscle_force_consistency_residual_max_n"]),
            float(criteria["muscle_force_consistency_residual_max_n"]),
            "N",
        ),
        _criterion(
            "opensim.ms.kkt-optimality-residual",
            "recruitment",
            "Largest bounded least-norm KKT stationarity/complementarity residual of the "
            "per-frame recruitment controls against the independent recruitment matrix.",
            float(summary["kkt_optimality_residual_max"]),
            float(criteria["kkt_optimality_residual_max"]),
            "1",
        ),
        _criterion(
            "opensim.ms.muscle-geometry-residual",
            "muscle-geometry",
            "Largest absolute difference between OpenSim MuscleAnalysis muscle lengths, moment "
            "arms, path-point positions and the independent planar geometry oracle.",
            float(summary["muscle_geometry_residual_max_m"]),
            float(criteria["muscle_geometry_residual_max_m"]),
            "m",
        ),
        _criterion(
            "opensim.ms.net-moment-oracle-residual",
            "inverse-dynamics",
            "Largest absolute difference between OpenSim InverseDynamicsSolver net generalized "
            "moments and the independent planar multibody oracle.",
            float(summary["net_moment_oracle_residual_max_nm"]),
            float(criteria["net_moment_oracle_residual_max_nm"]),
            "N*m",
        ),
        _criterion(
            "opensim.ms.joint-reaction-force-residual",
            "joint-reaction",
            "Largest absolute difference between OpenSim JointReaction modeled joint reaction "
            "forces and the independent Newton-Euler subtree oracle.",
            float(summary["joint_reaction_force_residual_max_n"]),
            float(criteria["joint_reaction_force_residual_max_n"]),
            "N",
        ),
        _criterion(
            "opensim.ms.joint-reaction-moment-residual",
            "joint-reaction",
            "Largest absolute difference between OpenSim JointReaction modeled pin-axis joint "
            "reaction moments and the independent Newton-Euler subtree oracle.",
            float(summary["joint_reaction_moment_residual_max_nm"]),
            float(criteria["joint_reaction_moment_residual_max_nm"]),
            "N*m",
        ),
        _criterion(
            "opensim.ms.synchronization-time-error",
            "synchronization",
            "Largest absolute time difference between the synchronized kinematics and "
            "external-load recordings.",
            float(summary["synchronization_time_error_max_s"]),
            float(criteria["synchronization_time_error_max_s"]),
            "s",
        ),
        _criterion(
            "opensim.ms.control-bound-violation",
            "recruitment",
            "Largest violation of the declared muscle and reserve control bounds.",
            float(summary["control_bound_violation_max"]),
            float(criteria["control_bound_violation_max"]),
            "1",
        ),
    ]


def _model_descriptor() -> dict[str, Any]:
    metadata = fixture.metadata_object()
    musculoskeletal = metadata["musculoskeletal_model"]
    return {
        "schema": native_descriptors.MODEL_SCHEMA,
        "model_sha256": contract.MODEL_SHA256,
        "engine": contract.ENGINE,
        "engine_version": contract.ENGINE_VERSION,
        "model_name": fixture.MODEL_NAME,
        "units": metadata["units"],
        "frames": metadata["frames"],
        "bodies": [
            {
                "name": spec.name,
                "parent": spec.parent,
                "mass_kg": spec.mass_kg,
                "com_m": list(spec.com_m),
                "inertia_kg_m2": list(spec.inertia_kg_m2),
                "parent_offset_m": list(spec.parent_offset_m),
            }
            for spec in fixture.BODY_SPECS
        ],
        "coordinates": [
            {
                "name": spec.name,
                "joint": spec.joint,
                "unit": "1",
                "range_rad": [
                    math.radians(spec.range_deg[0]),
                    math.radians(spec.range_deg[1]),
                ],
                "native_default_rad": spec.default_rad,
            }
            for spec in fixture.COORDINATES
        ],
        "markers": [
            {
                "name": spec.name,
                "body": spec.body,
                "local_position_m": list(spec.position_m),
            }
            for spec in fixture.MARKERS
        ],
        "muscles": musculoskeletal["muscles"],
        "reserves": musculoskeletal["reserve_actuators"],
        "methods": fixture.METHODS,
        "claims": {
            "execution_claim": contract.EXECUTION_CLAIM,
            "claim_limit": contract.CLAIM_LIMIT,
            "estimated_vs_measured": metadata["load_and_coordinate_conventions"][
                "estimated_vs_measured"
            ],
            "limitations": metadata["limitations"],
        },
        "metadata_sha256": contract.METADATA_SHA256,
        "claim": contract.EXECUTION_CLAIM,
    }


def _record(
    request: WorkerRequest,
    configuration: case.OpenSimMusculoskeletalConfiguration,
    result: engine.EngineResult,
    identity: OpenSimMusculoskeletalImplementationIdentity,
    trajectory_sha256: str,
    checks: list[dict[str, Any]],
) -> dict[str, Any]:
    metadata = fixture.metadata_object()
    musculoskeletal = metadata["musculoskeletal_model"]
    return {
        "schema": native_descriptors.RECORD_SCHEMA,
        "run_id": str(request.run_id),
        "execution_fingerprint": request.execution_fingerprint.hex,
        "implementation_digest": identity.digest,
        "engine": contract.ENGINE,
        "engine_version": contract.ENGINE_VERSION,
        "python_version": _python_version(),
        "model_sha256": contract.MODEL_SHA256,
        "source_asset_sha256": {
            "model": contract.MODEL_SHA256,
            "kinematics": contract.KINEMATICS_SHA256,
            "external_loads": contract.EXTERNAL_LOADS_SHA256,
            "external_loads_xml": contract.EXTERNAL_LOADS_XML_SHA256,
            "subject_metadata": contract.METADATA_SHA256,
        },
        "configuration": configuration.as_json_object(),
        "sample_period_s": fixture.SAMPLE_PERIOD_S,
        "duration_s": fixture.DURATION_S,
        "rows": result.rows,
        "completed": True,
        "failure": "",
        "trajectory_sha256": trajectory_sha256,
        "kinematics": {
            "format": "opensim-mot",
            "sample_rate_hz": fixture.SAMPLE_RATE_HZ,
            "rows": result.rows,
            "native_angle_unit": "deg" if result.kinematics_in_degrees else "rad",
            "stored_angle_unit": "rad",
            "angles_converted_to_radians": result.kinematics_converted_to_radians,
            "coordinates": list(fixture.COORDINATE_NAMES),
        },
        "external_loads": {
            "format": "opensim-externalloads-xml-and-mot-storage",
            "xml_file": fixture.EXTERNAL_LOADS_XML_FILE,
            "data_file": fixture.EXTERNAL_LOADS_FILE,
            "name": fixture.ACTIVE_EXTERNAL_FORCE_NAME,
            "applied_to_body": fixture.EXTERNAL_LOAD_APPLIED_BODY,
            "force_expressed_in_body": fixture.EXTERNAL_LOAD_FORCE_EXPRESSED_IN,
            "point_expressed_in_body": fixture.EXTERNAL_LOAD_POINT_EXPRESSED_IN,
            "force_identifier": fixture.EXTERNAL_LOAD_FORCE_IDENTIFIER,
            "point_identifier": fixture.EXTERNAL_LOAD_POINT_IDENTIFIER,
            "torque_identifier": fixture.EXTERNAL_LOAD_TORQUE_IDENTIFIER,
            "applied_cop_offset_x_m": 0.0,
            "columns": list(fixture.EXTERNAL_FORCE_COLUMNS),
            "units": dict(fixture.EXTERNAL_LOAD_UNITS),
        },
        "differentiation": {
            "method": fixture.DIFFERENTIATION_METHOD,
            "method_version": fixture.DIFFERENTIATION_METHOD_VERSION,
            "filter_policy": fixture.FILTER_POLICY,
            "sample_period_s": fixture.SAMPLE_PERIOD_S,
        },
        "calibration": {
            "method": fixture.CALIBRATION_METHOD,
            "method_version": fixture.CALIBRATION_METHOD_VERSION,
            "transform": "identity",
        },
        "methods": {
            **fixture.METHODS,
            "recruitment": musculoskeletal["recruitment_assumptions"],
            "activation_analysis": musculoskeletal["muscle_activation_analysis_assumptions"],
            "joint_reaction": musculoskeletal["joint_reaction_assumptions"],
            "force_length_velocity": musculoskeletal["force_length_velocity_assumptions"],
            "geometry": musculoskeletal["muscle_geometry_convention"],
        },
        "recruitment": {
            "method": fixture.METHODS["muscle_force_estimation"],
            "activation_exponent": result.applied_activation_exponent,
            "reserve_optimal_force_nm": result.applied_reserve_optimal_force_nm,
            "objective": musculoskeletal["recruitment_assumptions"]["objective"],
            "constraints": musculoskeletal["recruitment_assumptions"]["constraints"],
            "optimizer": musculoskeletal["recruitment_assumptions"]["optimizer"],
            "convergence_criterion": fixture.ACCEPTANCE_CRITERION,
            "max_iterations": fixture.MAXIMUM_ITERATIONS,
            "muscle_min_control": fixture.MUSCLE_MIN_CONTROL,
            "muscle_max_control": fixture.MUSCLE_MAX_CONTROL,
            "reserve_min_control": fixture.RESERVE_MIN_CONTROL,
            "reserve_max_control": fixture.RESERVE_MAX_CONTROL,
            "muscle_count": len(fixture.MUSCLE_SPECS),
            "joint_moment_constraints": 3,
            "moment_arm_rank": int(round(result.summary["moment_arm_rank"])),
            "nullspace_dimension": len(fixture.MUSCLE_SPECS)
            - int(round(result.summary["moment_arm_rank"])),
            "identifiability": musculoskeletal["recruitment_assumptions"]["identifiability"],
        },
        "summary": {key: float(result.summary[key]) for key in engine.SUMMARY_FIELDS},
        "checks": checks,
        "claim": contract.EXECUTION_CLAIM,
        "metadata_sha256": contract.METADATA_SHA256,
    }


def _native_assets(assets: Mapping[str, bytes] | None) -> dict[str, bytes]:
    required = {
        fixture.MODEL_FILE,
        fixture.KINEMATICS_FILE,
        fixture.EXTERNAL_LOADS_FILE,
        fixture.EXTERNAL_LOADS_XML_FILE,
        fixture.METADATA_FILE,
    }
    if assets is not None:
        if set(assets) != required:
            raise contract.OpenSimModelError(
                "the worker requires exactly the five admitted musculoskeletal fixture assets"
            )
        return {name: bytes(content) for name, content in assets.items()}
    return {
        fixture.MODEL_FILE: contract.model_bytes(),
        fixture.KINEMATICS_FILE: contract.asset_bytes(contract.KINEMATICS_ASSET_PATH),
        fixture.EXTERNAL_LOADS_FILE: contract.asset_bytes(contract.EXTERNAL_LOADS_ASSET_PATH),
        fixture.EXTERNAL_LOADS_XML_FILE: contract.asset_bytes(
            contract.EXTERNAL_LOADS_XML_ASSET_PATH
        ),
        fixture.METADATA_FILE: contract.asset_bytes(contract.METADATA_ASSET_PATH),
    }


def write_native(
    directory: Path,
    request: WorkerRequest,
    configuration: case.OpenSimMusculoskeletalConfiguration,
    *,
    assets: Mapping[str, bytes] | None = None,
    identity: OpenSimMusculoskeletalImplementationIdentity | None = None,
) -> dict[str, Any]:
    """Run the configured musculoskeletal methods and write native output into ``directory``."""
    if identity is None:
        identity = _identity()
    verify_installed(request, identity)
    admitted = _native_assets(assets)
    model_bytes = admitted[fixture.MODEL_FILE]
    model_subset.validate_model_xml(model_bytes)
    result = engine.run_musculoskeletal(
        model_bytes=model_bytes,
        assets=admitted,
        activation_exponent=configuration.activation_exponent,
        reserve_optimal_force_nm=configuration.reserve_optimal_force_nm,
        scratch=directory,
    )
    names = native_descriptors.OPENSIM_MS_SAMPLE_COLUMNS
    if tuple(result.columns) != names:
        raise contract.OpenSimEngineError(
            "the native sample columns are not the declared musculoskeletal schema"
        )
    samples = _parquet_bytes(names, [result.columns[name] for name in names])
    trajectory_sha256 = hashlib.sha256(samples).hexdigest()
    checks = _checks(result)
    if any(check["status"] != "pass" for check in checks):
        raising = next(check for check in checks if check["status"] != "pass")
        raise contract.OpenSimEngineError(
            f"the musculoskeletal predeclared check {raising['criterion_id']!r} did not pass"
        )
    files = {
        "model.json": _json_bytes(_model_descriptor()),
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
        _write_stderr(f"dynamisbench opensim musculoskeletal worker: {message}")
        _write_response(_response(request, status=WorkerStatus.FAILED, message=message))
        return 0
    except Exception as error:  # noqa: BLE001 - fail closed without leaking a traceback
        message = f"the OpenSim musculoskeletal run failed ({type(error).__name__})"
        _write_stderr(f"dynamisbench opensim musculoskeletal worker: {message}")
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
                "OpenSim musculoskeletal StaticOptimization, MuscleAnalysis and JointReaction "
                "completed; native output written for harvest"
            ),
        )
    )
    return 0


def _print_identity() -> int:
    try:
        identity = _identity()
    except (contract.OpenSimError, ValueError) as error:
        _write_stderr(f"dynamisbench opensim musculoskeletal worker: {_failure_message(error)}")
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
            "dynamisbench opensim musculoskeletal worker: no arguments are accepted except "
            "--identity"
        )
        return 2
    return _run_protocol()


if __name__ == "__main__":
    raise SystemExit(main())
