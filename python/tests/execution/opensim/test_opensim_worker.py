"""Real OpenSim 4.6 worker, engine, native harvest and derived evidence tests."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from dynamisbench.adapters.opensim import (
    contract,
    dependencies,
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
from dynamisbench.pipeline import opensim
from dynamisbench.pipeline.derivation import derive_run
from dynamisbench.pipeline.reading import read_run
from dynamisbench.workspace import PersistenceClass
from tests.execution.opensim import support


def test_worker_identity_is_clean_pinned_and_complete() -> None:
    payload = support.worker_identity()
    assert payload["schema"] == pins.IMPLEMENTATION_IDENTITY_SCHEMA
    assert payload["adapter_id"] == pins.ADAPTER_ID
    assert payload["adapter_version"] == pins.ADAPTER_VERSION
    assert payload["engine"] == contract.ENGINE
    assert payload["engine_version"] == contract.ENGINE_VERSION
    assert payload["protocol_version"] == 1
    assert payload["capabilities"] == ["analysis"]
    assert payload["model_sha256"] == contract.MODEL_SHA256
    assert payload["asset_sha256"] == {
        "model": contract.MODEL_SHA256,
        "static_markers": contract.STATIC_TRC_SHA256,
        "ik_markers": contract.IK_TRC_SHA256,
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
    assert set(manifest) == set(pins.ADAPTER_SOURCE_FILES)
    digest = hashlib.sha256(
        canonical_semantic_bytes(
            {key: value for key, value in payload.items() if key != "implementation_digest"}
        )
    ).hexdigest()
    assert digest == payload["implementation_digest"]


def test_native_stdout_silencing_redirects_to_stderr_without_opening_a_device_path() -> None:
    payload = support.run_worker_code(
        """
import json, os
from dynamisbench.adapters.opensim import engine

calls = []
real_dup, real_dup2 = os.dup, os.dup2
saved_fd = None

def forbidden_open(*args, **kwargs):
    calls.append(["open", str(args[0] if args else "")])
    raise PermissionError("no device path may be opened")

def spy_dup(fd):
    global saved_fd
    calls.append(["dup", fd])
    saved_fd = real_dup(fd)
    return saved_fd

def spy_dup2(source, target):
    calls.append(["dup2", source, target])
    return real_dup2(source, target)

os.open = forbidden_open
os.dup = spy_dup
os.dup2 = spy_dup2
with engine._silent_native_stdout():
    pass
print(json.dumps({"calls": calls, "saved": saved_fd}))
"""
    )
    assert payload["calls"] == [
        ["dup", 1],
        ["dup2", 2, 1],
        ["dup2", payload["saved"], 1],
    ]


def test_worker_rejects_unknown_arguments() -> None:
    completed = support.run_worker(("--not-a-mode",), timeout_s=120)
    assert completed.returncode == 2
    assert completed.stdout == b""


def test_engine_regenerates_the_pinned_assets_and_recovers_scaling_and_ik() -> None:
    payload = support.run_worker_code(
        """
import json, tempfile
from pathlib import Path
from dynamisbench.adapters.opensim import contract, engine, fixture, native_descriptors, worker

assets = engine.generate_assets(Path(tempfile.mkdtemp()))
expected = {
    fixture.MODEL_FILE: contract.model_bytes(),
    fixture.STATIC_TRC_FILE: contract.asset_bytes(contract.STATIC_TRC_ASSET_PATH),
    fixture.IK_TRC_FILE: contract.asset_bytes(contract.IK_TRC_ASSET_PATH),
    fixture.METADATA_FILE: contract.asset_bytes(contract.METADATA_ASSET_PATH),
}
regenerated_equal = {name: assets[name] == expected[name] for name in expected}
result = engine.run_scaling_ik(
    model_bytes=assets[fixture.MODEL_FILE],
    assets=assets,
    ik_accuracy=1e-5,
    hip_marker_weight=1.0,
    scratch=Path(tempfile.mkdtemp()),
)
coord_error = 0.0
for i, t in enumerate(fixture.TIMES_S):
    truth = fixture.true_coordinates(t)
    for name, value in truth.items():
        coord_error = max(coord_error, abs(result.columns[f"coordinate.{name}.angle"][i] - value))
print(json.dumps({
    "version": engine.opensim_version(),
    "regenerated_equal": regenerated_equal,
    "rows": result.rows,
    "columns": list(result.columns),
    "scale_factors": {k: list(v) for k, v in result.scale_factors.items()},
    "max_scale_factor_error": result.max_scale_factor_error,
    "max_scaling_pair_error_m": result.max_scaling_pair_error_m,
    "max_marker_rms_m": result.max_marker_rms_m,
    "max_marker_max_m": result.max_marker_max_m,
    "native_unit": result.native_mot_angle_unit,
    "coord_error": coord_error,
}))
"""
    )
    assert payload["version"] == contract.ENGINE_VERSION
    assert payload["regenerated_equal"] == {
        fixture.MODEL_FILE: True,
        fixture.STATIC_TRC_FILE: True,
        fixture.IK_TRC_FILE: True,
        fixture.METADATA_FILE: True,
    }
    assert payload["rows"] == fixture.ROWS
    assert tuple(payload["columns"]) == native_descriptors.OPENSIM_SAMPLE_COLUMNS
    assert payload["scale_factors"] == {
        "thigh": [1.1, 1.1, 1.1],
        "shank": [1.06, 1.06, 1.06],
        "foot": [0.95, 0.95, 0.95],
    }
    assert payload["max_scale_factor_error"] < 1e-6
    assert payload["max_scaling_pair_error_m"] < 1e-3
    assert 0.0 <= payload["max_marker_rms_m"] <= 0.01
    assert 0.0 <= payload["max_marker_max_m"] <= 0.02
    assert payload["native_unit"] == "deg"
    assert payload["coord_error"] < 1e-3


def test_engine_produces_a_valid_failing_fit_example_and_refuses_invalid_datasets() -> None:
    payload = support.run_worker_code(
        """
import json, tempfile
from pathlib import Path
from dynamisbench.adapters.opensim import contract, engine, fixture, trc, worker

def run(assets):
    try:
        result = engine.run_scaling_ik(
            model_bytes=assets[fixture.MODEL_FILE],
            assets=assets,
            ik_accuracy=1e-5,
            hip_marker_weight=1.0,
            scratch=Path(tempfile.mkdtemp()),
        )
    except Exception as error:
        return {"error": type(error).__name__, "message": str(error)[:200]}
    return {
        "max_rms": result.max_marker_rms_m,
        "max_max": result.max_marker_max_m,
        "checks": {c["criterion_id"]: c["status"] for c in worker._checks(result)},
    }

base = {
    fixture.MODEL_FILE: contract.model_bytes(),
    fixture.STATIC_TRC_FILE: contract.asset_bytes(contract.STATIC_TRC_ASSET_PATH),
    fixture.IK_TRC_FILE: contract.asset_bytes(contract.IK_TRC_ASSET_PATH),
    fixture.METADATA_FILE: contract.asset_bytes(contract.METADATA_ASSET_PATH),
}

trial = trc.parse_trc(base[fixture.IK_TRC_FILE], expected_markers=fixture.MARKER_NAMES)
perturbed_frames = []
for frame in trial.frames:
    copy = {name: list(point) for name, point in frame.items()}
    copy["toe"][0] += 0.06
    perturbed_frames.append({name: tuple(point) for name, point in copy.items()})
perturbed = {
    **base,
    fixture.IK_TRC_FILE: trc.write_trc_bytes(
        filename=fixture.IK_TRC_FILE,
        times=trial.times,
        frames=perturbed_frames,
        marker_names=fixture.MARKER_NAMES,
    ),
}

trial_text = base[fixture.IK_TRC_FILE].decode("utf-8")
missing_marker = trial_text.replace("\\thip\\t", "\\thip_extra\\t", 1).encode("utf-8")
wrong_units = trial_text.replace(
    "\\tm\\t100.000000\\t1\\t201", "\\tmm\\t100.000000\\t1\\t201", 1
).encode("utf-8")
bad_model = base[fixture.MODEL_FILE].replace(
    b'<Model name="planar_leg">',
    b'<Model name="planar_leg"><Thelen2003Muscle name="unsupported"/>',
    1,
)
print(json.dumps({
    "perturbed": run(perturbed),
    "missing_marker": run({**base, fixture.IK_TRC_FILE: missing_marker}),
    "wrong_units": run({**base, fixture.IK_TRC_FILE: wrong_units}),
    "bad_model": run({**base, fixture.MODEL_FILE: bad_model}),
}))
""",
        timeout_s=900,
    )
    assert payload["perturbed"]["max_max"] > 0.02
    assert payload["perturbed"]["checks"]["opensim.ik.marker-max"] == "fail"
    assert payload["perturbed"]["checks"]["opensim.ik.marker-rms"] in {"pass", "fail"}
    assert "error" in payload["missing_marker"]
    assert "error" in payload["wrong_units"]
    assert "error" in payload["bad_model"]


@pytest.mark.parametrize("case_id", ["nominal", "high-ik-accuracy"])
def test_unprotected_worker_produces_verified_native_derived_and_readable_evidence(
    tmp_path: Path, case_id: str
) -> None:
    values = (
        None
        if case_id == "nominal"
        else {str(key): float(item) for key, item in opensim.STUDY_PRESETS[case_id].items()}
    )
    expected_accuracy = 1e-5 if values is None else values["f.opensim.ik-accuracy"]
    fixture_case, admission, native, identity = support.opensim_setup(tmp_path, values=values)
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
    assert result.seal_outcome is RunOutcome.SUCCEEDED
    # The unprotected diagnostic route leaves the supervisor-composed input view to the
    # caller; compose the same CAS-backed view so the derivation link can be exercised here.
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
    assert record["configuration"] == {
        "ik_accuracy": expected_accuracy,
        "hip_marker_weight": 1.0,
    }
    assert record["ik"]["accuracy"] == expected_accuracy
    assert all(check["status"] == "pass" for check in record["checks"])
    assert {check["criterion_id"] for check in record["checks"]} == {
        "opensim.scaling.scale-factor-error",
        "opensim.scaling.marker-pair-error",
        "opensim.ik.marker-rms",
        "opensim.ik.marker-max",
    }
    samples_bytes = (native_dir / "samples.parquet").read_bytes()
    assert record["trajectory_sha256"] == hashlib.sha256(samples_bytes).hexdigest()
    table = pq.ParquetFile(native_dir / "samples.parquet")
    assert table.metadata.num_rows == fixture.ROWS
    assert table.metadata.num_columns == len(native_descriptors.OPENSIM_SAMPLE_COLUMNS)
    assert tuple(table.schema_arrow.names) == native_descriptors.OPENSIM_SAMPLE_COLUMNS
    table.close()

    model = json.loads((native_dir / "model.json").read_bytes())
    assert model["schema"] == "dynamisbench.opensim.scaling-ik.model/1"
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
        (
            "q.opensim.hip-flexion",
            "q.opensim.knee-flexion",
            "q.opensim.ankle-dorsiflexion",
            "q.opensim.ik-marker-error-rms",
            "q.opensim.ik-marker-error-max",
        )
    )
    assert all(column.values for column in read.series.columns)
    # Canonical knee flexion is the negated native OpenSim coordinate.
    knee_native = read_native_column(samples_bytes, "coordinate.knee_flexion.angle")
    assert all(
        abs(canonical + native) <= 1e-12
        for canonical, native in zip(
            read.series.values("q.opensim.knee-flexion"), knee_native, strict=True
        )
    )
    assert [item["status"] for item in read.verification] == ["pass"] * 6
    assert {item["check_id"] for item in read.verification} == {
        "time-grid",
        "canonical-roundtrip",
        "angle-sign-oracle",
        "marker-residual-oracle",
        "scaling-oracle",
        "fit-summary-oracle",
    }
    metrics = {item["metric_id"]: item for item in read.assessment["metrics"]}
    assert metrics["m.opensim.ik-marker-rms.maximum"]["status"] == "pass"
    assert metrics["m.opensim.ik-marker-max.maximum"]["status"] == "pass"
    assert metrics["m.opensim.knee-flexion.maximum"]["status"] == "reported"
    assert metrics["m.opensim.hip-flexion.maximum"]["status"] == "reported"
    assert len(read.catalogue["columns"]) == 5
    assert read.catalogue["rows"] == fixture.ROWS

    from dynamisbench.pipeline.service import LocalRunService

    service = LocalRunService()
    try:
        view = service.opensim_view(fixture_case.workspace, fixture_case.run_id)
        assert view["status"] == "verified"
        assert view["rows"] == fixture.ROWS
        assert [item["quantity_id"] for item in view["channels"]] == [
            "q.opensim.hip-flexion",
            "q.opensim.knee-flexion",
            "q.opensim.ankle-dorsiflexion",
            "q.opensim.ik-marker-error-rms",
            "q.opensim.ik-marker-error-max",
        ]
        assert len(view["series"]) == 67
        assert view["model"]["engine_version"] == contract.ENGINE_VERSION
        assert view["scaling"]["scale_factors"]["thigh"] == [1.1, 1.1, 1.1]
        assert view["ik"]["accuracy"] == expected_accuracy
        from dynamisbench.api.runs import OpenSimRunResponse

        OpenSimRunResponse(**view)
        runs = service.runs(fixture_case.workspace)["runs"]
        entry = next(item for item in runs if item["run_id"] == fixture_case.run_id)
        assert entry["realization_id"] == pins.REALIZATION_ID
        assert entry["status"] == "verified"
    finally:
        service.close()


def read_native_column(samples_bytes: bytes, column: str) -> tuple[float, ...]:
    from dynamisbench.normalization.canonical import read_native_columns

    return read_native_columns(samples_bytes, columns=("t", column)).columns[column]


def test_preflight_refuses_a_changed_fixture_asset(tmp_path: Path) -> None:
    fixture_case, admission, _, _ = support.opensim_setup(tmp_path)
    target = fixture_case.workspace.source_root / pins.IK_TRC_SOURCE_PATH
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
