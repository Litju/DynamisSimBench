"""Sealed squat execution fixture shared by the RES-569 test suites and browser gate."""

from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from dynamisbench.adapters.mujoco.squat import case, contract, pins
from dynamisbench.adapters.mujoco.squat import native as native_module
from dynamisbench.evidence import RunOutcome, create_staging_bundle, finalize_bundle, parse_run_id
from dynamisbench.execution.contracts import WorkerAdapterIdentity
from dynamisbench.execution.environment import WorkerCommand, WorkerEnvironmentManifest
from dynamisbench.execution.input_binding import build_worker_input_binding
from dynamisbench.execution.native_contract import (
    NativeCheck,
    NativeFileEntry,
    NativeValidatorIdentity,
    NativeVerification,
)
from dynamisbench.execution.preflight import prepare_execution_inputs
from dynamisbench.execution.protected_launch import write_protected_input_view
from dynamisbench.identity import canonical_semantic_bytes
from dynamisbench.pipeline import squat
from dynamisbench.planning import PlanningContext, plan_study
from dynamisbench.workspace import Workspace, open_workspace

RUN_ID = "run-0000000000-569"
ROWS = 551
SAMPLE_PERIOD_S = 0.01
DURATION_S = 5.5
TIMESTEP_S = 0.001

_REPLAY_FIXTURES = (
    Path(__file__).resolve().parents[2]
    / "apps"
    / "workbench"
    / "src"
    / "test"
    / "fixtures"
    / "runs"
)


def _parquet_bytes(columns: dict[str, list[float]]) -> bytes:
    fields = [pa.field(name, pa.float64(), nullable=False) for name in columns]
    table = pa.table(columns, schema=pa.schema(fields))
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink, compression="zstd", compression_level=3)
    return sink.getvalue().to_pybytes()


def _series_values(offset: float = 0.0) -> tuple[list[float], list[float]]:
    times = [index * SAMPLE_PERIOD_S for index in range(ROWS)]
    values = [0.45 + 0.28 * math.sin(0.55 * t) + 0.05 * t + offset for t in times]
    return times, values


def _replay_samples(times: list[float], knee: list[float]) -> dict[str, list[float]]:
    columns: dict[str, list[float]] = {"t": list(times)}
    for joint in case.JOINT_NAMES:
        angle = [
            knee[index] if joint == "knee_flexion_l" else 0.35 + 0.2 * math.sin(0.6 * t)
            for index, t in enumerate(times)
        ]
        columns[f"joint.{joint}.angle"] = angle
        columns[f"joint.{joint}.reference"] = list(angle)
        columns[f"joint.{joint}.velocity"] = [0.12 * math.cos(0.6 * t) for t in times]
        columns[f"joint.{joint}.torque"] = [-20.0 for _ in times]
    for body in case.BODY_NAMES:
        columns[f"body.{body}.position.x"] = [0.05 * math.sin(0.5 * t) for t in times]
        columns[f"body.{body}.position.y"] = [0.0 for _ in times]
        columns[f"body.{body}.position.z"] = [1.0 + 0.1 * math.sin(0.5 * t) for t in times]
        columns[f"body.{body}.quaternion.w"] = [1.0 for _ in times]
        columns[f"body.{body}.quaternion.x"] = [0.0 for _ in times]
        columns[f"body.{body}.quaternion.y"] = [0.0 for _ in times]
        columns[f"body.{body}.quaternion.z"] = [0.0 for _ in times]
    for prefix in ("com.position", "com.velocity", "bar.position", "bar.velocity"):
        for axis, value in (("x", 0.0), ("y", 0.0), ("z", 1.0 if "position" in prefix else 0.1)):
            columns[f"{prefix}.{axis}"] = [value for _ in times]
    columns["bar.tilt"] = [0.0 for _ in times]
    for side in ("left", "right"):
        for axis, value in (("x", 0.0), ("y", 0.0), ("z", 466.3)):
            columns[f"grf.{side}.{axis}"] = [value for _ in times]
    columns["plan.vertical_grf"] = [932.6 for _ in times]
    for which in ("both", "left", "right"):
        for axis in ("x", "y"):
            columns[f"cop.{which}.{axis}"] = [0.0 for _ in times]
    for point in case.CONTACT_POINTS:
        columns[f"contact.{point}.normal"] = [50.0 for _ in times]
        columns[f"contact.{point}.tangential"] = [0.0 for _ in times]
        columns[f"contact.{point}.position.x"] = [0.0 for _ in times]
        columns[f"contact.{point}.position.y"] = [0.0 for _ in times]
    for name, value in (
        ("margin.cop", 0.09),
        ("margin.xcom", 0.09),
        ("actuator.power", 0.0),
        ("actuator.activation_peak", 0.4),
        ("shelf.force", 600.0),
        ("trunk.inclination", 0.2),
        ("pelvis.height", 0.9),
        ("intent.depth", 1.0),
    ):
        columns[name] = [value for _ in times]
    columns["phase.commanded"] = [float(min(4, int(t / DURATION_S * 5))) for t in times]
    return columns


def build_execution(
    root: Path,
    *,
    run_id: str = RUN_ID,
    state_mode: str = "match",
    replay: bool = False,
) -> tuple[Workspace, str]:
    """Seal a synthetic native squat execution with real materialized input authority."""
    root.mkdir(parents=True, exist_ok=True)
    from tools.mujoco_squat_authority import write_workspace

    write_workspace(root)
    workspace = open_workspace(root / "source", root / "evidence")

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
    plan = plan_study(
        study,
        PlanningContext(
            benchmarks=(benchmark,),
            realizations=(realization,),
            systems_under_test=(system_under_test,),
            environments=environments,
        ),
        factor_cases=(case.nominal_factor_case(),),
    )
    run = next(item for item in plan.runs if str(item.spec.environment.identifier) == platform_id)
    adapter = WorkerAdapterIdentity(
        adapter_id=pins.ADAPTER_ID,
        adapter_version=pins.ADAPTER_VERSION,
        engine=contract.ENGINE,
        engine_version=contract.ENGINE_VERSION,
        capabilities=pins.CAPABILITIES,
        implementation_digest="4" * 64,
    )
    manifest = WorkerEnvironmentManifest(
        environment=run.spec.environment,
        adapter=adapter,
        command=WorkerCommand(
            program=str(Path(sys.executable)),
            arguments=("-I", "-m", "dynamisbench.adapters.mujoco.squat.worker"),
        ),
        timeout_seconds=300.0,
    )
    prepared = prepare_execution_inputs(
        parse_run_id(run_id),
        run,
        benchmark=benchmark,
        scenario=case.scenario_definition(),
        realization=realization,
        system_under_test=system_under_test,
        environment=environment,
        manifest=manifest,
        workspace=workspace,
    )
    binding = build_worker_input_binding(
        prepared,
        manifest,
        runtime_closure_sha256="5" * 64,
        isolation_profile_sha256="6" * 64,
    )
    view_root = root / "input-view"
    write_protected_input_view(view_root, workspace, prepared, binding)

    times, values = _series_values()
    if state_mode == "fail":
        _, state_values = _series_values(offset=1e-6)
        state_times = times
    elif state_mode == "inconclusive":
        state_times = times[:5]
        state_values = values[:5]
    else:
        state_times = times
        state_values = values
    if replay:
        columns = _replay_samples(times, values)
        columns[squat.SOURCE_COLUMN] = values
        samples_bytes = _parquet_bytes(columns)
    else:
        samples_bytes = _parquet_bytes({"t": times, squat.SOURCE_COLUMN: values})
    state_bytes = (
        None
        if state_mode == "unsupported"
        else _parquet_bytes({"t": state_times, squat.ORACLE_QPOS_COLUMN: state_values})
    )
    configuration = case.configuration_from_values(
        {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}
    ).as_json_object()
    request = prepared.request
    assert request is not None
    record = {
        "schema": native_module.RECORD_SCHEMA,
        "run_id": str(request.run_id),
        "execution_fingerprint": request.execution_fingerprint.hex,
        "implementation_digest": request.adapter.implementation_digest,
        "engine": contract.ENGINE,
        "engine_version": contract.ENGINE_VERSION,
        "python_version": "3.12.3",
        "model_sha256": contract.MODEL_SHA256,
        "configuration": configuration,
        "timestep_s": TIMESTEP_S,
        "sample_period_s": SAMPLE_PERIOD_S,
        "duration_s": DURATION_S,
        "steps": 5500,
        "completed": True,
        "failure": "",
        "trajectory_sha256": "b" * 64,
        "checks": [
            {
                "criterion_id": "momentum",
                "group": "Mechanics",
                "label": "Impulse-momentum residual",
                "unit": "N.s",
                "bound": "< 0.05",
                "rationale": "momentum change equals the external impulse",
                "value": 0.01,
                "status": "pass",
            }
        ],
        "total_mass_kg": 95.0,
        "gravity_m_s2": 9.80665,
        "friction_coefficient": 0.9,
    }
    if replay:
        recording_fixture = json.loads(
            (_REPLAY_FIXTURES / "recording.json").read_text(encoding="utf-8")
        )
        record.update(
            {
                "joint_names": list(case.JOINT_NAMES),
                "body_names": list(case.BODY_NAMES),
                "contact_points": list(case.CONTACT_POINTS),
                "summary": recording_fixture["summary"],
                "extrema": recording_fixture["extrema"],
                "work": recording_fixture["work"],
                "command_events": recording_fixture["command_events"],
                "loaded_threshold_n": 5.0,
            }
        )
    record_bytes = canonical_semantic_bytes(record)
    if replay:
        model_bytes = (_REPLAY_FIXTURES / "model.json").read_bytes()
    else:
        model_bytes = canonical_semantic_bytes({"model_sha256": contract.MODEL_SHA256})
    native_files: dict[str, bytes] = {
        "model.json": model_bytes,
        "record.json": record_bytes,
        "samples.parquet": samples_bytes,
    }
    if state_bytes is not None:
        native_files["state.parquet"] = state_bytes
    binding_bytes = (view_root / "binding.json").read_bytes()
    payload = tuple(
        NativeFileEntry(
            path=name,
            size_bytes=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        )
        for name, content in sorted(native_files.items())
    )
    verification = NativeVerification(
        admission_binding_digest=hashlib.sha256(canonical_semantic_bytes(binding)).hexdigest(),
        policy_digest="a" * 64,
        index_digest="b" * 64,
        payload=payload,
        declared_schema_id="dynamisbench.mujoco.squat.native-output/1",
        validator=NativeValidatorIdentity(
            implementation_digest="c" * 64,
            runtime_digest="d" * 64,
            version="dynamisbench.native-validator/1",
        ),
        input_view_digest="e" * 64,
        runtime_closure_digest="5" * 64,
        process_tree_empty=True,
        stdin_delivered=True,
        producer_completed=True,
        checks=(NativeCheck(id="index", detail="canonical index bound to run"),),
    )
    verification_bytes = canonical_semantic_bytes(verification.model_dump(mode="json"))
    native_files["verification.json"] = verification_bytes
    assert binding_bytes == (view_root / "binding.json").read_bytes()

    staging = create_staging_bundle(workspace, parse_run_id(run_id))
    for path in sorted(view_root.rglob("*")):
        if path.is_file():
            relative = path.relative_to(view_root).as_posix()
            staging.write_payload(f"inputs/{relative}", path.read_bytes())
    for name, content in native_files.items():
        staging.write_payload(f"native/{name}", content)
    staging.write_payload(
        "diagnostics.json",
        canonical_semantic_bytes(
            {
                "schema_version": 1,
                "run_id": run_id,
                "state": "completed",
                "refusals": [],
            }
        ),
    )
    staging.write_payload("logs/worker.stderr.txt", b"")
    finalize_bundle(staging, RunOutcome.SUCCEEDED)
    return workspace, run_id
