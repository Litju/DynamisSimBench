"""Real OpenSim 4.6 inverse-dynamics worker, engine, native and derived evidence tests."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from dynamisbench.adapters.opensim import dependencies
from dynamisbench.adapters.opensim.inverse_dynamics import (
    contract,
    fixture,
    native_descriptors,
    pins,
)
from dynamisbench.evidence import RunOutcome
from dynamisbench.execution import (
    RunLifecycleState,
    execute_preflighted,
    preflight_run,
    prepare_execution_inputs,
)
from dynamisbench.execution.input_binding import build_worker_input_binding
from dynamisbench.execution.native_contract import NativeVerification
from dynamisbench.execution.protected_launch import write_protected_input_view
from dynamisbench.identity import canonical_semantic_bytes
from dynamisbench.pipeline import opensim_inverse_dynamics
from dynamisbench.pipeline.derivation import derive_run
from dynamisbench.pipeline.reading import read_run
from dynamisbench.workspace import PersistenceClass
from tests.execution.opensim_inverse_dynamics import support


def test_worker_identity_is_clean_pinned_and_complete() -> None:
    payload = support.worker_identity()
    assert payload["schema"] == pins.IMPLEMENTATION_IDENTITY_SCHEMA
    assert payload["adapter_id"] == pins.ADAPTER_ID
    assert payload["adapter_version"] == pins.ADAPTER_VERSION
    assert payload["engine"] == contract.ENGINE
    assert payload["engine_version"] == contract.ENGINE_VERSION
    assert payload["protocol_version"] == 1
    assert payload["capabilities"] == ["inverse_dynamics"]
    assert payload["model_sha256"] == contract.MODEL_SHA256
    assert payload["asset_sha256"] == {
        "model": contract.MODEL_SHA256,
        "kinematics": contract.KINEMATICS_SHA256,
        "external_loads": contract.EXTERNAL_LOADS_SHA256,
        "external_loads_xml": contract.EXTERNAL_LOADS_XML_SHA256,
        "subject_metadata": contract.METADATA_SHA256,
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
    assert manifest["assets/planar_leg.osim"] == contract.MODEL_SHA256
    assert manifest["assets/id_kinematics.mot"] == contract.KINEMATICS_SHA256
    assert manifest["assets/id_external_loads.mot"] == contract.EXTERNAL_LOADS_SHA256
    assert manifest["assets/id_external_loads.xml"] == contract.EXTERNAL_LOADS_XML_SHA256
    assert manifest["assets/id_subject_metadata.json"] == contract.METADATA_SHA256
    assert set(manifest) == set(pins.ADAPTER_SOURCE_FILES)
    digest = hashlib.sha256(
        canonical_semantic_bytes(
            {key: value for key, value in payload.items() if key != "implementation_digest"}
        )
    ).hexdigest()
    assert digest == payload["implementation_digest"]


def test_worker_rejects_unknown_arguments() -> None:
    completed = support.run_worker(("--not-a-mode",), timeout_s=120)
    assert completed.returncode == 2
    assert completed.stdout == b""


def test_engine_regenerates_pinned_assets_and_runs_real_inverse_dynamics() -> None:
    payload = support.run_worker_code(
        """
import json, math, tempfile
from pathlib import Path
from dynamisbench.adapters.opensim.inverse_dynamics import contract, engine, fixture, motion

base = engine.generate_assets(Path(tempfile.mkdtemp()))
pinned = {
    fixture.MODEL_FILE: contract.model_bytes(),
    fixture.KINEMATICS_FILE: contract.asset_bytes(contract.KINEMATICS_ASSET_PATH),
    fixture.EXTERNAL_LOADS_FILE: contract.asset_bytes(contract.EXTERNAL_LOADS_ASSET_PATH),
    fixture.EXTERNAL_LOADS_XML_FILE: contract.asset_bytes(contract.EXTERNAL_LOADS_XML_ASSET_PATH),
    fixture.METADATA_FILE: contract.asset_bytes(contract.METADATA_ASSET_PATH),
}
generated_equal = {name: base[name] == pinned[name] for name in pinned}

def run(assets, offset=0.0):
    try:
        result = engine.run_inverse_dynamics(
            model_bytes=assets[fixture.MODEL_FILE],
            assets=assets,
            cop_offset_x_m=offset,
            scratch=Path(tempfile.mkdtemp()),
        )
    except Exception as error:
        return {"error": type(error).__name__, "message": str(error)[:180]}
    return {
        "rows": result.rows,
        "columns": list(result.columns),
        "residual": result.max_moment_residual_nm,
        "sync": result.max_synchronization_time_error_s,
        "kinetic_max": result.kinetic_energy_max_j,
        "converted": result.kinematics_converted_to_radians,
        "in_deg": result.kinematics_in_degrees,
        "offset": result.applied_cop_offset_x_m,
        "first_cop_x": result.columns["external_cop.x"][0],
        "first_angle": result.columns["coordinate.hip_flexion.angle"][0],
        "first_hip_moment": result.columns["joint.hip_flexion.moment"][0],
        "last_knee_moment": result.columns["joint.knee_flexion.moment"][-1],
    }

nominal = run(base)
offset_run = run(base, offset=0.005)

coords = {
    name: tuple(math.degrees(fixture.true_coordinates(t)[name]) for t in fixture.TIMES_S)
    for name in fixture.COORDINATE_NAMES
}
degrees = dict(base)
degrees[fixture.KINEMATICS_FILE] = motion.write_kinematics_mot_bytes(
    filename=fixture.KINEMATICS_FILE,
    times=fixture.TIMES_S,
    coordinates=coords,
    in_degrees=True,
)
degrees_run = run(degrees)

kin_text = base[fixture.KINEMATICS_FILE].decode("utf-8")
load_text = base[fixture.EXTERNAL_LOADS_FILE].decode("utf-8")
xml_text = base[fixture.EXTERNAL_LOADS_XML_FILE].decode("utf-8")

def first_row(text):
    lines = text.splitlines()
    index = next(i for i, line in enumerate(lines) if line.startswith("0.000000"))
    return lines, index, lines[index].split()

lines, index, tokens = first_row(kin_text)
tokens[1] = "nan"
nan_kinematics = "\\n".join(lines[:index] + ["\\t".join(tokens)] + lines[index + 1 :]).encode()
lines, index, tokens = first_row(kin_text)
tokens[0] = "0.010100"
off_grid_kinematics = "\\n".join(lines[:index] + ["\\t".join(tokens)] + lines[index + 1 :]).encode()
lines, index, tokens = first_row(load_text)
tokens[0] = "0.010100"
desync_loads = "\\n".join(lines[:index] + ["\\t".join(tokens)] + lines[index + 1 :]).encode()
lines, index, tokens = first_row(load_text)
tokens[1] = "nan"
nan_loads = "\\n".join(lines[:index] + ["\\t".join(tokens)] + lines[index + 1 :]).encode()
bad_load_column = load_text.replace("ground_torque_z", "unknown_torque", 1).encode()
bad_model = base[fixture.MODEL_FILE].replace(b"<mass>8</mass>", b"<mass>9</mass>", 1)
missing_loads = {key: value for key, value in base.items() if key != fixture.EXTERNAL_LOADS_FILE}

bad_xml_body = xml_text.replace(
    "<applied_to_body>foot<", "<applied_to_body>shank<"
).encode()
print(json.dumps({
    "version": engine.opensim_version(),
    "generated_equal": generated_equal,
    "nominal": nominal,
    "offset": offset_run,
    "degrees": degrees_run,
    "nan_kinematics": run({**base, fixture.KINEMATICS_FILE: nan_kinematics}),
    "off_grid_kinematics": run({**base, fixture.KINEMATICS_FILE: off_grid_kinematics}),
    "desync_loads": run({**base, fixture.EXTERNAL_LOADS_FILE: desync_loads}),
    "nan_loads": run({**base, fixture.EXTERNAL_LOADS_FILE: nan_loads}),
    "bad_load_column": run({**base, fixture.EXTERNAL_LOADS_FILE: bad_load_column}),
    "bad_model": run({**base, fixture.MODEL_FILE: bad_model}),
    "missing_loads": run(missing_loads),
    "bad_xml_body": run({**base, fixture.EXTERNAL_LOADS_XML_FILE: bad_xml_body}),
}))
""",
        timeout_s=900,
    )
    assert payload["version"] == contract.ENGINE_VERSION
    assert payload["generated_equal"] == {name: True for name in payload["generated_equal"]}
    nominal = payload["nominal"]
    assert nominal["rows"] == fixture.ROWS
    assert tuple(nominal["columns"]) == native_descriptors.OPENSIM_ID_SAMPLE_COLUMNS
    assert nominal["residual"] < 1e-3
    assert nominal["sync"] <= 1e-9
    assert nominal["kinetic_max"] > 0.0
    assert nominal["in_deg"] is False
    assert nominal["converted"] is False
    assert nominal["first_angle"] == pytest.approx(fixture.true_coordinates(0.0)["hip_flexion"])
    assert nominal["first_cop_x"] == pytest.approx(fixture.external_load(0.0)["cop_x"])
    offset = payload["offset"]
    assert offset["offset"] == 0.005
    assert offset["first_cop_x"] == pytest.approx(fixture.external_load(0.0)["cop_x"] + 0.005)
    assert offset["residual"] < 1e-3
    assert offset["first_hip_moment"] != nominal["first_hip_moment"]
    degrees = payload["degrees"]
    assert degrees["in_deg"] is True
    assert degrees["converted"] is True
    assert degrees["first_angle"] == pytest.approx(fixture.true_coordinates(0.0)["hip_flexion"])
    assert degrees["first_hip_moment"] == pytest.approx(nominal["first_hip_moment"])
    assert "error" in payload["nan_kinematics"]
    assert "error" in payload["off_grid_kinematics"]
    assert "error" in payload["desync_loads"]
    assert "error" in payload["nan_loads"]
    assert "error" in payload["bad_load_column"]
    assert "error" in payload["bad_model"]
    assert "error" in payload["missing_loads"]
    assert "error" in payload["bad_xml_body"]


@pytest.mark.parametrize("case_id", ["nominal", "anterior-cop-offset"])
def test_unprotected_worker_produces_verified_native_derived_and_readable_evidence(
    tmp_path: Path, case_id: str
) -> None:
    values = (
        None
        if case_id == "nominal"
        else {
            str(key): float(item)
            for key, item in opensim_inverse_dynamics.STUDY_PRESETS[case_id].items()
        }
    )
    expected_offset = 0.0 if values is None else values["f.opensim.id-cop-offset-x"]
    fixture_case, admission, native, identity = support.opensim_id_setup(tmp_path, values=values)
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
    native = replace(
        native,
        admission_binding_digest=hashlib.sha256(canonical_semantic_bytes(binding)).hexdigest(),
    )
    supervised = execute_preflighted(admission, native_output=native)
    result = supervised.result
    assert result.state is RunLifecycleState.COMPLETED, result.refusals
    assert result.refusals == ()
    assert result.worker_exit_code == 0
    assert result.stdin_delivered is True
    assert result.process_tree_cleaned is True
    assert result.worker_reaped is True
    assert result.seal_outcome is RunOutcome.SUCCEEDED

    staging = fixture_case.workspace.location(PersistenceClass.STAGING).path / fixture_case.run_id
    write_protected_input_view(staging / "inputs", fixture_case.workspace, prepared, binding)
    sealed = supervised.finalize()
    assert sealed.manifest.outcome is RunOutcome.SUCCEEDED

    sealed_root = (
        fixture_case.workspace.location(PersistenceClass.SEALED_EVIDENCE).path / fixture_case.run_id
    )
    native_dir = sealed_root / "native"
    assert {path.name for path in native_dir.iterdir()} == {
        "index.json",
        "model.json",
        "record.json",
        "samples.parquet",
        "verification.json",
    }
    verification = NativeVerification.model_validate_json(
        (native_dir / "verification.json").read_bytes()
    )
    assert verification.outcome == "verified"
    assert verification.producer_completed is True
    assert verification.admission_binding_digest == native.admission_binding_digest

    record = json.loads((native_dir / "record.json").read_bytes())
    assert record["schema"] == native_descriptors.RECORD_SCHEMA
    assert record["completed"] is True and record["failure"] == ""
    assert record["engine_version"] == contract.ENGINE_VERSION
    assert record["model_sha256"] == contract.MODEL_SHA256
    assert record["metadata_sha256"] == contract.METADATA_SHA256
    assert record["implementation_digest"] == identity
    assert record["rows"] == fixture.ROWS
    assert record["sample_period_s"] == fixture.SAMPLE_PERIOD_S
    assert record["duration_s"] == fixture.DURATION_S
    assert record["configuration"] == {"cop_offset_x_m": expected_offset}
    assert record["source_asset_sha256"] == {
        "model": contract.MODEL_SHA256,
        "kinematics": contract.KINEMATICS_SHA256,
        "external_loads": contract.EXTERNAL_LOADS_SHA256,
        "external_loads_xml": contract.EXTERNAL_LOADS_XML_SHA256,
        "subject_metadata": contract.METADATA_SHA256,
    }
    assert record["kinematics"]["native_angle_unit"] == "rad"
    assert record["kinematics"]["angles_converted_to_radians"] is False
    assert record["external_loads"]["applied_cop_offset_x_m"] == expected_offset
    assert record["differentiation"]["method"] == fixture.DIFFERENTIATION_METHOD
    assert record["differentiation"]["filter_policy"] == "none"
    assert record["calibration"]["transform"] == "identity"
    assert record["solver"]["solver"] == "OpenSim InverseDynamicsSolver"
    assert record["moment_residual_max_nm"] <= 1e-3
    assert record["synchronization_time_error_max_s"] <= 1e-9
    assert record["kinetic_energy_max_j"] > 0.0
    assert all(check["status"] == "pass" for check in record["checks"])
    assert {check["criterion_id"] for check in record["checks"]} == {
        "opensim.id.moment-verification-residual",
        "opensim.id.synchronization-time-error",
    }

    samples_bytes = (native_dir / "samples.parquet").read_bytes()
    assert record["trajectory_sha256"] == hashlib.sha256(samples_bytes).hexdigest()
    table = pq.ParquetFile(native_dir / "samples.parquet")
    assert table.metadata.num_rows == fixture.ROWS
    assert table.metadata.num_columns == len(native_descriptors.OPENSIM_ID_SAMPLE_COLUMNS)
    assert tuple(table.schema_arrow.names) == native_descriptors.OPENSIM_ID_SAMPLE_COLUMNS
    table.close()

    model = json.loads((native_dir / "model.json").read_bytes())
    assert model["schema"] == native_descriptors.MODEL_SCHEMA
    assert model["model_sha256"] == contract.MODEL_SHA256
    assert [body["name"] for body in model["bodies"]] == list(fixture.BODY_NAMES)
    assert [marker["name"] for marker in model["markers"]] == list(fixture.MARKER_NAMES)
    assert [coordinate["name"] for coordinate in model["coordinates"]] == list(
        fixture.COORDINATE_NAMES
    )

    derived = derive_run(fixture_case.workspace, fixture_case.run_id)
    assert derived.manifest.outcome is RunOutcome.SUCCEEDED
    read = read_run(fixture_case.workspace, fixture_case.run_id, with_series=True)
    assert read.status == "verified", read.reasons
    assert read.series is not None
    assert [column.quantity_id for column in read.series.columns] == list(
        opensim_inverse_dynamics.PUBLISHED_QUANTITY_IDS
    )
    assert len(read.verification) == 9
    assert all(item["status"] == "pass" for item in read.verification)
    assert {item["check_id"] for item in read.verification} == {
        "time-grid",
        "canonical-roundtrip",
        "canonical-sign-oracle",
        "differentiation-speed-oracle",
        "differentiation-acceleration-oracle",
        "synchronization-oracle",
        "multibody-moment-oracle",
        "residual-column-oracle",
        "kinetic-energy-oracle",
    }
    metrics = {item["metric_id"]: item for item in read.assessment["metrics"]}
    assert metrics["m.opensim.id-moment-residual.maximum"]["status"] == "pass"
    assert metrics["m.opensim.id-hip-flexion-moment.maximum"]["status"] == "reported"
    assert metrics["m.opensim.id-total-kinetic-energy.maximum"]["status"] == "reported"
    assert read.catalogue["rows"] == fixture.ROWS
    assert len(read.catalogue["columns"]) == 15
    knee_moment = read.series.values("q.opensim.id-knee-flexion-moment")
    native_knee = _native_column(samples_bytes, "joint.knee_flexion.moment")
    for canonical, native_value in zip(knee_moment, native_knee, strict=True):
        assert abs(canonical + native_value) <= 1e-12
    force_y = read.series.values("q.opensim.id-ground-reaction-force-y")
    assert force_y[0] == pytest.approx(fixture.external_load(0.0)["force_y"])
    cop_x = _native_column(samples_bytes, "external_cop.x")
    assert cop_x[0] == pytest.approx(fixture.external_load(0.0)["cop_x"] + expected_offset)

    from dynamisbench.api.runs import OpenSimInverseDynamicsRunResponse
    from dynamisbench.pipeline.service import LocalRunService

    service = LocalRunService()
    try:
        view = service.inverse_dynamics_view(fixture_case.workspace, fixture_case.run_id)
        assert view["status"] == "verified"
        assert view["rows"] == fixture.ROWS
        assert len(view["channels"]) == 15
        assert len(view["series"]) == 65
        assert [item["quantity_id"] for item in view["channels"]] == list(
            opensim_inverse_dynamics.PUBLISHED_QUANTITY_IDS
        )
        assert view["model"]["engine_version"] == contract.ENGINE_VERSION
        assert view["kinematics"]["native_angle_unit"] == "rad"
        assert view["external_loads"]["applied_cop_offset_x_m"] == expected_offset
        assert view["differentiation"]["method"] == fixture.DIFFERENTIATION_METHOD
        assert view["summary"]["moment_residual_max_nm"] == record["moment_residual_max_nm"]
        assert view["configuration"] == {"f.opensim.id-cop-offset-x": expected_offset}
        OpenSimInverseDynamicsRunResponse(**view)
        runs = service.runs(fixture_case.workspace)["runs"]
        entry = next(item for item in runs if item["run_id"] == fixture_case.run_id)
        assert entry["realization_id"] == pins.REALIZATION_ID
        assert entry["status"] == "verified"
    finally:
        service.close()


def _native_column(samples_bytes: bytes, column: str) -> tuple[float, ...]:
    from dynamisbench.normalization.canonical import read_native_columns

    return read_native_columns(samples_bytes, columns=("t", column)).columns[column]


@pytest.mark.parametrize(
    "asset_path",
    [
        pins.MODEL_SOURCE_PATH,
        pins.KINEMATICS_SOURCE_PATH,
        pins.EXTERNAL_LOADS_SOURCE_PATH,
        pins.EXTERNAL_LOADS_XML_SOURCE_PATH,
        pins.METADATA_SOURCE_PATH,
    ],
)
def test_preflight_refuses_a_changed_fixture_asset(tmp_path: Path, asset_path: str) -> None:
    fixture_case, admission, _, _ = support.opensim_id_setup(tmp_path)
    target = fixture_case.workspace.source_root.joinpath(*asset_path.split("/"))
    if asset_path == pins.METADATA_SOURCE_PATH:
        target.write_bytes(
            target.read_bytes().replace(b"synthetic-subject-id-1", b"synthetic-subject-id-2", 1)
        )
    else:
        target.write_bytes(target.read_bytes() + b"\n")
    refused = preflight_run(
        fixture_case.run_id,
        fixture_case.run,
        realization=fixture_case.realization,
        environment=fixture_case.environment,
        manifest=admission.manifest,
        workspace=fixture_case.workspace,
    )
    assert refused.ready is False
    assert refused.report.refusals
