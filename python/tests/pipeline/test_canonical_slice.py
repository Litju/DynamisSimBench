"""Qualification of the single canonical quantity mapping, derivation and read-back."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from dynamisbench.adapters.mujoco.squat import case, native
from dynamisbench.evidence import (
    SealResult,
    VerificationResult,
    parse_run_id,
    verify_sealed_bundle,
)
from dynamisbench.normalization.canonical import (
    CanonicalMapping,
    NormalizationError,
    canonical_parquet_bytes,
    normalize_identity,
    read_canonical_parquet,
)
from dynamisbench.pipeline import squat
from dynamisbench.pipeline.derivation import derive_run, derived_run_id
from dynamisbench.pipeline.reading import read_run
from dynamisbench.workspace import PersistenceClass, Workspace
from tests.pipeline.support import _parquet_bytes, build_execution

EXPECTED_COLUMNS = ("t", squat.SOURCE_COLUMN)


def _record(*, period: float = 0.01, duration: float = 0.03) -> dict[str, object]:
    return {
        "schema": native.RECORD_SCHEMA,
        "completed": True,
        "failure": "",
        "sample_period_s": period,
        "duration_s": duration,
    }


def test_the_selected_quantity_mapping_comes_from_accepted_squat_authority() -> None:
    mapping = squat.canonical_mapping()
    quantity = squat.canonical_quantity()

    assert mapping.quantity_id == "q.squat.knee-flexion-left"
    assert mapping.quantity_version == "1.0.0"
    assert mapping.unit == "1"
    assert mapping.frame_id == "joint-hinge"
    assert "flexion" in mapping.sign_convention
    assert mapping.source == "joint.knee_flexion_l.angle"
    assert mapping.transform_name == "identity"
    assert mapping.transform_version == "1.0.0"
    assert mapping.sampling_kind == "uniform"
    assert mapping.time_basis == "relative_to_start"
    assert quantity.sampling.rate_hz == 100.0
    assert squat.ORACLE_QPOS_ADDRESS == 7 + list(case.JOINT_NAMES).index("knee_flexion_l")


def test_identity_mapping_preserves_sign_and_roundtrips_the_time_grid_unit_and_frame() -> None:
    times = [0.0, 0.01, 0.02, 0.03]
    values = [-0.25, 0.0, 0.5, 1.0]
    samples = _parquet_bytes({"t": times, squat.SOURCE_COLUMN: values})
    record = _record()
    series = squat.normalize(record, samples)

    assert list(series.t) == times
    assert list(series.values(squat.QUANTITY_ID)) == values
    column = series.columns[0]
    assert column.unit == "1"
    assert column.frame_id == "joint-hinge"
    assert column.transform == "identity@1.0.0"
    assert column.source == "joint.knee_flexion_l.angle"
    assert column.sign_convention == squat.canonical_mapping().sign_convention

    raw = canonical_parquet_bytes(series)
    assert raw == canonical_parquet_bytes(series)
    roundtrip = read_canonical_parquet(raw)
    assert roundtrip == series

    checks = squat.verify_time_grid(series, record)
    assert checks.status == "pass"
    assert checks.value == 0.0


def test_off_grid_or_nonfinite_native_values_are_refused_not_regridded() -> None:
    off_grid = _parquet_bytes({"t": [0.0, 0.02, 0.04], squat.SOURCE_COLUMN: [1.0, 2.0, 3.0]})
    with pytest.raises(NormalizationError, match="off the"):
        squat.normalize(_record(duration=0.04), off_grid)

    nonfinite = _parquet_bytes({"t": [0.0, 0.01], squat.SOURCE_COLUMN: [1.0, math.nan]})
    with pytest.raises(NormalizationError, match="non-finite"):
        squat.normalize(_record(duration=0.01), nonfinite)

    missing = _parquet_bytes({"t": [0.0, 0.01], "other": [1.0, 2.0]})
    with pytest.raises(NormalizationError, match="no column"):
        squat.normalize(_record(duration=0.01), missing)


def test_an_unknown_transform_or_incomplete_record_is_refused() -> None:
    mapping = squat.canonical_mapping()
    unsupported = CanonicalMapping(
        quantity_id=mapping.quantity_id,
        quantity_version=mapping.quantity_version,
        source=mapping.source,
        transform_name="scale-by-two",
        transform_version="1.0.0",
        unit=mapping.unit,
        frame_id=mapping.frame_id,
        sign_convention=mapping.sign_convention,
        sampling_kind=mapping.sampling_kind,
        time_basis=mapping.time_basis,
    )
    samples = _parquet_bytes({"t": [0.0, 0.01], squat.SOURCE_COLUMN: [0.1, 0.2]})
    native_table = squat.read_native_columns(samples, columns=EXPECTED_COLUMNS)
    from dynamisbench.normalization.canonical import NormalizationConstants

    with pytest.raises(NormalizationError, match="not supported"):
        normalize_identity(
            native_table,
            mapping=unsupported,
            constants=NormalizationConstants(0.01, 0.01),
        )

    incomplete = {**_record(duration=0.01), "completed": False}
    with pytest.raises(NormalizationError, match="incomplete"):
        squat.normalize(incomplete, samples)


SealedCase = tuple[Workspace, str, VerificationResult, dict[str, bytes], SealResult]


@pytest.fixture(scope="module")
def sealed_case(tmp_path_factory: pytest.TempPathFactory) -> SealedCase:
    root = tmp_path_factory.mktemp("res569-sealed")
    workspace, run_id = build_execution(root)
    execution = verify_sealed_bundle(workspace, parse_run_id(run_id))
    assert execution.is_valid and execution.bundle is not None
    native_bytes = {
        entry.relative_path: (execution.bundle.path / entry.relative_path).read_bytes()
        for entry in execution.bundle.manifest.files
        if entry.relative_path.startswith("native/")
    }
    sealed = derive_run(workspace, run_id)
    return workspace, run_id, execution, native_bytes, sealed


def test_derived_bundle_seals_verifies_and_reads_back_the_one_quantity(
    sealed_case: SealedCase,
) -> None:
    workspace, run_id, execution, native_bytes, sealed = sealed_case
    assert execution.bundle is not None
    derived = verify_sealed_bundle(workspace, parse_run_id(derived_run_id(run_id)))
    assert derived.is_valid and derived.bundle is not None
    assert derived.bundle.evidence_digest == sealed.evidence_digest
    assert derived.bundle.manifest.outcome.value == "succeeded"
    assert derived.bundle.run_id == derived_run_id(run_id)

    read = read_run(workspace, run_id)
    assert read.status == "verified"
    assert read.reasons == []
    assert read.series is not None
    assert len(read.series.t) == 551
    expected = [
        0.45 + 0.28 * math.sin(0.55 * t) + 0.05 * t for t in (index * 0.01 for index in range(551))
    ]
    assert list(read.series.values(squat.QUANTITY_ID)) == pytest.approx(expected, abs=1e-12)
    assert [item["status"] for item in read.verification] == ["pass", "pass", "pass"]
    assert read.assessment["metrics"] == [
        {
            "metric_id": "m.squat.knee-flexion.maximum",
            "label": "Deepest knee flexion",
            "quantity_id": "q.squat.knee-flexion-left",
            "aggregation": "maximum",
            "value": max(expected),
            "unit": "1",
            "operator": None,
            "threshold": None,
            "status": "reported",
            "description": read.assessment["metrics"][0]["description"],
        }
    ]
    assert read.assessment["adapter_checks"][0]["criterion_id"] == "momentum"
    assert read.provenance["execution"]["run_id"] == run_id
    assert read.provenance["execution"]["evidence_digest"] == execution.bundle.evidence_digest.hex
    assert set(read.provenance["definitions"]) == {
        "benchmark",
        "scenario",
        "realization",
        "system_under_test",
        "environment",
    }
    assert len(read.provenance["source_documents"]) == 5
    assert read.catalogue["mapping"]["unit"] == "1"
    assert read.catalogue["mapping"]["frame_id"] == "joint-hinge"
    assert read.catalogue["mapping"]["transform"] == "identity@1.0.0"
    assert read.claim == squat.CANONICAL_SLICE_CLAIM

    # The original sealed native bytes are preserved unchanged beside the derived bundle.
    assert verify_sealed_bundle(workspace, parse_run_id(run_id)).is_valid
    for relative, content in native_bytes.items():
        assert (execution.bundle.path / relative).read_bytes() == content


def test_derivation_is_reproducible_for_identical_native_and_input_bytes(tmp_path: Path) -> None:
    first_workspace, first_run = build_execution(tmp_path / "first")
    second_workspace, second_run = build_execution(tmp_path / "second")
    first = derive_run(first_workspace, first_run)
    second = derive_run(second_workspace, second_run)
    first_bundle = verify_sealed_bundle(
        first_workspace, parse_run_id(derived_run_id(first_run))
    ).bundle
    second_bundle = verify_sealed_bundle(
        second_workspace, parse_run_id(derived_run_id(second_run))
    ).bundle
    assert first_bundle is not None and second_bundle is not None
    assert [entry.relative_path for entry in first.manifest.files] == [
        entry.relative_path for entry in second.manifest.files
    ]
    for relative in (
        "canonical/series.parquet",
        "canonical/catalogue.json",
        "verification.json",
        "assessment.json",
        "run.json",
    ):
        assert (first_bundle.path / relative).read_bytes() == (
            second_bundle.path / relative
        ).read_bytes()


def test_tampered_canonical_payload_is_rejected_without_presenting_a_result(
    tmp_path: Path,
) -> None:
    workspace, run_id = build_execution(tmp_path)
    derive_run(workspace, run_id)
    derived_root = workspace.location(PersistenceClass.SEALED_EVIDENCE).path / derived_run_id(
        run_id
    )
    series_path = derived_root / "canonical" / "series.parquet"
    series_path.write_bytes(series_path.read_bytes() + b"tampered")

    read = read_run(workspace, run_id)
    assert read.status == "rejected"
    assert read.reasons
    assert "payload" in read.reasons[0]
    assert read.verification == []
    assert read.assessment == {}
    assert read.series is None
    assert read.claim is None


@pytest.mark.parametrize(
    ("state_mode", "expected_status"),
    [
        ("match", "pass"),
        ("fail", "fail"),
        ("inconclusive", "inconclusive"),
        ("unsupported", "unsupported"),
    ],
)
def test_independent_oracle_statuses_are_separate_from_the_structural_seal(
    tmp_path: Path, state_mode: str, expected_status: str
) -> None:
    workspace, run_id = build_execution(tmp_path, state_mode=state_mode)
    sealed = derive_run(workspace, run_id)

    derived = verify_sealed_bundle(workspace, parse_run_id(derived_run_id(run_id)))
    assert derived.is_valid
    assert derived.bundle is not None and sealed.evidence_digest == derived.bundle.evidence_digest
    read = read_run(workspace, run_id)
    assert read.status == "verified"
    checks = {item["check_id"]: item for item in read.verification}
    assert checks["time-grid"]["status"] == "pass"
    assert checks["canonical-roundtrip"]["status"] == "pass"
    assert checks["knee-flexion-oracle"]["status"] == expected_status
    assert read.assessment["metrics"][0]["status"] == "reported"
