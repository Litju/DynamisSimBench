"""The isolated MuJoCo worker of the barbell back-squat realization.

Launched by the engine-independent supervisor exactly like the reference worker: a fixed
vector (``python -I -m dynamisbench.adapters.mujoco.squat.worker``), one canonical protocol-v1
request on stdin, a rebuilt minimal environment, a deadline, and a scratch working directory
it does not own. It does exactly this:

    parse one v1 request
    -> prove it names this adapter and the pinned squat authority (semantic digests)
    -> read the configuration from the RunSpec's factor assignments, refusing any value
       outside the qualified domain
    -> prove the running engine and installed implementation are the request's identity
    -> configure the packaged model (timestep, sole friction) and integrate one repetition
    -> write native/ (samples, raw state, run record, compiled model, index) in the scratch
       directory, for the supervisor to verify and harvest
    -> emit one bounded diagnostic line on stderr and one valid v1 response on stdout

A scientific refusal after the request is understood is a protocol-valid ``failed`` response,
so it is sealed as a failed run rather than mistaken for a crash. ``--identity`` prints the
implementation identity (the qualification interface the pipeline uses to select the
environment); no other argument is accepted.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, Final, NoReturn

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from dynamisbench.adapters.mujoco.squat import (
    analysis,
    case,
    contract,
    criteria,
    engine,
    movement,
    native,
    pins,
)
from dynamisbench.adapters.mujoco.squat import anthropometry as anth
from dynamisbench.adapters.mujoco.squat.identity import (
    SquatImplementationIdentity,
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

__all__ = ["DIAGNOSTIC_PREFIX", "main"]

DIAGNOSTIC_PREFIX: Final = "DYNAMISBENCH_MUJOCO_SQUAT_DIAGNOSTIC "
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
    _write_stderr(f"dynamisbench squat worker: {message}")
    raise SystemExit(2)


def _identity() -> SquatImplementationIdentity:
    """The installed implementation identity, after proving the engine and model load."""
    engine.load_model()
    return build_implementation_identity(
        engine_version=engine.engine_version(),
        python_version=_python_version(),
        platform_tag=pins.platform_tag(),
    )


def _in_series(version: str) -> bool:
    def parts(text: str) -> tuple[int, ...]:
        return tuple(int(piece) for piece in text.split("."))

    lower, upper = pins.PYTHON_SERIES
    return parts(lower) <= parts(version) < parts(upper)


def verify_authority(request: WorkerRequest) -> case.SquatConfiguration:
    """Prove the request names exactly the compiled squat realization; return its config."""
    adapter = request.adapter
    for label, observed, expected in (
        ("adapter id", adapter.adapter_id, pins.ADAPTER_ID),
        ("adapter version", adapter.adapter_version, pins.ADAPTER_VERSION),
        ("engine", adapter.engine, contract.ENGINE),
        ("engine version", adapter.engine_version, contract.ENGINE_VERSION),
        ("protocol version", adapter.protocol_version, WORKER_PROTOCOL_VERSION),
    ):
        if observed != expected:
            raise pins.SquatAuthorityError(f"the request's {label} is not the squat adapter's")
    if (
        tuple(adapter.capabilities) != pins.CAPABILITIES
        or tuple(request.required_capabilities) != pins.CAPABILITIES
    ):
        raise pins.SquatAuthorityError(
            "the request's capabilities are not the single forward-dynamics capability"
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
            raise pins.SquatAuthorityError(f"the request's {label} is not the squat authority")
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
            raise pins.SquatAuthorityError(
                f"the request's {label} semantic digest is not the pinned squat definition"
            )
    if spec.seed != pins.SEED:
        raise pins.SquatAuthorityError(f"the squat realization runs seed {pins.SEED} only")
    if tuple(spec.outcomes) != (pins.OUTCOME,):
        raise pins.SquatAuthorityError(f"the squat realization produces only {pins.OUTCOME!r}")
    return case.configuration_from_assignments(spec.factors)


def verify_installed(request: WorkerRequest, identity: SquatImplementationIdentity) -> None:
    """Bind the admitted request to the files, engine and interpreter that will execute it."""
    if request.adapter.engine_version != engine.engine_version():
        raise pins.SquatAuthorityError("the installed engine is not the request's engine version")
    if not _in_series(_python_version()):
        raise pins.SquatAuthorityError("the worker's CPython is outside the qualified 3.12 series")
    if request.adapter.implementation_digest != identity.digest:
        raise pins.SquatAuthorityError(
            "the request's implementation digest is not the installed squat implementation"
        )


def plan_for(configuration: case.SquatConfiguration) -> movement.RepetitionPlan:
    """The repetition plan of one configuration (the unconfigured durations are nominal).

    The controller plans in degrees. The configured depth (radians, canonical) is converted and
    rounded to 1e-9 degree, so the nominal 2.0943951023931953 rad is exactly the qualified 120
    degree plan rather than its 1-ulp neighbour (math.degrees alone gives 119.99999999999999).
    """
    nominal = movement.REPETITION
    return movement.RepetitionPlan(
        bottom_knee_flexion_deg=round(math.degrees(configuration.bottom_knee_flexion_rad), 9),
        standing_s=nominal.standing_s,
        descent_s=configuration.descent_s,
        bottom_pause_s=nominal.bottom_pause_s,
        ascent_s=configuration.ascent_s,
        return_s=nominal.return_s,
        blend_width_deg=nominal.blend_width_deg,
    )


def configured_model(configuration: case.SquatConfiguration, *, model: Any | None = None) -> Any:
    """The model with the configured timestep and sole friction time constant.

    The unprotected worker passes no model and compiles the packaged asset. The protected
    worker passes the model compiled from the supervisor-verified input view.
    """
    if model is None:
        model = engine.load_model()
    model.opt.timestep = configuration.timestep_s
    for pair in range(model.npair):
        model.pair_solreffriction[pair, 0] = configuration.sole_friction_time_constant_s
    return model


def _column(values: Any) -> pa.Array:
    return pa.array(np.ascontiguousarray(values, dtype=np.float64), type=pa.float64())


def _parquet_bytes(names: list[str], columns: list[Any]) -> bytes:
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


def samples_table(record: engine.RepetitionRecord) -> bytes:
    """``samples.parquet``: every sampled channel, in native SI units and MuJoCo frames."""
    s = record.samples
    joints = list(record.joint_names)
    bodies = list(record.body_names)
    points = list(case.CONTACT_POINTS)
    names = ["t"]
    columns: list[Any] = [np.asarray(s["t"], dtype=np.float64)]

    def add(name: str, values: Any) -> None:
        names.append(name)
        columns.append(np.asarray(values, dtype=np.float64))

    angle = np.asarray(s["joint_angle_rad"])
    velocity = np.asarray(s["joint_velocity_rad_s"])
    reference = np.asarray(s["reference_angle_rad"])
    torque = np.asarray(s["joint_torque_nm"])
    for j, joint in enumerate(joints):
        add(f"joint.{joint}.angle", angle[:, j])
        add(f"joint.{joint}.velocity", velocity[:, j])
        add(f"joint.{joint}.reference", reference[:, j])
        add(f"joint.{joint}.torque", torque[:, j])
    position = np.asarray(s["body_position_m"])
    quaternion = np.asarray(s["body_quaternion"])
    for b, body in enumerate(bodies):
        for a, axis in enumerate("xyz"):
            add(f"body.{body}.position.{axis}", position[:, b, a])
        for a, axis in enumerate("wxyz"):
            add(f"body.{body}.quaternion.{axis}", quaternion[:, b, a])
    for key, prefix in (
        ("com_position_m", "com.position"),
        ("com_velocity_m_s", "com.velocity"),
        ("bar_position_m", "bar.position"),
        ("bar_velocity_m_s", "bar.velocity"),
    ):
        values = np.asarray(s[key])
        for a, axis in enumerate("xyz"):
            add(f"{prefix}.{axis}", values[:, a])
    add("bar.tilt", s["bar_tilt_rad"])
    for key, side in (("grf_left_n", "left"), ("grf_right_n", "right")):
        values = np.asarray(s[key])
        for a, axis in enumerate("xyz"):
            add(f"grf.{side}.{axis}", values[:, a])
    add("plan.vertical_grf", s["grf_planned_vertical_n"])
    for key, which in (("cop_m", "both"), ("cop_left_m", "left"), ("cop_right_m", "right")):
        values = np.asarray(s[key])
        for a, axis in enumerate("xy"):
            add(f"cop.{which}.{axis}", values[:, a])
    normal = np.asarray(s["contact_normal_n"])
    tangential = np.asarray(s["contact_tangential_n"])
    contact_position = np.asarray(s["contact_position_m"])
    for p, point in enumerate(points):
        add(f"contact.{point}.normal", normal[:, p])
        add(f"contact.{point}.tangential", tangential[:, p])
        add(f"contact.{point}.position.x", contact_position[:, p, 0])
        add(f"contact.{point}.position.y", contact_position[:, p, 1])
    add("margin.cop", s["cop_margin_m"])
    add("margin.xcom", s["xcom_margin_m"])
    add("actuator.power", s["actuator_power_w"])
    add("actuator.activation_peak", s["activation_max"])
    add("shelf.force", s["shelf_force_n"])
    add("trunk.inclination", s["trunk_inclination_rad"])
    add("pelvis.height", s["pelvis_height_m"])
    add("intent.depth", np.radians(np.asarray(s["depth_intent_deg"], dtype=np.float64)))
    add(
        "phase.commanded",
        [float(native.COMMANDED_PHASES.index(phase)) for phase in s["phase"]],
    )
    expected = ["t", *native.sample_columns(joints, bodies, points)]
    if names != expected:
        raise engine.EngineError("the native sample columns are not the declared schema")
    return _parquet_bytes(names, columns)


def state_table(record: engine.RepetitionRecord, model: Any) -> bytes:
    """``state.parquet``: the raw MuJoCo state at every snapshot."""
    s = record.samples
    qpos = np.asarray(s["qpos"], dtype=np.float64).reshape(len(s["t"]), -1)
    qvel = np.asarray(s["qvel"], dtype=np.float64).reshape(len(s["t"]), -1)
    act = np.asarray(s["act"], dtype=np.float64).reshape(len(s["t"]), -1)
    names = ["t", *native.state_columns(int(model.nq), int(model.nv), int(model.na))]
    columns: list[Any] = [np.asarray(s["t"], dtype=np.float64)]
    columns += [qpos[:, i] for i in range(int(model.nq))]
    columns += [qvel[:, i] for i in range(int(model.nv))]
    columns += [act[:, i] for i in range(int(model.na))]
    return _parquet_bytes(names, columns)


def _finite(value: Any) -> Any:
    """Plain JSON values, refusing a non-finite number (it would not be JSON)."""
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
            raise engine.EngineError("a recorded value is not finite")
        return number
    return value


def run_record(
    request: WorkerRequest,
    configuration: case.SquatConfiguration,
    plan: movement.RepetitionPlan,
    record: engine.RepetitionRecord,
    identity: SquatImplementationIdentity,
) -> dict[str, Any]:
    """``record.json``: what the worker measured, in its own words."""
    summary = analysis.summarize_repetition(
        record.samples,
        record.joint_names,
        athlete_mass_kg=anth.BODY_MASS_KG,
        total_mass_kg=anth.BODY_MASS_KG + anth.BARBELL.mass,
        gravity_m_s2=anth.GRAVITY_M_S2,
    )
    evaluated = {
        "extrema": record.extrema,
        "summary": summary,
        "work": record.work,
        "numerics": None,
    }
    return {
        "schema": native.RECORD_SCHEMA,
        "run_id": str(request.run_id),
        "execution_fingerprint": request.execution_fingerprint.hex,
        "implementation_digest": identity.digest,
        "engine": contract.ENGINE,
        "engine_version": engine.engine_version(),
        "python_version": _python_version(),
        "model_sha256": contract.MODEL_SHA256,
        "configuration": configuration.as_json_object(),
        "plan": {
            "bottom_knee_flexion_deg": plan.bottom_knee_flexion_deg,
            "standing_s": plan.standing_s,
            "descent_s": plan.descent_s,
            "bottom_pause_s": plan.bottom_pause_s,
            "ascent_s": plan.ascent_s,
            "return_s": plan.return_s,
            "blend_width_deg": plan.blend_width_deg,
        },
        "timestep_s": record.timestep_s,
        "sample_period_s": case.SAMPLE_PERIOD_S,
        "duration_s": record.duration_s,
        "steps": record.steps,
        "completed": record.completed,
        "failure": record.failure or "",
        "trajectory_sha256": record.trajectory_sha256,
        "command_events": record.command_events,
        "joint_names": list(record.joint_names),
        "body_names": list(record.body_names),
        "contact_points": list(case.CONTACT_POINTS),
        "summary": summary,
        "extrema": record.extrema,
        "work": record.work,
        "checks": criteria.evaluate(evaluated, depth_target_deg=plan.bottom_knee_flexion_deg),
        "total_mass_kg": anth.BODY_MASS_KG + anth.BARBELL.mass,
        "gravity_m_s2": anth.GRAVITY_M_S2,
        "friction_coefficient": list(engine.mjcf.CONTACT_FRICTION)[0],
        "loaded_threshold_n": engine.LOADED_CONTACT_THRESHOLD_N,
        "claim": contract.EXECUTION_CLAIM,
    }


def _json_bytes(value: Any) -> bytes:
    return canonical_semantic_bytes(_finite(value))


def write_native(
    directory: Path,
    request: WorkerRequest,
    configuration: case.SquatConfiguration,
    *,
    model: Any | None = None,
    identity: SquatImplementationIdentity | None = None,
) -> dict[str, Any]:
    """Run the configured repetition and write its native output into ``directory``.

    ``model`` and ``identity`` are supplied by the protected worker from the measured input
    view and measured source snapshot. The unprotected worker leaves both unset and uses the
    packaged model and installed identity.
    """
    if identity is None:
        identity = _identity()
    verify_installed(request, identity)
    plan = plan_for(configuration)
    configured = configured_model(configuration, model=model)
    record = engine.simulate_repetition(
        configured,
        plan,
        sample_period_s=case.SAMPLE_PERIOD_S,
        feedforward_dynamics_gain=configuration.internal_model_gain,
    )
    files = {
        native.SAMPLES_FILE: samples_table(record),
        native.STATE_FILE: state_table(record, configured),
        native.RECORD_FILE: _json_bytes(run_record(request, configuration, plan, record, identity)),
        native.MODEL_FILE: _json_bytes(engine.describe_model(configured)),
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
        "trajectory_sha256": record.trajectory_sha256,
        "completed": record.completed,
        "steps": record.steps,
        "duration_s": record.duration_s,
        "implementation_digest": identity.digest,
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
    except (pins.SquatAuthorityError, contract.SquatModelError, engine.EngineError) as error:
        message = _failure_message(error)
        _write_stderr(f"dynamisbench squat worker: {message}")
        _write_response(_response(request, status=WorkerStatus.FAILED, message=message))
        return 0
    except Exception as error:  # noqa: BLE001 - fail closed without leaking a traceback
        message = f"the squat run failed ({type(error).__name__})"
        _write_stderr(f"dynamisbench squat worker: {message}")
        _write_response(_response(request, status=WorkerStatus.FAILED, message=message))
        return 0

    _write_stderr(DIAGNOSTIC_PREFIX + json.dumps(outcome, sort_keys=True))
    _write_response(
        _response(
            request,
            status=WorkerStatus.COMPLETED,
            message="squat repetition integrated; native output written for harvest",
        )
    )
    return 0


def _print_identity() -> int:
    try:
        identity = _identity()
    except (pins.SquatAuthorityError, contract.SquatModelError, engine.EngineError) as error:
        _write_stderr(f"dynamisbench squat worker: {_failure_message(error)}")
        return 2
    _write_stdout(canonical_semantic_bytes(identity.as_json_object()) + b"\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    """The fixed entry point. Only ``--identity`` is a qualification interface."""
    arguments = sys.argv[1:] if argv is None else argv
    if arguments == ["--identity"]:
        return _print_identity()
    if arguments:
        _write_stderr("dynamisbench squat worker: no arguments are accepted except --identity")
        return 2
    return _run_protocol()


if __name__ == "__main__":
    raise SystemExit(main())
