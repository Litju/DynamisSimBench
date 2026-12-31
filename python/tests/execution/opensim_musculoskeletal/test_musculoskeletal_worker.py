"""Real OpenSim 4.6 musculoskeletal worker, engine, native and derived evidence tests."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from dynamisbench.adapters.opensim import dependencies
from dynamisbench.adapters.opensim.musculoskeletal import (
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
from dynamisbench.pipeline import opensim_musculoskeletal
from dynamisbench.pipeline.derivation import derive_run
from dynamisbench.pipeline.reading import read_run
from dynamisbench.workspace import PersistenceClass
from tests.execution.opensim_musculoskeletal import support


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
    assert manifest["assets/planar_leg_muscles.osim"] == contract.MODEL_SHA256
    assert manifest["assets/ms_kinematics.mot"] == contract.KINEMATICS_SHA256
    assert manifest["assets/ms_external_loads.mot"] == contract.EXTERNAL_LOADS_SHA256
    assert manifest["assets/ms_external_loads.xml"] == contract.EXTERNAL_LOADS_XML_SHA256
    assert manifest["assets/ms_subject_metadata.json"] == contract.METADATA_SHA256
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


def test_engine_regenerates_pinned_assets_qualifies_presets_and_refuses_negative_cases() -> None:
    payload = support.run_worker_code(
        """
import json, tempfile
from pathlib import Path
from dynamisbench.adapters.opensim.musculoskeletal import analytic, contract, engine, fixture
from dynamisbench.identity import canonical_semantic_bytes

base = engine.generate_assets(Path(tempfile.mkdtemp()))
pinned = {
    fixture.MODEL_FILE: contract.model_bytes(),
    fixture.KINEMATICS_FILE: contract.asset_bytes(contract.KINEMATICS_ASSET_PATH),
    fixture.EXTERNAL_LOADS_FILE: contract.asset_bytes(contract.EXTERNAL_LOADS_ASSET_PATH),
    fixture.EXTERNAL_LOADS_XML_FILE: contract.asset_bytes(contract.EXTERNAL_LOADS_XML_ASSET_PATH),
    fixture.METADATA_FILE: contract.asset_bytes(contract.METADATA_ASSET_PATH),
}
generated_equal = {name: base[name] == pinned[name] for name in pinned}
xml_text = base[fixture.EXTERNAL_LOADS_XML_FILE].decode("utf-8")
kin_text = base[fixture.KINEMATICS_FILE].decode("utf-8")
load_text = base[fixture.EXTERNAL_LOADS_FILE].decode("utf-8")

def first_row(text):
    lines = text.splitlines()
    index = next(i for i, line in enumerate(lines) if line.startswith("0.000000"))
    return lines, index, lines[index].split()

lines, index, tokens = first_row(kin_text)
tokens[1] = "nan"
nan_kinematics = "\\n".join(lines[:index] + ["\\t".join(tokens)] + lines[index + 1 :]).encode()
lines, index, tokens = first_row(load_text)
tokens[0] = "0.010100"
desync_loads = "\\n".join(lines[:index] + ["\\t".join(tokens)] + lines[index + 1 :]).encode()
lines, index, tokens = first_row(load_text)
tokens[1] = "nan"
nan_loads = "\\n".join(lines[:index] + ["\\t".join(tokens)] + lines[index + 1 :]).encode()
bad_xml_body = xml_text.replace("<applied_to_body>foot<", "<applied_to_body>shank<").encode()
bad_model = base[fixture.MODEL_FILE].replace(b"<mass>8</mass>", b"<mass>9</mass>", 1)
missing_loads = {key: value for key, value in base.items() if key != fixture.EXTERNAL_LOADS_FILE}
extra_asset = {**base, "extra.txt": b"x"}

def run(assets=None, exponent=2.0, reserve=20.0):
    assets = base if assets is None else assets
    try:
        result = engine.run_musculoskeletal(
            model_bytes=base[fixture.MODEL_FILE],
            assets=assets,
            activation_exponent=exponent,
            reserve_optimal_force_nm=reserve,
            scratch=Path(tempfile.mkdtemp()),
        )
    except Exception as error:
        return {"error": type(error).__name__, "message": str(error)[:160]}
    return {
        "rows": result.rows,
        "columns": len(result.columns),
        "match": tuple(result.columns) == engine._ANALYSIS_COLUMNS,
        "moment_balance": result.summary["moment_balance_residual_max_nm"],
        "kkt": result.summary["kkt_optimality_residual_max"],
        "joint_force_residual": result.summary["joint_reaction_force_residual_max_n"],
        "joint_moment_residual": result.summary["joint_reaction_moment_residual_max_nm"],
        "geometry": result.summary["muscle_geometry_residual_max_m"],
        "net_moment": result.summary["net_moment_oracle_residual_max_nm"],
        "force_consistency": result.summary["muscle_force_consistency_residual_max_n"],
        "reserve_fraction": result.summary["reserve_fraction_max"],
        "peak_force": result.summary["peak_muscle_force_n"],
        "knee_extensor": list(result.columns["muscle.knee_extensor.force"]),
        "activation_peak": result.summary["peak_activation"],
        "methods": result.applied_activation_exponent,
        "reserve": result.applied_reserve_optimal_force_nm,
    }

nominal = run()
high_exponent = run(exponent=3.0)
low_exponent = run(exponent=1.75)
limited_reserves = run(reserve=5.0)
amplified_reserves = run(reserve=35.0)
# monkeypatch the independent KKT oracle to force a nonconvergence guard refusal
original_kkt = analytic.kkt_residual
analytic.kkt_residual = lambda *args, **kwargs: 1.0
forced_nonconvergence = run()
analytic.kkt_residual = original_kkt
# monkeypatch the moment balance oracle to force a balance refusal
original_balance = analytic.moment_balance_residual
analytic.moment_balance_residual = lambda *args, **kwargs: 1.0
forced_balance = run()
analytic.moment_balance_residual = original_balance
# Cap the real OpenSim optimizer at one iteration so it returns an unconverged iterate.
original_iterations = fixture.MAXIMUM_ITERATIONS
fixture.MAXIMUM_ITERATIONS = 1
real_assets = {
    **base,
    fixture.METADATA_FILE: canonical_semantic_bytes(fixture.metadata_object()),
}
real_nonconvergence = run(real_assets)
fixture.MAXIMUM_ITERATIONS = original_iterations

print(json.dumps({
    "version": engine.opensim_version(),
    "generated_equal": generated_equal,
    "asset_count": len(base),
    "nominal": nominal,
    "high_exponent": high_exponent,
    "low_exponent": low_exponent,
    "limited_reserves": limited_reserves,
    "amplified_reserves": amplified_reserves,
    "nan_kinematics": run({**base, fixture.KINEMATICS_FILE: nan_kinematics}),
    "desync_loads": run({**base, fixture.EXTERNAL_LOADS_FILE: desync_loads}),
    "nan_loads": run({**base, fixture.EXTERNAL_LOADS_FILE: nan_loads}),
    "bad_xml_body": run({**base, fixture.EXTERNAL_LOADS_XML_FILE: bad_xml_body}),
    "bad_model": run({**base, fixture.MODEL_FILE: bad_model}),
    "missing_loads": run(missing_loads),
    "extra_asset": run(extra_asset),
    "bad_exponent": run(exponent=1.0),
    "bad_exponent_low": run(exponent=1.7),
    "bad_exponent_high": run(exponent=4.0),
    "bad_reserve": run(reserve=1.0),
    "bad_reserve_high": run(reserve=36.0),
    "forced_nonconvergence": forced_nonconvergence,
    "forced_balance": forced_balance,
    "real_nonconvergence": real_nonconvergence,
    "mutated_model_bytes": run({**base, fixture.MODEL_FILE: base[fixture.MODEL_FILE] + b"\\n"}),
}, sort_keys=True))
""",
        timeout_s=600,
    )
    assert payload["version"] == "4.6.0"
    assert payload["asset_count"] == 5
    assert all(payload["generated_equal"].values())
    nominal = payload["nominal"]
    assert nominal["rows"] == fixture.ROWS
    assert nominal["columns"] == len(native_descriptors.OPENSIM_MS_SAMPLE_COLUMNS)
    assert nominal["match"] is True
    assert nominal["moment_balance"] <= 5e-3
    assert nominal["kkt"] <= 5e-3
    assert nominal["joint_force_residual"] <= 5e-3
    assert nominal["joint_moment_residual"] <= 5e-3
    assert nominal["geometry"] <= 1e-6
    assert nominal["net_moment"] <= 1e-6
    assert nominal["force_consistency"] <= 0.05
    assert nominal["methods"] == 2.0 and nominal["reserve"] == 20.0
    for key in ("high_exponent", "low_exponent", "limited_reserves", "amplified_reserves"):
        preset = payload[key]
        assert "error" not in preset, (key, preset)
        assert preset["rows"] == fixture.ROWS
        assert preset["moment_balance"] <= 5e-3
        assert preset["kkt"] <= 5e-3
        assert preset["joint_force_residual"] <= 5e-3
        assert preset["joint_moment_residual"] <= 5e-3
    assert payload["high_exponent"]["methods"] == 3.0
    assert payload["low_exponent"]["methods"] == 1.75
    assert payload["limited_reserves"]["reserve"] == 5.0
    assert payload["amplified_reserves"]["reserve"] == 35.0
    # Recruitment depends on the declared objective and reserve capacity even though every
    # preset satisfies the same moment balance: estimated forces are not unique physiology.
    assert payload["high_exponent"]["knee_extensor"] != nominal["knee_extensor"]
    assert payload["low_exponent"]["knee_extensor"] != nominal["knee_extensor"]
    assert payload["limited_reserves"]["peak_force"] != nominal["peak_force"]
    amplified_fraction = payload["amplified_reserves"]["reserve_fraction"]
    limited_fraction = payload["limited_reserves"]["reserve_fraction"]
    assert amplified_fraction >= limited_fraction
    for key in (
        "nan_kinematics",
        "desync_loads",
        "nan_loads",
        "bad_xml_body",
        "bad_model",
        "missing_loads",
        "extra_asset",
        "bad_exponent",
        "bad_exponent_low",
        "bad_exponent_high",
        "bad_reserve",
        "bad_reserve_high",
        "mutated_model_bytes",
    ):
        assert "error" in payload[key], (key, payload[key])
    # The nonconvergence guard refuses; no forced solution is returned.
    assert "error" in payload["forced_nonconvergence"]
    assert "did not converge" in payload["forced_nonconvergence"]["message"]
    assert "error" in payload["forced_balance"]
    assert "did not converge" in payload["forced_balance"]["message"]
    # A real one-iteration OpenSim optimizer call is refused by the residual guard.
    assert "error" in payload["real_nonconvergence"]
    assert "did not converge" in payload["real_nonconvergence"]["message"]


def _native_column(samples_bytes: bytes, column: str) -> tuple[float, ...]:
    from dynamisbench.normalization.canonical import read_native_columns

    return read_native_columns(samples_bytes, columns=("t", column)).columns[column]


@pytest.mark.parametrize(
    "case_id",
    ["nominal", "low-activation-exponent", "limited-reserves"],
)
def test_unprotected_worker_produces_verified_native_derived_and_readable_evidence(
    tmp_path: Path, case_id: str
) -> None:
    values = (
        None
        if case_id == "nominal"
        else {
            str(key): float(item)
            for key, item in opensim_musculoskeletal.STUDY_PRESETS[case_id].items()
        }
    )
    expected_config = {
        "activation_exponent": 2.0,
        "reserve_optimal_force_nm": 20.0,
    }
    if values is not None:
        for key, item in values.items():
            if key == "f.opensim.ms-activation-exponent":
                expected_config["activation_exponent"] = item
            if key == "f.opensim.ms-reserve-optimal-force":
                expected_config["reserve_optimal_force_nm"] = item
    fixture_case, admission, native, identity = support.musculoskeletal_setup(
        tmp_path, values=values
    )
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
    assert record["configuration"] == expected_config
    assert record["source_asset_sha256"] == {
        "model": contract.MODEL_SHA256,
        "kinematics": contract.KINEMATICS_SHA256,
        "external_loads": contract.EXTERNAL_LOADS_SHA256,
        "external_loads_xml": contract.EXTERNAL_LOADS_XML_SHA256,
        "subject_metadata": contract.METADATA_SHA256,
    }
    assert record["kinematics"]["native_angle_unit"] == "rad"
    assert record["kinematics"]["angles_converted_to_radians"] is False
    assert record["external_loads"]["applied_to_body"] == "foot"
    assert record["differentiation"]["method"] == fixture.DIFFERENTIATION_METHOD
    assert record["calibration"]["transform"] == "identity"
    assert record["methods"]["muscle_force_estimation"]["method_id"] == (
        "opensim.static-optimization.muscle-force"
    )
    assert record["methods"]["muscle_force_estimation"]["method_version"] == "1.0.0"
    assert record["methods"]["muscle_activation_analysis"]["method_id"] == (
        "opensim.muscle-analysis.activation"
    )
    assert record["methods"]["joint_reaction_analysis"]["method_id"] == (
        "opensim.joint-reaction.modeled"
    )
    assert record["recruitment"]["activation_exponent"] == expected_config["activation_exponent"]
    assert (
        record["recruitment"]["reserve_optimal_force_nm"]
        == (expected_config["reserve_optimal_force_nm"])
    )
    assert record["recruitment"]["moment_arm_rank"] == 3
    assert record["recruitment"]["nullspace_dimension"] == 5
    assert "identifiability" in record["recruitment"]
    assert all(check["status"] == "pass" for check in record["checks"])
    assert {check["criterion_id"] for check in record["checks"]} == {
        "opensim.ms.moment-balance-residual",
        "opensim.ms.muscle-force-consistency",
        "opensim.ms.kkt-optimality-residual",
        "opensim.ms.muscle-geometry-residual",
        "opensim.ms.net-moment-oracle-residual",
        "opensim.ms.joint-reaction-force-residual",
        "opensim.ms.joint-reaction-moment-residual",
        "opensim.ms.synchronization-time-error",
        "opensim.ms.control-bound-violation",
    }
    summary = record["summary"]
    assert summary["moment_balance_residual_max_nm"] <= 5e-3
    assert summary["kkt_optimality_residual_max"] <= 5e-3
    assert summary["muscle_force_consistency_residual_max_n"] <= 0.05
    assert summary["muscle_geometry_residual_max_m"] <= 1e-6
    assert summary["joint_reaction_force_residual_max_n"] <= 5e-3
    assert summary["joint_reaction_moment_residual_max_nm"] <= 5e-3
    assert summary["net_moment_oracle_residual_max_nm"] <= 1e-6
    assert summary["control_bound_violation_max"] == 0.0
    assert "estimated" in record["claim"]
    assert "not measured" in record["claim"]

    samples_bytes = (native_dir / "samples.parquet").read_bytes()
    assert record["trajectory_sha256"] == hashlib.sha256(samples_bytes).hexdigest()
    table = pq.ParquetFile(native_dir / "samples.parquet")
    assert table.metadata.num_rows == fixture.ROWS
    assert table.metadata.num_columns == len(native_descriptors.OPENSIM_MS_SAMPLE_COLUMNS)
    assert tuple(table.schema_arrow.names) == native_descriptors.OPENSIM_MS_SAMPLE_COLUMNS
    table.close()

    model = json.loads((native_dir / "model.json").read_bytes())
    assert model["schema"] == native_descriptors.MODEL_SCHEMA
    assert model["model_sha256"] == contract.MODEL_SHA256
    assert [body["name"] for body in model["bodies"]] == list(fixture.BODY_NAMES)
    assert [marker["name"] for marker in model["markers"]] == list(fixture.MARKER_NAMES)
    assert [coordinate["name"] for coordinate in model["coordinates"]] == list(
        fixture.COORDINATE_NAMES
    )
    assert [muscle["name"] for muscle in model["muscles"]] == list(fixture.MUSCLE_NAMES)
    assert all(len(muscle["path_points"]) == 2 for muscle in model["muscles"])
    assert [reserve["name"] for reserve in model["reserves"]] == list(fixture.RESERVE_NAMES)
    assert "model estimates" in model["claims"]["estimated_vs_measured"]
    assert "none is a measured force" in model["claims"]["estimated_vs_measured"]

    derived = derive_run(fixture_case.workspace, fixture_case.run_id)
    assert derived.manifest.outcome is RunOutcome.SUCCEEDED
    read = read_run(fixture_case.workspace, fixture_case.run_id, with_series=True)
    assert read.status == "verified", read.reasons
    assert read.series is not None
    assert [column.quantity_id for column in read.series.columns] == list(
        opensim_musculoskeletal.PUBLISHED_QUANTITY_IDS
    )
    assert len(read.verification) == 10
    assert all(item["status"] == "pass" for item in read.verification)
    assert {item["check_id"] for item in read.verification} == {
        "time-grid",
        "canonical-roundtrip",
        "canonical-sign-oracle",
        "muscle-geometry-oracle",
        "muscle-force-oracle",
        "recruitment-kkt-oracle",
        "multibody-net-moment-oracle",
        "joint-reaction-oracle",
        "synchronization-oracle",
        "recruitment-identifiability",
    }
    metrics = {item["metric_id"]: item for item in read.assessment["metrics"]}
    assert metrics["m.opensim.ms-moment-balance-residual.maximum"]["status"] == "pass"
    assert metrics["m.opensim.ms-kkt-optimality-residual.maximum"]["status"] == "pass"
    assert metrics["m.opensim.ms-joint-reaction-force-residual.maximum"]["status"] == "pass"
    assert metrics["m.opensim.ms-hip-joint-reaction-fy.maximum"]["status"] == "reported"
    assert read.catalogue["rows"] == fixture.ROWS
    assert len(read.catalogue["columns"]) == len(opensim_musculoskeletal.PUBLISHED_QUANTITY_IDS)
    assert read.catalogue["identifiability"]
    assert "calibration_vs_validation" in read.catalogue
    knee_moment = read.series.values("q.opensim.ms-knee-net-moment")
    native_knee = _native_column(samples_bytes, "joint.knee_flexion.net_moment")
    for canonical, native_value in zip(knee_moment, native_knee, strict=True):
        assert abs(canonical + native_value) <= 1e-12
    force_y = read.series.values("q.opensim.ms-ankle-joint-reaction-fy")
    assert max(force_y) < 0.0
    # Distinct quantities: estimated knee extensor force is not the knee net moment.
    extensor_force = read.series.values("q.opensim.ms-muscle-knee-extensor-force")
    assert max(abs(value) for value in extensor_force) > 10.0
    assert max(abs(value) for value in knee_moment) > 5.0

    from dynamisbench.api.runs import OpenSimMusculoskeletalRunResponse
    from dynamisbench.pipeline.service import LocalRunService

    service = LocalRunService()
    try:
        view = service.musculoskeletal_view(fixture_case.workspace, fixture_case.run_id)
        assert view["status"] == "verified"
        assert view["rows"] == fixture.ROWS
        assert len(view["channels"]) == len(opensim_musculoskeletal.PUBLISHED_QUANTITY_IDS)
        assert len(view["series"]) == len(native_descriptors.OPENSIM_MS_SAMPLE_COLUMNS) - 1
        assert [item["quantity_id"] for item in view["channels"]] == list(
            opensim_musculoskeletal.PUBLISHED_QUANTITY_IDS
        )
        assert view["model"]["engine_version"] == contract.ENGINE_VERSION
        assert view["kinematics"]["native_angle_unit"] == "rad"
        assert view["differentiation"]["method"] == fixture.DIFFERENTIATION_METHOD
        assert (
            view["summary"]["moment_balance_residual_max_nm"]
            == (summary["moment_balance_residual_max_nm"])
        )
        assert view["configuration"] == {
            "f.opensim.ms-activation-exponent": expected_config["activation_exponent"],
            "f.opensim.ms-reserve-optimal-force": expected_config["reserve_optimal_force_nm"],
        }
        assert view["methods"]["muscle_force_estimation"]["method_version"] == "1.0.0"
        assert view["recruitment"]["moment_arm_rank"] == 3
        OpenSimMusculoskeletalRunResponse(**view)
        runs = service.runs(fixture_case.workspace)["runs"]
        entry = next(item for item in runs if item["run_id"] == fixture_case.run_id)
        assert entry["realization_id"] == pins.REALIZATION_ID
        assert entry["status"] == "verified"
    finally:
        service.close()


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
    fixture_case, admission, _, _ = support.musculoskeletal_setup(tmp_path)
    target = fixture_case.workspace.source_root.joinpath(*asset_path.split("/"))
    if asset_path == pins.METADATA_SOURCE_PATH:
        target.write_bytes(
            target.read_bytes().replace(
                b"synthetic-musculoskeletal-subject-1",
                b"synthetic-musculoskeletal-subject-2",
                1,
            )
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
